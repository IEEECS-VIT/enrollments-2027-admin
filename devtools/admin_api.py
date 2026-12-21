"""Serve the admin portal API without exposing student routes.

Run python -m uvicorn devtools.admin_api:app --env-file .env --reload --port 8000
from the repository root. Writes use the configured DynamoDB table.
"""

from app.admin_server import app

__all__ = ["app"]
