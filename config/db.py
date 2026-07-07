#!/usr/bin/env python3
"""
Deployr — database layer (SQLAlchemy ORM, MySQL/MariaDB).

All table schema is defined in models.py and managed via Flask-Migrate:

    flask db migrate -m "describe change"
    flask db upgrade

Connection details come from environment variables (set in app.py):
    DEPLOYR_DB_HOST   (default 127.0.0.1)
    DEPLOYR_DB_PORT   (default 3306)
    DEPLOYR_DB_USER   (default liege)
    DEPLOYR_DB_PASS   (default rihaan1810)
    DEPLOYR_DB_NAME   (default deployr)
"""

import os

from config.extensions import db
from models import Tool

# Expose connection info for logging (used by routes/tools.py).
DB_CONF = {
    "host": os.environ.get("DEPLOYR_DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("DEPLOYR_DB_PORT", "3306")),
    "user": os.environ.get("DEPLOYR_DB_USER", ""),
    "password": os.environ.get("DEPLOYR_DB_PASS", ""),
}
DB_NAME = os.environ.get("DEPLOYR_DB_NAME", "deployr")

# ── Seed payloads ──────────────────────────────────────────────────────
SEED = []


# ── Connectivity check + seeding ───────────────────────────────────────

def init_db():
    """
    Check connectivity and seed the table if empty.

    Table creation is handled by `flask db upgrade` (Flask-Migrate / Alembic).
    This function only seeds initial data — it does NOT create tables.

    Raises if the DB is genuinely unreachable. Warns (but does not raise) if the
    schema is stale (e.g. a pending migration hasn't been applied yet).
    """
    from pymysql.err import OperationalError as PyMySQLOperationalError
    from sqlalchemy.exc import OperationalError as SAOperationalError

    try:
        db.session.execute(db.text("SELECT 1"))
    except (SAOperationalError, PyMySQLOperationalError) as e:
        raise

    try:
        if Tool.query.count() == 0:
            _seed()
    except (SAOperationalError, PyMySQLOperationalError):
        import warnings
        warnings.warn(
            "[deployr] Schema out of date — run `flask db upgrade` to apply "
            "pending migrations. Seeding skipped.",
            stacklevel=2,
        )


def _seed():
    """Insert seed rows via ORM."""
    for row in SEED:
        if not Tool.query.get(row["id"]):
            db.session.add(Tool(**row))
    db.session.commit()


if __name__ == "__main__":
    from app import app
    from repository.tools import list_tools
    with app.app_context():
        init_db()
        tools = list_tools()
        print(f"deployr DB ready · {len(tools)} tools:")
        for t in tools:
            print(f"  · {t['id']:24} tools.{t['tool']:18} [{t['status']}]")
