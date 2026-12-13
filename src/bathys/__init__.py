"""Bathys — deep-research MCP server.

One system: SearXNG sonar finds coordinates, Crawl4AI dives for the full text,
a query-focused distiller keeps both: the model's tokens go to answers, not to
boilerplate.
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _version

try:
    __version__ = _version("bathys")
except PackageNotFoundError:
    # Cold clone without an installed distribution: report honestly
    # instead of a stale hardcoded number.
    __version__ = "0.0.0+unknown"
