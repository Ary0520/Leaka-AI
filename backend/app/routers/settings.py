"""Integration settings (.env read/write at runtime)."""
import logging
import os
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..auth import (
    get_current_user,
    is_server_admin,
)
from ..models import (
    UserSettings,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# Integration Settings — read/write .env values at runtime
# ---------------------------------------------------------------------------
_ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), ".env")


def _read_env_file() -> dict[str, str]:
    """Read the backend .env file into a dict."""
    result: dict[str, str] = {}
    if not os.path.isfile(_ENV_PATH):
        return result
    with open(_ENV_PATH) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            result[key.strip()] = val.strip()
    return result


def _write_env_file(updates: dict[str, str]) -> None:
    """Merge updates into the .env file, preserving comments and order."""
    for key, val in updates.items():
        if any(c in str(val) for c in ("\n", "\r", "\x00")):
            raise HTTPException(400, f"Invalid value for {key}: control characters are not allowed.")
    lines: list[str] = []
    if os.path.isfile(_ENV_PATH):
        with open(_ENV_PATH) as f:
            lines = f.readlines()

    written_keys: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#") or not stripped or "=" not in stripped:
            new_lines.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in updates:
            new_lines.append(f"{key}={updates[key]}\n")
            written_keys.add(key)
        else:
            new_lines.append(line)

    # Append any keys not already in the file
    for key, val in updates.items():
        if key not in written_keys:
            new_lines.append(f"{key}={val}\n")

    with open(_ENV_PATH, "w") as f:
        f.writelines(new_lines)


def _mask(val: str | None) -> str:
    """Mask a secret: show first 8 chars then ***"""
    if not val:
        return ""
    if len(val) <= 8:
        return "***"
    return val[:8] + "***"


@router.get("/api/settings/integrations")
def get_integration_settings(user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return current integration config, combining global and user-specific settings."""
    env = _read_env_file()
    
    # Defaults from global env
    llm_provider = env.get("LLM_PROVIDER", "openai")
    openrouter_model = env.get("LLM_MODEL_OPENROUTER", "")
    openai_model = env.get("LLM_MODEL_OPENAI", "")
    anthropic_model = env.get("LLM_MODEL_ANTHROPIC", "")
    ollama_model = env.get("OLLAMA_MODEL", "")
    
    or_set = bool(env.get("OPENROUTER_API_KEY"))
    oa_set = bool(env.get("OPENAI_API_KEY"))
    an_set = bool(env.get("ANTHROPIC_API_KEY"))

    # Override with per-user DB settings
    user_settings = db.query(UserSettings).filter(UserSettings.owner_id == user["sub"]).first()
    if user_settings and user_settings.llm_provider:
        llm_provider = user_settings.llm_provider
        # Only the active provider's key is known to be set from user_settings
        has_key = bool(user_settings.llm_api_key)
        if llm_provider == "openrouter":
            or_set = has_key
            if user_settings.llm_model: openrouter_model = user_settings.llm_model
        elif llm_provider == "openai":
            oa_set = has_key
            if user_settings.llm_model: openai_model = user_settings.llm_model
        elif llm_provider == "anthropic":
            an_set = has_key
            if user_settings.llm_model: anthropic_model = user_settings.llm_model
        elif llm_provider == "ollama":
            if user_settings.llm_model: ollama_model = user_settings.llm_model

    return {
        "linear": {
            "api_key": _mask(env.get("LINEAR_API_KEY")),
            "api_key_set": bool(env.get("LINEAR_API_KEY")),
            "team_id": env.get("LINEAR_TEAM_ID", ""),
        },
        "resend": {
            "api_key": _mask(env.get("RESEND_API_KEY")),
            "api_key_set": bool(env.get("RESEND_API_KEY")),
            "email_from": env.get("EMAIL_FROM", ""),
            "email_alert_to": env.get("EMAIL_ALERT_TO", ""),
        },
        "slack": {
            "webhook_url": _mask(env.get("SLACK_WEBHOOK_URL")),
            "webhook_url_set": bool(env.get("SLACK_WEBHOOK_URL")),
        },
        "llm": {
            "provider": llm_provider,
            "openrouter_model": openrouter_model,
            "openai_model": openai_model,
            "anthropic_model": anthropic_model,
            "ollama_model": ollama_model,
            "openrouter_key_set": or_set,
            "openai_key_set": oa_set,
            "anthropic_key_set": an_set,
        },
        "ci": {
            # Never returned in the clear: the token is a server-wide credential.
            "webhook_token": _mask(env.get("CI_WEBHOOK_TOKEN")),
            "webhook_token_set": bool(env.get("CI_WEBHOOK_TOKEN")),
        },
        # Lets the dashboard disable the global-settings controls for non-admins.
        "is_admin": is_server_admin(user),
    }


class IntegrationSettingsUpdate(BaseModel):
    # Linear
    linear_api_key: Optional[str] = None
    linear_team_id: Optional[str] = None
    # Resend
    resend_api_key: Optional[str] = None
    email_from: Optional[str] = None
    email_alert_to: Optional[str] = None
    # Slack
    slack_webhook_url: Optional[str] = None
    # LLM
    llm_provider: Optional[str] = None
    llm_model_openrouter: Optional[str] = None
    openrouter_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    # CI
    ci_webhook_token: Optional[str] = None


@router.patch("/api/settings/integrations")
def update_integration_settings(body: IntegrationSettingsUpdate, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    """
    Persist integration settings.
    Global integrations (Linear, Resend, Slack, CI) go to .env and os.environ.
    LLM settings (BYOK) go to UserSettings in DB.
    """
    field_map = {
        "linear_api_key": "LINEAR_API_KEY",
        "linear_team_id": "LINEAR_TEAM_ID",
        "resend_api_key": "RESEND_API_KEY",
        "email_from": "EMAIL_FROM",
        "email_alert_to": "EMAIL_ALERT_TO",
        "slack_webhook_url": "SLACK_WEBHOOK_URL",
        "ci_webhook_token": "CI_WEBHOOK_TOKEN",
    }

    updates: dict[str, str] = {}
    for field, env_key in field_map.items():
        val = getattr(body, field)
        if val is not None:  # None = skip; "" = clear
            updates[env_key] = val

    updated_fields = list(updates.keys())

    # Global settings rewrite the server's .env and os.environ for EVERY tenant, so
    # they are server-admin only (LEAKA_ADMIN_EMAILS). Per-user LLM (BYOK) settings
    # below remain available to any signed-in user.
    if updates and not is_server_admin(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Server-wide integration settings can only be changed by a server admin "
            "(set LEAKA_ADMIN_EMAILS) or in the server's environment file.",
        )

    if updates:
        # 1. Persist to .env so changes survive a restart
        _write_env_file(updates)

        # 2. Apply immediately to os.environ so the running process picks them up
        for env_key, val in updates.items():
            if val:
                os.environ[env_key] = val
            elif env_key in os.environ:
                del os.environ[env_key]

    # Handle per-user LLM BYOK settings
    if any(v is not None for v in [body.llm_provider, body.openrouter_api_key, body.openai_api_key, body.anthropic_api_key, body.llm_model_openrouter]):
        owner = user["sub"]
        us = db.query(UserSettings).filter(UserSettings.owner_id == owner).first()
        if not us:
            us = UserSettings(owner_id=owner)
            db.add(us)
            
        if body.llm_provider is not None:
            us.llm_provider = body.llm_provider
            
        # Only update the api key for the provider being saved.
        # This matches how the frontend submits the form.
        provider_to_save = body.llm_provider or us.llm_provider
        if provider_to_save == "openrouter" and body.openrouter_api_key is not None:
            us.llm_api_key = body.openrouter_api_key if body.openrouter_api_key else None
        elif provider_to_save == "openai" and body.openai_api_key is not None:
            us.llm_api_key = body.openai_api_key if body.openai_api_key else None
        elif provider_to_save == "anthropic" and body.anthropic_api_key is not None:
            us.llm_api_key = body.anthropic_api_key if body.anthropic_api_key else None

        if body.llm_model_openrouter is not None and provider_to_save == "openrouter":
            us.llm_model = body.llm_model_openrouter

        db.commit()
        updated_fields.append("llm_settings")

    if not updated_fields:
        return {"message": "Nothing to update", "updated": []}

    logger.info(
        "Integration settings updated live: %s",
        updated_fields,
    )

    return {
        "message": "Settings saved and active immediately.",
        "updated": updated_fields,
    }
