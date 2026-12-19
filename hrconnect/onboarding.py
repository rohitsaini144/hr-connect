"""Onboarding engine: one place that decides Under process / Complete / Blocked.

Rules (from the brief):
  * Every mandatory activity must be completed (or Not Applicable).
  * BGV Pending or Positive never blocks completion. BGV Negative blocks it. BGV Not Required -> Not Applicable.
  * A completed employee who later gets a Negative BGV becomes Blocked; the earlier completion stays in history.
  * Dropped candidates are out of every active queue; their data stays.
Status of automatic activities is read live from the real records, so it can never drift from the truth.
"""
import json

from .db import now
from .notifications import fire
from .security import log_activity, is_downstream, is_super

STATE_LABEL = {"under_process": "Under Process", "complete": "Complete Onboarding", "blocked": "Blocked", "dropped": "Dropped"}
TASK_LABEL = {"pending": "Pending", "completed": "Completed", "not_applicable": "Not Applicable", "blocked": "Blocked"}
BGV_LABEL = {"pending": "Pending", "positive": "Positive", "negative": "Negative"}


def bgv_required(db, cid):
    r = db.execute("SELECT value FROM candidate_field_values WHERE candidate_id=? AND field_key='bgv_required'", (cid,)).fetchone()
    return bool(r) and json.loads(r["value"]) == "Yes"


def latest_bgv(db, cid):
    return db.execute("SELECT b.*, u.full_name by_name FROM bgv_records b JOIN users u ON u.id=b.updated_by "
                      "WHERE b.candidate_id=? ORDER BY b.id DESC LIMIT 1", (cid,)).fetchone()


def ensure_tasks(db, cid):
    t = now()
    have = {r["activity_id"] for r in db.execute("SELECT activity_id FROM candidate_onboarding_tasks WHERE candidate_id=?", (cid,))}
    for a in db.execute("SELECT id FROM onboarding_activities WHERE is_active=1"):
        if a["id"] not in have:
            db.execute("INSERT INTO candidate_onboarding_tasks(candidate_id,activity_id,created_at,updated_at) VALUES(?,?,?,?)",
                       (cid, a["id"], t, t))


def evaluate(db, cid):
    """Return {status, tasks, pending, blocked_reason} for an approved candidate (or dropped)."""
    c = db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
    if c["status"] == "dropped":
        return {"status": "dropped", "tasks": [], "pending": [], "blocked_reason": None}
    ensure_tasks(db, cid)
    items = db.execute("SELECT status FROM asset_request_items WHERE candidate_id=?", (cid,)).fetchall()
    emp = db.execute("SELECT 1 FROM employee_records WHERE candidate_id=? AND is_active=1", (cid,)).fetchone()
    em = db.execute("SELECT status FROM email_creation_records WHERE candidate_id=?", (cid,)).fetchone()
    req, bgv = bgv_required(db, cid), latest_bgv(db, cid)
    rows = db.execute(
        "SELECT t.*, a.key, a.name, a.responsible_roles, a.source, a.is_mandatory, a.sort_order, u.full_name by_name "
        "FROM candidate_onboarding_tasks t JOIN onboarding_activities a ON a.id=t.activity_id "
        "LEFT JOIN users u ON u.id=t.completed_by WHERE t.candidate_id=? AND a.is_active=1 ORDER BY a.sort_order, a.id", (cid,)).fetchall()
    tasks, pending, blocked_reason = [], [], None
    for r in rows:
        src, auto, note = r["source"], True, None
        done_at, done_by, remarks = r["completed_at"], r["by_name"], r["remarks"]
        if src == "approval":
            st = "completed" if c["status"] == "approved" else "pending"
        elif src == "assets":
            if items:
                n_ok = sum(1 for i in items if i["status"] in ("provided", "not_applicable"))
                st, note = ("completed" if n_ok == len(items) else "pending"), f"{n_ok}/{len(items)} assets ready"
            else:
                auto = False
                st = "not_applicable" if r["status"] == "not_applicable" else "pending"
                note = None if st == "not_applicable" else "No asset request raised yet"
        elif src == "employee_code":
            st = "completed" if emp else "pending"
        elif src == "email":
            st = "completed" if em and em["status"] == "created" else "pending"
        elif src == "bgv":
            if not req:
                st, note = "not_applicable", "BGV not required"
            elif not bgv:
                st, note = "pending", "BGV pending"
            else:
                st = {"positive": "completed", "pending": "pending", "negative": "blocked"}[bgv["status"]]
                note, done_at, done_by, remarks = f"BGV {BGV_LABEL[bgv['status']]}", bgv["created_at"], bgv["by_name"], bgv["remarks"]
            if st == "blocked":
                blocked_reason = bgv["remarks"] or "BGV result is Negative"
        else:
            auto, st = False, r["status"]
        mandatory = bool(r["is_mandatory"])
        if mandatory and st == "pending" and src != "bgv":
            pending.append(r["name"])
        tasks.append({"activity_id": r["activity_id"], "key": r["key"], "name": r["name"], "source": src, "auto": auto,
                      "mandatory": mandatory, "status": st, "status_label": TASK_LABEL[st], "note": note,
                      "responsible_roles": json.loads(r["responsible_roles"]), "completed_at": done_at,
                      "completed_by": done_by, "remarks": remarks})
    status = "blocked" if blocked_reason is not None else ("complete" if not pending else "under_process")
    return {"status": status, "tasks": tasks, "pending": pending, "blocked_reason": blocked_reason}


def recompute(db, cid, user, reason=None, silent=False):
    """Re-evaluate and persist the onboarding state. Records history, activity and notifications on a change."""
    c = db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
    if c["status"] not in ("approved", "dropped"):
        return None
    ev = evaluate(db, cid)
    st = ev["status"]
    cur = db.execute("SELECT * FROM onboarding_state WHERE candidate_id=?", (cid,)).fetchone()
    t = now()
    if cur and cur["status"] == st:
        return ev
    prev = cur["status"] if cur else None
    done = t if st == "complete" else (cur["completed_at"] if cur else None)
    if cur:
        db.execute("UPDATE onboarding_state SET status=?, completed_at=?, updated_at=? WHERE candidate_id=?", (st, done, t, cid))
    else:
        db.execute("INSERT INTO onboarding_state(candidate_id,status,completed_at,updated_at) VALUES(?,?,?,?)", (cid, st, done, t))
    why = reason or ("BGV Negative" if st == "blocked" else None)
    db.execute("INSERT INTO onboarding_status_history(candidate_id,status,previous_status,reason,created_at) VALUES(?,?,?,?,?)",
               (cid, st, prev, why, t))
    if silent or st == "dropped":
        return ev
    if st in ("complete", "blocked") or (prev in ("complete", "blocked")):
        log_activity(db, cid, user, {"complete": "Onboarding Completed", "blocked": "Onboarding Blocked",
                                     "under_process": "Onboarding Reopened"}[st], prev_status=prev, new_status=st,
                     remarks=why if st == "blocked" else None, kind="onboarding")
    if st == "complete":
        fire(db, "onboarding_complete", user, "Onboarding completed",
             f"{c['name']} ({c['candidate_code']}) has completed onboarding.", cid, owner_ids=[c["created_by"]])
    elif st == "blocked":
        fire(db, "onboarding_blocked", user, "Onboarding blocked",
             f"{c['name']} ({c['candidate_code']}): onboarding is blocked. {why or ''}", cid, owner_ids=[c["created_by"]])
    return ev


def ensure_states(db, user):
    """Create the state row for approved candidates that do not have one yet (silent)."""
    for r in db.execute("SELECT c.id FROM candidates c WHERE c.status='approved' AND NOT EXISTS "
                        "(SELECT 1 FROM onboarding_state s WHERE s.candidate_id=c.id)").fetchall():
        recompute(db, r["id"], user, silent=True)


def visible_state(user, state):
    """IT roles must not learn a BGV result: a Blocked candidate looks Under Process to them."""
    if state == "blocked" and is_downstream(user) and not is_super(user):
        return "under_process"
    return state
