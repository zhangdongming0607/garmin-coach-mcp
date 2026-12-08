"""Tests for region routing, API key storage, date chunking, and 401 auto-refresh."""

from __future__ import annotations

from datetime import date
import os
from pathlib import Path
import stat

from garmin_personal_api import BearerToken, HttpError
import pytest

from garmin_coach_mcp.config import (
    CN_BASE_URL,
    COM_BASE_URL,
    GarminCoachConfig,
    save_api_key,
)
from garmin_coach_mcp.gateway import GarminPersonalGateway, chunk_date_range


def test_default_cn_region_disables_env_proxy() -> None:
    cfg = GarminCoachConfig.from_env({})
    assert cfg.region == "cn"
    assert cfg.base_url == CN_BASE_URL
    assert cfg.use_env_proxy is False
    assert cfg.token_cache_file.name.endswith("-cn.json")


def test_com_region_routing_and_proxy_default() -> None:
    cfg = GarminCoachConfig.from_env({"GARMIN_REGION": "com"})
    assert cfg.region == "com"
    assert cfg.base_url == COM_BASE_URL
    assert cfg.use_env_proxy is True
    assert cfg.token_cache_file.name.endswith("-com.json")


def test_save_api_key_sets_0600_permissions(tmp_path: Path) -> None:
    key_path = tmp_path / "garmin" / "key"
    saved = save_api_key("  test-personal-key-12345  \n", key_path)
    assert saved == key_path
    assert key_path.read_text(encoding="utf-8") == "test-personal-key-12345\n"
    mode = stat.S_IMODE(os.stat(key_path).st_mode)
    assert mode == 0o600

    cfg = GarminCoachConfig.from_env({}, key_file_override=key_path)
    assert cfg.resolve_key(env={}) == "test-personal-key-12345"


def test_chunk_date_range_splits_over_28_days() -> None:
    chunks = chunk_date_range(date(2026, 10, 1), date(2026, 11, 30), max_days=28)
    assert chunks == [
        (date(2026, 10, 1), date(2026, 10, 28)),
        (date(2026, 10, 29), date(2026, 11, 25)),
        (date(2026, 11, 26), date(2026, 11, 30)),
    ]


def test_gateway_retries_once_on_401_with_forced_token_refresh(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key_path = tmp_path / "key"
    save_api_key("valid-api-key-abcdef", key_path)
    cfg = GarminCoachConfig.from_env({}, key_file_override=key_path)
    gw = GarminPersonalGateway(cfg)

    refresh_flags: list[bool] = []

    def fake_obtain(*, force_refresh: bool = False) -> tuple[str, BearerToken]:
        refresh_flags.append(force_refresh)
        tok = "fresh-jwt" if force_refresh else "stale-jwt"
        return "valid-api-key-abcdef", BearerToken(access_token=tok, expires_at=9999999999.0)

    monkeypatch.setattr(gw, "_obtain_token", fake_obtain)

    seen_headers: list[str] = []

    def op(client: object) -> dict[str, str]:
        auth_hdr = getattr(client, "_headers")["Authorization"]
        seen_headers.append(auth_hdr)
        if auth_hdr == "Bearer stale-jwt":
            raise HttpError(status_code=401, method="GET", url="https://personal.connectapi.garmin.cn/test", response_text="expired")
        return {"ok": auth_hdr}

    res = gw.call(op)
    assert res == {"ok": "Bearer fresh-jwt"}
    assert refresh_flags == [False, True]
    assert seen_headers == ["Bearer stale-jwt", "Bearer fresh-jwt"]
