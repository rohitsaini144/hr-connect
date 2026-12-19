"""Data layer. One code base, two engines: SQLite (local dev, tests) and PostgreSQL (Supabase).

Queries are written once with `?` placeholders; the wrapper rewrites them for PostgreSQL.
Set DATABASE_URL=postgresql://... to use PostgreSQL, otherwise a SQLite file is used.
"""
import sqlite3
from datetime import datetime, timezone

from flask import g, current_app


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_pg(target):
    return str(target).startswith(("postgres://", "postgresql://"))


class DB:
    def __init__(self, target):
        self.pg = is_pg(target)
        if self.pg:
            import psycopg
            from psycopg.rows import dict_row
            self.conn = psycopg.connect(target, row_factory=dict_row, prepare_threshold=None)
        else:
            self.conn = sqlite3.connect(target)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA journal_mode=WAL")

    def _sql(self, sql):
        return sql.replace("?", "%s") if self.pg else sql

    def execute(self, sql, params=()):
        if self.pg:
            cur = self.conn.cursor()
            cur.execute(self._sql(sql), tuple(params))
            return cur
        return self.conn.execute(sql, tuple(params))

    def executemany(self, sql, rows):
        for r in rows:
            self.execute(sql, r)

    def insert(self, sql, params=()):
        """INSERT and return the new row id (tables have an integer `id`)."""
        if self.pg:
            return self.execute(sql + " RETURNING id", params).fetchone()["id"]
        return self.conn.execute(sql, tuple(params)).lastrowid

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


def connect(target):
    return DB(target)


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------------------------------------------------------------- schema
TABLES = """
CREATE TABLE IF NOT EXISTS roles (
  key TEXT PRIMARY KEY, name TEXT NOT NULL,
  hidden_statuses TEXT NOT NULL DEFAULT '[]',
  is_system INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS modules (
  key TEXT PRIMARY KEY, name TEXT NOT NULL, sort_order INTEGER NOT NULL,
  implemented INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS role_permissions (
  role_key TEXT NOT NULL REFERENCES roles(key), module_key TEXT NOT NULL REFERENCES modules(key),
  action TEXT NOT NULL, PRIMARY KEY (role_key, module_key, action)
);
CREATE TABLE IF NOT EXISTS users (
  id {PK},
  username TEXT NOT NULL UNIQUE, full_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL, auth_user_id TEXT UNIQUE, role_key TEXT NOT NULL REFERENCES roles(key),
  is_active INTEGER NOT NULL DEFAULT 1, failed_attempts INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT, last_login TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_permissions (
  user_id INTEGER NOT NULL REFERENCES users(id), module_key TEXT NOT NULL REFERENCES modules(key),
  action TEXT NOT NULL, allowed INTEGER NOT NULL, PRIMARY KEY (user_id, module_key, action)
);
CREATE TABLE IF NOT EXISTS system_configurations (
  key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_by INTEGER, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS form_definitions (
  id {PK}, form_key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, current_version_id INTEGER
);
CREATE TABLE IF NOT EXISTS form_versions (
  id {PK}, form_id INTEGER NOT NULL REFERENCES form_definitions(id),
  version_no INTEGER NOT NULL, created_by INTEGER, created_at TEXT NOT NULL,
  UNIQUE (form_id, version_no)
);
CREATE TABLE IF NOT EXISTS form_fields (
  id {PK}, version_id INTEGER NOT NULL REFERENCES form_versions(id),
  field_key TEXT NOT NULL, label TEXT NOT NULL, field_type TEXT NOT NULL, section TEXT NOT NULL DEFAULT 'General',
  is_required INTEGER NOT NULL DEFAULT 0, is_system INTEGER NOT NULL DEFAULT 0, is_active INTEGER NOT NULL DEFAULT 1,
  sort_order INTEGER NOT NULL, options TEXT NOT NULL DEFAULT '[]', condition TEXT, validation TEXT NOT NULL DEFAULT '{}',
  view_roles TEXT NOT NULL DEFAULT '[]', edit_roles TEXT NOT NULL DEFAULT '[]',
  UNIQUE (version_id, field_key)
);
CREATE TABLE IF NOT EXISTS candidates (
  id {PK}, candidate_code TEXT NOT NULL UNIQUE,
  form_version_id INTEGER NOT NULL REFERENCES form_versions(id),
  name TEXT NOT NULL, mobile TEXT NOT NULL, email TEXT NOT NULL, doj TEXT NOT NULL,
  status TEXT NOT NULL, created_by INTEGER NOT NULL REFERENCES users(id),
  archived INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cand_status ON candidates(status);
CREATE INDEX IF NOT EXISTS idx_cand_creator ON candidates(created_by);
CREATE INDEX IF NOT EXISTS idx_cand_email ON candidates(email);
CREATE INDEX IF NOT EXISTS idx_cand_mobile ON candidates(mobile);
CREATE INDEX IF NOT EXISTS idx_cand_doj ON candidates(doj);
CREATE TABLE IF NOT EXISTS candidate_field_values (
  candidate_id INTEGER NOT NULL REFERENCES candidates(id), field_key TEXT NOT NULL,
  value TEXT NOT NULL,
  PRIMARY KEY (candidate_id, field_key)
);
CREATE TABLE IF NOT EXISTS approval_records (
  id {PK}, candidate_id INTEGER NOT NULL REFERENCES candidates(id),
  decision TEXT NOT NULL, remarks TEXT, decided_by INTEGER NOT NULL REFERENCES users(id), decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS candidate_activity (
  id {PK}, candidate_id INTEGER NOT NULL REFERENCES candidates(id),
  user_id INTEGER, user_name TEXT NOT NULL, user_role TEXT NOT NULL, activity TEXT NOT NULL,
  field_key TEXT, previous_value TEXT, new_value TEXT, previous_status TEXT, new_status TEXT,
  remarks TEXT, confidential INTEGER NOT NULL DEFAULT 0, kind TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_act_cand ON candidate_activity(candidate_id);
CREATE TABLE IF NOT EXISTS audit_log (
  id {PK}, actor_id INTEGER, actor_name TEXT NOT NULL,
  action TEXT NOT NULL, target TEXT, detail TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
  id {PK}, user_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL, message TEXT NOT NULL, candidate_id INTEGER REFERENCES candidates(id),
  is_read INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, is_read);
CREATE TABLE IF NOT EXISTS asset_categories (
  id {PK}, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, needs_serial INTEGER NOT NULL DEFAULT 0,
  is_active INTEGER NOT NULL DEFAULT 1, sort_order INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS asset_requests (
  id {PK}, request_code TEXT NOT NULL UNIQUE, candidate_id INTEGER NOT NULL REFERENCES candidates(id),
  requested_by INTEGER NOT NULL REFERENCES users(id), notes TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ar_cand ON asset_requests(candidate_id);
CREATE TABLE IF NOT EXISTS asset_request_items (
  id {PK}, request_id INTEGER NOT NULL REFERENCES asset_requests(id),
  candidate_id INTEGER NOT NULL REFERENCES candidates(id), category_id INTEGER NOT NULL REFERENCES asset_categories(id),
  asset_name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'requested', serial_number TEXT,
  arranged_date TEXT, provided_date TEXT, provided_by INTEGER REFERENCES users(id),
  assigned_to INTEGER REFERENCES users(id), remarks TEXT, updated_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  UNIQUE (candidate_id, category_id)
);
CREATE TABLE IF NOT EXISTS employee_records (
  id {PK}, candidate_id INTEGER NOT NULL REFERENCES candidates(id), employee_code TEXT NOT NULL,
  actual_doj TEXT, is_active INTEGER NOT NULL DEFAULT 1, created_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL, retired_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_emp_active_cand ON employee_records(candidate_id) WHERE is_active=1;
CREATE UNIQUE INDEX IF NOT EXISTS uq_emp_active_code ON employee_records(employee_code) WHERE is_active=1;
CREATE TABLE IF NOT EXISTS email_creation_records (
  id {PK}, candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates(id),
  employee_id INTEGER NOT NULL REFERENCES employee_records(id), status TEXT NOT NULL DEFAULT 'pending',
  official_email TEXT UNIQUE, assigned_to INTEGER REFERENCES users(id), created_date TEXT,
  created_by INTEGER REFERENCES users(id), remarks TEXT, updated_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_email_status ON email_creation_records(status);
CREATE TABLE IF NOT EXISTS doj_change_history (
  id {PK}, candidate_id INTEGER NOT NULL REFERENCES candidates(id), previous_doj TEXT NOT NULL,
  new_doj TEXT NOT NULL, reason TEXT NOT NULL, changed_by INTEGER NOT NULL REFERENCES users(id), changed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
  id {PK}, ip TEXT NOT NULL, username TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_attempts_ip ON login_attempts(ip, created_at);
CREATE TABLE IF NOT EXISTS notification_rules (
  event_key TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1, roles TEXT NOT NULL DEFAULT '[]',
  notify_owner INTEGER NOT NULL DEFAULT 0, notify_assignees INTEGER NOT NULL DEFAULT 0, updated_by INTEGER, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS onboarding_activities (
  id {PK}, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, responsible_roles TEXT NOT NULL DEFAULT '[]',
  source TEXT NOT NULL DEFAULT 'manual', is_mandatory INTEGER NOT NULL DEFAULT 1, is_active INTEGER NOT NULL DEFAULT 1,
  sort_order INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS candidate_onboarding_tasks (
  id {PK}, candidate_id INTEGER NOT NULL REFERENCES candidates(id), activity_id INTEGER NOT NULL REFERENCES onboarding_activities(id),
  status TEXT NOT NULL DEFAULT 'pending', remarks TEXT, completed_by INTEGER REFERENCES users(id), completed_at TEXT,
  updated_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  UNIQUE (candidate_id, activity_id)
);
CREATE TABLE IF NOT EXISTS onboarding_state (
  candidate_id INTEGER PRIMARY KEY REFERENCES candidates(id), status TEXT NOT NULL, completed_at TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_obstate_status ON onboarding_state(status);
CREATE TABLE IF NOT EXISTS onboarding_status_history (
  id {PK}, candidate_id INTEGER NOT NULL REFERENCES candidates(id), status TEXT NOT NULL, previous_status TEXT,
  reason TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bgv_records (
  id {PK}, candidate_id INTEGER NOT NULL REFERENCES candidates(id), status TEXT NOT NULL, remarks TEXT,
  received_date TEXT, updated_by INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bgv_cand ON bgv_records(candidate_id);
CREATE TABLE IF NOT EXISTS drop_records (
  id {PK}, candidate_id INTEGER NOT NULL REFERENCES candidates(id), drop_date TEXT NOT NULL, reason TEXT NOT NULL,
  remarks TEXT NOT NULL, previous_status TEXT NOT NULL, updated_by INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ari_status ON asset_request_items(status);
CREATE INDEX IF NOT EXISTS idx_ari_assignee ON asset_request_items(assigned_to);
"""

HISTORY_TABLES = ("candidate_activity", "audit_log", "approval_records", "doj_change_history",
                  "onboarding_status_history", "bgv_records", "drop_records")


def _statements(pg):
    pk = ("INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if pg
          else "INTEGER PRIMARY KEY AUTOINCREMENT")
    stmts = [s.strip() for s in TABLES.replace("{PK}", pk).split(";") if s.strip()]
    if pg:
        stmts.append("CREATE OR REPLACE FUNCTION forbid_history_change() RETURNS trigger AS $$ "
                     "BEGIN RAISE EXCEPTION 'history is immutable'; END; $$ LANGUAGE plpgsql")
        for t in HISTORY_TABLES:
            stmts.append(f"DROP TRIGGER IF EXISTS {t}_immutable ON {t}")
            stmts.append(f"CREATE TRIGGER {t}_immutable BEFORE UPDATE OR DELETE ON {t} "
                         f"FOR EACH ROW EXECUTE FUNCTION forbid_history_change()")
        # The browser-facing Supabase API (anon / authenticated keys) must not read any table.
        # RLS on with no policy denies it; the backend connects as the database owner and bypasses RLS.
        names = [s.split()[5] for s in stmts if s.startswith("CREATE TABLE")]
        stmts += [f"ALTER TABLE {n} ENABLE ROW LEVEL SECURITY" for n in names]
    else:
        for t in HISTORY_TABLES:
            for op in ("UPDATE", "DELETE"):
                stmts.append(f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} "
                             f"BEGIN SELECT RAISE(ABORT,'history is immutable'); END")
    return stmts


# ---------------------------------------------------------------- migrations
# Add a new entry at the END for every change to an existing table. Never edit or reorder old entries.
# New tables can simply go in TABLES (CREATE IF NOT EXISTS). Columns on existing tables need a migration.
MIGRATIONS = [
    (1, "users.session_version",
     "ALTER TABLE users ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 0",
     "ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0"),
    (2, "users.must_change_password",
     "ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password INTEGER NOT NULL DEFAULT 0",
     "ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0"),
]


def migrate(db):
    """Apply migrations that have not run yet, each in its own transaction. Safe to call on every start."""
    done = {r["version"] for r in db.execute("SELECT version FROM schema_migrations")}
    applied = []
    for version, name, pg_sql, sqlite_sql in MIGRATIONS:
        if version in done:
            continue
        try:
            db.execute(pg_sql if db.pg else sqlite_sql)
        except Exception as e:                       # SQLite has no IF NOT EXISTS for columns: treat "duplicate" as done
            if "duplicate column" not in str(e).lower():
                db.rollback()
                raise
            db.rollback()
        db.execute("INSERT INTO schema_migrations(version,name,applied_at) VALUES(?,?,?) ON CONFLICT(version) DO NOTHING",
                   (version, name, now()))
        db.commit()
        applied.append(name)
    return applied


def schema_sql(pg):
    out = ";\n\n".join(_statements(pg)) + ";\n"
    if pg:   # the same migrations, written so they are safe to run by hand and again later
        out += "\n-- migrations\n"
        for version, name, pg_sql, _s in MIGRATIONS:
            out += (f"{pg_sql};\nINSERT INTO schema_migrations(version,name,applied_at) VALUES({version},'{name}',"
                    f"to_char(now() at time zone 'utc','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')) ON CONFLICT(version) DO NOTHING;\n")
    return out


def init_schema(target):
    db = connect(target)
    for s in _statements(db.pg):
        db.execute(s)
    db.commit()
    migrate(db)
    db.close()
