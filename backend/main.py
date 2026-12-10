"""Compatibility entry point so `uvicorn main:app` keeps working. Code lives in app/."""
from app.main import app  # noqa: F401
