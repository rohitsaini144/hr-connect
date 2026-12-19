"""Password authority. 'local': hashes live in our users table. 'supabase': Supabase Auth owns the passwords.

Supabase mode needs SUPABASE_URL, SUPABASE_ANON_KEY and SUPABASE_SERVICE_ROLE_KEY. The service-role key can do
anything in your project, so it is read from the server environment only and never sent to the browser.
The browser never talks to Supabase: it talks to this backend, which checks the password with Supabase Auth,
then starts its own signed, HTTP-only session. Permissions always come from our own tables.
"""
import json
import os
import urllib.error
import urllib.request

from flask import current_app
from werkzeug.security import check_password_hash, generate_password_hash


class AuthUnavailable(Exception):
    pass


def hash_pw(pw):
    # Tests set HRC_TEST_FAST_HASH to keep the suite quick. Never set it in production.
    if os.environ.get("HRC_TEST_FAST_HASH"):
        return generate_password_hash(pw, method="pbkdf2:sha256:1000")
    return generate_password_hash(pw)


def enabled():
    c = current_app.config
    return bool(c.get("SUPABASE_URL") and c.get("SUPABASE_ANON_KEY") and c.get("SUPABASE_SERVICE_ROLE_KEY"))


def _call(method, path, body=None, key="SUPABASE_SERVICE_ROLE_KEY"):
    c = current_app.config
    token = c[key]
    headers = {"apikey": token, "Content-Type": "application/json"}
    if not token.startswith(("sb_publishable_", "sb_secret_")):
        # Legacy anon / service_role keys are JWTs and are also sent as a Bearer token.
        # The newer sb_publishable_ / sb_secret_ keys are NOT JWTs: Supabase says to send them on the apikey header only,
        # because a Bearer copy is parsed as a JWT and rejected.
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(
        c["SUPABASE_URL"].rstrip("/") + path, method=method,
        data=json.dumps(body).encode() if body is not None else None, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, TimeoutError, OSError):
        raise AuthUnavailable("Cannot reach the sign-in service. Try again shortly.")


def verify_password(user, password):
    """True when the password is right for this user row."""
    if enabled():
        status, _ = _call("POST", "/auth/v1/token?grant_type=password",
                          {"email": user["email"], "password": password}, key="SUPABASE_ANON_KEY")
        if status >= 500:
            raise AuthUnavailable("The sign-in service is having trouble. Try again shortly.")
        return status == 200
    return check_password_hash(user["password_hash"], password)


def create_credentials(email, password):
    """Return (password_hash_column, auth_user_id)."""
    if enabled():
        status, d = _call("POST", "/auth/v1/admin/users", {"email": email, "password": password, "email_confirm": True})
        if status not in (200, 201):
            raise AuthUnavailable(d.get("msg") or d.get("message") or "Supabase refused to create the user.")
        return "!supabase", d["id"]
    return hash_pw(password), None


def set_password(user, password):
    """Return the value for users.password_hash after the change."""
    if enabled() and user["auth_user_id"]:
        status, d = _call("PUT", f"/auth/v1/admin/users/{user['auth_user_id']}", {"password": password})
        if status != 200:
            raise AuthUnavailable(d.get("msg") or d.get("message") or "Supabase refused the password change.")
        return user["password_hash"]
    return hash_pw(password)


def set_banned(user, banned):
    """Block or allow sign-in at Supabase when a user is deactivated or reactivated."""
    if enabled() and user["auth_user_id"]:
        _call("PUT", f"/auth/v1/admin/users/{user['auth_user_id']}", {"ban_duration": "876000h" if banned else "none"})
