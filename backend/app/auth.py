"""
Supabase JWT authentication for FastAPI.

New Supabase projects (2025+) use asymmetric ES256 signing via JWKS.
We fetch the public keys from the JWKS endpoint once, cache them in-process,
and verify every incoming Bearer token locally — no network round-trip per request.

Verified against:
  https://objectgraph.com/blog/migrating-supabase-jwt-jwks/
  https://supabase.com/docs/guides/auth/jwts
"""

import hashlib
import logging
import os
import sys
import threading
from datetime import datetime
from typing import Any, Optional

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwk, jwt

from .config import settings

logger = logging.getLogger("revguard.auth")

_bearer = HTTPBearer(auto_error=False)


# ── Auth mode: "supabase" (multi-user) or "local" (single user, no sign-in) ───
# LEAKA_AUTH_MODE=local   every request is one fixed local admin user. Meant for a
#                         self-hosted instance on your own machine; it has NO login,
#                         so it refuses to start unless bound to localhost (or
#                         LEAKA_LOCAL_MODE_ALLOW_REMOTE=true).
# LEAKA_AUTH_MODE=supabase  Supabase JWTs (needs SUPABASE_JWKS_URL).
# unset                   supabase when SUPABASE_JWKS_URL is set, local when no
#                         SUPABASE_* variable is set. A half-configured Supabase
#                         (only SUPABASE_URL) is an ERROR, never a silent local mode.
LOCAL_USER_ID = "00000000-0000-4000-8000-000000000001"
LOCAL_USER_EMAIL = "admin@localhost"
_LOOPBACK_HOSTS = {"localhost", "::1", "[::1]"}


class AuthConfigError(RuntimeError):
    """The auth environment is inconsistent; the server must not guess."""


def local_user() -> dict[str, Any]:
    return {
        "sub": LOCAL_USER_ID,
        "email": LOCAL_USER_EMAIL,
        "role": "authenticated",
        "user_metadata": {"full_name": "Local admin"},
        "is_local": True,
    }


def auth_mode() -> str:
    """Resolve the auth mode from the environment, or raise AuthConfigError."""
    explicit = os.getenv("LEAKA_AUTH_MODE", "").strip().lower()
    jwks = (os.getenv("SUPABASE_JWKS_URL") or "").strip()
    url = (os.getenv("SUPABASE_URL") or "").strip()
    if explicit not in ("", "local", "supabase"):
        raise AuthConfigError(f"LEAKA_AUTH_MODE={explicit!r} is not valid; use 'local' or 'supabase'.")
    if explicit == "local":
        if jwks or url:
            raise AuthConfigError(
                "LEAKA_AUTH_MODE=local but SUPABASE_URL / SUPABASE_JWKS_URL is also set. Remove the "
                "Supabase variables for local mode, or set LEAKA_AUTH_MODE=supabase."
            )
        return "local"
    if explicit == "supabase":
        if not jwks:
            raise AuthConfigError("LEAKA_AUTH_MODE=supabase requires SUPABASE_JWKS_URL to be set.")
        return "supabase"
    if jwks:
        return "supabase"
    if url:
        raise AuthConfigError(
            "SUPABASE_URL is set but SUPABASE_JWKS_URL is not: Supabase is half-configured. Set "
            "SUPABASE_JWKS_URL (https://<project>.supabase.co/auth/v1/.well-known/jwks.json), or remove "
            "SUPABASE_URL to run in single-user local mode (LEAKA_AUTH_MODE=local)."
        )
    return "local"


def is_local_mode() -> bool:
    """True in local mode. Never raises: a broken config counts as 'not local'
    (the API refuses to start in that case, see validate_auth_config)."""
    try:
        return auth_mode() == "local"
    except AuthConfigError:
        return False


def _bind_host() -> str:
    """The address the server is reachable on. LEAKA_BIND_HOST wins (set it when a
    container or proxy publishes the port); else `--host` from the command line;
    else uvicorn's default, 127.0.0.1."""
    env = os.getenv("LEAKA_BIND_HOST", "").strip()
    if env:
        return env
    argv = sys.argv
    for i, arg in enumerate(argv):
        if arg == "--host" and i + 1 < len(argv):
            return argv[i + 1].strip()
        if arg.startswith("--host="):
            return arg.split("=", 1)[1].strip()
    return "127.0.0.1"


def _is_loopback(host: str) -> bool:
    host = host.strip().lower()
    return host in _LOOPBACK_HOSTS or host == "127.0.0.1" or host.startswith("127.")


def validate_auth_config() -> str:
    """Call at API startup. Returns the mode, or raises AuthConfigError."""
    mode = auth_mode()
    if mode != "local":
        return mode
    host = _bind_host()
    allow_remote = os.getenv("LEAKA_LOCAL_MODE_ALLOW_REMOTE", "").strip().lower() in ("1", "true", "yes")
    if not _is_loopback(host) and not allow_remote:
        raise AuthConfigError(
            f"Local auth mode has no login, and this server is bound to {host!r}, not localhost. "
            "Anyone who can reach it would be the admin. Bind to 127.0.0.1 (set LEAKA_BIND_HOST=127.0.0.1 "
            "if a container publishes the port on loopback only), configure Supabase, or set "
            "LEAKA_LOCAL_MODE_ALLOW_REMOTE=true if you accept that risk (e.g. behind your own auth proxy)."
        )
    logger.warning(
        "LOCAL AUTH MODE: there is no login. Every request is treated as the admin user %s. "
        "Bound to %s%s. Do not expose this instance to a network you do not trust.",
        LOCAL_USER_EMAIL,
        host,
        " (LEAKA_LOCAL_MODE_ALLOW_REMOTE=true: REMOTE ACCESS IS OPEN TO ANYONE WHO CAN REACH IT)"
        if allow_remote and not _is_loopback(host)
        else "",
    )
    return mode

# ── JWKS cache ────────────────────────────────────────────────────────────────
_jwks_cache: Optional[dict[str, Any]] = None
_jwks_lock = threading.Lock()


def _get_jwks() -> dict[str, Any]:
    """Fetch JWKS from Supabase and cache in-process (thread-safe)."""
    global _jwks_cache
    if _jwks_cache is not None:
        return _jwks_cache

    url = settings.SUPABASE_JWKS_URL
    if not url:
        raise RuntimeError("SUPABASE_JWKS_URL is not configured in .env")

    with _jwks_lock:
        if _jwks_cache is not None:          # double-check after lock
            return _jwks_cache
        try:
            resp = httpx.get(url, timeout=10)
            resp.raise_for_status()
            _jwks_cache = resp.json()
            logger.info("JWKS fetched and cached from %s", url)
        except Exception as exc:
            logger.error("Failed to fetch JWKS: %s", exc)
            raise RuntimeError(f"Could not fetch Supabase JWKS: {exc}") from exc

    return _jwks_cache


def _get_signing_key(kid: str) -> str:
    """Find the public key matching `kid` in the cached JWKS and return PEM."""
    jwks_data = _get_jwks()
    for key in jwks_data.get("keys", []):
        if key.get("kid") == kid:
            return jwk.construct(key).to_pem().decode()
    # Key not found — might be a rotation; bust cache and retry once
    global _jwks_cache
    _jwks_cache = None
    jwks_data = _get_jwks()
    for key in jwks_data.get("keys", []):
        if key.get("kid") == kid:
            return jwk.construct(key).to_pem().decode()
    raise ValueError(f"No JWKS key found for kid={kid!r}")


def verify_token(token: str) -> dict[str, Any]:
    """
    Verify a Supabase JWT and return its claims.
    Supports ES256 (asymmetric, default for new projects) and HS256 (legacy).
    """
    if is_local_mode():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "JWT sign-in is disabled in local auth mode")
    try:
        header = jwt.get_unverified_header(token)
    except JWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Malformed token") from exc

    alg = header.get("alg", "ES256")

    try:
        if alg == "ES256":
            kid = header.get("kid")
            if not kid:
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token missing kid")
            signing_key = _get_signing_key(kid)
            payload = jwt.decode(
                token,
                signing_key,
                algorithms=["ES256"],
                options={"verify_aud": False},
            )
        else:
            # HS256 fallback — uses the project JWT secret (older projects)
            # If you ever need this path, set SUPABASE_JWT_SECRET in .env
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "HS256 tokens not supported — enable asymmetric signing in Supabase",
            )
    except JWTError as exc:
        logger.warning("JWT verification failed: %s", exc)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc

    return payload


def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> dict[str, Any]:
    """
    FastAPI dependency — extracts and verifies the Supabase Bearer token.
    Returns the JWT payload (contains `sub` = user UUID, `email`, `role`, etc.).
    Raises 401 if token is missing or invalid. In local auth mode returns the fixed
    local admin user for every request.
    """
    if auth_mode() == "local":
        return local_user()
    if not creds or not creds.credentials:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Authentication required. Please sign in.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verify_token(creds.credentials)


def get_current_user_optional(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> Optional[dict[str, Any]]:
    """
    Like get_current_user but returns None instead of raising for unauthenticated requests.
    Used for endpoints that are public but show more data when authed.
    """
    if auth_mode() == "local":
        return local_user()
    if not creds or not creds.credentials:
        return None
    try:
        return verify_token(creds.credentials)
    except HTTPException:
        return None

from fastapi import Header
from sqlalchemy.orm import Session
from .database import get_db
from .models import ApiKey


# ── Server administration ─────────────────────────────────────────────────────
# Global/server-wide settings (the .env-backed Slack webhook, Linear key, Resend
# key, CI token) belong to the operator, not to every logged-in user. An admin is
# identified by email (LEAKA_ADMIN_EMAILS, comma-separated, case-insensitive) or by
# Supabase user id (LEAKA_ADMIN_USER_IDS, used by the worker which only knows the
# owner id). If neither is set, nobody can change global settings through the API;
# edit the env file instead.
def _env_list(name: str) -> set[str]:
    return {v.strip().lower() for v in os.getenv(name, "").split(",") if v.strip()}


def is_server_admin(user: Optional[dict[str, Any]]) -> bool:
    if not user:
        return False
    sub = str(user.get("sub") or "").lower()
    if sub == LOCAL_USER_ID and is_local_mode():
        return True  # the single local user is the operator
    if sub and sub in _env_list("LEAKA_ADMIN_USER_IDS"):
        return True
    email = str(user.get("email") or "").lower()
    return bool(email) and email in _env_list("LEAKA_ADMIN_EMAILS")


def require_server_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not is_server_admin(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Server-wide settings can only be changed by a server admin "
            "(set LEAKA_ADMIN_EMAILS) or in the server's environment file.",
        )
    return user


def global_integrations_allowed(owner_id: Optional[str]) -> bool:
    """
    May this run owner's failures use the server-wide (env) Slack / Linear / email
    config? Only when the instance is single-user (LEAKA_SINGLE_USER=true), the run
    has no owner (legacy), or the owner is a server admin. Otherwise one tenant's
    failures would be posted into the operator's channel / tracker.
    """
    if os.getenv("LEAKA_SINGLE_USER", "").strip().lower() in ("1", "true", "yes"):
        return True
    if is_local_mode():
        return True  # local mode is single-user by definition
    if not owner_id:
        return True
    return is_server_admin({"sub": owner_id})


# ── API keys ──────────────────────────────────────────────────────────────────
def lookup_api_key(db: Session, raw_key: str, required_scope: Optional[str] = None) -> Optional[ApiKey]:
    """
    Resolve a raw API key to its row, or None. Rejects expired keys and (when
    `required_scope` is given) keys of another scope. Touches last_used_at.
    """
    if not raw_key:
        return None
    key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    api_key = db.query(ApiKey).filter(ApiKey.key_hash == key_hash).first()
    if not api_key:
        return None
    if api_key.expires_at is not None and api_key.expires_at <= datetime.utcnow():
        return None
    if required_scope and (api_key.scope or "developer") != required_scope:
        return None
    api_key.last_used_at = datetime.utcnow()
    db.commit()
    return api_key


def get_runner_user(
    x_runner_token: str = Header(..., description="Long-lived API key for CI/CD runners"),
    db: Session = Depends(get_db)
) -> dict[str, Any]:
    """
    Authenticates a self-hosted Runner using a long-lived, unexpired API key of
    scope "runner". Returns `{"sub": owner_id}` so it interfaces with the
    owner-scoped lookups.
    """
    api_key = lookup_api_key(db, x_runner_token, required_scope="runner")
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired or revoked Runner Token."
        )
    return {"sub": api_key.owner_id, "is_runner": True, "api_key_id": api_key.id}

def get_extension_user(
    authorization: Optional[str] = Header(None, description="Bearer token for Extension API Key"),
    db: Session = Depends(get_db)
) -> dict[str, Any]:
    """
    Authenticates the Chrome Extension using a long-lived API Key provided as Bearer token.
    """
    if auth_mode() == "local":
        # No sign-in in local mode: a valid API key resolves to its owner, anything
        # else (including no header) is the local user.
        if authorization and authorization.startswith("Bearer "):
            api_key = lookup_api_key(db, authorization.split(" ", 1)[1].strip())
            if api_key:
                return {"sub": api_key.owner_id, "is_api_key": True}
        return local_user()

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header. Expected 'Bearer <api_key>'."
        )
    
    token = authorization.split(" ", 1)[1].strip()
    
    # Try as Supabase JWT first, if it fails, try as API Key
    try:
        return verify_token(token)
    except Exception:
        pass
        
    api_key = lookup_api_key(db, token)
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired or revoked Extension API Key."
        )
    
    return {"sub": api_key.owner_id, "is_api_key": True}
