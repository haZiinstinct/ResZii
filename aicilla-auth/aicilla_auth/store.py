"""Encrypted credential & provider profile storage with LUKS persistence awareness."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field

ProviderType = Literal["anthropic", "openai_compatible", "ollama", "offline"]


class AuthProfile(BaseModel):
    provider: ProviderType = "offline"
    auth_mode: Literal["none", "api_key", "oauth"] = "none"
    api_key: str | None = None
    oauth_access_token: str | None = None
    oauth_refresh_token: str | None = None
    base_url: str | None = None
    model: str = "claude-sonnet-4-5"
    custom_headers: dict[str, str] = Field(default_factory=dict)

    @property
    def is_configured(self) -> bool:
        if self.provider == "offline":
            return False
        if self.provider == "ollama":
            return True
        return bool(self.api_key or self.oauth_access_token)

    def masked_secret(self) -> str:
        secret = self.api_key or self.oauth_access_token or ""
        if not secret:
            return "(nicht gesetzt)"
        if len(secret) <= 10:
            return "***"
        return f"{secret[:6]}...{secret[-4:]}"


def detect_persistence_dir() -> tuple[Path, bool]:
    """Detect if a live-boot LUKS persistence mount is active, else return user config dir."""
    persistence_candidates = [
        Path("/run/live/persistence"),
        Path("/lib/live/mount/persistence"),
    ]
    is_persistent = any(
        cand.is_dir() and any(cand.iterdir())
        for cand in persistence_candidates
        if cand.exists()
    )

    env_override = os.environ.get("AICILLA_CONFIG_DIR")
    if env_override:
        return Path(env_override), is_persistent

    live_sys_cfg = Path("/etc/aicilla/config")
    if live_sys_cfg.is_dir():
        return live_sys_cfg, is_persistent

    if os.environ.get("XDG_CONFIG_HOME"):
        base = Path(os.environ["XDG_CONFIG_HOME"]) / "aicilla"
    else:
        base = Path.home() / ".config" / "aicilla"
    return base, is_persistent


class AuthStore:
    """Stores provider credentials encrypted at rest (Fernet AES-128-CBC + HMAC-SHA256)."""

    KEY_FILENAME = ".store.key"
    DATA_FILENAME = "credentials.enc"

    def __init__(self, config_dir: Path | str | None = None) -> None:
        if config_dir is not None:
            self.config_dir = Path(config_dir)
            self.is_persistent = True
        else:
            self.config_dir, self.is_persistent = detect_persistence_dir()
        self.key_path = self.config_dir / self.KEY_FILENAME
        self.data_path = self.config_dir / self.DATA_FILENAME

    def _ensure_dir(self) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.config_dir, 0o700)
        except OSError:
            pass

    def _load_or_create_fernet(self) -> Fernet:
        self._ensure_dir()
        if self.key_path.is_file():
            raw_key = self.key_path.read_bytes().strip()
        else:
            raw_key = Fernet.generate_key()
            self.key_path.write_bytes(raw_key)
            try:
                os.chmod(self.key_path, 0o600)
            except OSError:
                pass
        return Fernet(raw_key)

    def save(self, profile: AuthProfile) -> None:
        fernet = self._load_or_create_fernet()
        payload = profile.model_dump_json().encode("utf-8")
        encrypted = fernet.encrypt(payload)
        self.data_path.write_bytes(encrypted)
        try:
            os.chmod(self.data_path, 0o600)
        except OSError:
            pass

    def load(self, *, include_env: bool = True) -> AuthProfile:
        profile = AuthProfile(provider="offline", auth_mode="none")

        if self.data_path.is_file() and self.key_path.is_file():
            try:
                fernet = self._load_or_create_fernet()
                decrypted = fernet.decrypt(self.data_path.read_bytes())
                profile = AuthProfile.model_validate_json(decrypted.decode("utf-8"))
            except (InvalidToken, ValueError, OSError):
                profile = AuthProfile(provider="offline", auth_mode="none")

        if include_env:
            profile = self._apply_env_overrides(profile)

        return profile

    @staticmethod
    def _apply_env_overrides(profile: AuthProfile) -> AuthProfile:
        env_provider = os.environ.get("AICILLA_PROVIDER", "").strip().lower()
        anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
        openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        custom_base = os.environ.get("AICILLA_BASE_URL", "").strip() or None
        custom_model = os.environ.get("AICILLA_MODEL", "").strip() or None

        if env_provider == "offline":
            return AuthProfile(provider="offline", auth_mode="none")

        if anthropic_key and (not profile.is_configured or env_provider == "anthropic"):
            return AuthProfile(
                provider="anthropic",
                auth_mode="api_key",
                api_key=anthropic_key,
                base_url=custom_base or "https://api.anthropic.com",
                model=custom_model or "claude-sonnet-4-5",
            )

        if openrouter_key and (not profile.is_configured or env_provider in {"openrouter", "openai_compatible"}):
            return AuthProfile(
                provider="openai_compatible",
                auth_mode="api_key",
                api_key=openrouter_key,
                base_url=custom_base or "https://openrouter.ai/api/v1",
                model=custom_model or "anthropic/claude-sonnet-4.5",
                custom_headers={"HTTP-Referer": "https://ai-cilla.local", "X-Title": "AI-Cilla"},
            )

        if openai_key and (not profile.is_configured or env_provider in {"openai", "openai_compatible"}):
            return AuthProfile(
                provider="openai_compatible",
                auth_mode="api_key",
                api_key=openai_key,
                base_url=custom_base or "https://api.openai.com/v1",
                model=custom_model or "gpt-4.1",
            )

        if env_provider == "ollama":
            return AuthProfile(
                provider="ollama",
                auth_mode="none",
                base_url=custom_base or "http://127.0.0.1:11434",
                model=custom_model or "qwen2.5:7b",
            )

        return profile

    def clear(self) -> None:
        if self.data_path.is_file():
            self.data_path.unlink(missing_ok=True)


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, S256 code_challenge) for Claude CLI OAuth."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class ClaudeOAuthFlow:
    """PKCE OAuth 2.0 flow helper for Anthropic / Claude CLI login (with external CLI fallback)."""

    DEFAULT_AUTH_URL = "https://claude.ai/oauth/authorize"
    DEFAULT_TOKEN_URL = "https://console.anthropic.com/v1/oauth/token"
    DEFAULT_CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
    DEFAULT_REDIRECT_URI = "https://console.anthropic.com/oauth/code/callback"

    def __init__(
        self,
        *,
        client_id: str | None = None,
        auth_url: str | None = None,
        token_url: str | None = None,
        redirect_uri: str | None = None,
    ) -> None:
        self.client_id = client_id or os.environ.get("AICILLA_CLAUDE_CLIENT_ID", self.DEFAULT_CLIENT_ID)
        self.auth_url = auth_url or self.DEFAULT_AUTH_URL
        self.token_url = token_url or self.DEFAULT_TOKEN_URL
        self.redirect_uri = redirect_uri or self.DEFAULT_REDIRECT_URI
        self.verifier, self.challenge = generate_pkce_pair()
        self.state = secrets.token_urlsafe(24)

    def build_authorize_url(self, scope: str = "org:create_api_key user:profile user:inference") -> str:
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "scope": scope,
            "code_challenge": self.challenge,
            "code_challenge_method": "S256",
            "state": self.state,
        }
        return f"{self.auth_url}?{urlencode(params)}"

    def exchange_code(self, raw_code: str, *, timeout: float = 20.0) -> AuthProfile:
        """Exchange authorization code (supports `code#state` paste format) for OAuth tokens."""
        code = raw_code.strip()
        returned_state = self.state
        if "#" in code:
            code, returned_state = code.split("#", 1)

        payload = {
            "grant_type": "authorization_code",
            "code": code,
            "state": returned_state,
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "code_verifier": self.verifier,
        }
        resp = httpx.post(self.token_url, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()

        access_token = data.get("access_token")
        if not access_token:
            raise ValueError(f"OAuth-Antwort enthält kein access_token: {json.dumps(data)[:200]}")

        return AuthProfile(
            provider="anthropic",
            auth_mode="oauth",
            oauth_access_token=access_token,
            oauth_refresh_token=data.get("refresh_token"),
            base_url="https://api.anthropic.com",
            model="claude-sonnet-4-5",
        )
