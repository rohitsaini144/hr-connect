"""Phase 4: employee code, employee record, IT email creation queue, Date-of-Joining changes."""
import json
import re
from datetime import date

from flask import Blueprint, request, g, jsonify

from .db import get_db, now
from .security import (ApiError, can, current_user, is_downstream, is_super, log_activity, notify, require,
                       require_login, users_with_role)
from .api_candidates import body, get_candidate, scope, STATUS_LABEL
from . import onboarding as ob
from .notifications import fire

bp = Blueprint("employee", __name__)
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9._/-]{1,29}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EMAIL_STATUS = {"pending": "Pending", "in_progress": "In Progress", "created": "Created"}


def _valid_date(v, label):
    from datetime import datetime
    try:
        return datetime.strptime(str(v), "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ApiError(f"{label}: use a valid date (YYYY-MM-DD).", 422, fields={label: "Invalid date."})


def _own_only(user, perms):
    """IT Associates see only email tasks assigned to them."""
    return is_downstream(user) and not can(perms, "it_email", "assign") and not is_super(user)


def can_change_doj(user, perms, c):
    if c["status"] == "dropped":
        return False
    if can(perms, "candidates", "edit_all") or can(perms, "onboarding", "edit"):
        return True
    return can(perms, "candidates", "edit") and c["created_by"] == user["id"]


def active_employee(db, cid):
    return db.execute("SELECT * FROM employee_records WHERE candidate_id=? AND is_active=1", (cid,)).fetchone()


# ---------------- employee code ----------------
@bp.post("/api/candidates/<int:cid>/employee-code")
@require("onboarding", "edit")
def enter_code(cid):
    d, db, user = body(), get_db(), current_user()
    c = get_candidate(db, user, g.perms, cid, force_all=can(g.perms, "candidates", "view_all"))
    if c["status"] != "approved":
        raise ApiError("An Employee Code can be entered only for an approved candidate who has not dropped.", 409)
    code = str(d.get("employee_code", "")).strip().upper()
    if not CODE_RE.match(code):
        raise ApiError("Employee Code: 2-30 letters, digits or . _ / -", 422, fields={"employee_code": "Invalid code."})
    actual = _valid_date(d["actual_doj"], "actual_doj") if d.get("actual_doj") else None
    clash = db.execute("SELECT candidate_id FROM employee_records WHERE employee_code=? AND is_active=1 AND candidate_id!=?",
                       (code, cid)).fetchone()
    if clash:
        raise ApiError("This Employee Code is already used by another employee.", 409, fields={"employee_code": "Already in use."})
    old = active_employee(db, cid)
    t = now()
    if old and old["employee_code"] == code and old["actual_doj"] == actual:
        raise ApiError("Nothing changed.", 409)
    if old:   # correction: retire the old record, keep it as history
        db.execute("UPDATE employee_records SET is_active=0, retired_at=? WHERE id=?", (t, old["id"]))
    eid = db.insert("INSERT INTO employee_records(candidate_id,employee_code,actual_doj,created_by,created_at) VALUES(?,?,?,?,?)",
                    (cid, code, actual, user["id"], t))
    if old:
        db.execute("UPDATE email_creation_records SET employee_id=?, updated_at=? WHERE candidate_id=?", (eid, t, cid))
        if old["employee_code"] != code:
            log_activity(db, cid, user, "Employee Code Corrected", prev=old["employee_code"], new=code, kind="employee")
        if old["actual_doj"] != actual:
            log_activity(db, cid, user, "Actual Date of Joining Updated", prev=old["actual_doj"], new=actual, kind="employee")
    else:
        db.insert("INSERT INTO email_creation_records(candidate_id,employee_id,created_at,updated_at) VALUES(?,?,?,?)",
                  (cid, eid, t, t))
        log_activity(db, cid, user, "Employee Code Entered", new=code, kind="employee")
        fire(db, "employee_code_entered", user, "Email creation pending",
             f"Employee Code {code} entered for {c['name']} ({c['candidate_code']}). Please create the official email ID.", cid)
    ob.recompute(db, cid, user)
    db.commit()
    return jsonify(employee_id=eid), 201


# ---------------- employee + email view for one candidate ----------------
@bp.get("/api/candidates/<int:cid>/employee")
@require_login
def candidate_employee(cid):
    db, user, perms = get_db(), current_user(), g.perms
    if not (can(perms, "onboarding", "view") or can(perms, "it_email", "view")):
        raise ApiError("You do not have permission for this action.", 403)
    c = get_candidate(db, user, perms, cid, force_all=can(perms, "approvals", "view"))
    emp = active_employee(db, cid)
    em = db.execute("SELECT e.*, au.full_name assignee, cu.full_name creator FROM email_creation_records e "
                    "LEFT JOIN users au ON au.id=e.assigned_to LEFT JOIN users cu ON cu.id=e.created_by "
                    "WHERE e.candidate_id=?", (cid,)).fetchone()
    if em and _own_only(user, perms) and em["assigned_to"] != user["id"]:
        em = None
    hist = db.execute("SELECT h.*, u.full_name by_name FROM doj_change_history h JOIN users u ON u.id=h.changed_by "
                      "WHERE h.candidate_id=? ORDER BY h.id", (cid,)).fetchall()
    hide_reason = is_downstream(user) and not is_super(user)
    return jsonify(
        employee=None if not emp else {"employee_code": emp["employee_code"], "actual_doj": emp["actual_doj"],
                                       "entered_at": emp["created_at"]},
        email=None if not em else {"id": em["id"], "status": em["status"], "official_email": em["official_email"],
                                   "assignee": em["assignee"], "created_date": em["created_date"],
                                   "created_by": em["creator"], "remarks": em["remarks"], "updated_at": em["updated_at"]},
        doj=c["doj"],
        doj_history=[{"previous_doj": h["previous_doj"], "new_doj": h["new_doj"], "changed_by": h["by_name"],
                      "changed_at": h["changed_at"], "reason": None if hide_reason else h["reason"]} for h in hist],
        can={"enter_code": c["status"] == "approved" and can(perms, "onboarding", "edit"),
             "change_doj": can_change_doj(user, perms, c)})


# ---------------- DOJ change ----------------
@bp.post("/api/candidates/<int:cid>/doj")
@require_login
def change_doj(cid):
    d, db, user, perms = body(), get_db(), current_user(), g.perms
    c = get_candidate(db, user, perms, cid, force_all=can(perms, "candidates", "view_all"))
    if not can_change_doj(user, perms, c):
        raise ApiError("You cannot change the Date of Joining for this candidate.", 403)
    new = _valid_date(d.get("new_doj"), "new_doj")
    reason = str(d.get("reason", "")).strip()
    if len(reason) < 3:
        raise ApiError("A reason is required.", 422, fields={"reason": "Required."})
    if new == c["doj"]:
        raise ApiError("The new date is the same as the current date.", 409, fields={"new_doj": "Same as current."})
    t = now()
    db.execute("UPDATE candidates SET doj=?, updated_at=? WHERE id=?", (new, t, cid))
    db.execute("INSERT INTO candidate_field_values VALUES(?,?,?) ON CONFLICT(candidate_id,field_key) "
               "DO UPDATE SET value=excluded.value", (cid, "date_of_joining", json.dumps(new)))
    db.execute("INSERT INTO doj_change_history(candidate_id,previous_doj,new_doj,reason,changed_by,changed_at) VALUES(?,?,?,?,?,?)",
               (cid, c["doj"], new, reason[:500], user["id"], t))
    log_activity(db, cid, user, "Date of Joining Changed", prev=c["doj"], new=new, remarks=reason[:500], kind="doj")
    who = [r["assigned_to"] for r in db.execute(
        "SELECT assigned_to FROM asset_request_items WHERE candidate_id=? AND assigned_to IS NOT NULL AND status NOT IN ('provided','not_applicable')", (cid,))]
    who += [r["assigned_to"] for r in db.execute(
        "SELECT assigned_to FROM email_creation_records WHERE candidate_id=? AND assigned_to IS NOT NULL AND status!='created'", (cid,))]
    fire(db, "doj_changed", user, "Date of joining changed",
         f"{c['name']} ({c['candidate_code']}): joining moved from {c['doj']} to {new}. Pending tasks now follow the new date.", cid,
         owner_ids=[c["created_by"]], assignee_ids=who)
    db.commit()
    return jsonify(doj=new)


# ---------------- onboarding queue (joiners and employee codes) ----------------
@bp.get("/api/onboarding")
@require("onboarding", "view")
def onboarding_list():
    db, user, a = get_db(), current_user(), request.args
    where, params = scope(user, g.perms)
    where.append("c.status='approved'")
    ob.ensure_states(db, user)
    sees_bgv = is_super(user) or can(g.perms, "bgv", "view")
    st = a.get("state")
    if st == "blocked":
        where.append("s.status='blocked'" if sees_bgv else "1=0")
    elif st == "under_process":
        where.append("s.status='under_process'" if sees_bgv else "s.status IN ('under_process','blocked')")
    elif st == "complete":
        where.append("s.status='complete'")
    pk = a.get("pending", "")
    if re.match(r"^[a-z0-9_]{1,60}$", pk):
        where.append("EXISTS (SELECT 1 FROM candidate_onboarding_tasks t JOIN onboarding_activities x ON x.id=t.activity_id "
                     "WHERE t.candidate_id=c.id AND x.key=? AND x.source='manual' AND t.status='pending')")
        params.append(pk)
    if a.get("code") == "pending":
        where.append("e.id IS NULL")
    elif a.get("code") == "entered":
        where.append("e.id IS NOT NULL")
    today = date.today()
    if a.get("joining") == "today":
        where.append("c.doj=?"); params.append(today.isoformat())
    elif a.get("joining") == "upcoming":
        from datetime import timedelta
        where.append("c.doj>? AND c.doj<=?"); params += [today.isoformat(), (today + timedelta(days=7)).isoformat()]
    if a.get("q"):
        like = "%" + a["q"].strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(LOWER(c.name) LIKE ? ESCAPE '\\' OR LOWER(c.candidate_code) LIKE ? ESCAPE '\\' "
                     "OR LOWER(COALESCE(e.employee_code,'')) LIKE ? ESCAPE '\\')")
        params += [like] * 3
    page = max(int(a["page"]), 1) if a.get("page", "").isdigit() else 1
    per = min(int(a["per_page"]), 100) if a.get("per_page", "").isdigit() else 15
    frm = ("FROM candidates c LEFT JOIN employee_records e ON e.candidate_id=c.id AND e.is_active=1 "
           "LEFT JOIN email_creation_records em ON em.candidate_id=c.id "
           "LEFT JOIN onboarding_state s ON s.candidate_id=c.id WHERE " + " AND ".join(where))
    total = db.execute("SELECT COUNT(*) n " + frm, params).fetchone()["n"]
    rows = db.execute(
        "SELECT c.id, c.candidate_code, c.name, c.doj, s.status onboarding_status, e.employee_code, e.actual_doj, em.status email_status, "
        "em.official_email, (SELECT COUNT(*) FROM asset_request_items a WHERE a.candidate_id=c.id) assets_total, "
        "(SELECT COUNT(*) FROM asset_request_items a WHERE a.candidate_id=c.id AND a.status IN ('provided','not_applicable')) assets_done "
        + frm + " ORDER BY c.doj ASC, c.id ASC LIMIT ? OFFSET ?", params + [per, (page - 1) * per]).fetchall()
    can_edit = can(g.perms, "onboarding", "edit")
    items = []
    for r in rows:
        days = (date.fromisoformat(r["doj"]) - today).days
        ev = ob.evaluate(db, r["id"])
        state = r["onboarding_status"] if sees_bgv or r["onboarding_status"] != "blocked" else "under_process"
        raw = {k: v for k, v in dict(r).items() if k != "onboarding_status"}      # never expose the unmasked column
        items.append(raw | {"days_to_join": days, "can_enter_code": can_edit, "state": state,
                                "state_label": ob.STATE_LABEL.get(state), "pending": ev["pending"],
                                "blocked_reason": ev["blocked_reason"] if sees_bgv else None})
    return jsonify(items=items, total=total, page=page, per_page=per)


# ---------------- email creation queue ----------------
EMAIL_SQL = ("SELECT em.*, c.candidate_code, c.name candidate_name, c.doj, c.status candidate_status, e.employee_code, "
             "au.full_name assignee_name, cu.full_name creator_name FROM email_creation_records em "
             "JOIN candidates c ON c.id=em.candidate_id JOIN employee_records e ON e.id=em.employee_id "
             "LEFT JOIN users au ON au.id=em.assigned_to LEFT JOIN users cu ON cu.id=em.created_by")


def email_filter(user, perms):
    where, params = scope(user, perms, force_all=can(perms, "it_email", "view"))
    where.append("c.status!='dropped'")
    if _own_only(user, perms):
        where.append("em.assigned_to=?"); params.append(user["id"])
    return where, params


def email_json(r, user, perms):
    editable = can(perms, "it_email", "edit") and r["candidate_status"] != "dropped"
    return {"id": r["id"], "candidate_id": r["candidate_id"], "candidate_code": r["candidate_code"],
            "candidate_name": r["candidate_name"], "doj": r["doj"], "employee_code": r["employee_code"],
            "status": r["status"], "status_label": EMAIL_STATUS[r["status"]], "official_email": r["official_email"],
            "assigned_to": r["assigned_to"], "assignee": r["assignee_name"], "created_date": r["created_date"],
            "created_by": r["creator_name"], "remarks": r["remarks"], "updated_at": r["updated_at"],
            "days_to_join": (date.fromisoformat(r["doj"]) - date.today()).days,
            "can_edit": editable, "can_assign": can(perms, "it_email", "assign")}


@bp.get("/api/email-tasks")
@require("it_email", "view")
def list_email_tasks():
    db, user, a = get_db(), current_user(), request.args
    where, params = email_filter(user, g.perms)
    base_where, base_params = list(where), list(params)
    if a.get("status") in EMAIL_STATUS:
        where.append("em.status=?"); params.append(a["status"])
    if a.get("open") == "1":
        where.append("em.status!='created'")
    if a.get("assignee") == "unassigned":
        where.append("em.assigned_to IS NULL")
    elif a.get("assignee", "").isdigit():
        where.append("em.assigned_to=?"); params.append(int(a["assignee"]))
    if a.get("q"):
        like = "%" + a["q"].strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(LOWER(c.name) LIKE ? ESCAPE '\\' OR LOWER(c.candidate_code) LIKE ? ESCAPE '\\' "
                     "OR LOWER(e.employee_code) LIKE ? ESCAPE '\\' OR LOWER(COALESCE(em.official_email,'')) LIKE ? ESCAPE '\\')")
        params += [like] * 4
    page = max(int(a["page"]), 1) if a.get("page", "").isdigit() else 1
    per = min(int(a["per_page"]), 100) if a.get("per_page", "").isdigit() else 15
    frm = ("FROM email_creation_records em JOIN candidates c ON c.id=em.candidate_id "
           "JOIN employee_records e ON e.id=em.employee_id WHERE ")
    total = db.execute("SELECT COUNT(*) n " + frm + " AND ".join(where), params).fetchone()["n"]
    rows = db.execute(f"{EMAIL_SQL} WHERE {' AND '.join(where)} ORDER BY c.doj ASC, em.id ASC LIMIT ? OFFSET ?",
                      params + [per, (page - 1) * per]).fetchall()
    allrows = db.execute("SELECT em.status, em.assigned_to " + frm + " AND ".join(base_where), base_params).fetchall()
    summary = {k: sum(1 for r in allrows if r["status"] == k) for k in EMAIL_STATUS}
    out = {"items": [email_json(r, user, g.perms) for r in rows], "total": total, "page": page, "per_page": per,
           "summary": summary}
    if can(g.perms, "it_email", "assign"):
        out["unassigned"] = sum(1 for r in allrows if r["assigned_to"] is None and r["status"] != "created")
    return jsonify(out)


@bp.get("/api/email-tasks/assignees")
@require("it_email", "assign")
def email_assignees():
    rows = get_db().execute("SELECT u.id, u.full_name FROM users u WHERE u.is_active=1 AND u.role_key IN "
                            "('it_associate','it_admin') ORDER BY u.full_name").fetchall()
    return jsonify(items=[dict(r) for r in rows])


@bp.post("/api/email-tasks/assign")
@require("it_email", "assign")
def assign_email_tasks():
    d, db, user = body(), get_db(), current_user()
    ids, aid = d.get("task_ids"), d.get("assignee_id")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        raise ApiError("Select at least one task.")
    assignee = None
    if aid is not None:
        assignee = db.execute("SELECT * FROM users WHERE id=? AND is_active=1 AND role_key IN ('it_associate','it_admin')",
                              (aid,)).fetchone()
        if not assignee:
            raise ApiError("Choose an active IT user.", 422)
    where, params = email_filter(user, g.perms)
    names, t = [], now()
    for tid in ids:
        r = db.execute(f"{EMAIL_SQL} WHERE em.id=? AND {' AND '.join(where)}", [tid] + params).fetchone()
        if not r:
            raise ApiError("Email task not found.", 404)
        if r["assigned_to"] == aid:
            continue
        db.execute("UPDATE email_creation_records SET assigned_to=?, updated_by=?, updated_at=? WHERE id=?",
                   (aid, user["id"], t, tid))
        log_activity(db, r["candidate_id"], user, "Email Creation " + (f"Assigned to {assignee['full_name']}" if assignee else "Unassigned"),
                     prev=r["assignee_name"], new=assignee["full_name"] if assignee else None, kind="email")
        names.append(r["candidate_name"])
    if assignee and names and assignee["id"] != user["id"]:
        fire(db, "email_assigned", user, "Email creation task assigned", "Candidates: " + ", ".join(names),
             assignee_ids=[assignee["id"]])
    db.commit()
    return jsonify(updated=len(names))


@bp.put("/api/email-tasks/<int:tid>")
@require("it_email", "edit")
def update_email_task(tid):
    d, db, user = body(), get_db(), current_user()
    where, params = email_filter(user, g.perms)
    r = db.execute(f"{EMAIL_SQL} WHERE em.id=? AND {' AND '.join(where)}", [tid] + params).fetchone()
    if not r:
        raise ApiError("Email task not found.", 404)
    if r["candidate_status"] == "dropped":
        raise ApiError("This candidate has dropped.", 409)
    email = r["official_email"]
    if "official_email" in d:
        email = str(d["official_email"] or "").strip().lower() or None
        if email and (len(email) > 254 or not EMAIL_RE.match(email)):
            raise ApiError("Enter a valid email address.", 422, fields={"official_email": "Invalid email."})
        if email and db.execute("SELECT 1 FROM email_creation_records WHERE official_email=? AND id!=?", (email, tid)).fetchone():
            raise ApiError("This email ID is already used by another employee.", 409, fields={"official_email": "Already in use."})
    status = d.get("status")
    if status is None:
        status = "created" if email and email != r["official_email"] and r["status"] != "created" else r["status"]
    if status not in EMAIL_STATUS:
        raise ApiError("Unknown status.", 422, fields={"status": "Unknown status."})
    if status == "created" and not email:
        raise ApiError("Enter the official email ID before marking it Created.", 422, fields={"official_email": "Required."})
    if r["status"] == "created" and not email:
        raise ApiError("A created email ID cannot be cleared. Edit it instead.", 422, fields={"official_email": "Required."})
    if status != "created" and r["status"] == "created":
        raise ApiError("A created email stays Created. Edit the ID if it changed.", 409)
    remarks = str(d["remarks"]).strip()[:1000] if d.get("remarks") is not None else r["remarks"]
    t = now()
    created_date, created_by = r["created_date"], r["created_by"]
    if status == "created" and r["status"] != "created":
        created_date, created_by = date.today().isoformat(), user["id"]
    db.execute("UPDATE email_creation_records SET status=?, official_email=?, created_date=?, created_by=?, remarks=?, "
               "updated_by=?, updated_at=? WHERE id=?", (status, email, created_date, created_by, remarks, user["id"], t, tid))
    changed = []
    if status != r["status"]:
        log_activity(db, r["candidate_id"], user, f"Email Creation Status Updated to {EMAIL_STATUS[status]}",
                     prev_status=r["status"], new_status=status, remarks=remarks, kind="email")
        changed.append("status")
    if email != r["official_email"]:
        first = not r["official_email"]
        log_activity(db, r["candidate_id"], user, "Official Email ID " + ("Created" if first else "Modified"),
                     prev=r["official_email"], new=email, kind="email")
        changed.append("email")
        owner = db.execute("SELECT created_by FROM candidates WHERE id=?", (r["candidate_id"],)).fetchone()["created_by"]
        fire(db, "email_created" if first else "email_modified", user, "Official email " + ("created" if first else "modified"),
             f"{r['candidate_name']} ({r['employee_code']}): {email}", r["candidate_id"], owner_ids=[owner])
    ob.recompute(db, r["candidate_id"], user)
    db.commit()
    return jsonify(ok=True, changed=changed)


# ---------------- dashboard cards ----------------
@bp.get("/api/dashboard/employee")
@require_login
def dashboard_employee():
    db, user, perms = get_db(), current_user(), g.perms
    cards = []
    if can(perms, "onboarding", "view"):
        ob.ensure_states(db, user)
        w2, p2 = scope(user, perms)
        counts = {r["status"]: r["n"] for r in db.execute(
            "SELECT s.status, COUNT(*) n FROM onboarding_state s JOIN candidates c ON c.id=s.candidate_id WHERE "
            + " AND ".join(w2) + " AND c.status='approved' GROUP BY s.status", p2)}
        sees = is_super(user) or can(perms, "bgv", "view")
        up = counts.get("under_process", 0) + (0 if sees else counts.get("blocked", 0))
        cards.append({"key": "under_process", "label": "Under Process", "count": up, "target": "onboarding", "filter": {"state": "under_process"}})
        cards.append({"key": "complete", "label": "Complete Onboarding", "count": counts.get("complete", 0), "target": "onboarding", "filter": {"state": "complete"}})
        for akey, alabel in (("induction", "Induction Pending"), ("hr_one", "HR One Pending")):
            n = db.execute("SELECT COUNT(*) n FROM candidate_onboarding_tasks t JOIN onboarding_activities x ON x.id=t.activity_id "
                           "JOIN candidates c ON c.id=t.candidate_id WHERE " + " AND ".join(w2) + " AND c.status='approved' "
                           "AND x.key=? AND x.is_active=1 AND t.status='pending'", p2 + [akey]).fetchone()["n"]
            cards.append({"key": akey + "_pending", "label": alabel, "count": n, "target": "onboarding", "filter": {"pending": akey}})
        if sees:
            cards.append({"key": "blocked", "label": "Blocked (BGV Negative)", "count": counts.get("blocked", 0), "target": "onboarding", "filter": {"state": "blocked"}})
        where, params = scope(user, perms)
        n = db.execute("SELECT COUNT(*) n FROM candidates c WHERE " + " AND ".join(where) + " AND c.status='approved' AND NOT EXISTS "
                       "(SELECT 1 FROM employee_records e WHERE e.candidate_id=c.id AND e.is_active=1)", params).fetchone()["n"]
        cards.append({"key": "code_pending", "label": "Employee Code Pending", "count": n, "target": "onboarding", "filter": {"code": "pending"}})
        m = db.execute("SELECT COUNT(*) n FROM candidates c WHERE " + " AND ".join(where) + " AND c.status='approved' AND EXISTS "
                       "(SELECT 1 FROM employee_records e WHERE e.candidate_id=c.id AND e.is_active=1)", params).fetchone()["n"]
        cards.append({"key": "code_done", "label": "Employee Code Updated", "count": m, "target": "onboarding", "filter": {"code": "entered"}})
    if can(perms, "it_email", "view"):
        where, params = email_filter(user, perms)
        rows = db.execute("SELECT em.status FROM email_creation_records em JOIN candidates c ON c.id=em.candidate_id "
                          "JOIN employee_records e ON e.id=em.employee_id WHERE " + " AND ".join(where), params).fetchall()
        cards.append({"key": "email_pending", "label": "Email Creation Pending",
                      "count": sum(1 for r in rows if r["status"] != "created"), "target": "it_email", "filter": {"open": "1"}})
        cards.append({"key": "email_created", "label": "Email Created",
                      "count": sum(1 for r in rows if r["status"] == "created"), "target": "it_email", "filter": {"status": "created"}})
    if can(perms, "bgv", "view"):
        st = "COALESCE((SELECT b.status FROM bgv_records b WHERE b.candidate_id=c.id ORDER BY b.id DESC LIMIT 1),'pending')"
        rows = db.execute(f"SELECT {st} AS s FROM candidates c WHERE c.archived=0 AND c.status='approved' AND EXISTS "
                          "(SELECT 1 FROM candidate_field_values v WHERE v.candidate_id=c.id AND v.field_key='bgv_required' AND v.value=?)",
                          [json.dumps("Yes")]).fetchall()
        for key, label in (("pending", "BGV Pending"), ("negative", "BGV Negative")):
            cards.append({"key": "bgv_" + key, "label": label, "count": sum(1 for r in rows if r["s"] == key),
                          "target": "bgv", "filter": {"status": key}})
    return jsonify(cards=cards)
