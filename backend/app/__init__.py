"""AegisBreach: attack your own AI and see what gets through."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("aegisbreach")
except PackageNotFoundError:  # running from a clone, not an installed package
    __version__ = "0.0.0+source"
