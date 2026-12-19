"""Phase 7: reports, filters, Excel export and dashboard charts.

Every report reads the same filtered candidate set, which always starts from the caller's own access scope
(recruiters see their own candidates, IT roles never see approval-stage candidates, and so on). A report can
only be opened by a role that may open its module, and Excel export needs the separate Export permission.
"""
import io
import json
import re
from collections import Counter, OrderedDict
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from flask import Blueprint, request, g, jsonify, Response

from . import forms, onboarding as ob
from .api_assets import LABEL as ASSET_LABEL, _restricted_to_own, STATUSES as ASSET_STATUSES
from .api_candidates import scope, STATUS_LABEL
from .db import get_db, now
from .security import ApiError, can, current_user, is_downstream, is_super, log_audit, require, require_login

bp = Blueprint("reports", __name__)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EXPORT_ROW_CAP = 20000
EMAIL_LABEL = {"pending": "Pending", "in_progress": "In Progress", "created": "Created"}


def jv(x):
    if x is None:
        return None
    v = json.loads(x)
    return ", ".join(v) if isinstance(v, list) else v


def days_between(a, b):
    return (date.fromisoformat(a) - date.fromisoformat(b)).days


# ------------------------------------------------------------------ filters
def sees_bgv(user, perms):
    return is_super(user) or can(perms, "bgv", "view")


def viewable_keys(db, user):
    return {f["field_key"] for f in forms.load_fields(db, forms.current_version_id(db), active_only=False) if forms.can_view(f, user)}


def build_filters(db, user, perms, a):
    where, params = scope(user, perms)
    applied = OrderedDict()
    view = viewable_keys(db, user)

    def day(k):
        return a.get(k) if DATE_RE.match(a.get(k, "")) else None

    if day("date_from"):
        where.append("c.doj>=?"); params.append(a["date_from"]); applied["Joining from"] = a["date_from"]
    if day("date_to"):
        where.append("c.doj<=?"); params.append(a["date_to"]); applied["Joining to"] = a["date_to"]
    if day("created_from"):
        where.append("c.created_at>=?"); params.append(a["created_from"] + "T00:00:00Z"); applied["Created from"] = a["created_from"]
    if day("created_to"):
        where.append("c.created_at<=?"); params.append(a["created_to"] + "T23:59:59Z"); applied["Created to"] = a["created_to"]
    if a.get("recruiter", "").isdigit():
        where.append("c.created_by=?"); params.append(int(a["recruiter"]))
        r = db.execute("SELECT full_name FROM users WHERE id=?", (int(a["recruiter"]),)).fetchone()
        applied["Recruiter"] = r["full_name"] if r else a["recruiter"]
    dims = (("department", ["department"], "Department"), ("business_head", ["business_head"], "Business Head"),
            ("reporting_manager", ["reporting_manager_1", "reporting_manager_2"], "Reporting Manager"))
    for arg, keys, label in dims:
        if a.get(arg) and all(k in view for k in keys):       # a filter must never reveal a field the user cannot see
            marks = ",".join("?" * len(keys))
            where.append(f"EXISTS (SELECT 1 FROM candidate_field_values v WHERE v.candidate_id=c.id AND v.field_key IN ({marks}) AND v.value=?)")
            params += keys + [json.dumps(a[arg])]
            applied[label] = a[arg]
    if a.get("status") in STATUS_LABEL:
        where.append("c.status=?"); params.append(a["status"]); applied["Candidate status"] = STATUS_LABEL[a["status"]]
    st = a.get("onboarding")
    if st in ("under_process", "complete", "blocked"):
        if st == "blocked" and not sees_bgv(user, perms):
            where.append("1=0")
        elif st == "under_process" and not sees_bgv(user, perms):
            where.append("EXISTS (SELECT 1 FROM onboarding_state s WHERE s.candidate_id=c.id AND s.status IN ('under_process','blocked'))")
        else:
            where.append("EXISTS (SELECT 1 FROM onboarding_state s WHERE s.candidate_id=c.id AND s.status=?)"); params.append(st)
        applied["Onboarding"] = ob.STATE_LABEL[st]
    if a.get("bgv") in ("pending", "positive", "negative", "not_required") and sees_bgv(user, perms):
        expr = ("(CASE WHEN EXISTS(SELECT 1 FROM candidate_field_values vb WHERE vb.candidate_id=c.id AND vb.field_key='bgv_required' AND vb.value=?) "
                "THEN COALESCE((SELECT b.status FROM bgv_records b WHERE b.candidate_id=c.id ORDER BY b.id DESC LIMIT 1),'pending') ELSE 'not_required' END)=?")
        where.append(expr); params += [json.dumps("Yes"), a["bgv"]]; applied["BGV"] = a["bgv"].replace("_", " ").title()
    if a.get("asset_status") in ASSET_STATUSES:
        extra = " AND i.assigned_to=?" if _restricted_to_own(user, perms) else ""
        where.append("EXISTS (SELECT 1 FROM asset_request_items i WHERE i.candidate_id=c.id AND i.status=?" + extra + ")")
        params.append(a["asset_status"]); params += [user["id"]] if extra else []
        applied["Asset status"] = ASSET_LABEL[a["asset_status"]]
    return where, params, applied, view


def base_rows(ctx):
    if ctx._rows is not None:
        return ctx._rows
    v = ctx.view
    j = lambda key, al: (f"LEFT JOIN candidate_field_values {al} ON {al}.candidate_id=c.id AND {al}.field_key='{key}'" if key in v else "")  # noqa: E731
    sel = lambda key, al: (f"{al}.value" if key in v else "NULL")  # noqa: E731
    sql = (f"SELECT c.id, c.candidate_code, c.name, c.doj, c.status, c.created_at, c.created_by, u.full_name recruiter, "
           f"{sel('department', 'vd')} dep, {sel('business_head', 'vb')} bh, {sel('offered_designation', 'vg')} desig, "
           "s.status ostate, s.completed_at, e.employee_code, em.status email_status, "
           "(SELECT COUNT(*) FROM asset_request_items a WHERE a.candidate_id=c.id) at, "
           "(SELECT COUNT(*) FROM asset_request_items a WHERE a.candidate_id=c.id AND a.status IN ('provided','not_applicable')) ad "
           "FROM candidates c JOIN users u ON u.id=c.created_by "
           f"{j('department', 'vd')} {j('business_head', 'vb')} {j('offered_designation', 'vg')} "
           "LEFT JOIN onboarding_state s ON s.candidate_id=c.id LEFT JOIN employee_records e ON e.candidate_id=c.id AND e.is_active=1 "
           "LEFT JOIN email_creation_records em ON em.candidate_id=c.id "
           f"WHERE {' AND '.join(ctx.where)} ORDER BY c.doj ASC, c.id ASC")
    out = []
    mask = not sees_bgv(ctx.user, ctx.perms)
    for r in ctx.db.execute(sql, ctx.params):
        st = r["ostate"]
        if mask and st == "blocked":
            st = "under_process"
        out.append({"id": r["id"], "code": r["candidate_code"], "name": r["name"], "doj": r["doj"], "status": r["status"],
                    "created_at": r["created_at"], "recruiter": r["recruiter"], "department": jv(r["dep"]), "business_head": jv(r["bh"]),
                    "designation": jv(r["desig"]), "ostate": st, "completed_at": r["completed_at"], "employee_code": r["employee_code"],
                    "email_status": r["email_status"], "assets_total": r["at"], "assets_done": r["ad"]})
    ctx._rows = out
    return out


def days_to_join(r, today):
    return days_between(r["doj"], today)


# ------------------------------------------------------------------ reports
def group_report(ctx, key_fn, label):
    agg = {}
    for r in base_rows(ctx):
        k = key_fn(r) or "—"
        a = agg.setdefault(k, Counter())
        a["total"] += 1
        a[r["status"]] += 1
        if r["ostate"] == "complete":
            a["complete"] += 1
    return [{label: k, "total": v["total"], "pending_approval": v["pending_approval"], "approved": v["approved"], "sent_back": v["sent_back"],
             "rejected": v["rejected"], "dropped": v["dropped"], "complete": v["complete"]} for k, v in sorted(agg.items())]


def r_recruiter(ctx):
    return group_report(ctx, lambda r: r["recruiter"], "name")


def r_monthly(ctx):
    return [dict(x, name=x["name"]) for x in group_report(ctx, lambda r: r["doj"][:7], "name")]


def r_department(ctx):
    return group_report(ctx, lambda r: r["department"], "name")


def r_business_head(ctx):
    return group_report(ctx, lambda r: r["business_head"], "name")


def r_upcoming(ctx):
    today = date.today().isoformat()
    has_range = "date_from" in ctx.args or "date_to" in ctx.args
    limit = (date.today() + timedelta(days=30)).isoformat()
    rows = []
    for r in base_rows(ctx):
        if r["status"] != "approved" or r["doj"] < today or (not has_range and r["doj"] > limit):
            continue
        rows.append({**r, "days": days_to_join(r, today), "email": EMAIL_LABEL.get(r["email_status"], "No code yet") if r["email_status"] else "No code yet",
                     "assets": f"{r['assets_done']}/{r['assets_total']}" if r["assets_total"] else "—", "state": ob.STATE_LABEL.get(r["ostate"], "—")})
    return rows


def r_approval_pending(ctx):
    today = date.today().isoformat()
    return [{**r, "waiting": days_between(today, r["created_at"][:10])} for r in base_rows(ctx) if r["status"] == "pending_approval"]


def item_sql(ctx, extra=""):
    own = _restricted_to_own(ctx.user, ctx.perms)
    sql = ("SELECT i.*, c.candidate_code, c.name cname, c.doj, c.status cstatus, r.request_code, au.full_name assignee, pu.full_name pby, ru.full_name rby "
           "FROM asset_request_items i JOIN candidates c ON c.id=i.candidate_id JOIN asset_requests r ON r.id=i.request_id "
           "JOIN users ru ON ru.id=r.requested_by LEFT JOIN users au ON au.id=i.assigned_to LEFT JOIN users pu ON pu.id=i.provided_by "
           f"WHERE {' AND '.join(ctx.where)} {extra}" + (" AND i.assigned_to=?" if own else "") + " ORDER BY c.doj ASC, i.id ASC")
    return sql, ctx.params + ([ctx.user["id"]] if own else [])


def asset_row(r):
    return {"code": r["candidate_code"], "name": r["cname"], "doj": r["doj"], "asset": r["asset_name"], "status": ASSET_LABEL[r["status"]],
            "serial": r["serial_number"], "assignee": r["assignee"], "requested_by": r["rby"], "requested_at": r["created_at"],
            "arranged": r["arranged_date"], "provided": r["provided_date"], "provided_by": r["pby"], "remarks": r["remarks"],
            "request": r["request_code"]}


def r_asset_allocation(ctx):
    extra = " AND i.status=?" if ctx.args.get("asset_status") in ASSET_STATUSES else ""
    sql, params = item_sql(ctx, extra)
    if extra:
        params = ctx.params + ([ctx.args["asset_status"]]) + ([ctx.user["id"]] if _restricted_to_own(ctx.user, ctx.perms) else [])
    return [asset_row(r) for r in ctx.db.execute(sql, params)]


def r_asset_pending(ctx):
    sql, params = item_sql(ctx, "AND i.status NOT IN ('provided','not_applicable') AND c.status!='dropped'")
    today = date.today().isoformat()
    out = []
    for r in ctx.db.execute(sql, params):
        row = asset_row(r)
        row["waiting"] = days_between(today, r["created_at"][:10])
        row["days_to_join"] = days_between(r["doj"], today)
        out.append(row)
    return out


def r_code_pending(ctx):
    today = date.today().isoformat()
    return [{**r, "days": days_to_join(r, today)} for r in base_rows(ctx) if r["status"] == "approved" and not r["employee_code"]]


def r_email_pending(ctx):
    own = _restricted_to_own(ctx.user, ctx.perms) and not can(ctx.perms, "it_email", "assign")
    sql = ("SELECT em.status, em.created_at ecreated, em.official_email, c.candidate_code, c.name cname, c.doj, e.employee_code, au.full_name assignee "
           "FROM email_creation_records em JOIN candidates c ON c.id=em.candidate_id JOIN employee_records e ON e.id=em.employee_id "
           f"LEFT JOIN users au ON au.id=em.assigned_to WHERE {' AND '.join(ctx.where)} AND em.status!='created' AND c.status!='dropped'"
           + (" AND em.assigned_to=?" if own else "") + " ORDER BY c.doj ASC, em.id ASC")
    today = date.today().isoformat()
    return [{"code": r["candidate_code"], "name": r["cname"], "employee_code": r["employee_code"], "doj": r["doj"],
             "status": EMAIL_LABEL[r["status"]], "assignee": r["assignee"], "waiting": days_between(today, r["ecreated"][:10]),
             "days": days_between(r["doj"], today)}
            for r in ctx.db.execute(sql, ctx.params + ([ctx.user["id"]] if own else []))]


def r_onboarding_completion(ctx):
    return [{**r, "state": ob.STATE_LABEL.get(r["ostate"], "—"), "assets": f"{r['assets_done']}/{r['assets_total']}" if r["assets_total"] else "—",
             "email": EMAIL_LABEL.get(r["email_status"], "—")} for r in base_rows(ctx) if r["status"] == "approved"]


def r_onboarding_pending(ctx):
    today, out = date.today().isoformat(), []
    roles = {r["key"]: r["name"] for r in ctx.db.execute("SELECT key,name FROM roles")}
    for r in base_rows(ctx):
        if r["status"] != "approved" or r["ostate"] == "complete":
            continue
        ev = ob.evaluate(ctx.db, r["id"])
        for t in ev["tasks"]:
            if t["mandatory"] and t["status"] == "pending" and t["source"] != "bgv":
                out.append({"code": r["code"], "name": r["name"], "doj": r["doj"], "days": days_between(r["doj"], today), "activity": t["name"],
                            "team": ", ".join(roles.get(x, x) for x in t["responsible_roles"]), "note": t["note"]})
    return out


def r_bgv(ctx):
    out = []
    for r in base_rows(ctx):
        if r["status"] != "approved" or not ob.bgv_required(ctx.db, r["id"]):
            continue
        last = ob.latest_bgv(ctx.db, r["id"])
        out.append({"code": r["code"], "name": r["name"], "doj": r["doj"], "bgv": ob.BGV_LABEL[last["status"]] if last else "Pending",
                    "received": last["received_date"] if last else None, "by": last["by_name"] if last else None,
                    "remarks": last["remarks"] if last else None, "onboarding": ob.STATE_LABEL.get(r["ostate"], "—")})
    return out


def r_dropped(ctx):
    hide = is_downstream(ctx.user) and not is_super(ctx.user)
    sql = ("SELECT d.*, c.candidate_code, c.name cname, c.doj, u.full_name dby FROM drop_records d JOIN candidates c ON c.id=d.candidate_id "
           f"JOIN users u ON u.id=d.updated_by WHERE {' AND '.join(ctx.where)} AND c.status='dropped' ORDER BY d.id DESC")
    return [{"code": r["candidate_code"], "name": r["cname"], "doj": r["doj"], "drop_date": r["drop_date"], "reason": None if hide else r["reason"],
             "remarks": None if hide else r["remarks"], "was": STATUS_LABEL.get(r["previous_status"], r["previous_status"]), "by": r["dby"]}
            for r in ctx.db.execute(sql, ctx.params)]


def r_associates(ctx):
    w = " AND ".join(ctx.where)
    a = {}
    for r in ctx.db.execute("SELECT au.full_name n, COUNT(*) t, SUM(CASE WHEN i.status IN ('provided','not_applicable') THEN 1 ELSE 0 END) d "
                            "FROM asset_request_items i JOIN candidates c ON c.id=i.candidate_id JOIN users au ON au.id=i.assigned_to "
                            f"WHERE {w} AND c.status!='dropped' GROUP BY au.full_name", ctx.params):
        a.setdefault(r["n"], {})["at"], a[r["n"]]["ad"] = r["t"], r["d"] or 0
    for r in ctx.db.execute("SELECT au.full_name n, COUNT(*) t, SUM(CASE WHEN em.status='created' THEN 1 ELSE 0 END) d "
                            "FROM email_creation_records em JOIN candidates c ON c.id=em.candidate_id JOIN users au ON au.id=em.assigned_to "
                            f"WHERE {w} AND c.status!='dropped' GROUP BY au.full_name", ctx.params):
        a.setdefault(r["n"], {})["et"], a[r["n"]]["ed"] = r["t"], r["d"] or 0
    return [{"name": n, "asset_total": v.get("at", 0), "asset_pending": v.get("at", 0) - v.get("ad", 0), "asset_done": v.get("ad", 0),
             "email_total": v.get("et", 0), "email_pending": v.get("et", 0) - v.get("ed", 0), "email_done": v.get("ed", 0)} for n, v in sorted(a.items())]


C = lambda k, l, t="text": (k, l, t)  # noqa: E731
GROUP_COLS = [C("total", "Total", "int"), C("pending_approval", "Pending approval", "int"), C("approved", "Approved", "int"), C("sent_back", "Sent back", "int"),
              C("rejected", "Rejected", "int"), C("dropped", "Dropped", "int"), C("complete", "Onboarding complete", "int")]
CAND = [C("code", "Candidate ID"), C("name", "Candidate"), C("doj", "Joining date", "date")]
REPORTS = [
    dict(key="recruiter_wise", title="Recruiter-wise candidates", group="Candidates", fn=r_recruiter, perm=[("candidates", "view")],
         desc="How many candidates each recruiter submitted and where they stand.", columns=[C("name", "Recruiter")] + GROUP_COLS),
    dict(key="monthly_joining", title="Monthly joining", group="Candidates", fn=r_monthly, perm=[("candidates", "view")],
         desc="Candidates by joining month.", columns=[C("name", "Month")] + GROUP_COLS),
    dict(key="department_wise", title="Department-wise joining", group="Candidates", fn=r_department, perm=[("candidates", "view")],
         desc="Candidates by department.", columns=[C("name", "Department")] + GROUP_COLS),
    dict(key="business_head_wise", title="Business Head-wise joining", group="Candidates", fn=r_business_head, perm=[("candidates", "view")],
         desc="Candidates by Business Head.", columns=[C("name", "Business Head")] + GROUP_COLS),
    dict(key="upcoming_joining", title="Upcoming joining", group="Candidates", fn=r_upcoming, perm=[("candidates", "view")],
         desc="Approved candidates joining soon (next 30 days unless you set a date range).",
         columns=CAND + [C("days", "Days to join", "int"), C("department", "Department"), C("designation", "Designation"), C("recruiter", "Recruiter"),
                         C("employee_code", "Employee code"), C("email", "Email"), C("assets", "Assets ready"), C("state", "Onboarding")]),
    dict(key="dropped", title="Dropped candidates", group="Candidates", fn=r_dropped, perm=[("candidates", "view")],
         desc="Who dropped, when and why.", columns=CAND + [C("drop_date", "Drop date", "date"), C("reason", "Reason"), C("remarks", "Remarks"),
                                                            C("was", "Status before"), C("by", "Marked by")]),
    dict(key="approval_pending", title="HR approval pending", group="Approvals", fn=r_approval_pending, perm=[("approvals", "view")],
         desc="Candidates waiting for HR Head.", columns=[C("code", "Candidate ID"), C("name", "Candidate"), C("doj", "Joining date", "date"), C("recruiter", "Recruiter"),
                                                           C("department", "Department"), C("designation", "Designation"), C("created_at", "Submitted", "datetime"),
                                                           C("waiting", "Days waiting", "int")]),
    dict(key="asset_allocation", title="Asset requirement and allocation", group="Assets", fn=r_asset_allocation, perm=[("assets", "view")],
         desc="Every requested asset with its status and dates.",
         columns=CAND + [C("asset", "Asset"), C("status", "Status"), C("serial", "Serial / IMEI"), C("assignee", "Assigned to"), C("requested_by", "Requested by"),
                         C("requested_at", "Requested on", "datetime"), C("arranged", "Arranged on", "date"), C("provided", "Provided on", "date"),
                         C("provided_by", "Provided by"), C("remarks", "Remarks"), C("request", "Request ID")]),
    dict(key="asset_pending", title="Assets pending", group="Assets", fn=r_asset_pending, perm=[("assets", "view")],
         desc="Assets not yet provided.", columns=CAND + [C("asset", "Asset"), C("status", "Status"), C("assignee", "Assigned to"), C("waiting", "Days waiting", "int"),
                                                           C("days_to_join", "Days to join", "int"), C("remarks", "Remarks")]),
    dict(key="code_pending", title="Employee Code pending", group="Onboarding", fn=r_code_pending, perm=[("onboarding", "view")],
         desc="Approved candidates without an Employee Code.", columns=CAND + [C("days", "Days to join", "int"), C("department", "Department"), C("recruiter", "Recruiter")]),
    dict(key="email_pending", title="Email creation pending", group="Onboarding", fn=r_email_pending, perm=[("it_email", "view")],
         desc="Official emails still to be created.", columns=CAND + [C("employee_code", "Employee code"), C("status", "Status"), C("assignee", "Assigned to"),
                                                                       C("waiting", "Days waiting", "int"), C("days", "Days to join", "int")]),
    dict(key="onboarding_completion", title="Onboarding completion", group="Onboarding", fn=r_onboarding_completion, perm=[("onboarding", "view")],
         desc="Under process, complete and blocked.", columns=CAND + [C("state", "Onboarding"), C("completed_at", "Completed on", "datetime"), C("employee_code", "Employee code"),
                                                                      C("email", "Email"), C("assets", "Assets ready"), C("department", "Department")]),
    dict(key="onboarding_pending", title="Onboarding pending activities", group="Onboarding", fn=r_onboarding_pending, perm=[("onboarding", "view")],
         desc="One line per pending mandatory activity.", columns=CAND + [C("days", "Days to join", "int"), C("activity", "Pending activity"), C("team", "Responsible team"), C("note", "Note")]),
    dict(key="bgv_status", title="BGV status", group="Onboarding", fn=r_bgv, perm=[("bgv", "view")],
         desc="Background verification for candidates where it is required.", columns=CAND + [C("bgv", "BGV"), C("received", "Received on", "date"), C("by", "Updated by"),
                                                                                              C("remarks", "Remarks"), C("onboarding", "Onboarding")]),
    dict(key="it_associate_tasks", title="IT associate tasks", group="IT", fn=r_associates, perm=[("assets", "assign"), ("it_email", "assign")],
         desc="Assets and emails assigned to each IT user.", columns=[C("name", "IT user"), C("asset_total", "Asset tasks", "int"), C("asset_pending", "Assets pending", "int"),
                                                                       C("asset_done", "Assets done", "int"), C("email_total", "Email tasks", "int"),
                                                                       C("email_pending", "Emails pending", "int"), C("email_done", "Emails done", "int")]),
]
BY_KEY = {r["key"]: r for r in REPORTS}


def allowed(user, perms, rep):
    return is_super(user) or any(can(perms, m, a) for m, a in rep["perm"])


def make_ctx(db, user, perms, args):
    where, params, applied, view = build_filters(db, user, perms, args)
    ob.ensure_states(db, user)
    return SimpleNamespace(db=db, user=user, perms=perms, args=args, where=where, params=params, applied=applied, view=view, _rows=None)


# ------------------------------------------------------------------ API
@bp.get("/api/reports")
@require("reports", "view")
def list_reports():
    db, user, perms = get_db(), current_user(), g.perms
    view = viewable_keys(db, user)
    fld = {f["field_key"]: f for f in forms.load_fields(db, forms.current_version_id(db), active_only=False)}
    opt = lambda k: fld[k]["options"] if k in view and k in fld else []  # noqa: E731
    where, params = scope(user, perms)
    rec = db.execute(f"SELECT DISTINCT u.id, u.full_name FROM users u JOIN candidates c ON c.created_by=u.id WHERE {' AND '.join(where)} ORDER BY u.full_name", params).fetchall()
    out = {"recruiters": [{"id": r["id"], "name": r["full_name"]} for r in rec], "departments": opt("department"),
           "business_heads": opt("business_head"), "managers": sorted(set(opt("reporting_manager_1")) | set(opt("reporting_manager_2"))),
           "statuses": [{"key": k, "label": v} for k, v in STATUS_LABEL.items()],
           "onboarding": [{"key": k, "label": ob.STATE_LABEL[k]} for k in (["under_process", "complete"] + (["blocked"] if sees_bgv(user, perms) else []))],
           "asset_statuses": [{"key": k, "label": ASSET_LABEL[k]} for k in ASSET_STATUSES] if can(perms, "assets", "view") else [],
           "bgv": [{"key": k, "label": k.replace("_", " ").title()} for k in ("pending", "positive", "negative", "not_required")] if sees_bgv(user, perms) else []}
    return jsonify(reports=[{"key": r["key"], "title": r["title"], "group": r["group"], "description": r["desc"]} for r in REPORTS if allowed(user, perms, r)],
                   options=out, can_export=can(perms, "reports", "export") or is_super(user))


def _get_report(key):
    rep = BY_KEY.get(key)
    if not rep:
        raise ApiError("Unknown report.", 404)
    if not allowed(current_user(), g.perms, rep):
        raise ApiError("You do not have permission for this report.", 403)
    return rep


@bp.get("/api/reports/<key>")
@require("reports", "view")
def show_report(key):
    rep, db = _get_report(key), get_db()
    ctx = make_ctx(db, current_user(), g.perms, request.args)
    rows = rep["fn"](ctx)
    db.commit()
    page = max(int(request.args["page"]), 1) if request.args.get("page", "").isdigit() else 1
    per = min(int(request.args["per_page"]), 200) if request.args.get("per_page", "").isdigit() else 50
    return jsonify(key=key, title=rep["title"], description=rep["desc"], columns=[{"key": k, "label": l, "type": t} for k, l, t in rep["columns"]],
                   rows=rows[(page - 1) * per:page * per], total=len(rows), page=page, per_page=per, filters=ctx.applied)


def _safe(v):
    """Neutralise spreadsheet formula injection: text starting with = + - @ must stay text."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def _cell(v, typ):
    if v is None or v == "":
        return None
    try:
        if typ == "date":
            return datetime.strptime(str(v)[:10], "%Y-%m-%d")
        if typ == "datetime":
            return datetime.strptime(str(v)[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
        if typ == "int":
            return int(v)
    except ValueError:
        pass
    return _safe(v if not isinstance(v, (list, dict)) else json.dumps(v))


@bp.get("/api/reports/<key>/export")
@require("reports", "export")
def export_report(key):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    rep, db, user = _get_report(key), get_db(), current_user()
    ctx = make_ctx(db, user, g.perms, request.args)
    rows = rep["fn"](ctx)
    if len(rows) > EXPORT_ROW_CAP:
        raise ApiError(f"This report has {len(rows)} rows. Narrow the filters (limit {EXPORT_ROW_CAP}).", 422)
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    ws.append([label for _k, label, _t in rep["columns"]])
    for c in ws[1]:
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0F2A4A"), Alignment(vertical="center")
    for r in rows:
        ws.append([_cell(r.get(k), t) for k, _l, t in rep["columns"]])
    for i, (_k, label, t) in enumerate(rep["columns"], 1):
        letter = get_column_letter(i)
        ws.column_dimensions[letter].width = max(12, min(40, len(label) + 4))
        if t in ("date", "datetime"):
            for cell in ws[letter][1:]:
                cell.number_format = "DD-MMM-YYYY" if t == "date" else "DD-MMM-YYYY HH:MM"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    info = wb.create_sheet("Filters")
    info.append(["Report", rep["title"]]); info.append(["Exported by", _safe(user["full_name"])]); info.append(["Exported at (UTC)", now()])
    info.append(["Rows", len(rows)])
    for k, v in ctx.applied.items():
        info.append([k, _safe(v)])
    if not ctx.applied:
        info.append(["Filters", "None"])
    info.column_dimensions["A"].width, info.column_dimensions["B"].width = 22, 40
    buf = io.BytesIO()
    wb.save(buf)
    log_audit(db, user, "report_exported", key, {"rows": len(rows), "filters": dict(ctx.applied)})
    db.commit()
    return Response(buf.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="hrconnect-{key}-{date.today():%Y%m%d}.xlsx"', "Cache-Control": "no-store"})


# ------------------------------------------------------------------ dashboard charts
@bp.get("/api/dashboard/charts")
@require("reports", "view")
def dashboard_charts():
    db, user, perms = get_db(), current_user(), g.perms
    ctx = make_ctx(db, user, perms, {})
    rows = base_rows(ctx)
    live = [r for r in rows if r["status"] != "dropped"]
    dep = Counter((r["department"] or "—") for r in live)
    month = Counter(r["doj"][:7] for r in live)
    today = date.today()
    months = []
    y, m = today.year, today.month - 3
    for _ in range(9):                                                 # three months back, this month, five ahead
        yy, mm = y + (m - 1) // 12, (m - 1) % 12 + 1
        months.append(f"{yy:04d}-{mm:02d}")
        m += 1
    out = {"departments": [{"label": k, "count": v} for k, v in sorted(dep.items(), key=lambda x: -x[1])],
           "monthly": [{"label": k, "count": month.get(k, 0)} for k in months]}
    if can(perms, "candidates", "view_all") or is_super(user):
        rc = Counter(r["recruiter"] for r in rows)
        out["recruiters"] = [{"label": k, "count": v} for k, v in sorted(rc.items(), key=lambda x: -x[1])]
    if can(perms, "assets", "assign"):
        w, p = scope(user, perms)
        w.append("c.status!='dropped'")
        out["associates"] = [{"label": r["n"], "count": r["c"]} for r in db.execute(
            "SELECT au.full_name n, COUNT(*) c FROM asset_request_items i JOIN candidates c ON c.id=i.candidate_id JOIN users au ON au.id=i.assigned_to "
            f"WHERE {' AND '.join(w)} AND i.status NOT IN ('provided','not_applicable') GROUP BY au.full_name ORDER BY c DESC", p)]
    db.commit()
    return jsonify(out)
