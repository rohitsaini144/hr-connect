"""Dynamic form engine: versioned field definitions, conditional logic, validation, calculations."""
import json
import math
import re
from datetime import datetime

from .security import ApiError

FIELD_TYPES = {"text", "textarea", "number", "currency", "percentage", "date", "email", "phone", "dropdown",
               "multiselect", "yesno", "checkbox", "radio", "file", "calculated"}
OPTION_TYPES = {"dropdown", "multiselect", "radio"}
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^\+?[0-9][0-9 \-()]{5,20}$")
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


def _row_to_field(r):
    f = dict(r)
    for k in ("options", "validation", "view_roles", "edit_roles"):
        f[k] = json.loads(f[k] or ("{}" if k == "validation" else "[]"))
    f["condition"] = json.loads(f["condition"]) if f["condition"] else None
    return f


def current_version_id(db, form_key="candidate"):
    r = db.execute("SELECT current_version_id FROM form_definitions WHERE form_key=?", (form_key,)).fetchone()
    return r["current_version_id"] if r else None


def load_fields(db, version_id, active_only=True):
    q = "SELECT * FROM form_fields WHERE version_id=?" + (" AND is_active=1" if active_only else "") + " ORDER BY sort_order"
    return [_row_to_field(r) for r in db.execute(q, (version_id,))]


def can_view(field, user):
    return user["role_key"] == "super_admin" or not field["view_roles"] or user["role_key"] in field["view_roles"]


def can_edit(field, user):
    return user["role_key"] == "super_admin" or not field["edit_roles"] or user["role_key"] in field["edit_roles"]


def cond_met(cond, values):
    if not cond:
        return True
    v = values.get(cond.get("field"))
    target, op = cond.get("value"), cond.get("op", "eq")
    if isinstance(v, list):
        hit = target in v if op != "in" else any(x in target for x in v)
    else:
        hit = (v in target) if op == "in" else (v == target)
    return (not hit) if op == "neq" else hit


def _num(val, ftype, v):
    if isinstance(val, bool):
        raise ValueError("Enter a number.")
    try:
        n = float(val)
    except (TypeError, ValueError):
        raise ValueError("Enter a number.")
    if math.isnan(n) or math.isinf(n):
        raise ValueError("Enter a valid number.")
    lo = v.get("min", None if ftype == "percentage" else 0)
    hi = v.get("max", 10000 if ftype == "percentage" else 1e12)
    if lo is not None and n < lo:
        raise ValueError(f"Must be at least {lo}.")
    if n > hi:
        raise ValueError(f"Must be at most {hi}.")
    return round(n, 2)


def coerce(f, val):
    t, v = f["field_type"], f["validation"]
    if t in ("text", "textarea", "file"):
        s = str(val).strip()
        mx = v.get("max_length", 2000 if t == "textarea" else 500)
        if len(s) > mx:
            raise ValueError(f"Maximum {mx} characters.")
        return s
    if t in ("number", "currency", "percentage"):
        return _num(val, t, v)
    if t == "date":
        try:
            return datetime.strptime(str(val), "%Y-%m-%d").date().isoformat()
        except ValueError:
            raise ValueError("Use a valid date (YYYY-MM-DD).")
    if t == "email":
        s = str(val).strip().lower()
        if len(s) > 254 or not EMAIL_RE.match(s):
            raise ValueError("Enter a valid email address.")
        return s
    if t == "phone":
        s = str(val).strip()
        digits = re.sub(r"\D", "", s)
        if not PHONE_RE.match(s) or not 7 <= len(digits) <= 15:
            raise ValueError("Enter a valid phone number.")
        return s
    if t in ("dropdown", "radio"):
        s = str(val)
        if f["options"] and s not in f["options"]:
            raise ValueError("Choose one of the listed options.")
        return s
    if t == "multiselect":
        if not isinstance(val, list) or any(str(x) not in f["options"] for x in val):
            raise ValueError("Choose from the listed options.")
        return [str(x) for x in val]
    if t == "yesno":
        s = "Yes" if val in (True, "Yes", "yes") else "No" if val in (False, "No", "no") else None
        if s is None:
            raise ValueError("Choose Yes or No.")
        return s
    if t == "checkbox":
        return bool(val)
    raise ValueError("Unsupported field type.")


def validate(fields, raw, editable_keys, existing):
    """Return (cleaned, errors). Hidden (condition not met) fields are cleared."""
    merged, cleaned, errors = dict(existing), {}, {}
    for f in fields:
        k = f["field_type"] != "calculated" and f["field_key"]
        if not k:
            continue
        val = raw.get(k) if k in editable_keys else existing.get(k)
        if not cond_met(f["condition"], merged):
            merged.pop(k, None)
            cleaned[k] = None
            continue
        if val in (None, "", []):
            if f["is_required"]:
                errors[k] = "This field is required."
            merged.pop(k, None)
            cleaned[k] = None
            continue
        try:
            merged[k] = cleaned[k] = coerce(f, val)
        except ValueError as e:
            errors[k] = str(e)
    return apply_calculations(cleaned, fields), errors


def apply_calculations(values, fields):
    keys = {f["field_key"] for f in fields}
    a, c = values.get("offered_annual_ctc"), values.get("current_annual_ctc")
    if "offered_monthly_ctc" in keys:
        values["offered_monthly_ctc"] = round(a / 12, 2) if a else None
    if "hike_percentage" in keys and a and c:  # manual value kept when current CTC is absent
        values["hike_percentage"] = round((a - c) / c * 100, 2)
    return values


def validate_definition(db, fields_in, old_fields):
    """Validate a Super Admin supplied field list for a new form version."""
    if not isinstance(fields_in, list) or not fields_in:
        raise ApiError("Provide a list of fields.")
    role_keys = {r["key"] for r in db.execute("SELECT key FROM roles")}
    seen, out = set(), []
    for i, f in enumerate(fields_in):
        key = f.get("field_key", "")
        if not KEY_RE.match(key) or key in seen:
            raise ApiError(f"Invalid or duplicate field key: {key!r}")
        seen.add(key)
        if f.get("field_type") not in FIELD_TYPES:
            raise ApiError(f"Unknown field type for {key}.")
        if f["field_type"] in OPTION_TYPES and not f.get("options"):
            raise ApiError(f"{key}: options are required for this type.")
        for rk in list(f.get("view_roles", [])) + list(f.get("edit_roles", [])):
            if rk not in role_keys:
                raise ApiError(f"{key}: unknown role {rk}.")
        val = f.get("validation") or {}
        if (not isinstance(val, dict) or set(val) - {"max_length", "min", "max"}
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in val.values())):
            raise ApiError(f"{key}: validation settings must be numbers for max_length, min or max.")
        cond = f.get("condition")
        if cond and (not isinstance(cond, dict) or "field" not in cond or "value" not in cond
                     or cond.get("op", "eq") not in ("eq", "neq", "in")):
            raise ApiError(f"{key}: the show-when rule is not valid.")
        if cond and cond["field"] == key:
            raise ApiError(f"{key}: a field cannot depend on itself.")
        if not str(f.get("label") or "").strip():
            raise ApiError(f"{key}: a label is required.")
        out.append({
            "field_key": key, "label": str(f.get("label") or key)[:100], "field_type": f["field_type"],
            "section": str(f.get("section") or "General")[:60], "is_required": 1 if f.get("is_required") else 0,
            "is_active": 0 if f.get("is_active") is False else 1, "sort_order": i,
            "options": [str(o) for o in f.get("options", [])], "condition": f.get("condition") or None,
            "validation": f.get("validation") or {}, "view_roles": f.get("view_roles", []),
            "edit_roles": f.get("edit_roles", []), "is_system": 0})
    for f in out:
        c = f["condition"]
        if c and c.get("field") not in seen:
            raise ApiError(f"{f['field_key']}: condition refers to an unknown field.")
    parent = {f["field_key"]: f["condition"]["field"] for f in out if f["condition"]}
    for k in parent:                                   # a chain of show-when rules must not loop back
        seen_chain, cur = {k}, parent[k]
        while cur in parent:
            if cur in seen_chain:
                raise ApiError(f"{k}: show-when rules form a loop.")
            seen_chain.add(cur)
            cur = parent[cur]
    old = {o["field_key"]: o for o in old_fields}
    for k, o in old.items():
        if o["is_system"]:
            new = next((f for f in out if f["field_key"] == k), None)
            if not new or not new["is_active"] or new["field_type"] != o["field_type"]:
                raise ApiError(f"System field '{k}' cannot be removed, deactivated or retyped.")
    for f in out:
        f["is_system"] = 1 if old.get(f["field_key"], {}).get("is_system") else 0
    return out
