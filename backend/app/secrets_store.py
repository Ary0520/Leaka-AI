"""
Secret store — encrypt-at-rest secret references for PR Intelligence
(Requirement 9.3: secrets are stored as references, never plaintext, and are
never returned by any read API or shipped to the browser).

Design:
  A "secret ref" is an OPAQUE, encrypted-at-rest token of the form
      enc:v1:<fernet-ciphertext>
  It is what gets persisted in RepoConnection.secret_ref / webhook_secret_ref.
  The plaintext token/secret is NEVER stored in a column and NEVER returned by
  any API. Only server-side callers (the GitHub client, webhook verification)
  call `resolve_secret_ref(...)` to decrypt it in-memory for a single use.

Key management:
  Encryption uses Fernet (AES-128-CBC + HMAC) from the `cryptography` package
  (already a dependency via python-jose[cryptography]). The key comes from the
  `SECRET_STORE_KEY` env var (a urlsafe-base64 32-byte Fernet key). If unset, a
  key is DERIVED deterministically from the app's environment for local/dev use
  and a loud warning is logged — production MUST set SECRET_STORE_KEY.

This module has no DB dependency: the ciphertext lives inline in the ref, so no
extra table/migration is needed and the secret is portable with its row.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.types import Text, TypeDecorator

logger = logging.getLogger("revguard.secrets")

_REF_PREFIX = "enc:v1:"
_MASK = "••••••••"

# Process-cached Fernet instance.
_fernet: Fernet | None = None
_fernet_key_src: str | None = None


def _derive_dev_key() -> bytes:
    """
    Deterministically derive a Fernet key for local/dev when SECRET_STORE_KEY is
    unset. NOT for production — logs a warning. Derived from a fixed app salt +
    DATABASE_URL so it is stable across restarts on the same machine.
    """
    from .config import settings
    seed = f"leaka-secret-store::{settings.DATABASE_URL}".encode("utf-8")
    digest = hashlib.sha256(seed).digest()  # 32 bytes
    return base64.urlsafe_b64encode(digest)


def _get_fernet() -> Fernet:
    global _fernet, _fernet_key_src
    key_env = os.getenv("SECRET_STORE_KEY")
    src = key_env or "__dev_derived__"
    if _fernet is not None and _fernet_key_src == src:
        return _fernet

    if key_env:
        try:
            key = key_env.encode("utf-8")
            fernet = Fernet(key)  # validates the key
        except Exception as exc:
            raise RuntimeError(
                "SECRET_STORE_KEY is not a valid Fernet key (urlsafe base64, 32 bytes). "
                "Generate one with: python -c \"from cryptography.fernet import Fernet; "
                "print(Fernet.generate_key().decode())\""
            ) from exc
    else:
        if os.getenv("LEAKA_REQUIRE_SECRET_KEY", "").strip().lower() in ("1", "true", "yes"):
            raise RuntimeError(
                "SECRET_STORE_KEY is not set and LEAKA_REQUIRE_SECRET_KEY is enabled. "
                "Refusing to use the insecure dev key."
            )
        logger.critical(
            "SECURITY WARNING: SECRET_STORE_KEY is not set. Falling back to a DEV-ONLY key derived "
            "from DATABASE_URL, which anyone who can read your config can reproduce. Secrets "
            "encrypted this way are NOT safe. Set SECRET_STORE_KEY (python -c \"from "
            "cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\") "
            "before storing real credentials, or set LEAKA_REQUIRE_SECRET_KEY=true to refuse to start without it."
        )
        fernet = Fernet(_derive_dev_key())

    _fernet = fernet
    _fernet_key_src = src
    return fernet


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def store_secret(plaintext: str) -> str:
    """
    Encrypt `plaintext` and return an opaque secret ref ("enc:v1:<ciphertext>").
    The ref is what callers persist; the plaintext is never stored elsewhere.
    """
    if plaintext is None:
        raise ValueError("cannot store a None secret")
    token = _get_fernet().encrypt(plaintext.encode("utf-8"))
    return _REF_PREFIX + token.decode("utf-8")


def resolve_secret_ref(ref: str | None) -> str | None:
    """
    Decrypt an opaque secret ref back to plaintext for a single server-side use.
    Returns None if the ref is missing/malformed/undecryptable. NEVER expose the
    return value through an API.
    """
    if not ref or not ref.startswith(_REF_PREFIX):
        return None
    ciphertext = ref[len(_REF_PREFIX):].encode("utf-8")
    try:
        return _get_fernet().decrypt(ciphertext).decode("utf-8")
    except (InvalidToken, Exception):  # noqa: BLE001 — never leak crypto errors
        logger.warning("Failed to resolve a secret ref (key rotated or corrupt ref).")
        return None


def is_ref(value: str | None) -> bool:
    """True if `value` looks like one of our encrypted secret refs (not plaintext)."""
    return bool(value) and value.startswith(_REF_PREFIX)


def mask() -> str:
    """A constant mask string for API responses that must indicate 'a secret is set'."""
    return _MASK


# ---------------------------------------------------------------------------
# Transparent column encryption (LLM keys, Jira / Slack tokens, env credentials)
# ---------------------------------------------------------------------------
def encrypt_value(plaintext: str | None) -> str | None:
    """Encrypt for storage. None stays None; an already-encrypted ref is not re-encrypted."""
    if plaintext is None:
        return None
    if is_ref(plaintext):
        return plaintext
    return store_secret(plaintext)


def decrypt_value(stored: str | None) -> str | None:
    """
    Decrypt a stored value. Legacy rows written before encryption existed are
    plaintext (no `enc:v1:` prefix) and are returned unchanged, so the upgrade is
    transparent; `migrations._m20_encrypt_secrets_at_rest` re-encrypts them in place.
    An undecryptable ref (wrong / rotated key) resolves to None rather than leaking.
    """
    if stored is None:
        return None
    if not is_ref(stored):
        return stored
    return resolve_secret_ref(stored)


class EncryptedText(TypeDecorator):
    """SQLAlchemy column type: Fernet-encrypted at rest, plaintext in Python."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):  # noqa: ANN001
        return encrypt_value(value)

    def process_result_value(self, value, dialect):  # noqa: ANN001
        return decrypt_value(value)


def derive_signing_secret(purpose: str, dedicated_env: str | None = None) -> bytes:
    """
    A purpose-bound HMAC secret for signing short-lived tokens (e.g. OAuth state).
    Uses the dedicated env var if set, otherwise derives from SECRET_STORE_KEY.
    Raises RuntimeError if neither is configured: there is deliberately no constant
    fallback, so a default value can never be used to forge tokens.
    """
    base = (os.getenv(dedicated_env) if dedicated_env else None) or os.getenv("SECRET_STORE_KEY")
    if not base:
        raise RuntimeError(
            f"No signing secret configured for {purpose}. Set "
            + (f"{dedicated_env} or " if dedicated_env else "")
            + "SECRET_STORE_KEY."
        )
    return hmac.new(base.encode("utf-8"), f"leaka::{purpose}".encode("utf-8"), hashlib.sha256).digest()
