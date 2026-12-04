"""Vercel entry point: the FastAPI backend served as one Python function.

vercel.json sends /api/* and /health here; the frontend is served as static files from frontend/dist.
Set FABRICOPS_RUN_EXECUTION=request and a Postgres DATABASE_URL in the Vercel project. See docs/DEPLOY_VERCEL.md.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.main import app  # noqa: E402  (the import path must be set up first)

__all__ = ["app"]
