"""ResZii Auth package (Claude Account CLI & optional Anthropic API)."""

from .store import (
    DEFAULT_API_BASE_URL,
    DEFAULT_API_MODEL,
    AuthProfile,
    AuthStore,
    ProviderType,
    detect_persistence_dir,
    is_claude_cli_available,
    normalize_base_url,
)

__all__ = [
    "DEFAULT_API_BASE_URL",
    "DEFAULT_API_MODEL",
    "AuthProfile",
    "AuthStore",
    "ProviderType",
    "detect_persistence_dir",
    "is_claude_cli_available",
    "normalize_base_url",
]
