"""Install path: the printed client config must be absolute and must actually launch the MCP server."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import re
import shutil

import pytest

from garmin_coach_mcp.cli import _project_dir, build_mcp_config

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TOOLS = {
    "garmin_auth_status",
    "list_recent_runs",
    "analyze_run",
    "check_running_readiness",
    "get_recovery_trends",
    "get_training_load",
    "get_running_fitness",
    "analyze_fit_file",
}


def test_mcp_config_is_absolute_and_consistent() -> None:
    cfg = build_mcp_config(region="cn", uv_path="/opt/homebrew/bin/uv", project_dir="/Users/x/garmin-coach-mcp")
    server = cfg["json"]["mcpServers"]["garmin-coach"]
    assert server == {
        "type": "stdio",
        "command": "/opt/homebrew/bin/uv",
        "args": ["run", "--directory", "/Users/x/garmin-coach-mcp", "garmin-coach-mcp"],
        "env": {"GARMIN_REGION": "cn"},
    }
    assert cfg["doubao_work_form"]["命令"] == server["command"]
    assert cfg["doubao_work_form"]["参数（每项单独添加）"] == server["args"]
    for cmd in cfg["cli_commands"].values():
        assert "/opt/homebrew/bin/uv run --directory /Users/x/garmin-coach-mcp garmin-coach-mcp" in cmd
        assert "GARMIN_REGION=cn" in cmd


def test_project_dir_points_at_repo() -> None:
    assert Path(_project_dir()) == ROOT


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not installed")
def test_generated_config_launches_server_with_8_tools() -> None:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    cfg = build_mcp_config(region="cn", uv_path=shutil.which("uv") or "uv", project_dir=str(ROOT))

    async def _list() -> set[str]:
        params = StdioServerParameters(command=cfg["command"], args=cfg["args"], env={**os.environ, **cfg["env"]})
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            return {t.name for t in (await session.list_tools()).tools}

    assert asyncio.run(asyncio.wait_for(_list(), timeout=60)) == EXPECTED_TOOLS


def test_docs_relative_links_resolve() -> None:
    for doc in [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]:
        for target in re.findall(r"\]\((?!https?://|#|mailto:)([^)#\s]+)", doc.read_text(encoding="utf-8")):
            assert (doc.parent / target).exists(), f"{doc.name} 链接失效：{target}"


def _readme_prompt() -> str:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    return re.search(r'<a id="install"></a>.*?```text\n(.*?)```', readme, re.S).group(1).strip()


SITE_SRC = ROOT / "site" / "src"


def test_site_and_readme_share_the_same_install_prompt() -> None:
    assert (SITE_SRC / "install-prompt.txt").read_text(encoding="utf-8").strip() == _readme_prompt()


def test_install_prompt_points_at_existing_agent_checklist() -> None:
    url = re.search(r"https://github\.com/\S+/blob/main/(\S+)", _readme_prompt()).group(1)
    guide = (ROOT / url).read_text(encoding="utf-8")
    assert "给 AI 助手的执行清单" in guide and "garmin-coach mcp-config" in guide


def test_anchors_used_by_docs_and_site_exist() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    install = (ROOT / "docs" / "INSTALL.md").read_text(encoding="utf-8")
    app = (SITE_SRC / "App.tsx").read_text(encoding="utf-8")
    for anchor in re.findall(r"README\.md#([\w-]+)", install):
        assert f'<a id="{anchor}"></a>' in readme, anchor
    for anchor in re.findall(r"\]\(#([\w-]+)\)", install):
        assert f'<a id="{anchor}"></a>' in install, anchor
    for anchor in re.findall(r'"#([\w-]+)"', app):
        assert f'id="{anchor}"' in app, anchor


def test_site_links_point_at_existing_repo_files() -> None:
    content = (SITE_SRC / "content.ts").read_text(encoding="utf-8") + (SITE_SRC / "App.tsx").read_text(encoding="utf-8")
    for path in re.findall(r"/blob/main/([\w./-]+)", content):
        assert (ROOT / path).exists(), path


def test_issue_templates_linked_from_docs_exist() -> None:
    texts = [(ROOT / p).read_text(encoding="utf-8") for p in ("README.md", "docs/METRICS.md", "site/src/content.ts")]
    names = set(re.findall(r"issues/new\?template=([\w.-]+)", "".join(texts)))
    assert {"calibration.yml", "client.yml"} <= names
    for name in names:
        assert (ROOT / ".github" / "ISSUE_TEMPLATE" / name).exists(), name
