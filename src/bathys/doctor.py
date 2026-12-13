"""F-305: `bathys-doctor` — one-shot diagnostics of the local Bathys stack.

Checks (no MCP server needed, runs against the same env/config):
  backend ping, native pin marker, cache stats, metrics journal, robots mode,
  chromium presence (fast import probe; --full launches the browser).

Exit code: 0 = all critical checks pass, 1 = at least one failed.
"""

from __future__ import annotations

import argparse
import asyncio
import sqlite3
import sys
import time
from pathlib import Path

from . import __version__
from .config import SEARXNG_REF, Config

# Supported mcp SDK range — MUST match pyproject.toml; the compat guard
# test (tests/test_mcp_compat.py) fails loudly if they drift apart.
MCP_SUPPORTED_RANGE = ">=2.0,<3"
MCP_SUPPORTED_MAJOR = 2


def _ok(name: str, ok: bool, detail: str = "") -> bool:
    mark = "OK  " if ok else "FAIL"
    line = f"[{mark}] {name}" + (f" — {detail}" if detail else "")
    print(line)
    return ok


def _cache_stats(path: Path) -> tuple[int, int]:
    if not path.is_file():
        return 0, 0
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        total, alive = db.execute(
            "SELECT COUNT(*), SUM(CASE WHEN exp > ? THEN 1 ELSE 0 END) FROM cache",
            (time.time(),),
        ).fetchone()
        db.close()
        return int(total or 0), int(alive or 0)
    except sqlite3.Error:
        return -1, -1


async def _backend_ping(cfg: Config) -> tuple[bool, str]:
    import httpx

    try:
        r = await asyncio.to_thread(
            lambda: httpx.get(
                cfg.searxng_url + "/search",
                params={"q": "ping", "format": "json"}, timeout=5.0,
            )
        )
        if r.status_code == 200:
            return True, f"{cfg.searxng_url} answers JSON ({len(r.text)} chars)"
        return False, f"HTTP {r.status_code} from {cfg.searxng_url}"
    except Exception as e:
        return False, f"{e.__class__.__name__}: {str(e)[:120]}"


def _sdk_check() -> bool:
    """Report the live mcp SDK version against the supported range.

    The range is a module constant, guard-tested against the pin in
    pyproject.toml so doctor and the dependency declaration cannot
    drift apart (jira-doctor model). Returns True on pass.
    """
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version

    try:
        installed = version("mcp")
    except PackageNotFoundError:
        print(f"[FAIL] mcp SDK — не установлен (поддерживаемый диапазон: {MCP_SUPPORTED_RANGE})")
        return False
    major = int(installed.split(".")[0])
    supported = major == MCP_SUPPORTED_MAJOR
    mark = "OK  " if supported else "FAIL"
    hint = "" if supported else (
        " — сервер импортирует mcp.server.mcpserver (API 2.x); "
        "переустановите: pip install 'mcp>=2,<3'"
    )
    print(f"[{mark}] mcp SDK — установлен {installed}"
          f" (поддерживаемый диапазон: {MCP_SUPPORTED_RANGE}){hint}")
    return supported


async def run_checks(full: bool, start_backend: bool = False) -> int:
    cfg = Config.load()
    results: list[bool] = []

    print(f"bathys-doctor · bathys {__version__} · python {sys.version.split()[0]}")
    print(f"data={cfg.data_dir} cache={cfg.cache_dir} mode={cfg.start_mode} "
          f"robots={'on' if cfg.respect_robots else 'off'} "
          f"metrics={'on' if cfg.metrics else 'off'}")
    print()

    results.append(_ok("config loads", True, f"backend={cfg.searxng_url}"))

    if start_backend and cfg.auto_start:
        import httpx

        from .services import ensure_running

        print("       стартую бэкенд (—start-backend)…")
        async with httpx.AsyncClient() as _http:
            try:
                mode = await ensure_running(cfg, _http)
                print(f"       бэкенд поднят (режим: {mode})")
            except Exception as e:  # noqa: BLE001 — diagnostics must not die
                print(f"       не удалось поднять бэкенд: {e.__class__.__name__}: {e}")
    ping_ok, detail = await _backend_ping(cfg)
    results.append(_ok("searxng backend", ping_ok, detail))
    if not ping_ok and cfg.auto_start:
        print("       hint: запустите с --start-backend, чтобы поднять бэкенд "
              "перед проверкой, или сделайте любой вызов инструмента")

    marker = cfg.searxng_home / "repo" / ".bathys-ref"
    if cfg.searxng_home.joinpath("repo").is_dir():
        pinned = marker.read_text().strip() if marker.is_file() else "(none)"
        results.append(_ok(
            "searxng pin (F-302)",
            pinned == cfg.searxng_ref,
            f"marker={pinned[:12]}… expected={cfg.searxng_ref[:12]}…",
        ))
    else:
        _ok("searxng pin (F-302)", True, "native home absent — external/docker mode")

    total, alive = _cache_stats(cfg.cache_dir / "cache.db")
    results.append(_ok("cache db", total >= 0,
                       "absent (first run?)" if total == 0 else
                       f"{alive}/{total} alive rows" if total > 0 else "unreadable"))

    mpath = cfg.data_dir / "metrics.jsonl"
    if mpath.is_file():
        lines = sum(1 for _ in mpath.open("rb"))
        results.append(_ok("metrics journal (F-304)", True, f"{lines} events"))
    else:
        results.append(_ok("metrics journal (F-304)", True,
                           "no events yet (appears after first tool call)"))

    try:
        from crawl4ai import AsyncWebCrawler  # noqa: F401
        results.append(_ok("crawl4ai import", True))
    except Exception as e:
        results.append(_ok("crawl4ai import", False, str(e)[:120]))

    # SDK section (jira-doctor model): the supported mcp range is a
    # constant here, guard-tested against pyproject.toml (one source of
    # truth), and the live resolution reports what the server will
    # actually run against.
    results.append(_sdk_check())

    if full:
        try:
            from playwright.sync_api import sync_playwright

            p = sync_playwright().start()
            b = p.chromium.launch(headless=True)
            b.close()
            p.stop()
            results.append(_ok("chromium launch (--full)", True))
        except Exception as e:
            results.append(_ok("chromium launch (--full)", False, str(e)[:160]))

    failed = results.count(False)
    print()
    print(f"{len(results) - failed}/{len(results)} checks passed"
          + ("" if not failed else " — see FAIL lines above"))
    return 1 if failed else 0


def main() -> None:
    ap = argparse.ArgumentParser(prog="bathys-doctor",
                                 description="Bathys local stack diagnostics")
    ap.add_argument("--full", action="store_true",
                    help="также запустить headless chromium (медленнее)")
    ap.add_argument("--start-backend", action="store_true",
                    help="поднять бэкенд SearXNG перед проверкой (иначе пинг честно скажет, что сервер не запущен)")
    args = ap.parse_args()
    raise SystemExit(asyncio.run(run_checks(args.full, args.start_backend)))


if __name__ == "__main__":
    main()
