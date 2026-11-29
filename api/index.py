"""Vercel entrypoint.

Serverless has no chrome binary, so this shape needs CDP_WS pointing at a
remote browser (browserless.io, Browserbase, or your own container).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from web.server import app  # noqa: E402,F401  WSGI entrypoint
