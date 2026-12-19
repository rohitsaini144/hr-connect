"""Candidate form, candidates, approvals, activity history, dashboard."""
import json
import re
from datetime import date, timedelta

from flask import Blueprint, request, g, jsonify

from .db import get_db, now
from .security import (ApiError, can, current_user, is_super, is_downstream, log_activity, log_audit, notify, require,
                       require_login, require_super, users_with_role)
from . import forms
from . import onboarding as ob
from .notifications import fire
from .seed import insert_form_version

bp = Blueprint("candidates", __name__)
STATUS_LABEL = {"pending_approval": "Pending HR Approval", "approved": "HR Approved", "rejected": "Rejected",
                "sent_back": "Sent Back for Correction", "dropped": "Dropped"}
CORE = {"candidate_name": "name", "mobile_number": "mobile", "email_id": "email", "date_of_joining": "doj"}
SORTS = {"created_at": "c.created_at", "doj": "c.doj", "name": "c.name", "code": "c.candidate_code", "status": "c.status"}


def body():
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        raise ApiError("Send a JSON object.")
    return d


def norm_mobile(m):
    return re.sub(r"\D", "", str(m))[-10:]


# ---------- access helpers ----------
def scope(user, perms, force_all=False):
    where, params = ["c.archived=0"], []
    if not force_all and not can(perms, "candidates", "view_all"):
        where.append("c.created_by=?")
        params.append(user["id"])
    hidden = json.loads(user["hidden_statuses"] or "[]")
    if hidden:
        where.append(f"c.status NOT IN ({','.join('?' * len(hidden))})")
        params += hidden
    return where, params


def get_candidate(db, user, perms, cid, force_all=False):
    where, params = scope(user, perms, force_all)
    row = db.execute(f"SELECT c.*, u.full_name AS creator FROM candidates c JOIN users u ON u.id=c.created_by "
                     f"WHERE c.id=? AND {' AND '.join(where)}", [cid] + params).fetchone()
    if not row:
        raise ApiError("Candidate not found.", 404)
    return row


def values_of(db, cid):
    return {r["field_key"]: json.loads(r["value"]) for r in
            db.execute("SELECT field_key,value FROM candidate_field_values WHERE candidate_id=?", (cid,))}


def can_edit_candidate(user, perms, c):
    if not can(perms, "candidates", "edit") or c["status"] == "dropped":
        return False
    if can(perms, "candidates", "edit_all"):
        return True
    return c["created_by"] == user["id"] and c["status"] == "sent_back"


def can_resubmit(user, perms, c):
    return c["status"] == "sent_back" and can(perms, "candidates", "edit") and \
        (c["created_by"] == user["id"] or can(perms, "candidates", "edit_all"))


# ---------- form ----------
@bp.get("/api/form/candidate")
@require_login
def get_form():
    user, db = current_user(), get_db()
    vid = forms.current_version_id(db)
    fl = forms.load_fields(db, vid, active_only=not is_super(user))
    out = []
    for f in fl:
        if not forms.can_view(f, user):
            continue
        f = dict(f, editable=forms.can_edit(f, user))
        if not is_super(user):
            f.pop("view_roles"), f.pop("edit_roles")
        out.append(f)
    return jsonify(version_id=vid, fields=out)


@bp.get("/api/form/candidate/versions")
@require_super
def form_versions():
    db = get_db()
    cur = forms.current_version_id(db)
    rows = db.execute(
        "SELECT v.id, v.version_no, v.created_at, u.full_name AS by_name, "
        "(SELECT COUNT(*) FROM form_fields f WHERE f.version_id=v.id) AS fields, "
        "(SELECT COUNT(*) FROM candidates c WHERE c.form_version_id=v.id) AS candidates "
        "FROM form_versions v JOIN form_definitions d ON d.id=v.form_id LEFT JOIN users u ON u.id=v.created_by "
        "WHERE d.form_key='candidate' ORDER BY v.id DESC").fetchall()
    return jsonify(current=cur, items=[dict(r) for r in rows])


@bp.get("/api/form/candidate/versions/<int:vid>")
@require_super
def form_version_fields(vid):
    db = get_db()
    if not db.execute("SELECT 1 FROM form_versions v JOIN form_definitions d ON d.id=v.form_id "
                      "WHERE v.id=? AND d.form_key='candidate'", (vid,)).fetchone():
        raise ApiError("Version not found.", 404)
    return jsonify(version_id=vid, fields=forms.load_fields(db, vid, active_only=False))


@bp.put("/api/form/candidate")
@require_super
def put_form():
    d, db, user = body(), get_db(), current_user()
    old = forms.load_fields(db, forms.current_version_id(db), active_only=False)
    new = forms.validate_definition(db, d.get("fields"), old)
    vid = insert_form_version(db, "candidate", "Candidate Form", new, user["id"])
    log_audit(db, user, "form_version_created", "candidate", {"version_id": vid, "fields": len(new)})
    db.commit()
    return jsonify(version_id=vid), 201


# ---------- list ----------
def run_list(force_all=False):
    user, db, perms = current_user(), get_db(), g.perms
    a = request.args
    where, params = scope(user, perms, force_all)
    if a.get("status"):
        where.append("c.status=?")
        params.append(a["status"])
    if a.get("q"):
        like = "%" + a["q"].strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(c.name LIKE ? ESCAPE '\\' OR c.email LIKE ? ESCAPE '\\' OR c.mobile LIKE ? ESCAPE '\\' "
                     "OR c.candidate_code LIKE ? ESCAPE '\\')")
        params += [like] * 4
    if a.get("recruiter") and a["recruiter"].isdigit():
        where.append("c.created_by=?")
        params.append(int(a["recruiter"]))
    if a.get("department"):
        where.append("EXISTS(SELECT 1 FROM candidate_field_values v WHERE v.candidate_id=c.id "
                     "AND v.field_key='department' AND v.value=?)")
        params.append(json.dumps(a["department"]))
    today = date.today()
    if a.get("joining") == "today":
        where.append("c.doj=? AND c.status!='dropped'")
        params.append(today.isoformat())
    elif a.get("joining") == "upcoming":
        where.append("c.doj>? AND c.doj<=? AND c.status!='dropped'")
        params += [today.isoformat(), (today + timedelta(days=7)).isoformat()]
    for key, op in (("doj_from", ">="), ("doj_to", "<=")):
        if re.match(r"^\d{4}-\d{2}-\d{2}$", a.get(key, "")):
            where.append(f"c.doj{op}?")
            params.append(a[key])
    page = max(int(a.get("page", 1)) if a.get("page", "1").isdigit() else 1, 1)
    per = min(int(a.get("per_page", 15)) if a.get("per_page", "15").isdigit() else 15, 100)
    sort = SORTS.get(a.get("sort"), "c.created_at")
    direction = "ASC" if a.get("dir") == "asc" else "DESC"
    w = " AND ".join(where)
    total = db.execute(f"SELECT COUNT(*) n FROM candidates c WHERE {w}", params).fetchone()["n"]
    rows = db.execute(f"SELECT c.*, u.full_name AS creator FROM candidates c JOIN users u ON u.id=c.created_by "
                      f"WHERE {w} ORDER BY {sort} {direction}, c.id DESC LIMIT ? OFFSET ?",
                      params + [per, (page - 1) * per]).fetchall()
    fields = {f["field_key"]: f for f in forms.load_fields(db, forms.current_version_id(db), False)}
    show = [k for k in ("offered_designation", "department") if k in fields and forms.can_view(fields[k], user)]
    extra = {}
    if rows and show:
        ids = [r["id"] for r in rows]
        q = (f"SELECT candidate_id,field_key,value FROM candidate_field_values WHERE field_key IN "
             f"({','.join('?' * len(show))}) AND candidate_id IN ({','.join('?' * len(ids))})")
        for v in db.execute(q, show + ids):
            extra.setdefault(v["candidate_id"], {})[v["field_key"]] = json.loads(v["value"])
    items = [{"id": r["id"], "code": r["candidate_code"], "name": r["name"], "email": r["email"], "mobile": r["mobile"],
              "doj": r["doj"], "status": r["status"], "status_label": STATUS_LABEL.get(r["status"], r["status"]),
              "recruiter": r["creator"], "created_at": r["created_at"],
              "designation": extra.get(r["id"], {}).get("offered_designation"),
              "department": extra.get(r["id"], {}).get("department"),
              "can_edit": can_edit_candidate(user, perms, r), "can_resubmit": can_resubmit(user, perms, r)}
             for r in rows]
    dids = [i["id"] for i in items if i["status"] == "dropped"]
    if dids:
        hide = is_downstream(user) and not is_super(user)
        marks = ",".join("?" * len(dids))
        by_id = {x["candidate_id"]: x for x in db.execute(
            "SELECT candidate_id, drop_date, reason, remarks FROM drop_records WHERE candidate_id IN (" + marks + ")", dids)}
        for i in items:
            x = by_id.get(i["id"])
            if x:
                i["drop"] = {"date": x["drop_date"], "reason": None if hide else x["reason"],
                             "remarks": None if hide else x["remarks"]}
    return jsonify(items=items, total=total, page=page, per_page=per)


@bp.get("/api/candidates")
@require("candidates", "view")
def list_candidates():
    return run_list()


@bp.get("/api/approvals")
@require("approvals", "view")
def list_approvals():
    return run_list(force_all=True)


# ---------- create / update ----------
def find_duplicates(db, email, mobile, exclude=None):
    cfg = json.loads(db.execute("SELECT value FROM system_configurations WHERE key='duplicate_check'").fetchone()["value"])
    if not cfg.get("enabled"):
        return []
    conds, params = [], []
    if "email" in cfg["fields"] and email:
        conds.append("c.email=?")
        params.append(email)
    if "mobile" in cfg["fields"] and mobile:
        conds.append("c.mobile=?")
        params.append(mobile)
    if not conds:
        return []
    q = (f"SELECT c.id,c.candidate_code,c.name,c.status,u.full_name recruiter FROM candidates c "
         f"JOIN users u ON u.id=c.created_by WHERE c.archived=0 AND ({' OR '.join(conds)}) AND c.id IS DISTINCT FROM ?")
    return [dict(r) for r in db.execute(q, params + [exclude])]


def save_values(db, cid, cleaned):
    for k, v in cleaned.items():
        if v is None:
            db.execute("DELETE FROM candidate_field_values WHERE candidate_id=? AND field_key=?", (cid, k))
        else:
            db.execute("INSERT INTO candidate_field_values VALUES(?,?,?) ON CONFLICT(candidate_id,field_key) "
                       "DO UPDATE SET value=excluded.value", (cid, k, json.dumps(v)))


@bp.post("/api/candidates")
@require("candidates", "create")
def create_candidate():
    d, db, user = body(), get_db(), current_user()
    vid = forms.current_version_id(db)
    fields = forms.load_fields(db, vid)
    raw = d.get("values") if isinstance(d.get("values"), dict) else {}
    editable = {f["field_key"] for f in fields if forms.can_edit(f, user)}
    cleaned, errors = forms.validate(fields, raw, editable, {})
    if errors:
        raise ApiError("Please correct the highlighted fields.", 422, fields=errors)
    mobile = norm_mobile(cleaned["mobile_number"])
    dups = find_duplicates(db, cleaned["email_id"], mobile)
    if dups and not d.get("confirm_duplicate"):
        raise ApiError("Possible duplicate candidate.", 409, duplicates=dups)
    t = now()
    cid = db.insert("INSERT INTO candidates(candidate_code,form_version_id,name,mobile,email,doj,status,created_by,"
                     "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     ("TMP-" + t + str(user["id"]), vid, cleaned["candidate_name"], mobile, cleaned["email_id"],
                      cleaned["date_of_joining"], "pending_approval", user["id"], t, t))
    code = f"HRC-{t[:4]}-{cid:05d}"
    db.execute("UPDATE candidates SET candidate_code=? WHERE id=?", (code, cid))
    save_values(db, cid, cleaned)
    log_activity(db, cid, user, "Candidate Created", new_status="pending_approval",
                 remarks="Submitted despite possible duplicate" if dups else None)
    fire(db, "candidate_submitted", user, "New candidate for approval",
         f"{cleaned['candidate_name']} ({code}) submitted by {user['full_name']}.", cid)
    db.commit()
    return jsonify(id=cid, code=code), 201


def _apply_edit(db, user, c, raw):
    vid = forms.current_version_id(db)
    fields = forms.load_fields(db, vid)
    existing = values_of(db, c["id"])
    editable = {f["field_key"] for f in fields if forms.can_edit(f, user)}
    cleaned, errors = forms.validate(fields, raw, editable, existing)
    if errors:
        raise ApiError("Please correct the highlighted fields.", 422, fields=errors)
    if cleaned.get("date_of_joining") != c["doj"] and c["status"] not in ("pending_approval", "sent_back"):
        raise ApiError("After approval, change the joining date with Change DOJ so the reason is recorded.", 409,
                       fields={"date_of_joining": "Use Change DOJ."})
    labels = {f["field_key"]: f["label"] for f in fields}
    for k, new in cleaned.items():
        if k in labels and existing.get(k) != new and (existing.get(k) is not None or new is not None):
            log_activity(db, c["id"], user, f"{labels[k]} Updated", field_key=k, prev=existing.get(k), new=new)
    save_values(db, c["id"], cleaned)
    core = {col: cleaned[k] for k, col in CORE.items()}
    core["mobile"] = norm_mobile(core["mobile"])
    db.execute("UPDATE candidates SET name=?,mobile=?,email=?,doj=?,form_version_id=?,updated_at=? WHERE id=?",
               (core["name"], core["mobile"], core["email"], core["doj"], vid, now(), c["id"]))
    return cleaned, core


@bp.put("/api/candidates/<int:cid>")
@require("candidates", "edit")
def update_candidate(cid):
    d, db, user = body(), get_db(), current_user()
    c = get_candidate(db, user, g.perms, cid)
    if not can_edit_candidate(user, g.perms, c):
        raise ApiError("You cannot edit this candidate in its current state.", 403)
    raw = d.get("values") if isinstance(d.get("values"), dict) else {}
    _, core = _apply_edit(db, user, c, raw)
    dups = find_duplicates(db, core["email"], core["mobile"], exclude=cid)
    if dups and not d.get("confirm_duplicate"):
        db.rollback()
        raise ApiError("Possible duplicate candidate.", 409, duplicates=dups)
    db.commit()
    return jsonify(ok=True)


@bp.post("/api/candidates/<int:cid>/resubmit")
@require("candidates", "edit")
def resubmit(cid):
    db, user = get_db(), current_user()
    c = get_candidate(db, user, g.perms, cid)
    if not can_resubmit(user, g.perms, c):
        raise ApiError("Only a candidate sent back for correction can be resubmitted, by its recruiter.", 403)
    _apply_edit(db, user, c, values_of(db, cid))  # re-validates the stored record against the current form
    db.execute("UPDATE candidates SET status='pending_approval', updated_at=? WHERE id=?", (now(), cid))
    log_activity(db, cid, user, "Candidate Resubmitted", prev_status="sent_back", new_status="pending_approval", kind="approval")
    fire(db, "candidate_resubmitted", user, "Candidate resubmitted",
         f"{c['name']} ({c['candidate_code']}) was corrected and resubmitted.", cid)
    db.commit()
    return jsonify(ok=True)


# ---------- approval ----------
@bp.post("/api/candidates/<int:cid>/decision")
@require("approvals", "approve")
def decide(cid):
    d, db, user = body(), get_db(), current_user()
    decision, remarks = d.get("decision"), str(d.get("remarks") or "").strip()
    if decision not in ("approve", "reject", "send_back"):
        raise ApiError("Decision must be approve, reject or send_back.")
    if decision != "approve" and not remarks:
        raise ApiError("Remarks are required to reject or send back.", 422, fields={"remarks": "Required."})
    c = get_candidate(db, user, g.perms, cid, force_all=True)
    if c["status"] != "pending_approval":
        raise ApiError("This candidate is not waiting for approval.", 409)
    new = {"approve": "approved", "reject": "rejected", "send_back": "sent_back"}[decision]
    t = now()
    db.execute("INSERT INTO approval_records(candidate_id,decision,remarks,decided_by,decided_at) VALUES(?,?,?,?,?)",
               (cid, new, remarks or None, user["id"], t))
    db.execute("UPDATE candidates SET status=?, updated_at=? WHERE id=?", (new, t, cid))
    log_activity(db, cid, user, {"approved": "Candidate Approved", "rejected": "Candidate Rejected",
                                 "sent_back": "Candidate Sent Back for Correction"}[new],
                 prev_status="pending_approval", new_status=new, remarks=remarks or None, kind="approval")
    fire(db, {"approved": "candidate_approved", "rejected": "candidate_rejected", "sent_back": "candidate_sent_back"}[new], user,
         f"Candidate {STATUS_LABEL[new].lower()}",
         f"{c['name']} ({c['candidate_code']}): {STATUS_LABEL[new]} by {user['full_name']}."
         + (f" Remarks: {remarks}" if remarks else ""), cid, owner_ids=[c["created_by"]])
    if new == "approved":
        ob.recompute(db, cid, user, silent=True)      # the onboarding checklist starts at approval
    db.commit()
    return jsonify(status=new)


# ---------- detail / activity ----------
@bp.get("/api/candidates/<int:cid>")
@require_login
def detail(cid):
    db, user, perms = get_db(), current_user(), g.perms
    force = can(perms, "approvals", "view")
    if not (force or can(perms, "candidates", "view")):
        raise ApiError("You do not have permission for this action.", 403)
    c = get_candidate(db, user, perms, cid, force_all=force)
    vals = values_of(db, cid)
    fields = forms.load_fields(db, forms.current_version_id(db), False)
    vis = [f for f in fields if forms.can_view(f, user) and f["is_active"]]
    known = {f["field_key"] for f in fields if f["is_active"]}      # values of switched-off fields stay visible as "earlier fields"
    legacy = []
    if is_super(user) or can(perms, "candidates", "edit_all"):
        labels = {r["field_key"]: r["label"] for r in db.execute("SELECT field_key,label FROM form_fields")}
        legacy = [{"key": k, "label": labels.get(k, k), "value": v} for k, v in vals.items() if k not in known]
    appr = [] if is_downstream(user) else [dict(r, decided_by=db.execute("SELECT full_name FROM users WHERE id=?", (r["decided_by"],)).fetchone()["full_name"])
            for r in db.execute("SELECT decision,remarks,decided_by,decided_at FROM approval_records WHERE candidate_id=? "
                                "ORDER BY id", (cid,))]
    visible_keys = {f["field_key"] for f in vis}
    drop = None
    if c["status"] == "dropped":
        x = db.execute("SELECT drop_date, reason, remarks FROM drop_records WHERE candidate_id=? ORDER BY id DESC LIMIT 1", (cid,)).fetchone()
        if x:
            hide = is_downstream(user) and not is_super(user)
            drop = {"date": x["drop_date"], "reason": None if hide else x["reason"], "remarks": None if hide else x["remarks"]}
    return jsonify(drop=drop,
        candidate={"id": c["id"], "code": c["candidate_code"], "name": c["name"], "status": c["status"],
                   "status_label": STATUS_LABEL.get(c["status"]), "recruiter": c["creator"], "created_at": c["created_at"],
                   "doj": c["doj"]},
        fields=[f for f in vis], values={k: v for k, v in vals.items() if k in visible_keys}, legacy=legacy,
        approvals=appr,
        can={"edit": can_edit_candidate(user, perms, c), "resubmit": can_resubmit(user, perms, c),
             "decide": c["status"] == "pending_approval" and can(perms, "approvals", "approve")})


@bp.get("/api/candidates/<int:cid>/activity")
@require_login
def activity(cid):
    db, user, perms = get_db(), current_user(), g.perms
    force = can(perms, "approvals", "view")
    if not (force or can(perms, "candidates", "view")):
        raise ApiError("You do not have permission for this action.", 403)
    get_candidate(db, user, perms, cid, force_all=force)
    fmap = {f["field_key"]: f for f in forms.load_fields(db, forms.current_version_id(db), False)}
    out = []
    for r in db.execute("SELECT * FROM candidate_activity WHERE candidate_id=? ORDER BY id", (cid,)):
        if r["confidential"] and not is_super(user):
            continue
        if r["field_key"] and r["field_key"] in fmap and not forms.can_view(fmap[r["field_key"]], user):
            continue
        row = dict(r)
        if is_downstream(user) and not is_super(user):
            if r["kind"] in ("bgv", "onboarding"):
                continue                      # BGV and onboarding decisions are HR-only
            if r["kind"] == "approval" and r["new_status"] != "approved":
                continue                      # sent back / rejected / resubmitted / created: HR internal
            if r["kind"] not in ("asset", "email", "employee"):
                row["remarks"] = None         # HR remarks are not for IT
        for k in ("previous_value", "new_value"):
            row[k] = json.loads(row[k]) if row[k] is not None else None
        out.append(row)
    return jsonify(items=out)


@bp.post("/api/candidates/<int:cid>/confidential-note")
@require_super
def confidential_note(cid):
    d, db, user = body(), get_db(), current_user()
    get_candidate(db, user, g.perms, cid, force_all=True)
    if not str(d.get("note", "")).strip():
        raise ApiError("Note is required.")
    log_activity(db, cid, user, "Confidential Super Admin Note", remarks=d["note"].strip()[:1000], confidential=True)
    db.commit()
    return jsonify(ok=True), 201


# ---------- dashboard ----------
@bp.get("/api/dashboard")
@require("dashboard", "view")
def dashboard():
    db, user, perms = get_db(), current_user(), g.perms
    where, params = scope(user, perms)
    w = " AND ".join(where)
    counts = {r["status"]: r["n"] for r in db.execute(
        f"SELECT status, COUNT(*) n FROM candidates c WHERE {w} GROUP BY status", params)}
    today = date.today()
    base = f"SELECT COUNT(*) n FROM candidates c WHERE {w} AND c.status!='dropped'"
    tj = db.execute(base + " AND c.doj=?", params + [today.isoformat()]).fetchone()["n"]
    uj = db.execute(base + " AND c.doj>? AND c.doj<=?",
                    params + [today.isoformat(), (today + timedelta(days=7)).isoformat()]).fetchone()["n"]
    cards = [("total", "Total Candidates", sum(counts.values()), {}),
             ("pending_approval", "Pending Approval", counts.get("pending_approval", 0), {"status": "pending_approval"}),
             ("approved", "HR Approved", counts.get("approved", 0), {"status": "approved"}),
             ("sent_back", "Sent Back", counts.get("sent_back", 0), {"status": "sent_back"}),
             ("rejected", "Rejected", counts.get("rejected", 0), {"status": "rejected"}),
             ("today", "Today's Joinings", tj, {"joining": "today"}),
             ("upcoming", "Upcoming Joinings (7 days)", uj, {"joining": "upcoming"})]
    return jsonify(cards=[{"key": k, "label": l, "count": n, "filter": f} for k, l, n, f in cards])
