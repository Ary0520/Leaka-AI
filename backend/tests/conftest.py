import pytest


@pytest.fixture(autouse=True)
def _supabase_auth_mode_by_default(monkeypatch):
    """
    The suite was written for Supabase-style auth (401 without credentials). With no
    SUPABASE_* configured the app now defaults to single-user local mode, so pin the
    default test mode explicitly. Tests of local mode (test_local_auth.py) override it.
    """
    monkeypatch.setenv("LEAKA_AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_JWKS_URL", "https://example.invalid/auth/v1/.well-known/jwks.json")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("LEAKA_LOCAL_MODE_ALLOW_REMOTE", raising=False)
    monkeypatch.delenv("LEAKA_BIND_HOST", raising=False)
