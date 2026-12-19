"""Load check: fill a throw-away database with realistic volume, then time every list, dashboard and report.
   python tests/perf_check.py [candidates=1500]      (uses an on-disk SQLite file; set HRC_TEST_PG_URL to time PostgreSQL)
Budget: every request under 1.5 s. Exit code 1 when any request is over budget."""
import os
import random
import sys
import tempfile
import time
from datetime import date, timedelta

os.environ["HRC_TEST_FAST_HASH"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from hrconnect import create_app  # noqa: E402
from hrconnect.db import connect  # noqa: E402
from hrconnect.seed import seed_dev_users, DEV_PASSWORD  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
H = {"X-Requested-With": "HRConnect"}
BUDGET = 1.5
random.seed(7)
url = os.environ.get("HRC_TEST_PG_URL")
target = url or os.path.join(tempfile.mkdtemp(), "perf.db")
if url:
    d = connect(url); d.execute("DROP SCHEMA public CASCADE"); d.execute("CREATE SCHEMA public"); d.commit(); d.close()
app = create_app({"DATABASE": target, "TESTING": True, "SECRET_KEY": "x" * 40})
with app.app_context():
    db = connect(target); seed_dev_users(db); db.close()


def client(u):
    c = app.test_client()
    assert c.post("/api/login", json={"username": u, "password": DEV_PASSWORD}, headers=H).status_code == 200
    return c


rec, head, hradm, itadm, adm, itas = (client(u) for u in ("recruiter1", "hrhead", "hradmin1", "itadmin", "admin", "itassoc1"))
rec2 = client("recruiter2")
DEPS = ["IT", "HR", "Finance", "Sales", "Operations", "US Staffing", "Marketing", "Support"]
t0 = time.time()
cats = {c["key"]: c["id"] for c in rec.get("/api/asset-categories").get_json()["items"]}
ids = []
for i in range(N):
    who = rec if i % 2 == 0 else rec2
    v = {"candidate_name": f"Load Test {i}", "mobile_number": f"9{i:09d}", "email_id": f"load{i}@example.com",
         "date_of_joining": (date.today() + timedelta(days=random.randint(-30, 60))).isoformat(), "offered_designation": "Analyst",
         "department": random.choice(DEPS), "highest_qualification": "Graduate", "offered_annual_ctc": 500000 + i, "current_annual_ctc": 400000,
         "naps_nats": "No", "business_head": "Business Head 1", "reporting_manager_1": "Manager A", "mode_of_work": "Hybrid",
         "bgv_required": random.choice(["Yes", "No"])}
    r = who.post("/api/candidates", json={"values": v}, headers=H)
    assert r.status_code == 201, r.get_json()
    ids.append(r.get_json()["id"])
print(f"created {N} candidates in {time.time() - t0:.1f}s")
t0 = time.time()
for i, cid in enumerate(ids):
    if i % 10 == 0:
        continue                                           # leave 10% pending approval
    head.post(f"/api/candidates/{cid}/decision", json={"decision": "approve"}, headers=H)
    if i % 3 == 0:
        rec.post(f"/api/candidates/{cid}/asset-requests", json={"items": [{"category_id": cats[k], "required": True} for k in ("laptop", "sim", "mouse")]}, headers=H)
    if i % 4 == 0:
        hradm.post(f"/api/candidates/{cid}/employee-code", json={"employee_code": f"E{i:05d}"}, headers=H)
    if i % 17 == 0 and i % 10:
        head.post(f"/api/candidates/{cid}/drop", json={"reason": "Other", "remarks": "load test drop"}, headers=H)
print(f"approved / requested / coded in {time.time() - t0:.1f}s")

checks = [(head, "/api/candidates?per_page=15"), (head, "/api/candidates?q=Load%20Test%201&per_page=15"), (head, "/api/candidates?status=approved&sort=doj"),
          (head, "/api/approvals"), (head, "/api/dashboard"), (hradm, "/api/dashboard/employee"), (itadm, "/api/dashboard/assets"), (head, "/api/dashboard/charts"),
          (itadm, "/api/assets/candidates"), (itadm, "/api/assets/items?open=1"), (itadm, "/api/email-tasks"), (hradm, "/api/onboarding"),
          (hradm, "/api/onboarding?state=under_process"), (head, "/api/bgv"), (adm, "/api/audit"), (head, "/api/notifications")]
for key in ("recruiter_wise", "monthly_joining", "department_wise", "business_head_wise", "upcoming_joining", "dropped", "approval_pending",
            "asset_allocation", "asset_pending", "code_pending", "email_pending", "onboarding_completion", "onboarding_pending", "bgv_status"):
    checks.append((adm, f"/api/reports/{key}"))
checks += [(adm, "/api/reports/onboarding_completion/export"), (adm, "/api/reports/asset_allocation/export"), (adm, "/api/reports/it_associate_tasks")]
slow, worst = [], 0
t = time.time()
adm.get("/api/reports/it_associate_tasks/export")          # first export after a restart also loads the Excel library
print(f"\nfirst Excel export after start (loads the library, tiny report): {time.time() - t:.2f}s")
print(f"\n{'seconds':>8}  request")
for c, u in checks:
    t = time.time()
    r = c.get(u)
    dt = time.time() - t
    worst = max(worst, dt)
    flag = "  <-- OVER BUDGET" if dt > BUDGET else ""
    if r.status_code != 200:
        flag += f"  HTTP {r.status_code}"
    if dt > BUDGET or r.status_code != 200:
        slow.append(u)
    print(f"{dt:8.2f}  {u}{flag}")
print(f"\nrows: {len(ids)} candidates | worst request {worst:.2f}s | budget {BUDGET}s")
sys.exit(1 if slow else 0)
