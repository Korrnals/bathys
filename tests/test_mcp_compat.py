"""Drift guard for the ``mcp`` SDK API surface ``server.py`` relies on.

The server is built on the mcp 2.x high-level ``MCPServer`` API (the
successor of the 1.x ``FastMCP`` class, whose ``mcp.server.fastmcp``
module was removed in 2.x). Tools and prompts are registered with
``@mcp.*()`` decorators on the module-level singleton; the dependency
is pinned ``mcp>=2.0,<3`` in ``pyproject.toml``. These tests fail
loudly if the resolved SDK drifts out of that range, if the private
registry accessor the prompt-argument filler relies on moves, or if
doctor's supported-range constant drifts from the pyproject pin.
"""

from __future__ import annotations

import importlib
import tomllib
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version
from pathlib import Path

import pytest

import bathys

REPO_ROOT = Path(__file__).resolve().parents[1]

TOOL_NAMES = [
    "deep_research",
    "web_search",
    "read_url",
    "read_urls",
    "source_check",
    "library_docs",
]

PROMPT_NAMES = [
    "bathys_deep_research",
    "bathys_source_audit",
    "bathys_fresh_scan",
    "bathys_find_docs",
]


def test_mcp_pinned_to_major_2() -> None:
    """The installed SDK must resolve to mcp 2.x (MCPServer era)."""
    assert int(version("mcp").split(".")[0]) == 2


def test_fastmcp_module_is_gone_in_mcp_2x() -> None:
    """``mcp.server.fastmcp`` was removed in 2.x — importing must fail."""
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("mcp.server.fastmcp")


def test_mcpserver_import_path_exists() -> None:
    """The 2.x replacement module must be importable."""
    importlib.import_module("mcp.server.mcpserver")


def test_server_module_imports_on_pinned_mcp() -> None:
    """``bathys.server`` imports cleanly against mcp 2.x."""
    import bathys.server  # noqa: F401 — import is the assertion


def test_mcp_singleton_registers_tools_and_prompts() -> None:
    """The module-level ``MCPServer`` registers 6 tools and 4 prompts."""
    import asyncio

    from bathys.server import mcp

    tools = [t.name for t in asyncio.run(mcp.list_tools())]
    prompts = [p.name for p in asyncio.run(mcp.list_prompts())]
    assert sorted(tools) == sorted(TOOL_NAMES)
    assert sorted(prompts) == sorted(PROMPT_NAMES)


def test_prompt_arguments_carry_docstring_descriptions() -> None:
    """``_describe_prompt_args`` must have filled argument descriptions.

    mcp 2.x (like 1.x) does not propagate docstring Args into
    PromptArgument.description; the module-level filler patches the
    registry objects via the private ``_prompt_manager`` accessor. If
    SDK internals move, this guard goes red before users see bare
    argument names on the wire.
    """
    from bathys.server import mcp

    for name in PROMPT_NAMES:
        prompt = mcp._prompt_manager.get_prompt(name)
        assert prompt.arguments, f"prompt {name} has no arguments"
        for arg in prompt.arguments:
            assert arg.description, (
                f"prompt {name}.{arg.name} lost its docstring description"
            )


def test_server_identity_tracks_package_metadata() -> None:
    """Server name/version must track the package, not SDK defaults."""
    try:
        expected = version("bathys")
    except PackageNotFoundError:
        expected = "0.0.0+unknown"
    from bathys.server import mcp

    assert mcp.name == "bathys"
    assert mcp.version == expected == bathys.__version__


def test_doctor_supported_range_matches_pyproject_pin() -> None:
    """doctor's SDK range constant must equal the pyproject mcp pin."""
    from bathys import doctor

    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    deps = " ".join(pyproject["project"]["dependencies"])
    pin = next(part.strip('"') for part in deps.split() if part.startswith("mcp"))
    assert pin == f"mcp{doctor.MCP_SUPPORTED_RANGE}"
    assert doctor.MCP_SUPPORTED_MAJOR == int(
        doctor.MCP_SUPPORTED_RANGE.split(".")[0].lstrip(">=")
    )