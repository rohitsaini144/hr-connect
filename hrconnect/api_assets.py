"""Phase 3: asset categories, asset requests, individual asset tracking, IT task assignment.
Dates are never typed: arranged / provided dates are the day the status was set (for reporting)."""
import re
from datetime import date

from flask import Blueprint, request, g, jsonify

from .db import get_db, now
from . import onboarding as ob
from .notifications import fire
from .security import (ApiError, can, current_user, is_downstream, is_super, log_activity, notify, require,
                       require_super, users_with_role)
from .api_candidates import body, get_candidate, scope

bp = Blueprint("assets", __name__)
STATUSES = ["requested", "arranged", "provided", "pending", "not_available", "not_applicable"]
LABEL = {"requested": "Requested", "arranged": "Arranged", "provided": "Provided", "pending": "Pending",
         "not_available": "Not Available", "not_applicable": "Not Applicable"}
DONE = ("provided", "not_applicable")

DEFAULT_CATEGORIES = [("sim", "SIM", 1), ("laptop", "Laptop", 1), ("desktop_pc", "Desktop/PC", 1),
                      ("headphone", "Headphone", 0), ("mouse", "Mouse", 0), ("flowace", "Flowace", 0),
                      ("geotagging", "Geotagging", 0), ("mobile", "Mobile", 1), ("talentrecruit", "TalentRecruit", 0),
                      ("viop_us_staffing", "VIOP - US Staffing", 0), ("ciepal_us_staffing", "Ciepal - US Staffing", 0)]


def seed_categories(db):
    if db.execute("SELECT 1 FROM asset_categories LIMIT 1").fetchone():
        return
    for i, (k, n, s) in enumerate(DEFAULT_CATEGORIES):
        db.execute("INSERT INTO asset_categories(key,name,needs_serial,sort_order,created_at) VALUES(?,?,?,?,?)",
                   (k, n, s, i, now()))


def _restricted_to_own(user, perms):
    """IT Associates see only items assigned to them; Admins and HR see all items of candidates they can access."""
    return is_downstream(user) and not can(perms, "assets", "assign") and not is_super(user)


def item_filter(user, perms, active_only=False):
    where, params = scope(user, perms)
    if active_only:
        where.append("c.status!='dropped'")          # dropped candidates leave every working queue
    if _restricted_to_own(user, perms):
        where.append("i.assigned_to=?")
        params.append(user["id"])
    return where, params


ITEM_SQL = ("SELECT i.*, c.candidate_code, c.name AS candidate_name, c.doj, c.status AS candidate_status, "
            "r.request_code, r.notes AS request_notes, cat.needs_serial, "
            "au.full_name AS assignee_name, pu.full_name AS provided_by_name, ru.full_name AS requested_by_name "
            "FROM asset_request_items i JOIN candidates c ON c.id=i.candidate_id "
            "JOIN asset_requests r ON r.id=i.request_id JOIN asset_categories cat ON cat.id=i.category_id "
            "JOIN users ru ON ru.id=r.requested_by LEFT JOIN users au ON au.id=i.assigned_to "
            "LEFT JOIN users pu ON pu.id=i.provided_by")


def item_json(r, user, perms):
    editable = can(perms, "assets", "edit") and (not _restricted_to_own(user, perms) or r["assigned_to"] == user["id"])
    return {"id": r["id"], "request_code": r["request_code"], "candidate_id": r["candidate_id"],
            "candidate_code": r["candidate_code"], "candidate_name": r["candidate_name"], "doj": r["doj"],
            "asset_name": r["asset_name"], "status": r["status"], "status_label": LABEL[r["status"]],
            "serial_number": r["serial_number"], "arranged_date": r["arranged_date"],
            "provided_date": r["provided_date"], "provided_by": r["provided_by_name"],
            "assigned_to": r["assigned_to"], "assignee": r["assignee_name"], "remarks": r["remarks"],
            "needs_serial": bool(r["needs_serial"]), "requested_by": r["requested_by_name"],
            "requested_at": r["created_at"], "updated_at": r["updated_at"], "notes": r["request_notes"],
            "can_edit": editable and r["candidate_status"] != "dropped", "can_assign": can(perms, "assets", "assign")}


def summarize(rows):
    s = {k: 0 for k in STATUSES}
    for r in rows:
        s[r["status"]] += 1
    return s


# ---------------- categories ----------------
@bp.get("/api/asset-categories")
@require("assets", "view")
def categories():
    user = current_user()
    q = "SELECT * FROM asset_categories" + ("" if is_super(user) else " WHERE is_active=1") + " ORDER BY sort_order, id"
    return jsonify(items=[{"id": r["id"], "key": r["key"], "name": r["name"], "needs_serial": bool(r["needs_serial"]),
                           "is_active": bool(r["is_active"])} for r in get_db().execute(q)])


@bp.post("/api/asset-categories")
@require_super
def add_category():
    d, db = body(), get_db()
    name = str(d.get("name", "")).strip()
    if not 2 <= len(name) <= 60:
        raise ApiError("Name must be 2 to 60 characters.")
    key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if db.execute("SELECT 1 FROM asset_categories WHERE key=? OR LOWER(name)=LOWER(?)", (key, name)).fetchone():
        raise ApiError("That asset already exists.", 409)
    order = db.execute("SELECT COALESCE(MAX(sort_order),0)+1 n FROM asset_categories").fetchone()["n"]
    cid = db.insert("INSERT INTO asset_categories(key,name,needs_serial,sort_order,created_at) VALUES(?,?,?,?,?)",
                    (key, name, 1 if d.get("needs_serial") else 0, order, now()))
    db.commit()
    return jsonify(id=cid), 201


@bp.put("/api/asset-categories/<int:cid>")
@require_super
def edit_category(cid):
    d, db = body(), get_db()
    r = db.execute("SELECT * FROM asset_categories WHERE id=?", (cid,)).fetchone()
    if not r:
        raise ApiError("Not found.", 404)
    name = str(d.get("name", r["name"])).strip()
    if not 2 <= len(name) <= 60:
        raise ApiError("Name must be 2 to 60 characters.")
    db.execute("UPDATE asset_categories SET name=?, needs_serial=?, is_active=? WHERE id=?",
               (name, 1 if d.get("needs_serial", r["needs_serial"]) else 0,
                1 if d.get("is_active", r["is_active"]) else 0, cid))
    db.commit()
    return jsonify(ok=True)


# ---------------- raise request ----------------
@bp.post("/api/candidates/<int:cid>/asset-requests")
@require("assets", "create")
def raise_request(cid):
    d, db, user = body(), get_db(), current_user()
    c = get_candidate(db, user, g.perms, cid)
    if c["status"] != "approved":
        raise ApiError("Asset requests can be raised only after HR Head approval.", 409)
    wanted = [i.get("category_id") for i in d.get("items", []) if isinstance(i, dict) and i.get("required")]
    if not wanted or any(not isinstance(w, int) for w in wanted):
        raise ApiError("Select at least one asset (Yes).")
    wanted = list(dict.fromkeys(wanted))
    cats = {r["id"]: r for r in db.execute("SELECT * FROM asset_categories WHERE is_active=1")}
    if any(w not in cats for w in wanted):
        raise ApiError("Unknown or inactive asset.")
    have = {r["category_id"] for r in db.execute("SELECT category_id FROM asset_request_items WHERE candidate_id=?", (cid,))}
    dup = [cats[w]["name"] for w in wanted if w in have]
    if dup:
        raise ApiError("Already requested: " + ", ".join(dup), 409)
    t = now()
    rid = db.insert("INSERT INTO asset_requests(request_code,candidate_id,requested_by,notes,created_at) VALUES(?,?,?,?,?)",
                    ("TMP-" + t + str(cid), cid, user["id"], str(d.get("notes") or "").strip()[:500] or None, t))
    code = f"ASR-{t[:4]}-{rid:05d}"
    db.execute("UPDATE asset_requests SET request_code=? WHERE id=?", (code, rid))
    for w in wanted:
        db.execute("INSERT INTO asset_request_items(request_id,candidate_id,category_id,asset_name,created_at,updated_at) "
                   "VALUES(?,?,?,?,?,?)", (rid, cid, w, cats[w]["name"], t, t))
    log_activity(db, cid, user, f"Asset Request Raised ({len(wanted)} assets)", kind="asset",
                 new=[cats[w]["name"] for w in wanted])
    fire(db, "asset_requested", user, "New asset request",
         f"{code}: {len(wanted)} asset(s) for {c['name']} ({c['candidate_code']}), joining {c['doj']}.", cid)
    ob.recompute(db, cid, user, silent=True)
    db.commit()
    return jsonify(id=rid, code=code), 201


# ---------------- read ----------------
@bp.get("/api/candidates/<int:cid>/assets")
@require("assets", "view")
def candidate_assets(cid):
    db, user = get_db(), current_user()
    get_candidate(db, user, g.perms, cid)
    where, params = item_filter(user, g.perms)
    rows = db.execute(f"{ITEM_SQL} WHERE i.candidate_id=? AND {' AND '.join(where)} ORDER BY i.id", [cid] + params).fetchall()
    return jsonify(items=[item_json(r, user, g.perms) for r in rows], summary=summarize(rows),
                   ready=bool(rows) and all(r["status"] in DONE for r in rows))


def _like(q):
    return "%" + q.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _filters(a, user, perms):
    where, params = item_filter(user, perms, active_only=True)
    base_where, base_params = list(where), list(params)
    if a.get("status") in STATUSES:
        where.append("i.status=?"); params.append(a["status"])
    if a.get("open") == "1":
        where.append("i.status NOT IN ('provided','not_applicable')")
    if a.get("assignee") == "unassigned":
        where.append("i.assigned_to IS NULL")
    elif a.get("assignee") == "me":
        where.append("i.assigned_to=?"); params.append(user["id"])
    elif a.get("assignee", "").isdigit():
        where.append("i.assigned_to=?"); params.append(int(a["assignee"]))
    if a.get("candidate_id", "").isdigit():
        where.append("i.candidate_id=?"); params.append(int(a["candidate_id"]))
    if a.get("q"):
        where.append("(LOWER(c.name) LIKE ? ESCAPE '\\' OR LOWER(c.candidate_code) LIKE ? ESCAPE '\\' "
                     "OR LOWER(i.asset_name) LIKE ? ESCAPE '\\')")
        params += [_like(a["q"])] * 3
    return where, params, base_where, base_params


def _paging(a, default=20):
    page = max(int(a["page"]), 1) if a.get("page", "").isdigit() else 1
    per = min(int(a["per_page"]), 100) if a.get("per_page", "").isdigit() else default
    return page, per


@bp.get("/api/assets/items")
@require("assets", "view")
def list_items():
    db, user, a = get_db(), current_user(), request.args
    where, params, base_where, base_params = _filters(a, user, g.perms)
    page, per = _paging(a)
    w = " AND ".join(where)
    total = db.execute(f"SELECT COUNT(*) n FROM asset_request_items i JOIN candidates c ON c.id=i.candidate_id WHERE {w}",
                       params).fetchone()["n"]
    rows = db.execute(f"{ITEM_SQL} WHERE {w} ORDER BY c.doj ASC, i.id ASC LIMIT ? OFFSET ?",
                      params + [per, (page - 1) * per]).fetchall()
    return jsonify(_summary_block(db, user, base_where, base_params, {
        "items": [item_json(r, user, g.perms) for r in rows], "total": total, "page": page, "per_page": per}))


def _summary_block(db, user, base_where, base_params, out):
    allrows = db.execute("SELECT i.status, i.assigned_to FROM asset_request_items i JOIN candidates c ON c.id=i.candidate_id "
                         f"WHERE {' AND '.join(base_where)}", base_params).fetchall()
    out["summary"] = summarize(allrows)
    if can(g.perms, "assets", "assign"):
        out["unassigned"] = sum(1 for r in allrows if r["assigned_to"] is None and r["status"] not in DONE)
        names = {r["id"]: r["full_name"] for r in db.execute("SELECT id,full_name FROM users")}
        by = {}
        for r in allrows:
            if r["assigned_to"] and r["status"] not in DONE:
                by[r["assigned_to"]] = by.get(r["assigned_to"], 0) + 1
        out["pending_by_assignee"] = [{"user_id": k, "name": names.get(k), "pending": v} for k, v in by.items()]
    return out


@bp.get("/api/assets/candidates")
@require("assets", "view")
def list_by_candidate():
    """One row per candidate; each row carries that candidate's raised assets."""
    db, user, a = get_db(), current_user(), request.args
    where, params, base_where, base_params = _filters(a, user, g.perms)
    page, per = _paging(a, 12)
    w = " AND ".join(where)
    frm = "FROM candidates c JOIN asset_request_items i ON i.candidate_id=c.id"
    total = db.execute(f"SELECT COUNT(DISTINCT c.id) n {frm} WHERE {w}", params).fetchone()["n"]
    ids = [r["id"] for r in db.execute(f"SELECT c.id, MIN(c.doj) d {frm} WHERE {w} GROUP BY c.id ORDER BY d ASC, c.id ASC "
                                       f"LIMIT ? OFFSET ?", params + [per, (page - 1) * per])]
    rows = []
    if ids:
        iw, ip = item_filter(user, g.perms, active_only=True)
        rows = db.execute(f"{ITEM_SQL} WHERE i.candidate_id IN ({','.join('?' * len(ids))}) AND {' AND '.join(iw)} "
                          f"ORDER BY i.id", ids + ip).fetchall()
    by = {}
    for r in rows:
        by.setdefault(r["candidate_id"], []).append(r)
    cands = []
    for cid in ids:
        its = by.get(cid, [])
        if not its:
            continue
        cands.append({"candidate_id": cid, "candidate_code": its[0]["candidate_code"], "candidate_name": its[0]["candidate_name"],
                      "doj": its[0]["doj"], "days_to_join": (date.fromisoformat(its[0]["doj"]) - date.today()).days,
                      "request_codes": sorted({i["request_code"] for i in its}), "notes": its[0]["request_notes"],
                      "items": [item_json(i, user, g.perms) for i in its], "summary": summarize(its),
                      "ready": all(i["status"] in DONE for i in its),
                      "assignees": sorted({i["assignee_name"] for i in its if i["assignee_name"]}),
                      "can_edit": any(item_json(i, user, g.perms)["can_edit"] for i in its)})
    return jsonify(_summary_block(db, user, base_where, base_params, {"candidates": cands, "total": total, "page": page,
                                                                       "per_page": per}))


@bp.get("/api/assets/assignees")
@require("assets", "assign")
def assignees():
    rows = get_db().execute(
        "SELECT u.id, u.full_name, r.name role_name FROM users u JOIN roles r ON r.key=u.role_key "
        "WHERE u.is_active=1 AND u.role_key IN ('it_associate','it_admin') ORDER BY u.full_name").fetchall()
    return jsonify(items=[dict(r) for r in rows])


# ---------------- update (dates are automatic) ----------------
def _load_item(db, user, perms, iid):
    where, params = item_filter(user, perms)
    r = db.execute(f"{ITEM_SQL} WHERE i.id=? AND {' AND '.join(where)}", [iid] + params).fetchone()
    if not r:
        raise ApiError("Asset item not found.", 404)
    return r


def _apply_update(db, user, perms, r, d):
    """Apply one item's change. Returns a short description, or None when nothing changed."""
    if _restricted_to_own(user, perms) and r["assigned_to"] != user["id"]:
        raise ApiError("This task is not assigned to you.", 403)
    if r["candidate_status"] == "dropped":
        raise ApiError("This candidate has dropped; the asset can no longer be changed.", 409)
    new_status = d.get("status", r["status"])
    if new_status not in STATUSES:
        raise ApiError("Unknown status.", 422, fields={"status": "Unknown status."})
    serial = str(d["serial_number"]).strip()[:100] if d.get("serial_number") is not None else r["serial_number"]
    serial = serial or None
    remarks = str(d["remarks"]).strip()[:1000] if d.get("remarks") is not None else r["remarks"]
    remarks = remarks or None
    today = date.today().isoformat()
    arranged, provided, provided_by = r["arranged_date"], r["provided_date"], r["provided_by"]
    if new_status == "provided":
        if r["needs_serial"] and not serial:
            raise ApiError("Serial number / IMEI is required before marking this asset as Provided.", 422,
                           fields={"serial_number": "Required for this asset."})
        arranged = arranged or today
        if r["status"] != "provided":
            provided, provided_by = today, user["id"]
    elif new_status == "arranged":
        arranged, provided, provided_by = arranged or today, None, None
    elif new_status == "pending":
        provided, provided_by = None, None
    else:
        arranged, provided, provided_by = None, None, None
    if new_status in ("not_available", "not_applicable") and not remarks:
        raise ApiError("Add a remark explaining why.", 422, fields={"remarks": "Required for this status."})
    if new_status == r["status"] and serial == r["serial_number"] and remarks == r["remarks"]:
        return None
    db.execute("UPDATE asset_request_items SET status=?, serial_number=?, arranged_date=?, provided_date=?, "
               "provided_by=?, remarks=?, updated_by=?, updated_at=? WHERE id=?",
               (new_status, serial, arranged, provided, provided_by, remarks, user["id"], now(), r["id"]))
    notes = []
    if new_status != r["status"]:
        log_activity(db, r["candidate_id"], user, f"{r['asset_name']} Status Updated to {LABEL[new_status]}",
                     prev_status=r["status"], new_status=new_status, remarks=remarks, kind="asset")
        notes.append(f"{r['asset_name']}: {LABEL[new_status]}")
    if serial != r["serial_number"]:
        log_activity(db, r["candidate_id"], user, f"{r['asset_name']} Serial/IMEI Updated", prev=r["serial_number"],
                     new=serial, kind="asset")
        if not notes:
            notes.append(f"{r['asset_name']}: serial updated")
    return ", ".join(notes) or None


def _notify_changes(db, user, r, text):
    rq = db.execute("SELECT requested_by FROM asset_requests WHERE id=?", (r["request_id"],)).fetchone()["requested_by"]
    fire(db, "asset_updated", user, "Asset status update",
         f"{r['candidate_name']} ({r['candidate_code']}) - {text} (by {user['full_name']}).", r["candidate_id"], owner_ids=[rq])


@bp.put("/api/assets/items/<int:iid>")
@require("assets", "edit")
def update_item(iid):
    d, db, user = body(), get_db(), current_user()
    r = _load_item(db, user, g.perms, iid)
    text = _apply_update(db, user, g.perms, r, d)
    if text:
        _notify_changes(db, user, r, text)
        ob.recompute(db, r["candidate_id"], user)
    db.commit()
    return jsonify(ok=True)


@bp.put("/api/candidates/<int:cid>/assets")
@require("assets", "edit")
def update_candidate_assets(cid):
    """Update all of one candidate's assets in a single save. Either every change applies or none does."""
    d, db, user = body(), get_db(), current_user()
    get_candidate(db, user, g.perms, cid)
    sent = d.get("items")
    if not isinstance(sent, list) or not sent:
        raise ApiError("Send the assets to update.")
    where, params = item_filter(user, g.perms)
    mine = {r["id"]: r for r in db.execute(f"{ITEM_SQL} WHERE i.candidate_id=? AND {' AND '.join(where)}", [cid] + params)}
    errors, notes, first = {}, [], None
    for s in sent:
        r = mine.get(s.get("id")) if isinstance(s, dict) else None
        if not r:
            raise ApiError("One of the assets does not belong to this candidate.", 404)
        try:
            text = _apply_update(db, user, g.perms, r, s)
        except ApiError as e:
            errors[r["id"]] = {"error": e.message, "fields": e.extra.get("fields", {})}
            continue
        if text:
            notes.append(text)
            first = first or r
    if errors:
        db.rollback()
        raise ApiError("Some assets need attention.", 422, items=errors)
    if notes:
        _notify_changes(db, user, first, "; ".join(notes))
        ob.recompute(db, cid, user)
    db.commit()
    return jsonify(updated=len(notes))


@bp.post("/api/assets/assign")
@require("assets", "assign")
def assign():
    d, db, user = body(), get_db(), current_user()
    ids = d.get("item_ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        raise ApiError("Select at least one asset item.")
    aid = d.get("assignee_id")
    assignee = None
    if aid is not None:
        assignee = db.execute("SELECT * FROM users WHERE id=? AND is_active=1 AND role_key IN ('it_associate','it_admin')",
                              (aid,)).fetchone()
        if not assignee:
            raise ApiError("Choose an active IT user.", 422)
    t, per_cand = now(), {}
    for iid in ids:
        r = _load_item(db, user, g.perms, iid)
        if r["assigned_to"] == aid:
            continue
        db.execute("UPDATE asset_request_items SET assigned_to=?, updated_by=?, updated_at=? WHERE id=?",
                   (aid, user["id"], t, iid))
        log_activity(db, r["candidate_id"], user,
                     f"{r['asset_name']} " + (f"Assigned to {assignee['full_name']}" if assignee else "Unassigned"),
                     prev=r["assignee_name"], new=assignee["full_name"] if assignee else None, kind="asset")
        per_cand.setdefault(r["candidate_name"], []).append(r["asset_name"])
    if assignee and per_cand and assignee["id"] != user["id"]:
        fire(db, "asset_assigned", user, "New IT tasks assigned",
             "; ".join(f"{n}: {', '.join(a)}" for n, a in per_cand.items()), assignee_ids=[assignee["id"]])
    db.commit()
    return jsonify(updated=sum(len(v) for v in per_cand.values()))


# ---------------- dashboard cards ----------------
@bp.get("/api/dashboard/assets")
@require("assets", "view")
def dashboard_assets():
    db, user = get_db(), current_user()
    where, params = item_filter(user, g.perms, active_only=True)
    rows = db.execute("SELECT i.status, i.assigned_to, i.candidate_id FROM asset_request_items i JOIN candidates c ON c.id=i.candidate_id "
                      f"WHERE {' AND '.join(where)}", params).fetchall()
    s = summarize(rows)
    per = {}
    for r in rows:
        per.setdefault(r["candidate_id"], []).append(r["status"])
    ready = sum(1 for v in per.values() if all(x in DONE for x in v))
    cards = [("new_requests", "New Asset Requests (unassigned)",
              sum(1 for r in rows if r["status"] == "requested" and r["assigned_to"] is None), {"status": "requested", "assignee": "unassigned"}),
             ("pending_arrangement", "Pending Asset Arrangements", s["requested"] + s["pending"], {"open": "1"}),
             ("arranged", "Assets Arranged", s["arranged"], {"status": "arranged"}),
             ("provided", "Assets Provided", s["provided"], {"status": "provided"}),
             ("unavailable", "Assets Not Available", s["not_available"], {"status": "not_available"}),
             ("assets_ready", "Candidates with all assets ready", ready, {"status": "provided"}),
             ("assets_waiting", "Candidates still waiting on assets", len(per) - ready, {"open": "1"})]
    return jsonify(cards=[{"key": k, "label": l, "count": n, "filter": f, "target": "assets"} for k, l, n, f in cards])
