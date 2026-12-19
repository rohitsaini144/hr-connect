import json
import re
from functools import wraps

from flask import session, g
from werkzeug.security import generate_password_hash, check_password_hash  # noqa: F401

from .db import get_db, now

ACTIONS = ["view", "create", "edit", "approve", "delete", "export", "view_all", "edit_all", "assign"]


class ApiError(Exception):
    def __init__(self, message, code=400, **extra):
        super().__init__(message)
        self.message, self.code, self.extra = message, code, extra


def check_password_policy(pw):
    if not isinstance(pw, str) or len(pw) < 10 or not re.search(r"[a-z]", pw) \
            or not re.search(r"[A-Z]", pw) or not re.search(r"\d", pw):
        raise ApiError("Password needs at least 10 characters with upper case, lower case and a digit.")


def current_user():
    if hasattr(g, "_user"):
        return g._user
    g._user = None
    uid = session.get("uid")
    if uid:
        g._user = get_db().execute(
            "SELECT u.*, r.name AS role_name, r.hidden_statuses FROM users u "
            "JOIN roles r ON r.key=u.role_key WHERE u.id=? AND u.is_active=1", (uid,)).fetchone()
        # A password change, reset or deactivation raises session_version, which ends every older session.
        if g._user is None or session.get("sv", 0) != g._user["session_version"]:
            g._user = None
            session.clear()
    return g._user


def is_downstream(user):
    """Roles that must not see approval-stage decisions or HR remarks (they cannot see unapproved candidates)."""
    hidden = set(json.loads(user["hidden_statuses"] or "[]"))
    return bool(hidden & {"sent_back", "rejected"})


def is_super(user):
    return bool(user) and user["role_key"] == "super_admin"


def effective_perms(user):
    db = get_db()
    if is_super(user):
        return {m["key"]: set(ACTIONS) for m in db.execute("SELECT key FROM modules")}
    perms = {}
    for r in db.execute("SELECT module_key, action FROM role_permissions WHERE role_key=?", (user["role_key"],)):
        perms.setdefault(r["module_key"], set()).add(r["action"])
    for r in db.execute("SELECT module_key, action, allowed FROM user_permissions WHERE user_id=?", (user["id"],)):
        if r["allowed"]:
            perms.setdefault(r["module_key"], set()).add(r["action"])
        else:
            perms.get(r["module_key"], set()).discard(r["action"])
    return perms


def can(perms, module, action):
    return action in perms.get(module, ())


def require(module, action):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            user = current_user()
            if not user:
                raise ApiError("Please sign in.", 401)
            g.perms = effective_perms(user)
            if not can(g.perms, module, action):
                raise ApiError("You do not have permission for this action.", 403)
            return fn(*a, **kw)
        return wrapper
    return deco


def require_login(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not current_user():
            raise ApiError("Please sign in.", 401)
        g.perms = effective_perms(current_user())
        return fn(*a, **kw)
    return wrapper


def require_super(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not is_super(current_user()):
            raise ApiError("Super Admin access required.", 403 if current_user() else 401)
        g.perms = effective_perms(current_user())
        return fn(*a, **kw)
    return wrapper


def log_audit(db, user, action, target=None, detail=None):
    db.execute("INSERT INTO audit_log(actor_id,actor_name,action,target,detail,created_at) VALUES(?,?,?,?,?,?)",
               (user["id"] if user else None, user["full_name"] if user else "system", action, target,
                json.dumps(detail) if detail is not None else None, now()))


def log_activity(db, cid, user, activity, *, field_key=None, prev=None, new=None, prev_status=None,
                 new_status=None, remarks=None, confidential=False, kind=None):
    db.execute(
        "INSERT INTO candidate_activity(candidate_id,user_id,user_name,user_role,activity,field_key,previous_value,"
        "new_value,previous_status,new_status,remarks,confidential,kind,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (cid, user["id"], user["full_name"], user["role_name"], activity, field_key,
         None if prev is None else json.dumps(prev), None if new is None else json.dumps(new),
         prev_status, new_status, remarks, 1 if confidential else 0, kind, now()))


def users_with_role(db, *role_keys, exclude=None):
    q = ",".join("?" * len(role_keys))
    rows = db.execute(f"SELECT id FROM users WHERE is_active=1 AND role_key IN ({q})", role_keys).fetchall()
    return [r["id"] for r in rows if r["id"] != exclude]


def notify(db, user_ids, title, message, candidate_id=None):
    for uid in set(user_ids):
        db.execute("INSERT INTO notifications(user_id,title,message,candidate_id,created_at) VALUES(?,?,?,?,?)",
                   (uid, title, message, candidate_id, now()))
