"""Compatibility shim: the web layer lives in web.py, pages.py and
adminpages.py."""
from .web import build_server, serve  # noqa: F401
