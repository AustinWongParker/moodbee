"""Entry point.

Local (start.bat, uat.bat, preview): `python wsgi.py` updates the database, then serves on PORT.
Render: `flask --app wsgi db upgrade` then `gunicorn wsgi:app` (see render.yaml).
"""
import os

from flask_migrate import upgrade

from app import create_app

app = create_app()

if __name__ == "__main__":
    with app.app_context():
        upgrade()
        # Start the server on fresh database connections, set up the normal way (foreign keys on), rather
        # than reusing the one the migrations ran on.
        from app.models import db
        db.engine.dispose()
    port = int(os.environ.get("PORT", "5100"))
    env = app.config["MOODBEE_ENV"]
    print(f"moodbee ({env}) running on http://localhost:{port}  (Ctrl+C to stop)", flush=True)
    app.run(host="127.0.0.1", port=port, debug=False)
