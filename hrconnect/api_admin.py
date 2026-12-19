"""Auth, users, roles/permissions, configuration, audit, notifications."""
import json
import re
from datetime import datetime, timedelta, timezone

from flask import Blueprint, request, session, g, jsonify, current_app
from . import auth_provider as auth

from .db import get_db, now
from .security import (ApiError, ACTIONS, current_user, effective_perms, require, require_login, require_super,
                       is_super, check_password_policy, log_audit)

bp = Blueprint("admin", __name__)
MAX_ATTEMPTS, LOCK_MINUTES = 5, 15
USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,40}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
CONFIG_KEYS = {"duplicate_check", "drop_reasons"}


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Send a JSON object.")
    return data


def client_ip():
    return (request.remote_addr or "unknown")[:64]


def _stamp(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def ip_blocked(db, ip):
    limit = int(current_app.config.get("LOGIN_IP_MAX_FAILS", 30))
    n = db.execute("SELECT COUNT(*) n FROM login_attempts WHERE ip=? AND created_at>=?", (ip, _stamp(15))).fetchone()["n"]
    return n >= limit


def record_failure(db, ip, username):
    db.execute("INSERT INTO login_attempts(ip,username,created_at) VALUES(?,?,?)", (ip, username[:60], now()))
    db.execute("DELETE FROM login_attempts WHERE created_at<?", (_stamp(24 * 60),))


# ---------------- authentication ----------------
@bp.post("/api/login")
def login():
    d, db = body(), get_db()
    username, pw = str(d.get("username", "")).strip().lower(), str(d.get("password", ""))
    ip = client_ip()
    if ip_blocked(db, ip):                       # stops one address trying many usernames or passwords
        raise ApiError("Too many failed sign-in attempts from this address. Wait about 15 minutes and try again.", 429)
    u = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    generic = ApiError("Wrong username or password.", 401)
    if not u or not u["is_active"]:
        record_failure(db, ip, username)
        db.commit()
        raise generic
    if u["locked_until"] and u["locked_until"] > now():
        raise ApiError("Account locked after repeated failures. Try again later.", 423)
    try:
        good = auth.verify_password(u, pw)
    except auth.AuthUnavailable as e:
        raise ApiError(str(e), 503)
    if not good:
        record_failure(db, ip, username)
        n = u["failed_attempts"] + 1
        lock = (datetime.now(timezone.utc) + timedelta(minutes=LOCK_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ") \
            if n >= MAX_ATTEMPTS else None
        db.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?", (0 if lock else n, lock, u["id"]))
        if lock:
            log_audit(db, None, "account_locked", u["username"])
        db.commit()
        raise generic
    db.execute("UPDATE users SET failed_attempts=0, locked_until=NULL, last_login=? WHERE id=?", (now(), u["id"]))
    db.commit()
    session.clear()
    session.permanent = True
    session["uid"] = u["id"]
    session["sv"] = u["session_version"]
    return me_payload()


@bp.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


def me_payload():
    user = current_user()
    if not user:
        return jsonify(loggedIn=False)
    perms = effective_perms(user)
    mods = [dict(m) for m in get_db().execute("SELECT key,name,implemented FROM modules ORDER BY sort_order")]
    nav = [m for m in mods if m["implemented"] and "view" in perms.get(m["key"], ())]
    return jsonify(loggedIn=True, user={"id": user["id"], "username": user["username"], "name": user["full_name"],
                                        "role": user["role_key"], "role_name": user["role_name"],
                                        "must_change_password": bool(user["must_change_password"])},
                   permissions={k: sorted(v) for k, v in perms.items()}, nav=nav)


@bp.get("/api/me")
def me():
    return me_payload()


@bp.post("/api/change-password")
@require_login
def change_password():
    d, db, user = body(), get_db(), current_user()
    try:
        if not auth.verify_password(user, str(d.get("current", ""))):
            raise ApiError("Current password is wrong.", 400)
        check_password_policy(d.get("new"))
        if d["new"] == d.get("current"):
            raise ApiError("Choose a password different from the current one.", 400)
        new_hash = auth.set_password(user, d["new"])
    except auth.AuthUnavailable as e:
        raise ApiError(str(e), 503)
    sv = user["session_version"] + 1
    db.execute("UPDATE users SET password_hash=?, session_version=?, must_change_password=0, updated_at=? WHERE id=?", (new_hash, sv, now(), user["id"]))
    log_audit(db, user, "password_changed", user["username"])
    db.commit()
    session["sv"] = sv                       # this browser stays signed in; every other session ends
    return jsonify(ok=True)


# ---------------- users ----------------
def user_row(r):
    return {"id": r["id"], "username": r["username"], "full_name": r["full_name"], "email": r["email"],
            "role_key": r["role_key"], "role_name": r["role_name"], "is_active": bool(r["is_active"]),
            "last_login": r["last_login"], "locked": bool(r["locked_until"] and r["locked_until"] > now())}


@bp.get("/api/users")
@require("users", "view")
def list_users():
    rows = get_db().execute("SELECT u.*, r.name role_name FROM users u JOIN roles r ON r.key=u.role_key "
                            "ORDER BY u.is_active DESC, r.key, u.full_name").fetchall()
    return jsonify(users=[user_row(r) for r in rows])


def _check_role(db, role_key, actor):
    if not db.execute("SELECT 1 FROM roles WHERE key=?", (role_key,)).fetchone():
        raise ApiError("Unknown role.")
    if role_key == "super_admin" and not is_super(actor):
        raise ApiError("Only a Super Admin can assign the Super Admin role.", 403)


def _check_identity(db, d, uid=None):
    if not USERNAME_RE.match(str(d.get("username", "")).lower()):
        raise ApiError("Username: 3-40 characters, letters, digits, . _ -")
    if not str(d.get("full_name", "")).strip() or not EMAIL_RE.match(str(d.get("email", ""))):
        raise ApiError("Full name and a valid email are required.")
    dup = db.execute("SELECT id FROM users WHERE (username=? OR email=?) AND id IS DISTINCT FROM ?",
                     (d["username"].lower(), d["email"].lower(), uid)).fetchone()
    if dup:
        raise ApiError("Username or email already in use.", 409)


@bp.post("/api/users")
@require("users", "create")
def create_user():
    d, db, actor = body(), get_db(), current_user()
    _check_identity(db, d)
    _check_role(db, d.get("role_key"), actor)
    check_password_policy(d.get("password"))
    t = now()
    try:
        pw_hash, auth_id = auth.create_credentials(d["email"].lower(), d["password"])
    except auth.AuthUnavailable as e:
        raise ApiError(str(e), 503)
    # The admin chose this password, so the new person must replace it at their first sign-in.
    uid = db.insert("INSERT INTO users(username,full_name,email,password_hash,auth_user_id,role_key,must_change_password,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,1,?,?)", (d["username"].lower(), d["full_name"].strip(), d["email"].lower(),
                                                  pw_hash, auth_id, d["role_key"], t, t))
    log_audit(db, actor, "user_created", d["username"].lower(), {"role": d["role_key"]})
    db.commit()
    return jsonify(id=uid), 201


@bp.put("/api/users/<int:uid>")
@require("users", "edit")
def update_user(uid):
    d, db, actor = body(), get_db(), current_user()
    t = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not t:
        raise ApiError("User not found.", 404)
    if t["role_key"] == "super_admin" and not is_super(actor):
        raise ApiError("Only a Super Admin can change a Super Admin.", 403)
    merged = {"username": t["username"], "full_name": d.get("full_name", t["full_name"]),
              "email": d.get("email", t["email"]), "role_key": d.get("role_key", t["role_key"]),
              "is_active": d.get("is_active", bool(t["is_active"]))}
    _check_identity(db, merged, uid)
    _check_role(db, merged["role_key"], actor)
    if uid == actor["id"] and (merged["role_key"] != t["role_key"] or not merged["is_active"]):
        raise ApiError("You cannot change your own role or deactivate yourself.")
    if t["role_key"] == "super_admin" and (merged["role_key"] != "super_admin" or not merged["is_active"]):
        left = db.execute("SELECT COUNT(*) c FROM users WHERE role_key='super_admin' AND is_active=1 AND id!=?",
                          (uid,)).fetchone()["c"]
        if left == 0:
            raise ApiError("At least one active Super Admin must remain.")
    sets = ["full_name=?", "email=?", "role_key=?", "is_active=?", "updated_at=?"]
    args = [merged["full_name"].strip(), merged["email"].lower(), merged["role_key"],
            1 if merged["is_active"] else 0, now()]
    if d.get("password"):
        check_password_policy(d["password"])
        try:
            new_hash = auth.set_password(t, d["password"])
        except auth.AuthUnavailable as e:
            raise ApiError(str(e), 503)
        sets.append("password_hash=?")
        args.append(new_hash)
        sets.append("must_change_password=1")          # an admin-set password is temporary
    if bool(t["is_active"]) != bool(merged["is_active"]):
        try:
            auth.set_banned(t, not merged["is_active"])
        except auth.AuthUnavailable:
            pass
    if d.get("unlock"):
        sets += ["failed_attempts=0", "locked_until=NULL"]
    if d.get("password") or bool(t["is_active"]) != bool(merged["is_active"]) or merged["role_key"] != t["role_key"]:
        sets.append("session_version=?")           # ends the user's existing sessions
        args.append(t["session_version"] + 1)
    db.execute(f"UPDATE users SET {','.join(sets)} WHERE id=?", args + [uid])
    log_audit(db, actor, "user_updated", t["username"],
              {"role": merged["role_key"], "active": bool(merged["is_active"]), "password_reset": bool(d.get("password"))})
    db.commit()
    return jsonify(ok=True)


# ---------------- permissions ----------------
def _valid_pairs(db):
    mods = {m["key"] for m in db.execute("SELECT key FROM modules")}
    return mods


@bp.get("/api/meta/permissions")
@require("users", "view")
def perm_meta():
    db = get_db()
    return jsonify(actions=ACTIONS, modules=[dict(m) for m in db.execute("SELECT key,name,implemented FROM modules ORDER BY sort_order")],
                   roles=[{"key": r["key"], "name": r["name"]} for r in db.execute("SELECT key,name FROM roles")])


@bp.get("/api/roles/<role_key>/permissions")
@require("users", "view")
def role_perms(role_key):
    db = get_db()
    if not db.execute("SELECT 1 FROM roles WHERE key=?", (role_key,)).fetchone():
        raise ApiError("Unknown role.", 404)
    out = {}
    for r in db.execute("SELECT module_key, action FROM role_permissions WHERE role_key=?", (role_key,)):
        out.setdefault(r["module_key"], []).append(r["action"])
    return jsonify(permissions=out)


@bp.put("/api/roles/<role_key>/permissions")
@require_super
def set_role_perms(role_key):
    d, db = body(), get_db()
    if role_key == "super_admin" or not db.execute("SELECT 1 FROM roles WHERE key=?", (role_key,)).fetchone():
        raise ApiError("This role's permissions cannot be edited.", 400)
    mods, perms = _valid_pairs(db), d.get("permissions")
    if not isinstance(perms, dict):
        raise ApiError("Send {permissions: {module: [actions]}}.")
    rows = []
    for m, acts in perms.items():
        if m not in mods or not isinstance(acts, list) or any(a not in ACTIONS for a in acts):
            raise ApiError(f"Invalid module or action for {m}.")
        rows += [(role_key, m, a) for a in set(acts)]
    db.execute("DELETE FROM role_permissions WHERE role_key=?", (role_key,))
    db.executemany("INSERT INTO role_permissions VALUES(?,?,?)", rows)
    log_audit(db, current_user(), "role_permissions_changed", role_key, perms)
    db.commit()
    return jsonify(ok=True)


@bp.get("/api/users/<int:uid>/permissions")
@require("users", "view")
def user_perms(uid):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        raise ApiError("User not found.", 404)
    base = {}
    for r in db.execute("SELECT module_key, action FROM role_permissions WHERE role_key=?", (u["role_key"],)):
        base.setdefault(r["module_key"], []).append(r["action"])
    over = [{"module": r["module_key"], "action": r["action"], "allowed": bool(r["allowed"])}
            for r in db.execute("SELECT * FROM user_permissions WHERE user_id=?", (uid,))]
    return jsonify(role_permissions=base, overrides=over,
                   effective={k: sorted(v) for k, v in effective_perms(u).items()})


@bp.put("/api/users/<int:uid>/permissions")
@require_super
def set_user_perms(uid):
    d, db = body(), get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u or u["role_key"] == "super_admin":
        raise ApiError("User not found or is a Super Admin.", 404)
    mods, ov = _valid_pairs(db), d.get("overrides")
    if not isinstance(ov, list):
        raise ApiError("Send {overrides: [{module, action, allowed}]}.")
    rows = []
    for o in ov:
        if o.get("module") not in mods or o.get("action") not in ACTIONS:
            raise ApiError("Invalid module or action.")
        rows.append((uid, o["module"], o["action"], 1 if o.get("allowed") else 0))
    db.execute("DELETE FROM user_permissions WHERE user_id=?", (uid,))
    db.executemany("INSERT INTO user_permissions VALUES(?,?,?,?) ON CONFLICT(user_id,module_key,action) "
                   "DO UPDATE SET allowed=excluded.allowed", rows)
    log_audit(db, current_user(), "user_permissions_changed", u["username"], ov)
    db.commit()
    return jsonify(ok=True)


# ---------------- configuration ----------------
@bp.get("/api/config")
@require("settings", "view")
def get_config():
    rows = get_db().execute("SELECT key,value FROM system_configurations").fetchall()
    return jsonify(config={r["key"]: json.loads(r["value"]) for r in rows})


@bp.put("/api/config/<key>")
@require("settings", "edit")
def set_config(key):
    d, db = body(), get_db()
    if key not in CONFIG_KEYS:
        raise ApiError("Unknown setting.", 404)
    v = d.get("value")
    if key == "duplicate_check":
        if not isinstance(v, dict) or not set(v.get("fields", [])) <= {"email", "mobile"}:
            raise ApiError("duplicate_check: fields must be email and/or mobile.")
        v = {"enabled": bool(v.get("enabled")), "fields": sorted(set(v.get("fields", [])))}
    if key == "drop_reasons":
        if not isinstance(v, list) or not v or not all(isinstance(x, str) and 2 <= len(x.strip()) <= 80 for x in v):
            raise ApiError("drop_reasons: send a list of 1 or more reasons (2-80 characters each).")
        v = list(dict.fromkeys(x.strip() for x in v))
    db.execute("INSERT INTO system_configurations(key,value,updated_by,updated_at) VALUES(?,?,?,?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
               (key, json.dumps(v), current_user()["id"], now()))
    log_audit(db, current_user(), "config_changed", key, v)
    db.commit()
    return jsonify(ok=True)


# ---------------- Super Admin audit ----------------
@bp.get("/api/audit")
@require_super
def audit():
    page = max(int(request.args.get("page", 1) or 1), 1)
    rows = get_db().execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 50 OFFSET ?", ((page - 1) * 50,)).fetchall()
    return jsonify(entries=[dict(r) for r in rows])


# ---------------- notifications ----------------
@bp.get("/api/notifications")
@require_login
def notifications():
    from .notifications import run_reminders
    uid = current_user()["id"]
    db = get_db()
    if run_reminders(db):                     # joining reminders, at most once a day
        pass
    db.commit()
    a = request.args
    page = max(int(a["page"]), 1) if a.get("page", "").isdigit() else 1
    per = min(int(a["per_page"]), 100) if a.get("per_page", "").isdigit() else 50
    where, params = "user_id=?", [uid]
    if a.get("unread") == "1":
        where += " AND is_read=0"
    total = db.execute(f"SELECT COUNT(*) c FROM notifications WHERE {where}", params).fetchone()["c"]
    rows = db.execute(f"SELECT * FROM notifications WHERE {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                      params + [per, (page - 1) * per]).fetchall()
    unread = db.execute("SELECT COUNT(*) c FROM notifications WHERE user_id=? AND is_read=0", (uid,)).fetchone()["c"]
    return jsonify(unread=unread, total=total, page=page, per_page=per, items=[dict(r) for r in rows])


@bp.post("/api/notifications/<int:nid>/read")
@require_login
def read_notification(nid):
    db = get_db()
    db.execute("UPDATE notifications SET is_read=1 WHERE id=? AND user_id=?", (nid, current_user()["id"]))
    db.commit()
    return jsonify(ok=True)


@bp.post("/api/notifications/read-all")
@require_login
def read_all():
    db = get_db()
    db.execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (current_user()["id"],))
    db.commit()
    return jsonify(ok=True)


# ---------------- notification rules (Super Admin) ----------------
@bp.get("/api/notification-rules")
@require_super
def get_rules():
    from .notifications import EVENTS, rule, blocked_roles, reminder_days
    db = get_db()
    return jsonify(items=[{"event": k, "label": label, "confidential": conf, **{
        "enabled": rule(db, k)["enabled"], "roles": rule(db, k)["roles"], "notify_owner": rule(db, k)["owner"],
        "notify_assignees": rule(db, k)["assignees"]}} for k, label, conf, *_ in EVENTS],
        roles=[{"key": r["key"], "name": r["name"]} for r in db.execute("SELECT key,name FROM roles")],
        blocked_roles=sorted(blocked_roles(db)), reminder_days=reminder_days(db))


@bp.put("/api/notification-rules/<event>")
@require_super
def put_rule(event):
    from .notifications import BY_KEY, blocked_roles
    d, db = body(), get_db()
    if event not in BY_KEY:
        raise ApiError("Unknown event.", 404)
    roles = d.get("roles", [])
    valid = {r["key"] for r in db.execute("SELECT key FROM roles")}
    if not isinstance(roles, list) or any(r not in valid for r in roles):
        raise ApiError("Unknown role.", 422)
    if BY_KEY[event][2] and set(roles) & blocked_roles(db):
        raise ApiError("This event contains confidential HR or BGV information. IT roles cannot receive it.", 422)
    db.execute("UPDATE notification_rules SET enabled=?, roles=?, notify_owner=?, notify_assignees=?, updated_by=?, updated_at=? "
               "WHERE event_key=?", (1 if d.get("enabled", True) else 0, json.dumps(sorted(set(roles))),
                                     1 if d.get("notify_owner") else 0, 1 if d.get("notify_assignees") else 0,
                                     current_user()["id"], now(), event))
    log_audit(db, current_user(), "notification_rule_changed", event, d)
    db.commit()
    return jsonify(ok=True)


@bp.put("/api/reminder-days")
@require_super
def put_reminder_days():
    d, db = body(), get_db()
    n = d.get("days")
    if not isinstance(n, int) or not 1 <= n <= 14:
        raise ApiError("Choose 1 to 14 days.", 422)
    db.execute("INSERT INTO system_configurations(key,value,updated_by,updated_at) VALUES(?,?,?,?) ON CONFLICT(key) "
               "DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
               ("reminder_days", json.dumps(n), current_user()["id"], now()))
    log_audit(db, current_user(), "config_changed", "reminder_days", n)
    db.commit()
    return jsonify(ok=True)


@bp.post("/api/reminders/run")
@require_super
def run_reminders_now():
    from .notifications import run_reminders
    db = get_db()
    n = run_reminders(db, force=True)
    db.commit()
    return jsonify(sent=n)
