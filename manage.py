"""Admin commands.
  python manage.py check                      verify configuration and database (run this after every deploy)
  python manage.py print-schema [pg|sqlite]   print the table definitions (paste the pg one into Supabase SQL editor)
  python manage.py create-superadmin [--visible]   create the first Super Admin. Asks for the password twice.
  python manage.py reset-password <username> [--visible] [--temporary]   set a new password for a user who forgot or mistyped it.
                                              --temporary makes the person choose their own at next sign-in.
  python manage.py test-login [--visible]     check a username and password without opening the app (says only right or wrong)
                                              --visible shows what you type, so you can see it. Use it only when nobody is watching.
  python manage.py sync-permissions           add default permissions an older database is missing (never removes any)
  python manage.py seed-dev                   create development users with a KNOWN password. Refused in production.
  python manage.py backup [dir]               copy of a SQLite database (Supabase: use its backups or pg_dump)
  python manage.py verify-backup <file>       open a SQLite backup and check it is complete and healthy
  python manage.py run                        start the dev server on 127.0.0.1:5050 (production uses gunicorn, see DEPLOY.md)
Database: DATABASE_URL=postgresql://... (Supabase) or a local SQLite file when it is not set.
Supabase sign-in: also set SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SERVICE_ROLE_KEY.
"""
import getpass
import os
import sqlite3
import sys
from datetime import datetime

from hrconnect import create_app
from hrconnect.db import connect, schema_sql, MIGRATIONS, now
from hrconnect.security import check_password_policy, ApiError
from hrconnect.seed import seed_dev_users, create_user, DEV_PASSWORD, sync_default_permissions

CORE_TABLES = ["users", "roles", "candidates", "candidate_field_values", "candidate_activity", "approval_records",
               "asset_request_items", "employee_records", "email_creation_records", "bgv_records", "drop_records", "audit_log"]


def cmd_check(app, target):
    db = connect(target)
    ok = True

    def line(good, text):
        nonlocal ok
        ok = ok and good
        print(("OK    " if good else "FAIL  ") + text)

    line(True, f"database engine: {'PostgreSQL' if db.pg else 'SQLite'}")
    line(db.execute("SELECT 1").fetchone() is not None, "database reachable")
    done = {r["version"] for r in db.execute("SELECT version FROM schema_migrations")}
    line(done == {m[0] for m in MIGRATIONS}, f"migrations applied: {sorted(done)}")
    supers = db.execute("SELECT COUNT(*) n FROM users WHERE role_key='super_admin' AND is_active=1").fetchone()["n"]
    line(supers >= 1, f"active Super Admin accounts: {supers}")
    line(supers >= 2, "a second Super Admin exists as a spare" if supers >= 2 else "only one Super Admin: create a spare so you are never locked out")
    dev = [u[0] for u in __import__("hrconnect.seed", fromlist=["DEV_USERS"]).DEV_USERS]
    present = [r["username"] for r in db.execute("SELECT username FROM users") if r["username"] in dev]
    prod = app.config["ENVIRONMENT"] == "production"
    line(not (prod and present), f"development users present: {present or 'none'}")
    line(prod, f"HRC_ENV={app.config['ENVIRONMENT']} (production checks {'active' if prod else 'NOT active'})")
    line(bool(app.config.get("SESSION_COOKIE_SECURE")), "secure cookies on (HTTPS only)")
    from hrconnect import auth_provider
    with app.app_context():
        line(auth_provider.enabled(), "Supabase sign-in configured" if auth_provider.enabled() else "Supabase sign-in NOT configured (passwords stored in this database)")
    for t in CORE_TABLES:
        db.execute(f"SELECT COUNT(*) n FROM {t}").fetchone()
    line(True, f"core tables readable ({len(CORE_TABLES)})")
    db.close()
    print("\nAll good." if ok else "\nSome checks need attention (FAIL lines above).")
    return 0 if ok else 1


def cmd_verify_backup(path):
    if not os.path.isfile(path):
        sys.exit("File not found: " + path)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    res = conn.execute("PRAGMA integrity_check").fetchone()[0]
    print("integrity_check:", res)
    for t in ("users", "candidates", "candidate_activity", "audit_log"):
        print(f"{t:22s}", conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
    conn.close()
    sys.exit(0 if res == "ok" else 1)


def ask_password(visible=False):
    """Ask for a new password twice (once when it is shown on screen) and check the password rules."""
    for _ in range(3):
        if visible:
            a = b = input("Password (you can see it): ")
        else:
            a, b = getpass.getpass("Password (typing is hidden, that is normal): "), getpass.getpass("Type the same password again: ")
        if a != b:
            print("The two entries are different. Try again.")
            continue
        try:
            check_password_policy(a)
        except ApiError as e:
            print(e.message)
            continue
        return a
    sys.exit("Stopped after 3 tries.")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    visible = "--visible" in sys.argv
    if cmd == "print-schema":
        print(schema_sql(pg=(sys.argv[2] if len(sys.argv) > 2 else "pg") == "pg"))
        return
    if cmd == "verify-backup":
        cmd_verify_backup(sys.argv[2] if len(sys.argv) > 2 else sys.exit("Usage: verify-backup <file>"))
    app = create_app()
    target = app.config["DATABASE"]
    with app.app_context():
        if cmd == "check":
            sys.exit(cmd_check(app, target))
        elif cmd == "seed-dev":
            if app.config["ENVIRONMENT"] == "production":
                sys.exit("Refused: seed-dev creates users with a known password and must never run in production.")
            db = connect(target)
            seed_dev_users(db)
            print("Dev users ready. Password for all:", DEV_PASSWORD)
        elif cmd == "create-superadmin":
            db = connect(target)
            user = input("Username: ").strip()
            name, email = input("Full name: ").strip(), input("Email: ").strip()
            pw = ask_password(visible)
            try:
                create_user(db, user, name, email, "super_admin", pw)
            except Exception as e:
                sys.exit(f"Could not create the user: {e}")
            db.commit()
            print("Super Admin created.")
        elif cmd == "reset-password":
            from hrconnect import auth_provider
            args = [a for a in sys.argv[2:] if not a.startswith("--")]
            uname = (args[0] if args else input("Username: ")).strip().lower()
            db = connect(target)
            row = db.execute("SELECT * FROM users WHERE username=?", (uname,)).fetchone()
            if not row:
                sys.exit("No user with that username.")
            pw = ask_password(visible)
            try:
                new_hash = auth_provider.set_password(row, pw)
            except auth_provider.AuthUnavailable as e:
                sys.exit(f"Could not change the password: {e}")
            db.execute("UPDATE users SET password_hash=?, session_version=?, must_change_password=?, failed_attempts=0, locked_until=NULL, updated_at=? WHERE id=?",
                       (new_hash, row["session_version"] + 1, 1 if "--temporary" in sys.argv else 0, now(), row["id"]))
            db.commit()
            print(f"Password changed for {uname}. Any open sessions were ended and the account is unlocked.")
        elif cmd == "test-login":
            from hrconnect import auth_provider
            uname = input("Username: ").strip().lower()
            pw = input("Password: ") if visible else getpass.getpass("Password (typing is hidden): ")
            db = connect(target)
            row = db.execute("SELECT * FROM users WHERE username=?", (uname,)).fetchone()
            try:
                good = bool(row and row["is_active"] and auth_provider.verify_password(row, pw))
            except auth_provider.AuthUnavailable as e:
                sys.exit(f"Could not reach the sign-in service: {e}")
            print("Password is CORRECT for this user." if good else "WRONG: no active user with that username and password.")
            sys.exit(0 if good else 1)
        elif cmd == "sync-permissions":
            added = sync_default_permissions(connect(target))
            print("Added %d missing default permission(s)." % len(added))
            for a in added:
                print("  +", a)
        elif cmd == "backup":
            if target.startswith("postgres"):
                sys.exit("Use Supabase backups or: pg_dump \"$DATABASE_URL\" -Fc -f hrconnect-backup.dump")
            out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(target), "backups")
            os.makedirs(out, exist_ok=True)
            dest = os.path.join(out, f"hrconnect-{datetime.now():%Y%m%d-%H%M%S}.db")
            src, dst = sqlite3.connect(target), sqlite3.connect(dest)
            src.backup(dst)
            print("Backup written:", dest)
        elif cmd == "run":
            app.run(host=os.environ.get("HRC_HOST", "127.0.0.1"), port=int(os.environ.get("HRC_PORT", 5050)))
        else:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()
