"""Reference data (roles, modules, default permissions, candidate form) and optional dev users."""
import json


from .db import now

ROLES = [
    ("super_admin", "Super Admin", []),
    ("hr_head", "HR Head", []),
    ("hr_admin", "HR Admin", []),
    ("hr_recruiter", "HR Recruiter", []),
    ("it_admin", "IT Admin", ["pending_approval", "sent_back", "rejected"]),
    ("it_associate", "IT Associate", ["pending_approval", "sent_back", "rejected"]),
]
MODULES = [
    ("dashboard", "Dashboard", 1), ("candidates", "Candidate Management", 2), ("approvals", "HR Approvals", 3),
    ("assets", "Asset Management", 4), ("it_email", "IT & Email Management", 5),
    ("onboarding", "Employee Onboarding", 6), ("bgv", "BGV Management", 7), ("reports", "Reports & Analytics", 8),
    ("users", "User Management", 9), ("settings", "Settings", 10), ("form_builder", "Custom Form Builder", 11),
]
IMPLEMENTED = {"dashboard", "candidates", "approvals", "assets", "it_email", "onboarding", "bgv", "reports", "form_builder", "users", "settings"}
DEFAULT_PERMS = {
    "hr_head": {"dashboard": ["view"], "candidates": ["view", "view_all", "export", "delete"], "approvals": ["view", "approve"],
                "assets": ["view"], "it_email": ["view"], "onboarding": ["view"], "bgv": ["view", "edit"],
                "reports": ["view", "export"]},
    "hr_admin": {"dashboard": ["view"], "candidates": ["view", "view_all", "edit", "edit_all", "delete"],
                 "assets": ["view", "create", "edit"], "it_email": ["view"], "onboarding": ["view", "edit"],
                 "bgv": ["view"], "reports": ["view", "export"]},
    "hr_recruiter": {"dashboard": ["view"], "candidates": ["view", "create", "edit"], "assets": ["view", "create"],
                     "onboarding": ["view"], "reports": ["view"]},
    "it_admin": {"dashboard": ["view"], "candidates": ["view", "view_all"], "assets": ["view", "edit", "assign"],
                 "it_email": ["view", "edit", "assign"], "onboarding": ["view"], "reports": ["view"]},
    "it_associate": {"dashboard": ["view"], "candidates": ["view", "view_all"], "assets": ["view", "edit"],
                     "it_email": ["view", "edit"]},
}
IT = ["it_admin", "it_associate"]
HR_ROLES = ["super_admin", "hr_head", "hr_admin", "hr_recruiter"]
YN = {"yesno"}


def F(key, label, ftype, section, req=0, system=0, options=None, cond=None, view=None, edit=None, val=None):
    return dict(field_key=key, label=label, field_type=ftype, section=section, is_required=req, is_system=system,
                options=options or [], condition=cond, view_roles=view or [], edit_roles=edit or [],
                validation=val or {})


DEFAULT_CANDIDATE_FIELDS = [
    F("candidate_name", "Candidate Name", "text", "Basic Details", 1, 1),
    F("mobile_number", "Mobile Number", "phone", "Basic Details", 1, 1),
    F("email_id", "Email ID", "email", "Basic Details", 1, 1),
    F("date_of_joining", "Date of Joining", "date", "Basic Details", 1, 1),
    F("offered_designation", "Offered Designation", "text", "Basic Details", 1),
    F("department", "Department", "dropdown", "Basic Details", 1,
      options=["IT", "HR", "Finance", "Sales", "Operations", "US Staffing", "Marketing", "Support"]),
    F("highest_qualification", "Highest Qualification", "dropdown", "Basic Details", 1,
      options=["10th", "12th", "Diploma", "Graduate", "Post Graduate", "Doctorate", "Other"]),
    F("offered_annual_ctc", "Offered Annual CTC", "currency", "Compensation", 1, 1, view=HR_ROLES),
    F("offered_monthly_ctc", "Offered Monthly CTC", "calculated", "Compensation", view=HR_ROLES),
    F("current_annual_ctc", "Current Annual CTC", "currency", "Compensation", view=HR_ROLES),
    F("hike_percentage", "Hike Percentage", "percentage", "Compensation", view=HR_ROLES),
    F("naps_nats", "NAPS/NATS", "yesno", "Organisation", 1),
    F("naps_nats_details", "Apprenticeship Details", "textarea", "Organisation", 1,
      cond={"field": "naps_nats", "op": "eq", "value": "Yes"}),
    F("business_head", "Business Head", "dropdown", "Organisation", 1, options=["Business Head 1", "Business Head 2"]),
    F("reporting_manager_1", "Reporting Manager 1", "dropdown", "Organisation", 1,
      options=["Manager A", "Manager B", "Manager C"]),
    F("reporting_manager_2", "Reporting Manager 2", "dropdown", "Organisation", 0,
      options=["Manager A", "Manager B", "Manager C"]),
    F("mode_of_work", "Mode of Work", "dropdown", "Organisation", 1,
      options=["Work from Office", "Hybrid", "Remote", "Field"]),
    F("us_staffing_apps", "US Staffing Applications", "multiselect", "Organisation", 0,
      options=["VIOP", "Ciepal"], cond={"field": "department", "op": "eq", "value": "US Staffing"}),
    F("bgv_required", "BGV Required", "yesno", "Verification", 1),
    F("bgv_remarks", "BGV Remarks", "textarea", "Verification", 0, view=HR_ROLES,
      cond={"field": "bgv_required", "op": "eq", "value": "Yes"}),
    F("additional_remarks", "Additional Remarks", "textarea", "Verification", 0, view=HR_ROLES),
]


def insert_form_version(db, form_key, name, fields, user_id=None):
    row = db.execute("SELECT id FROM form_definitions WHERE form_key=?", (form_key,)).fetchone()
    if row:
        fid = row["id"]
    else:
        fid = db.insert("INSERT INTO form_definitions(form_key,name) VALUES(?,?)", (form_key, name))
    vno = (db.execute("SELECT COALESCE(MAX(version_no),0) m FROM form_versions WHERE form_id=?", (fid,)).fetchone()["m"]) + 1
    vid = db.insert("INSERT INTO form_versions(form_id,version_no,created_by,created_at) VALUES(?,?,?,?)",
                    (fid, vno, user_id, now()))
    for i, f in enumerate(fields):
        db.execute(
            "INSERT INTO form_fields(version_id,field_key,label,field_type,section,is_required,is_system,is_active,"
            "sort_order,options,condition,validation,view_roles,edit_roles) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (vid, f["field_key"], f["label"], f["field_type"], f["section"], f["is_required"], f["is_system"],
             f.get("is_active", 1), i, json.dumps(f["options"]),
             json.dumps(f["condition"]) if f["condition"] else None, json.dumps(f["validation"]),
             json.dumps(f["view_roles"]), json.dumps(f["edit_roles"])))
    db.execute("UPDATE form_definitions SET current_version_id=? WHERE id=?", (vid, fid))
    return vid


def seed_reference(db):
    db.execute("UPDATE modules SET implemented=1 WHERE key IN (" + ",".join("?" * len(IMPLEMENTED)) + ")", tuple(IMPLEMENTED))
    db.commit()
    if db.execute("SELECT 1 FROM roles LIMIT 1").fetchone():
        return False
    for k, n, hidden in ROLES:
        db.execute("INSERT INTO roles(key,name,hidden_statuses) VALUES(?,?,?)", (k, n, json.dumps(hidden)))
    for k, n, o in MODULES:
        db.execute("INSERT INTO modules(key,name,sort_order,implemented) VALUES(?,?,?,?)",
                   (k, n, o, 1 if k in IMPLEMENTED else 0))
    for role, mods in DEFAULT_PERMS.items():
        for m, acts in mods.items():
            for a in acts:
                db.execute("INSERT INTO role_permissions VALUES(?,?,?)", (role, m, a))
    db.execute("INSERT INTO system_configurations(key,value,updated_at) VALUES(?,?,?)",
               ("duplicate_check", json.dumps({"enabled": True, "fields": ["email", "mobile"]}), now()))
    insert_form_version(db, "candidate", "Candidate Form", DEFAULT_CANDIDATE_FIELDS)
    db.commit()
    return True


ACTIVITIES = [
    ("approval", "HR Head Approval", ["hr_head"], "approval"),
    ("assets", "Required Asset Allocation", ["it_admin", "it_associate"], "assets"),
    ("employee_code", "Employee Code Update", ["hr_admin"], "employee_code"),
    ("email", "Official Email Creation", ["it_admin", "it_associate"], "email"),
    ("induction", "Employee Induction", ["hr_admin", "hr_head"], "manual"),
    ("hr_one", "HR One Creation", ["hr_admin", "hr_head"], "manual"),
    ("talentrecruit", "TalentRecruit Training", ["super_admin"], "manual"),
    ("bgv", "BGV Status", ["hr_head"], "bgv"),
]
DROP_REASONS = ["Candidate declined the offer", "Accepted another offer", "Not reachable", "Personal reasons",
                "Relocation issue", "Background verification issue", "Offer withdrawn by company", "Other"]


def sync_default_permissions(db):
    """Add default role grants that an older database is missing. Never removes or changes a grant.
    Returns the list of grants it added, so an administrator can see exactly what changed."""
    have = {(r["role_key"], r["module_key"], r["action"]) for r in db.execute("SELECT * FROM role_permissions")}
    added = []
    for role, mods in DEFAULT_PERMS.items():
        for m, acts in mods.items():
            for a in acts:
                if (role, m, a) not in have:
                    db.execute("INSERT INTO role_permissions VALUES(?,?,?)", (role, m, a))
                    added.append(f"{role}: {m}.{a}")
    db.commit()
    return added


def seed_onboarding(db):
    if not db.execute("SELECT 1 FROM onboarding_activities LIMIT 1").fetchone():
        for i, (k, n, roles, src) in enumerate(ACTIVITIES):
            db.execute("INSERT INTO onboarding_activities(key,name,responsible_roles,source,sort_order,created_at) VALUES(?,?,?,?,?,?)",
                       (k, n, json.dumps(roles), src, i, now()))
    if not db.execute("SELECT 1 FROM system_configurations WHERE key=?", ("drop_reasons",)).fetchone():
        db.execute("INSERT INTO system_configurations(key,value,updated_at) VALUES(?,?,?)",
                   ("drop_reasons", json.dumps(DROP_REASONS), now()))
    db.commit()


def seed_assets(db):
    from .api_assets import seed_categories
    seed_categories(db)
    db.commit()
    return True


def create_user(db, username, full_name, email, role_key, password):
    from . import auth_provider
    pw_hash, auth_id = auth_provider.create_credentials(email.lower(), password)
    t = now()
    return db.insert(
        "INSERT INTO users(username,full_name,email,password_hash,auth_user_id,role_key,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
        (username.lower(), full_name, email.lower(), pw_hash, auth_id, role_key, t, t))


DEV_PASSWORD = "HrConnect#2026"
DEV_USERS = [
    ("admin", "Super Admin", "admin@example.test", "super_admin"),
    ("hrhead", "Hema Head", "hrhead@example.test", "hr_head"),
    ("hradmin1", "Asha Admin", "hradmin1@example.test", "hr_admin"),
    ("hradmin2", "Arun Admin", "hradmin2@example.test", "hr_admin"),
    ("recruiter1", "Ravi Recruiter", "recruiter1@example.test", "hr_recruiter"),
    ("recruiter2", "Rina Recruiter", "recruiter2@example.test", "hr_recruiter"),
    ("recruiter3", "Rohan Recruiter", "recruiter3@example.test", "hr_recruiter"),
    ("itadmin", "Ishan IT Admin", "itadmin@example.test", "it_admin"),
    ("itassoc1", "Isha IT Associate", "itassoc1@example.test", "it_associate"),
]


def seed_dev_users(db):
    for u, n, e, r in DEV_USERS:
        if not db.execute("SELECT 1 FROM users WHERE username=?", (u,)).fetchone():
            create_user(db, u, n, e, r, DEV_PASSWORD)
    db.commit()
