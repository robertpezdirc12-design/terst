"""Vercel serverless entry point — exposes the Flask app as a WSGI handler."""
import os
import sys

# Ensure the repository root (containing the `app` package) is importable.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402

app = create_app()
