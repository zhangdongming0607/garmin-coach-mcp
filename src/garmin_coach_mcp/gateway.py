"""Official Garmin Personal API gateway with region routing, 401 refresh, and date chunking."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any, TypeVar

from garmin_personal_api import (
    BearerToken,
    GarminPersonalApiClient,
    GarminPersonalApiError,
    HttpError,
    PersonalApiAuthenticator,
)
import requests

from .config import GarminCoachConfig

T = TypeVar("T")
MAX_GARMIN_RANGE_DAYS = 28


def chunk_date_range(
    start_d: date,
    end_d: date,
    *,
    max_days: int = MAX_GARMIN_RANGE_DAYS,
) -> list[tuple[date, date]]:
    """Split an inclusive date range into windows of at most `max_days` days."""
    if end_d < start_d:
        raise ValueError(f"end_date ({end_d}) must not precede start_date ({start_d}).")
    chunks: list[tuple[date, date]] = []
    cursor = start_d
    step = timedelta(days=max_days - 1)
    while cursor <= end_d:
        chunk_end = min(end_d, cursor + step)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    return chunks


class GarminPersonalGateway:
    """High-reliability wrapper around Garmin's official Personal API."""

    def __init__(self, config: GarminCoachConfig | None = None) -> None:
        self.config = config or GarminCoachConfig.from_env()

    def _build_session(self) -> requests.Session:
        sess = requests.Session()
        sess.trust_env = self.config.use_env_proxy
        return sess

    def _obtain_token(self, *, force_refresh: bool = False) -> tuple[str, BearerToken]:
        api_key = self.config.resolve_key()
        with self._build_session() as auth_session:
            auth = PersonalApiAuthenticator(
                timeout=self.config.timeout,
                session=auth_session,
                bearer_token_cache_file=self.config.token_cache_file,
            )
            auth.base_url = self.config.base_url
            token = auth.obtain_token(api_key, force_refresh=force_refresh)
            return api_key, token

    def auth_diagnostics(self, *, verify_remote: bool = False) -> dict[str, Any]:
        """Return clear authentication & region readiness without leaking secrets."""
        info: dict[str, Any] = {
            "region": self.config.region,
            "base_url": self.config.base_url,
            "key_portal_url": self.config.key_portal_url,
            "key_file_path": str(self.config.effective_key_file_display),
            "token_cache_file": str(self.config.token_cache_file),
            "direct_connection_ignore_env_proxy": not self.config.use_env_proxy,
        }
        try:
            key = self.config.resolve_key()
            info["api_key_configured"] = True
            info["api_key_preview"] = f"{key[:4]}...{key[-4:]}" if len(key) >= 10 else "***"
        except GarminPersonalApiError as exc:
            info["api_key_configured"] = False
            info["setup_instructions"] = (
                f"未检测到 Garmin Personal API Key。请打开 {self.config.key_portal_url} "
                f"点击创建 Personal API Key，然后运行 `garmin-coach set-key <YOUR_KEY>` "
                f"或在环境变量配置 `GARMIN_PERSONAL_API_KEY`。"
            )
            info["detail"] = str(exc)
            return info

        if verify_remote:
            try:
                _, token = self._obtain_token(force_refresh=False)
                info["token_valid"] = True
                info["token_expires_at_epoch"] = int(token.expires_at)
                profile = self.call(lambda c: c.get_user_profile_settings())
                if isinstance(profile, dict):
                    info["profile_connected"] = True
                    info["measurement_system"] = profile.get("measurementSystem")
            except Exception as exc:  # noqa: BLE001
                info["token_valid"] = False
                info["error"] = str(exc)
        return info

    def call(self, fn: Callable[[GarminPersonalApiClient], T]) -> T:
        """Execute a Personal API call with automatic 1x bearer-token refresh on HTTP 401."""
        _, token = self._obtain_token(force_refresh=False)
        with self._build_session() as api_session:
            client = GarminPersonalApiClient(
                token.access_token,
                timeout=self.config.timeout,
                session=api_session,
            )
            client.base_url = self.config.base_url
            try:
                return fn(client)
            except HttpError as err:
                if err.status_code != 401:
                    raise
                _, refreshed = self._obtain_token(force_refresh=True)
                client.update_bearer_token(refreshed.access_token)
                return fn(client)

    def fetch_chunked_list(
        self,
        start_d: date,
        end_d: date,
        fetcher: Callable[[GarminPersonalApiClient, date, date], Any],
        extractor: Callable[[Any], list[dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        """Fetch date-range data across >28-day spans cleanly."""
        windows = chunk_date_range(start_d, end_d)

        def _run(client: GarminPersonalApiClient) -> list[dict[str, Any]]:
            merged: list[dict[str, Any]] = []
            for w_start, w_end in windows:
                raw = fetcher(client, w_start, w_end)
                merged.extend(extractor(raw))
            return merged

        return self.call(_run)
