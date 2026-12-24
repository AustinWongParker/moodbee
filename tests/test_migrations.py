"""Migrations keep people's data.

SQLite changes a table by rebuilding it. With foreign keys on, dropping the old `user` table used to delete every
check-in through ON DELETE CASCADE (migrations 0003 and 0004 both change `user`). This runs the real migrations on a
database file holding one person and one check-in, and checks both are still there at the end.
"""
import sqlite3

from flask_migrate import upgrade

from tests.conftest import make_app


def test_migrations_keep_check_ins(tmp_path):
    path = tmp_path / "moodbee.db"
    app = make_app(tmp_path, SQLALCHEMY_DATABASE_URI=f"sqlite:///{path.as_posix()}")
    with app.app_context():
        from app.models import db
        db.drop_all()  # make_app built the newest tables; start instead from the oldest and migrate up
        db.session.remove()
        db.engine.dispose()
        upgrade(revision="0002")

        conn = sqlite3.connect(path)
        conn.execute("INSERT INTO user (email, created_at, timezone, ai_summary_opt_in)"
                     " VALUES ('keep@moodbee.test', '2026-12-01', 'UTC', 0)")
        conn.execute("INSERT INTO mood_entry (user_id, date, slot, mood, note, created_at, updated_at)"
                     " VALUES (1, '2026-12-01', 'morning', 4, 'still here', '2026-12-01', '2026-12-01')")
        conn.commit()
        conn.close()

        upgrade()  # every migration after 0002

    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT count(*) FROM user").fetchone()[0] == 1
        assert conn.execute("SELECT note FROM mood_entry").fetchall() == [("still here",)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()
