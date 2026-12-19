"""How much memory does one HR Connect worker use?  python tests/measure_memory.py
Starts the app on a throw-away database, uses the main screens and one Excel export, and prints the process memory after each stage.
(This is the app itself. Gunicorn adds a few MB per worker, and the Caddy and Docker pieces use memory on top.)"""
import os
import sys
import tempfile

os.environ["HRC_TEST_FAST_HASH"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import psutil  # noqa: E402
from hrconnect import create_app  # noqa: E402
from hrconnect.db import connect  # noqa: E402
from hrconnect.seed import seed_dev_users, DEV_PASSWORD  # noqa: E402

H = {"X-Requested-With": "HRConnect"}
proc = psutil.Process()
mb = lambda: proc.memory_info().rss / 1048576  # noqa: E731
print(f"python started                       {mb():6.0f} MB")
target = os.path.join(tempfile.mkdtemp(), "m.db")
app = create_app({"DATABASE": target, "TESTING": True, "SECRET_KEY": "x" * 40})
with app.app_context():
    db = connect(target); seed_dev_users(db); db.close()
print(f"app created                          {mb():6.0f} MB")
c = app.test_client()
c.post("/api/login", json={"username": "admin", "password": DEV_PASSWORD}, headers=H)
rec = app.test_client(); rec.post("/api/login", json={"username": "recruiter1", "password": DEV_PASSWORD}, headers=H)
for i in range(300):
    rec.post("/api/candidates", json={"values": {
        "candidate_name": f"Person {i}", "mobile_number": f"9{i:09d}", "email_id": f"p{i}@example.com", "date_of_joining": "2027-02-01",
        "offered_designation": "Analyst", "department": "IT", "highest_qualification": "Graduate", "offered_annual_ctc": 500000,
        "naps_nats": "No", "business_head": "Business Head 1", "reporting_manager_1": "Manager A", "mode_of_work": "Hybrid", "bgv_required": "No"}}, headers=H)
print(f"after adding 300 candidates          {mb():6.0f} MB")
for url in ("/api/dashboard", "/api/dashboard/charts", "/api/candidates?per_page=50", "/api/reports/recruiter_wise", "/api/reports/onboarding_completion"):
    c.get(url)
print(f"after opening dashboard and reports  {mb():6.0f} MB")
r = c.get("/api/reports/onboarding_completion/export")
print(f"after one Excel export ({len(r.data) // 1024} KB file)   {mb():6.0f} MB   <- the peak to plan for")
