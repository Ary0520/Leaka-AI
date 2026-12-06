"""Health check and LLM connection test."""
import logging

from fastapi import (
    APIRouter,
    Depends,
)

from ..config import settings
from ..auth import (
    get_current_user,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
@router.get("/api/health")
def health():
    model = (
        settings.LLM_MODEL_OPENROUTER if settings.LLM_PROVIDER == "openrouter"
        else settings.LLM_MODEL_OPENAI if settings.LLM_PROVIDER == "openai"
        else settings.LLM_MODEL_ANTHROPIC if settings.LLM_PROVIDER == "anthropic"
        else settings.OLLAMA_MODEL if settings.LLM_PROVIDER == "ollama"
        else "unknown"
    )
    return {"status": "ok", "llm_provider": settings.LLM_PROVIDER, "llm_model": model}


@router.post("/api/settings/llm/test-connection")
async def test_llm_connection(user: dict = Depends(get_current_user)):
    """
    Validate the currently configured LLM provider and API key by making a
    lightweight live API call (no tokens consumed for OpenAI/OpenRouter/Anthropic).

    Returns:
        {"ok": bool, "provider": str, "model": str, "detail": str}
    """
    from ..llm import _test_llm_connection
    result = await _test_llm_connection(owner_id=user["sub"])
    return result
