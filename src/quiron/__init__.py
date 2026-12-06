"""quiron — knowledge model, native recall and MCP server for learning vaults."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("quiron")
except PackageNotFoundError:  # running from a source tree without install
    __version__ = "0+unknown"
