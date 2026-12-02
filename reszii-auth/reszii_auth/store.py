"""Protected credential & provider profile storage with LUKS persistence awareness (Claude-only)."""

from __future__ import annotations

import contextlib
import os
import shutil
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel

ProviderType = Literal["claude_cli", "anthropic", "offline"]

# Default model for the optional Anthropic API-Key mode (the Claude-Account CLI mode uses aliases like "sonnet").
DEFAULT_API_MODEL = "claude-opus-5-5"
DEFAULT_API_BASE_URL = "https://api.anthropic.com"


def is_claude_cli_available() -> bool:
    """Return True if the native `claude` CLI binary is installed on this system."""
    return shutil.which("claude") is not None


def normalize_base_url(base_url: str | None) -> str:
    """Return a safe API base URL: the API key is only ever sent over HTTPS (or to localhost for testing)."""
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return DEFAULT_API_BASE_URL
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        _ = parts.port  # raises ValueError for a malformed port
    except ValueError:
        host, parts = "", None
    # Compare the parsed host exactly: a prefix check would accept "http://localhost.evil.example" or
    # "http://127.0.0.1@evil.example" and send the API key there in clear text.
    if parts is not None and host and parts.username is None and parts.password is None:
        if parts.scheme == "https":
            return url
        if parts.scheme == "http" and host in {"localhost", "127.0.0.1", "::1"}:
            return url
    raise ValueError(f"Unsichere Base-URL abgelehnt (nur https:// erlaubt, keine Zugangsdaten in der URL): {url}")


class AuthProfile(BaseModel):
    provider: ProviderType = "offline"
    auth_mode: Literal["none", "claude_account", "api_key"] = "none"
    api_key: str | None = None
    base_url: str | None = None
    model: str = "sonnet"

    def __repr__(self) -> str:  # never leak the key into logs/tracebacks
        return f"AuthProfile(provider={self.provider!r}, auth_mode={self.auth_mode!r}, model={self.model!r})"

    __str__ = __repr__

    @property
    def is_configured(self) -> bool:
        if self.provider == "offline":
            return False
        if self.provider == "claude_cli":
            return True
        return bool(self.api_key)

    def masked_secret(self) -> str:
        if self.provider == "claude_cli":
            return "Claude-Account (Browser-Login via claude CLI)"
        secret = self.api_key or ""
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

    env_override = os.environ.get("RESZII_CONFIG_DIR")
    if env_override:
        return Path(env_override), is_persistent

    live_sys_cfg = Path("/etc/reszii/config")
    if live_sys_cfg.is_dir():
        return live_sys_cfg, is_persistent

    if os.environ.get("XDG_CONFIG_HOME"):
        base = Path(os.environ["XDG_CONFIG_HOME"]) / "reszii"
    else:
        base = Path.home() / ".config" / "reszii"
    return base, is_persistent


def _write_private(path: Path, data: bytes) -> None:
    """Atomically write `data` with mode 0600 from the first byte (no world-readable window)."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        # Studio runs as root while the config dir belongs to the desktop user: keep the file readable for them.
        if hasattr(os, "chown"):
            with contextlib.suppress(OSError):
                st = path.parent.stat()
                os.chown(tmp, st.st_uid, st.st_gid)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


class AuthStore:
    """Stores the provider profile Fernet-obfuscated with 0600 permissions.

    The Fernet key lives next to the data file, so this only protects against casual disclosure
    (`cat`, backups, screen sharing) — real at-rest protection comes from the LUKS persistence volume.
    """

    KEY_FILENAME = ".store.key"
    DATA_FILENAME = "credentials.enc"

    def __init__(self, config_dir: Path | str | None = None) -> None:
        detected_dir, self.is_persistent = detect_persistence_dir()
        self.config_dir = Path(config_dir) if config_dir is not None else detected_dir
        self.key_path = self.config_dir / self.KEY_FILENAME
        self.data_path = self.config_dir / self.DATA_FILENAME
        self.last_load_error: str | None = None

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
            _write_private(self.key_path, raw_key)
        return Fernet(raw_key)

    def save(self, profile: AuthProfile) -> None:
        fernet = self._load_or_create_fernet()
        payload = profile.model_dump_json().encode("utf-8")
        _write_private(self.data_path, fernet.encrypt(payload))

    def load(self, *, include_env: bool = True) -> AuthProfile:
        profile = AuthProfile(provider="offline", auth_mode="none")
        self.last_load_error = None

        if self.data_path.is_file() and self.key_path.is_file():
            try:
                fernet = Fernet(self.key_path.read_bytes().strip())
                decrypted = fernet.decrypt(self.data_path.read_bytes())
                profile = AuthProfile.model_validate_json(decrypted.decode("utf-8"))
            except (InvalidToken, ValueError, OSError) as exc:
                # Fall back to offline, but keep the reason so CLI/GUI can show it instead of failing silently.
                self.last_load_error = f"Gespeichertes Profil nicht lesbar ({type(exc).__name__}): {self.data_path}"
                profile = AuthProfile(provider="offline", auth_mode="none")

        if include_env:
            profile = self._apply_env_overrides(profile)

        return profile

    @staticmethod
    def _apply_env_overrides(profile: AuthProfile) -> AuthProfile:
        env_provider = os.environ.get("RESZII_PROVIDER", "").strip().lower()
        anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        custom_base = os.environ.get("RESZII_BASE_URL", "").strip() or None
        custom_model = os.environ.get("RESZII_MODEL", "").strip() or None

        if env_provider == "offline":
            return AuthProfile(provider="offline", auth_mode="none")

        if env_provider in {"claude_cli", "claude", "claude_account"}:
            return AuthProfile(
                provider="claude_cli",
                auth_mode="claude_account",
                model=custom_model or "sonnet",
            )

        if anthropic_key and (not profile.is_configured or env_provider == "anthropic"):
            return AuthProfile(
                provider="anthropic",
                auth_mode="api_key",
                api_key=anthropic_key,
                base_url=normalize_base_url(custom_base),
                model=custom_model or DEFAULT_API_MODEL,
            )

        return profile

    def clear(self) -> None:
        if self.data_path.is_file():
            self.data_path.unlink(missing_ok=True)
