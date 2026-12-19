"""Phase 5: onboarding checklist, configurable activities, BGV, dropped candidates."""
import json
import re
from datetime import date, datetime

from flask import Blueprint, request, g, jsonify

from .db import get_db, now
from . import onboarding as ob
from .notifications import fire
from .security import (ApiError, can, current_user, is_downstream, is_super, log_activity, notify, require,
                       require_login, require_super, users_with_role)
from .api_candidates import body, get_candidate, scope

bp = Blueprint("onboarding", __name__)
DEFAULT_REASONS = ["Other"]


def show_bgv(user, perms):
    return is_super(user) or can(perms, "bgv", "view")


def masked_state(user, perms, state):
    return "under_process" if state == "blocked" and not show_bgv(user, perms) else state


def _load(db, user, perms, cid):
    return get_candidate(db, user, perms, cid, force_all=can(perms, "candidates", "view_all"))


def _hr_ids(db, c, user):
    return [i for i in users_with_role(db, "hr_head", "hr_admin") + [c["created_by"]] if i != user["id"]]


# ---------------- activities (Super Admin configures) ----------------
def _act_json(r):
    return {"id": r["id"], "key": r["key"], "name": r["name"], "responsible_roles": json.loads(r["responsible_roles"]),
            "source": r["source"], "is_mandatory": bool(r["is_mandatory"]), "is_active": bool(r["is_active"])}


@bp.get("/api/onboarding-activities")
@require_login
def list_activities():
    if not (is_super(current_user()) or can(g.perms, "onboarding", "view")):
        raise ApiError("You do not have permission for this action.", 403)
    rows = get_db().execute("SELECT * FROM onboarding_activities ORDER BY sort_order, id").fetchall()
    return jsonify(items=[_act_json(r) for r in rows])


def _roles_ok(db, roles):
    valid = {r["key"] for r in db.execute("SELECT key FROM roles")}
    if not isinstance(roles, list) or not roles or any(r not in valid for r in roles):
        raise ApiError("Choose at least one responsible role.", 422)
    return roles


def _recompute_all(db, user):
    for r in db.execute("SELECT id FROM candidates WHERE status='approved'").fetchall():
        ob.recompute(db, r["id"], user, reason="Activity configuration changed", silent=True)


@bp.post("/api/onboarding-activities")
@require_super
def add_activity():
    d, db, user = body(), get_db(), current_user()
    name = str(d.get("name", "")).strip()
    if not 2 <= len(name) <= 80:
        raise ApiError("Name must be 2 to 80 characters.", 422)
    roles = _roles_ok(db, d.get("responsible_roles"))
    key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if db.execute("SELECT 1 FROM onboarding_activities WHERE key=? OR LOWER(name)=LOWER(?)", (key, name)).fetchone():
        raise ApiError("That activity already exists.", 409)
    order = db.execute("SELECT COALESCE(MAX(sort_order),0)+1 n FROM onboarding_activities").fetchone()["n"]
    aid = db.insert("INSERT INTO onboarding_activities(key,name,responsible_roles,source,is_mandatory,sort_order,created_at) "
                    "VALUES(?,?,?,?,?,?,?)", (key, name, json.dumps(roles), "manual", 0 if d.get("is_mandatory") is False else 1, order, now()))
    _recompute_all(db, user)
    db.commit()
    return jsonify(id=aid), 201


@bp.put("/api/onboarding-activities/<int:aid>")
@require_super
def edit_activity(aid):
    d, db, user = body(), get_db(), current_user()
    r = db.execute("SELECT * FROM onboarding_activities WHERE id=?", (aid,)).fetchone()
    if not r:
        raise ApiError("Not found.", 404)
    name = str(d.get("name", r["name"])).strip()
    if not 2 <= len(name) <= 80:
        raise ApiError("Name must be 2 to 80 characters.", 422)
    roles = _roles_ok(db, d.get("responsible_roles", json.loads(r["responsible_roles"])))
    db.execute("UPDATE onboarding_activities SET name=?, responsible_roles=?, is_mandatory=?, is_active=? WHERE id=?",
               (name, json.dumps(roles), 1 if d.get("is_mandatory", r["is_mandatory"]) else 0,
                1 if d.get("is_active", r["is_active"]) else 0, aid))
    _recompute_all(db, user)
    db.commit()
    return jsonify(ok=True)


# ---------------- checklist ----------------
@bp.get("/api/candidates/<int:cid>/onboarding")
@require("onboarding", "view")
def checklist(cid):
    db, user, perms = get_db(), current_user(), g.perms
    c = _load(db, user, perms, cid)
    if c["status"] not in ("approved", "dropped"):
        return jsonify(applicable=False, status=None, tasks=[], pending=[])
    ev = ob.recompute(db, cid, user, silent=True)
    db.commit()
    sb = show_bgv(user, perms)
    n_items = db.execute("SELECT COUNT(*) n FROM asset_request_items WHERE candidate_id=?", (cid,)).fetchone()["n"]
    tasks = []
    for t in ev["tasks"]:
        if t["source"] == "bgv" and not sb:
            continue
        roles = set(t["responsible_roles"])
        mine = is_super(user) or user["role_key"] in roles
        manual_ok = t["source"] == "manual" and mine
        asset_ok = t["source"] == "assets" and n_items == 0 and (mine or user["role_key"] == "hr_admin")
        tasks.append(dict(t, can_update=bool(c["status"] == "approved" and (manual_ok or asset_ok)),
                          can_update_bgv=bool(t["source"] == "bgv" and can(perms, "bgv", "edit") and c["status"] == "approved"
                                              and t["status"] != "not_applicable")))
    return jsonify(applicable=True, status=masked_state(user, perms, ev["status"]), status_label=ob.STATE_LABEL[masked_state(user, perms, ev["status"])],
                   tasks=tasks, pending=ev["pending"], blocked_reason=ev["blocked_reason"] if sb else None,
                   bgv_required=ob.bgv_required(db, cid) if sb else None)


@bp.put("/api/candidates/<int:cid>/onboarding/<int:aid>")
@require("onboarding", "view")
def update_task(cid, aid):
    d, db, user, perms = body(), get_db(), current_user(), g.perms
    c = _load(db, user, perms, cid)
    if c["status"] != "approved":
        raise ApiError("Onboarding applies to approved candidates who have not dropped.", 409)
    a = db.execute("SELECT * FROM onboarding_activities WHERE id=? AND is_active=1", (aid,)).fetchone()
    if not a:
        raise ApiError("Activity not found.", 404)
    ob.ensure_tasks(db, cid)
    n_items = db.execute("SELECT COUNT(*) n FROM asset_request_items WHERE candidate_id=?", (cid,)).fetchone()["n"]
    roles = set(json.loads(a["responsible_roles"]))
    mine = is_super(user) or user["role_key"] in roles
    if a["source"] == "bgv":
        raise ApiError("BGV is updated from the BGV screen.", 409)
    if a["source"] == "assets":
        if n_items or not (mine or user["role_key"] == "hr_admin"):
            raise ApiError("Asset allocation follows the asset requests. Update the assets instead.", 409)
    elif a["source"] != "manual":
        raise ApiError("This activity is tracked automatically from the work itself.", 409)
    elif not mine:
        raise ApiError("This activity is the responsibility of another team.", 403)
    status = d.get("status")
    allowed = ("completed", "pending", "not_applicable") if a["source"] == "manual" else ("pending", "not_applicable")
    if status not in allowed:
        raise ApiError("Choose a valid status.", 422, fields={"status": "Invalid status."})
    remarks = str(d.get("remarks") or "").strip()[:500] or None
    t = now()
    old = db.execute("SELECT * FROM candidate_onboarding_tasks WHERE candidate_id=? AND activity_id=?", (cid, aid)).fetchone()
    if old["status"] == status and (old["remarks"] or None) == remarks:
        raise ApiError("Nothing changed.", 409)
    done = status in ("completed", "not_applicable")
    db.execute("UPDATE candidate_onboarding_tasks SET status=?, remarks=?, completed_by=?, completed_at=?, updated_by=?, updated_at=? "
               "WHERE candidate_id=? AND activity_id=?", (status, remarks, user["id"] if done else None, t if done else None,
                                                          user["id"], t, cid, aid))
    log_activity(db, cid, user, f"{a['name']} Marked {ob.TASK_LABEL[status]}", prev_status=old["status"], new_status=status,
                 remarks=remarks, kind="onboarding")
    fire(db, "onboarding_activity_updated", user, "Onboarding activity updated",
         f"{a['name']} for {c['name']}: {ob.TASK_LABEL[status]} (by {user['full_name']}).", cid, owner_ids=[c["created_by"]])
    ob.recompute(db, cid, user)
    db.commit()
    return jsonify(ok=True)


# ---------------- BGV ----------------
@bp.post("/api/candidates/<int:cid>/bgv")
@require("bgv", "edit")
def set_bgv(cid):
    d, db, user, perms = body(), get_db(), current_user(), g.perms
    c = get_candidate(db, user, perms, cid, force_all=True)
    if c["status"] != "approved":
        raise ApiError("BGV can be updated only for approved candidates who have not dropped.", 409)
    if not ob.bgv_required(db, cid):
        raise ApiError("BGV is not required for this candidate.", 409)
    status = d.get("status")
    if status not in ob.BGV_LABEL:
        raise ApiError("Choose Pending, Positive or Negative.", 422, fields={"status": "Invalid status."})
    remarks = str(d.get("remarks") or "").strip()[:1000] or None
    if status == "negative" and not remarks:
        raise ApiError("Remarks are required for a Negative result.", 422, fields={"remarks": "Required."})
    prev = ob.latest_bgv(db, cid)
    if prev and prev["status"] == status and (prev["remarks"] or None) == remarks:
        raise ApiError("Nothing changed.", 409)
    received = date.today().isoformat() if status in ("positive", "negative") else None   # captured automatically
    db.execute("INSERT INTO bgv_records(candidate_id,status,remarks,received_date,updated_by,created_at) VALUES(?,?,?,?,?,?)",
               (cid, status, remarks, received, user["id"], now()))
    log_activity(db, cid, user, f"BGV Status Updated to {ob.BGV_LABEL[status]}", prev_status=prev["status"] if prev else None,
                 new_status=status, remarks=remarks, kind="bgv")
    fire(db, "bgv_changed", user, "BGV status changed",
         f"{c['name']} ({c['candidate_code']}): BGV {ob.BGV_LABEL[status]}." + (f" {remarks}" if remarks else ""), cid,
         owner_ids=[c["created_by"]])
    ob.recompute(db, cid, user)
    db.commit()
    return jsonify(ok=True)


@bp.get("/api/candidates/<int:cid>/bgv")
@require("bgv", "view")
def bgv_history(cid):
    db, user = get_db(), current_user()
    get_candidate(db, user, g.perms, cid, force_all=True)
    rows = db.execute("SELECT b.*, u.full_name by_name FROM bgv_records b JOIN users u ON u.id=b.updated_by "
                      "WHERE b.candidate_id=? ORDER BY b.id", (cid,)).fetchall()
    return jsonify(required=ob.bgv_required(db, cid),
                   items=[{"status": r["status"], "status_label": ob.BGV_LABEL[r["status"]], "remarks": r["remarks"],
                           "received_date": r["received_date"], "updated_by": r["by_name"], "at": r["created_at"]} for r in rows])


@bp.get("/api/bgv")
@require("bgv", "view")
def bgv_list():
    db, a = get_db(), request.args
    st = "COALESCE((SELECT b.status FROM bgv_records b WHERE b.candidate_id=c.id ORDER BY b.id DESC LIMIT 1),'pending')"
    where = ["c.archived=0", "c.status='approved'",
             "EXISTS (SELECT 1 FROM candidate_field_values v WHERE v.candidate_id=c.id AND v.field_key='bgv_required' AND v.value=?)"]
    params = [json.dumps("Yes")]
    if a.get("status") in ob.BGV_LABEL:
        where.append(f"{st}=?"); params.append(a["status"])
    if a.get("q"):
        like = "%" + a["q"].strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(LOWER(c.name) LIKE ? ESCAPE '\\' OR LOWER(c.candidate_code) LIKE ? ESCAPE '\\')")
        params += [like] * 2
    page = max(int(a["page"]), 1) if a.get("page", "").isdigit() else 1
    per = min(int(a["per_page"]), 100) if a.get("per_page", "").isdigit() else 15
    w = " AND ".join(where)
    total = db.execute(f"SELECT COUNT(*) n FROM candidates c WHERE {w}", params).fetchone()["n"]
    rows = db.execute(f"SELECT c.id, c.candidate_code, c.name, c.doj, {st} AS bgv_status FROM candidates c WHERE {w} "
                      f"ORDER BY c.doj ASC, c.id ASC LIMIT ? OFFSET ?", params + [per, (page - 1) * per]).fetchall()
    items = []
    for r in rows:
        last = ob.latest_bgv(db, r["id"])
        items.append({"id": r["id"], "code": r["candidate_code"], "name": r["name"], "doj": r["doj"], "status": r["bgv_status"],
                      "status_label": ob.BGV_LABEL[r["bgv_status"]], "remarks": last["remarks"] if last else None,
                      "received_date": last["received_date"] if last else None, "updated_by": last["by_name"] if last else None,
                      "can_edit": can(g.perms, "bgv", "edit")})
    allrows = db.execute(f"SELECT {st} AS s FROM candidates c WHERE " + " AND ".join(where[:3]), [params[0]]).fetchall()
    return jsonify(items=items, total=total, page=page, per_page=per,
                   summary={k: sum(1 for x in allrows if x["s"] == k) for k in ob.BGV_LABEL})


# ---------------- dropped candidates ----------------
def drop_reasons(db):
    r = db.execute("SELECT value FROM system_configurations WHERE key='drop_reasons'").fetchone()
    return json.loads(r["value"]) if r else DEFAULT_REASONS


@bp.get("/api/drop-reasons")
@require_login
def reasons():
    return jsonify(items=drop_reasons(get_db()))


@bp.post("/api/candidates/<int:cid>/drop")
@require("candidates", "delete")
def drop(cid):
    d, db, user, perms = body(), get_db(), current_user(), g.perms
    c = _load(db, user, perms, cid)
    if c["status"] == "dropped":
        raise ApiError("This candidate is already marked as dropped.", 409)
    reason = str(d.get("reason", "")).strip()
    if reason not in drop_reasons(db):
        raise ApiError("Choose a drop reason from the list.", 422, fields={"reason": "Choose a reason."})
    remarks = str(d.get("remarks", "")).strip()
    if len(remarks) < 3:
        raise ApiError("Remarks are required.", 422, fields={"remarks": "Required."})
    try:
        when = datetime.strptime(d["drop_date"], "%Y-%m-%d").date() if d.get("drop_date") else date.today()
    except ValueError:
        raise ApiError("Use a valid drop date.", 422, fields={"drop_date": "Invalid date."})
    if when > date.today():
        raise ApiError("The drop date cannot be in the future.", 422, fields={"drop_date": "Not in the future."})
    t = now()
    db.execute("INSERT INTO drop_records(candidate_id,drop_date,reason,remarks,previous_status,updated_by,created_at) VALUES(?,?,?,?,?,?,?)",
               (cid, when.isoformat(), reason, remarks[:1000], c["status"], user["id"], t))
    db.execute("UPDATE candidates SET status='dropped', updated_at=? WHERE id=?", (t, cid))
    log_activity(db, cid, user, "Candidate Marked as Dropped", prev_status=c["status"], new_status="dropped",
                 remarks=f"{reason}. {remarks[:500]}")
    who = [r["assigned_to"] for r in db.execute(
        "SELECT assigned_to FROM asset_request_items WHERE candidate_id=? AND assigned_to IS NOT NULL", (cid,))]
    who += [r["assigned_to"] for r in db.execute(
        "SELECT assigned_to FROM email_creation_records WHERE candidate_id=? AND assigned_to IS NOT NULL", (cid,))]
    fire(db, "candidate_dropped", user, "Candidate dropped",
         f"{c['name']} ({c['candidate_code']}) was marked as dropped. All pending work for this candidate is closed.", cid,
         owner_ids=[c["created_by"]], assignee_ids=who)
    ob.recompute(db, cid, user, reason="Candidate dropped", silent=True)
    db.commit()
    return jsonify(status="dropped")
