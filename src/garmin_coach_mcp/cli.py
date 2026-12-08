"""Command-line interface for garmin-coach-mcp."""

from __future__ import annotations

import argparse
import getpass
import json
from pathlib import Path
import shlex
import shutil
import sys
from typing import Any

from .config import GarminCoachConfig, save_api_key
from .gateway import GarminPersonalGateway
from .service import GarminCoachService


def _print_json(data: Any) -> None:
    json.dump(data, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


SERVER_NAME = "garmin-coach"


def build_mcp_config(*, region: str, uv_path: str, project_dir: str) -> dict[str, Any]:
    """Ready-to-paste MCP client config with absolute paths (GUI clients don't inherit the shell PATH)."""
    args = ["run", "--directory", project_dir, "garmin-coach-mcp"]
    env = {"GARMIN_REGION": region}
    launch = shlex.join([uv_path, *args])
    return {
        "server_name": SERVER_NAME,
        "command": uv_path,
        "args": args,
        "env": env,
        "json": {"mcpServers": {SERVER_NAME: {"type": "stdio", "command": uv_path, "args": args, "env": env}}},
        "cli_commands": {
            "hermes": f"hermes mcp add {SERVER_NAME.replace('-', '_')} --env GARMIN_REGION={region} -- {launch}",
            "claude_code": f"claude mcp add {SERVER_NAME} -s user -e GARMIN_REGION={region} -- {launch}",
            "codex": f"codex mcp add {SERVER_NAME} --env GARMIN_REGION={region} -- {launch}",
        },
        "doubao_work_form": {
            "服务器名称": SERVER_NAME,
            "传输类型": "STDIO",
            "命令": uv_path,
            "参数（每项单独添加）": args,
            "环境变量": env,
        },
        "workbuddy_config_file": "~/.workbuddy/mcp.json",
    }


def _project_dir() -> str:
    repo = Path(__file__).resolve().parents[2]
    return str(repo if (repo / "pyproject.toml").is_file() else Path.cwd())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="garmin-coach",
        description="Deterministic Garmin running coach CLI (built on Garmin's official Personal API).",
    )
    parser.add_argument(
        "--region",
        choices=["cn", "com"],
        default=None,
        help="Override Garmin region ('cn' for garmin.cn, 'com' for garmin.com; defaults to GARMIN_REGION or 'cn').",
    )
    parser.add_argument(
        "--key-file",
        default=None,
        help="Optional path to Personal API key file (defaults to ~/.config/garmin/connect-personal-api-key).",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_key = sub.add_parser("set-key", help="Save Garmin Personal API key securely (chmod 600).")
    p_key.add_argument("api_key", nargs="?", default=None, help="Personal API key (omit to read from hidden prompt/stdin).")

    sub.add_parser(
        "mcp-config",
        help="打印本机可直接粘贴的 MCP 客户端配置（uv 与项目目录均为绝对路径），含 Hermes/Claude Code/Codex 命令与豆包工作表单字段。",
    )

    p_status = sub.add_parser("status", help="Check Personal API key & remote connectivity.")
    p_status.add_argument("--offline", action="store_true", help="Only check local key presence without calling Garmin.")

    p_runs = sub.add_parser("runs", help="按条件列出近期活动（默认跑步）。")
    p_runs.add_argument("--days", type=int, default=14)
    p_runs.add_argument("--limit", type=int, default=10)
    p_runs.add_argument("--all-sports", action="store_true")
    p_runs.add_argument("--sport", default=None, help="running / all / 佳明 typeKey（如 trail_running、cycling）")
    p_runs.add_argument("--min-km", type=float, default=None)
    p_runs.add_argument("--max-km", type=float, default=None)
    p_runs.add_argument("--min-minutes", type=float, default=None)
    p_runs.add_argument("--max-minutes", type=float, default=None)
    p_runs.add_argument("--faster-than", default=None, help="配速快于，如 5:00")
    p_runs.add_argument("--slower-than", default=None, help="配速慢于，如 6:00")
    p_runs.add_argument("--keyword", default=None)

    p_analyze = sub.add_parser("analyze", help="Analyze a run (latest run by default) including .fit stream decoupling.")
    p_analyze.add_argument("activity_id", nargs="?", type=int, default=None)
    _add_segment_args(p_analyze)

    p_ready = sub.add_parser("readiness", help="Evaluate today's running readiness from sleep, HRV, RHR, and Body Battery.")
    p_ready.add_argument("--date", default=None, help="Target date YYYY-MM-DD (defaults to today).")
    p_ready.add_argument("--baseline-days", type=int, default=14)

    p_trends = sub.add_parser("trends", help="Fetch multi-day recovery & running load trends.")
    p_trends.add_argument("--days", type=int, default=14)
    p_trends.add_argument("--end-date", default=None)

    sub.add_parser("fitness", aliases=["profile"], help="跑力 VDOT、成绩预测、训练配速 + 佳明 VO2max 与心率区间。")

    p_load = sub.add_parser("load", help="训练负荷：CTL/ATL/TSB、ACWR、周跑量、强度分布（推算）。")
    p_load.add_argument("--days", type=int, default=42)
    p_load.add_argument("--end-date", default=None)

    p_fit = sub.add_parser("fit", help="Offline analysis of a local .fit or .zip file.")
    p_fit.add_argument("file_path", help="Path to local .fit or .zip file.")
    p_fit.add_argument("--max-hr", type=int, default=None, help="Optional max HR for 5-zone calculation.")
    _add_segment_args(p_fit)

    return parser


def _add_segment_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--from-km", type=float, default=None, help="自定义区间起点（km）")
    p.add_argument("--to-km", type=float, default=None, help="自定义区间终点（km）")
    p.add_argument("--last-km", type=float, default=None, help="最后 N 公里")
    p.add_argument("--last-minutes", type=float, default=None, help="最后 N 分钟（有效移动时间）")


def _segment_from_args(args: argparse.Namespace) -> dict[str, float | None] | None:
    spec = {"start_km": args.from_km, "end_km": args.to_km, "last_km": args.last_km, "last_minutes": args.last_minutes}
    return spec if any(v is not None for v in spec.values()) else None


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    cfg = GarminCoachConfig.from_env(
        region_override=args.region,
        key_file_override=args.key_file,
    )

    if args.command == "set-key":
        raw_key = args.api_key
        if not raw_key:
            if sys.stdin.isatty():
                raw_key = getpass.getpass(f"Paste Garmin Personal API Key ({cfg.key_portal_url}): ")
            else:
                raw_key = sys.stdin.read()
        saved_path = save_api_key(raw_key, cfg.key_file)
        _print_json(
            {
                "saved": True,
                "key_file": str(saved_path),
                "region": cfg.region,
                "base_url": cfg.base_url,
            }
        )
        return 0

    if args.command == "mcp-config":
        _print_json(
            build_mcp_config(region=cfg.region, uv_path=shutil.which("uv") or "uv", project_dir=_project_dir())
        )
        return 0

    svc = GarminCoachService(GarminPersonalGateway(cfg))

    if args.command == "status":
        _print_json(svc.auth_status(verify_remote=not args.offline))
        return 0
    if args.command == "runs":
        _print_json(
            svc.list_recent_runs(
                days=args.days,
                limit=args.limit,
                include_all_sports=args.all_sports,
                sport=args.sport,
                min_distance_km=args.min_km,
                max_distance_km=args.max_km,
                min_minutes=args.min_minutes,
                max_minutes=args.max_minutes,
                faster_than_pace=args.faster_than,
                slower_than_pace=args.slower_than,
                name_keyword=args.keyword,
            )
        )
        return 0
    if args.command == "analyze":
        _print_json(svc.analyze_run(activity_id=args.activity_id, segment=_segment_from_args(args)))
        return 0
    if args.command == "readiness":
        _print_json(
            svc.check_running_readiness(
                target_date=args.date,
                baseline_days=args.baseline_days,
            )
        )
        return 0
    if args.command == "trends":
        _print_json(svc.get_recovery_trends(days=args.days, end_date=args.end_date))
        return 0
    if args.command in {"fitness", "profile"}:
        _print_json(svc.get_running_fitness())
        return 0
    if args.command == "load":
        _print_json(svc.get_training_load(days=args.days, end_date=args.end_date))
        return 0
    if args.command == "fit":
        _print_json(svc.analyze_local_fit(args.file_path, max_hr=args.max_hr, segment=_segment_from_args(args)))
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
