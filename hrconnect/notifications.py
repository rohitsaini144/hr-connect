"""Central notification engine. Every in-app notification is raised through fire(), which asks the
Super Admin-configured rule for that event who should receive it. Nothing else decides recipients.

Confidential events (approval remarks, BGV, blocked onboarding) can never reach IT roles, whatever the rule says.
"""
import json
from datetime import date, timedelta

from .db import now

# key, label, confidential, default roles, notify_owner, notify_assignees
EVENTS = [
    ("candidate_submitted", "New candidate submitted for approval", True, ["hr_head"], False, False),
    ("candidate_resubmitted", "Candidate corrected and resubmitted", True, ["hr_head"], False, False),
    ("candidate_approved", "Candidate approved", False, ["hr_admin"], True, False),
    ("candidate_rejected", "Candidate rejected", True, ["hr_admin"], True, False),
    ("candidate_sent_back", "Candidate sent back for correction", True, ["hr_admin"], True, False),
    ("asset_requested", "New asset request raised", False, ["it_admin"], False, False),
    ("asset_updated", "Asset status updated", False, ["hr_admin", "it_admin"], True, False),
    ("asset_assigned", "Asset task assigned to an IT user", False, [], False, True),
    ("employee_code_entered", "Employee Code entered (email creation pending)", False, ["it_admin"], False, False),
    ("email_assigned", "Email task assigned to an IT user", False, [], False, True),
    ("email_created", "Official email ID created", False, ["hr_admin"], True, False),
    ("email_modified", "Official email ID modified", False, ["hr_admin"], True, False),
    ("doj_changed", "Date of joining changed", False, ["hr_head", "hr_admin", "it_admin"], True, True),
    ("onboarding_activity_updated", "Onboarding activity updated (induction, HR One, TalentRecruit...)", False, ["hr_admin"], True, False),
    ("bgv_changed", "BGV status changed", True, ["hr_head", "hr_admin"], False, False),
    ("onboarding_complete", "Onboarding completed", False, ["hr_head", "hr_admin"], True, False),
    ("onboarding_blocked", "Onboarding blocked (BGV Negative)", True, ["hr_head", "hr_admin"], False, False),
    ("candidate_dropped", "Candidate marked as dropped", False, ["hr_head", "hr_admin", "it_admin"], True, True),
    ("upcoming_joining", "Upcoming joining reminder", False, ["hr_admin", "it_admin"], True, True),
    ("joining_today", "Joining today reminder", False, ["hr_admin", "it_admin"], True, True),
]
BY_KEY = {e[0]: e for e in EVENTS}


def seed_rules(db):
    """Add rows for events that have none yet. Never overwrites a rule the Super Admin edited."""
    have = {r["event_key"] for r in db.execute("SELECT event_key FROM notification_rules")}
    for key, _label, _conf, roles, owner, assign in EVENTS:
        if key not in have:
            db.execute("INSERT INTO notification_rules(event_key,enabled,roles,notify_owner,notify_assignees,updated_at) VALUES(?,?,?,?,?,?)",
                       (key, 1, json.dumps(roles), 1 if owner else 0, 1 if assign else 0, now()))
    if not db.execute("SELECT 1 FROM system_configurations WHERE key='reminder_days'").fetchone():
        db.execute("INSERT INTO system_configurations(key,value,updated_at) VALUES(?,?,?)", ("reminder_days", "2", now()))
    db.commit()


def blocked_roles(db):
    """Roles that must never receive confidential events (they cannot see approval-stage candidates)."""
    out = set()
    for r in db.execute("SELECT key, hidden_statuses FROM roles"):
        if set(json.loads(r["hidden_statuses"] or "[]")) & {"sent_back", "rejected"}:
            out.add(r["key"])
    return out


def rule(db, event):
    r = db.execute("SELECT * FROM notification_rules WHERE event_key=?", (event,)).fetchone()
    if r:
        return {"enabled": bool(r["enabled"]), "roles": json.loads(r["roles"]), "owner": bool(r["notify_owner"]),
                "assignees": bool(r["notify_assignees"])}
    _k, _l, _c, roles, owner, assign = BY_KEY[event]
    return {"enabled": True, "roles": roles, "owner": owner, "assignees": assign}


def fire(db, event, actor, title, message, candidate_id=None, owner_ids=(), assignee_ids=()):
    """Raise an event. Returns how many notifications were created."""
    rl = rule(db, event)
    if not rl["enabled"]:
        return 0
    ids = set()
    if rl["roles"]:
        marks = ",".join("?" * len(rl["roles"]))
        ids |= {r["id"] for r in db.execute(f"SELECT id FROM users WHERE is_active=1 AND role_key IN ({marks})", rl["roles"])}
    extra = set(owner_ids if rl["owner"] else ()) | set(assignee_ids if rl["assignees"] else ())
    if extra:
        marks = ",".join("?" * len(extra))
        ids |= {r["id"] for r in db.execute(f"SELECT id FROM users WHERE is_active=1 AND id IN ({marks})", list(extra))}
    if actor is not None:
        ids.discard(actor["id"])
    if BY_KEY[event][2] and ids:                     # confidential: drop anyone in an IT-type role
        bad = blocked_roles(db)
        if bad:
            marks = ",".join("?" * len(bad))
            ids -= {r["id"] for r in db.execute(f"SELECT id FROM users WHERE role_key IN ({marks})", list(bad))}
    t = now()
    for uid in ids:
        db.execute("INSERT INTO notifications(user_id,title,message,candidate_id,created_at) VALUES(?,?,?,?,?)",
                   (uid, title, message, candidate_id, t))
    return len(ids)


def reminder_days(db):
    r = db.execute("SELECT value FROM system_configurations WHERE key='reminder_days'").fetchone()
    try:
        return max(1, min(int(json.loads(r["value"])), 14)) if r else 2
    except (ValueError, TypeError):
        return 2


def run_reminders(db, force=False, today=None):
    """Joining reminders. Runs at most once a day (lazily, when someone opens notifications) or on demand."""
    today = today or date.today()
    last = db.execute("SELECT value FROM system_configurations WHERE key='reminders_last_run'").fetchone()
    if not force and last and json.loads(last["value"]) == today.isoformat():
        return 0
    horizon = (today + timedelta(days=reminder_days(db))).isoformat()
    sent = 0
    rows = db.execute("SELECT c.* FROM candidates c LEFT JOIN onboarding_state s ON s.candidate_id=c.id WHERE c.status='approved' "
                      "AND c.archived=0 AND c.doj>=? AND c.doj<=? AND COALESCE(s.status,'under_process')!='complete'",
                      (today.isoformat(), horizon)).fetchall()
    for c in rows:
        todays = c["doj"] == today.isoformat()
        event = "joining_today" if todays else "upcoming_joining"
        title = "Joining today" if todays else "Upcoming joining"
        msg = f"{c['name']} ({c['candidate_code']}) " + ("joins today." if todays else f"joins on {c['doj']}.") + " Check assets, employee code and email."
        if db.execute("SELECT 1 FROM notifications WHERE candidate_id=? AND title=? AND message=?", (c["id"], title, msg)).fetchone():
            continue
        assigned = [r["assigned_to"] for r in db.execute(
            "SELECT assigned_to FROM asset_request_items WHERE candidate_id=? AND assigned_to IS NOT NULL AND status NOT IN ('provided','not_applicable')", (c["id"],))]
        assigned += [r["assigned_to"] for r in db.execute(
            "SELECT assigned_to FROM email_creation_records WHERE candidate_id=? AND assigned_to IS NOT NULL AND status!='created'", (c["id"],))]
        sent += fire(db, event, None, title, msg, c["id"], owner_ids=[c["created_by"]], assignee_ids=assigned)
    db.execute("INSERT INTO system_configurations(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET "
               "value=excluded.value, updated_at=excluded.updated_at", ("reminders_last_run", json.dumps(today.isoformat()), now()))
    return sent
