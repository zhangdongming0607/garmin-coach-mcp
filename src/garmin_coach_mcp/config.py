"""Configuration, region routing (.cn / .com), and API key management."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import os
from pathlib import Path

from garmin_personal_api import (
    DEFAULT_API_KEY_FILE,
    GarminPersonalApiError,
    resolve_api_key,
)

CN_BASE_URL = "https://personal.connectapi.garmin.cn"
COM_BASE_URL = "https://personal.connectapi.garmin.com"

CN_KEY_PORTAL_URL = "https://connect.garmin.cn/app/settings/personalApiToken"
COM_KEY_PORTAL_URL = "https://connect.garmin.com/app/settings/personalApiToken"

REGION_ENV_VAR = "GARMIN_REGION"
KEY_FILE_ENV_VAR = "GARMIN_PERSONAL_API_KEY_FILE"
BASE_URL_ENV_VAR = "GARMIN_PERSONAL_API_BASE_URL"
USE_ENV_PROXY_VAR = "GARMIN_USE_ENV_PROXY"


def normalize_region(raw: str | None) -> str:
    """Normalize region string to 'cn' or 'com' (defaults to 'cn')."""
    if not raw:
        return "cn"
    val = raw.strip().lower()
    if val in {"cn", "china", "zh", "zh-cn", "zh_cn", "garmin.cn"}:
        return "cn"
    if val in {"com", "global", "intl", "international", "us", "garmin.com"}:
        return "com"
    raise GarminPersonalApiError(
        f"Unsupported GARMIN_REGION={raw!r}; expected 'cn' or 'com'."
    )


def _parse_bool(raw: str | None, *, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class GarminCoachConfig:
    """Resolved runtime configuration for garmin-coach-mcp."""

    region: str
    base_url: str
    key_portal_url: str
    key_file: Path | None
    token_cache_file: Path
    use_env_proxy: bool
    timeout: float = 30.0

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        region_override: str | None = None,
        key_file_override: str | Path | None = None,
    ) -> GarminCoachConfig:
        source = os.environ if env is None else env
        explicit_base = source.get(BASE_URL_ENV_VAR, "").strip()

        if region_override:
            region = normalize_region(region_override)
        elif explicit_base.endswith(".cn") or ".garmin.cn/" in explicit_base:
            region = "cn"
        elif explicit_base.endswith(".com") or ".garmin.com/" in explicit_base:
            region = "com"
        else:
            region = normalize_region(source.get(REGION_ENV_VAR))

        base_url = (
            explicit_base.rstrip("/")
            if explicit_base
            else (CN_BASE_URL if region == "cn" else COM_BASE_URL)
        )
        key_portal_url = CN_KEY_PORTAL_URL if region == "cn" else COM_KEY_PORTAL_URL

        raw_key_file = (
            str(key_file_override)
            if key_file_override is not None
            else source.get(KEY_FILE_ENV_VAR, "").strip()
        )
        key_file = Path(raw_key_file).expanduser() if raw_key_file else None

        config_dir = Path("~/.config/garmin").expanduser()
        token_cache_file = config_dir / f"connect-personal-api-bearer-token-{region}.json"

        # Default to direct connection for .cn so overseas TUN/HTTP_PROXY doesn't break domestic TLS.
        default_proxy = region != "cn"
        use_env_proxy = _parse_bool(source.get(USE_ENV_PROXY_VAR), default=default_proxy)

        return cls(
            region=region,
            base_url=base_url,
            key_portal_url=key_portal_url,
            key_file=key_file,
            token_cache_file=token_cache_file,
            use_env_proxy=use_env_proxy,
        )

    def resolve_key(
        self,
        explicit_key: str | None = None,
        *,
        env: Mapping[str, str] | None = None,
    ) -> str:
        """Resolve the Garmin Personal API key using official precedence rules."""
        return resolve_api_key(
            explicit_key,
            env=os.environ if env is None else env,
            key_file=self.key_file,
        )

    @property
    def effective_key_file_display(self) -> Path:
        return (self.key_file or DEFAULT_API_KEY_FILE).expanduser()


def save_api_key(
    api_key: str,
    key_file: str | Path | None = None,
) -> Path:
    """Save a Garmin Personal API key securely with 0600 permissions."""
    cleaned = api_key.strip()
    if not cleaned:
        raise ValueError("API key must not be empty.")
    target = Path(key_file or DEFAULT_API_KEY_FILE).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = target.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(cleaned + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(target)
    return target
