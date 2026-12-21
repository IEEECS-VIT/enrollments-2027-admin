"""Production entry point for the admin API.

Serves the admin routes, /config and /health only. Students use the main
enrollments backend, so their routes are left out here.

Run with: uvicorn app.admin_server:app --host 0.0.0.0 --port $PORT
"""

from app.main import create_app

app = create_app(include_student_routes=False)
