"""Live walkthrough against a running server (python manage.py run). Uses HTTP only."""
import json
import sys
import urllib.request
import http.cookiejar

BASE = "http://127.0.0.1:5050"
PW = "HrConnect#2026"


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method, path, body=None):
        req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "X-Requested-With": "HRConnect"})
        try:
            r = self.op.open(req)
            return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def login(self, u):
        s, d = self.call("POST", "/api/login", {"username": u, "password": PW})
        assert s == 200, d
        return self


def step(n, text, ok):
    print(f"{'PASS' if ok else 'FAIL'}  {n}. {text}")
    if not ok:
        sys.exit(1)


rec, head, it, admin = (Client().login(u) for u in ("recruiter1", "hrhead", "itassoc1", "admin"))
import time
tag = str(int(time.time()))[-6:]
vals = {"candidate_name": "Demo Candidate " + tag, "mobile_number": "98" + tag + "01", "email_id": f"demo{tag}@example.com",
        "date_of_joining": "2026-12-28", "offered_designation": "Data Analyst", "department": "US Staffing",
        "highest_qualification": "Graduate", "offered_annual_ctc": 720000, "current_annual_ctc": 600000, "naps_nats": "No",
        "business_head": "Business Head 1", "reporting_manager_1": "Manager A", "mode_of_work": "Hybrid",
        "bgv_required": "Yes", "bgv_remarks": "Standard check", "us_staffing_apps": ["VIOP", "Ciepal"]}
s, d = rec.call("POST", "/api/candidates", {"values": vals})
step(1, f"Recruiter submits candidate -> {d.get('code')}", s == 201)
cid = d["id"]
s, d = head.call("GET", "/api/notifications")
step(2, "HR Head receives a notification", d["unread"] >= 1)
s, d = it.call("GET", f"/api/candidates/{cid}")
step(3, "IT Associate cannot open an unapproved candidate (404)", s == 404)
s, d = head.call("POST", f"/api/candidates/{cid}/decision", {"decision": "send_back"})
step(4, "Send back without remarks is refused (422)", s == 422)
s, d = head.call("POST", f"/api/candidates/{cid}/decision", {"decision": "send_back", "remarks": "Please confirm CTC"})
step(5, "HR Head sends back with remarks", s == 200)
vals["offered_annual_ctc"] = 750000
s, d = rec.call("PUT", f"/api/candidates/{cid}", {"values": vals})
step(6, "Recruiter corrects CTC", s == 200)
s, d = rec.call("POST", f"/api/candidates/{cid}/resubmit")
step(7, "Recruiter resubmits", s == 200)
s, d = head.call("POST", f"/api/candidates/{cid}/decision", {"decision": "approve"})
step(8, "HR Head approves", s == 200 and d["status"] == "approved")
s, d = it.call("GET", f"/api/candidates/{cid}")
step(9, "IT Associate now sees the candidate, without any CTC", s == 200 and "offered_annual_ctc" not in d["values"]
     and "hike_percentage" not in d["values"])
s, d = head.call("GET", f"/api/candidates/{cid}")
step(10, f"HR Head sees CTC and calculations (monthly={d['values']['offered_monthly_ctc']}, hike={d['values']['hike_percentage']}%)",
     d["values"]["offered_monthly_ctc"] == 62500.0 and d["values"]["hike_percentage"] == 25.0)
s, d = admin.call("POST", f"/api/candidates/{cid}/confidential-note", {"note": "Internal"})
s, d = head.call("GET", f"/api/candidates/{cid}/activity")
names = [a["activity"] for a in d["items"]]
step(11, "HR Head timeline hides the confidential Super Admin entry", "Confidential Super Admin Note" not in names)
print("\nTimeline seen by HR Head:")
for a in d["items"]:
    print(f"  - {a['created_at']}  {a['activity']}  [{a['user_name']} / {a['user_role']}]  {a['previous_status'] or ''}->{a['new_status'] or ''}")

# ---------------- Phase 3: assets ----------------
itadm = Client().login("itadmin")
s, d = rec.call("GET", "/api/asset-categories")
cats = {c["key"]: c["id"] for c in d["items"]}
items = [{"category_id": i, "required": k in ("laptop", "sim", "flowace", "geotagging", "talentrecruit")} for k, i in cats.items()]
s, d = rec.call("POST", f"/api/candidates/{cid}/asset-requests", {"items": items, "notes": "Needed on joining day"})
step(12, f"Recruiter raises asset request {d.get('code')} (5 assets)", s == 201)
s, d = itadm.call("GET", "/api/notifications")
step(13, "IT Admin is notified immediately", any(n["title"] == "New asset request" for n in d["items"]))
s, d = it.call("GET", "/api/assets/items")
step(14, "IT Associate sees nothing until work is assigned", d["total"] == 0)
s, d = itadm.call("GET", "/api/assets/items")
ids = {i["asset_name"]: i["id"] for i in d["items"]}
s, me = it.call("GET", "/api/me")
s, d = itadm.call("POST", "/api/assets/assign", {"item_ids": [ids["Laptop"], ids["SIM"], ids["Flowace"]], "assignee_id": me["user"]["id"]})
step(15, "IT Admin assigns Laptop, SIM and Flowace to the IT Associate", s == 200 and d["updated"] == 3)
s, d = it.call("PUT", f"/api/assets/items/{ids['Laptop']}", {"status": "provided"})
step(16, "Laptop 'Provided' without serial number is refused (422)", s == 422)
s, d = it.call("PUT", f"/api/assets/items/{ids['Laptop']}", {"status": "provided", "serial_number": "LNV-" + tag})
step(17, "IT Associate provides the laptop with serial number", s == 200)
s, d = it.call("PUT", f"/api/assets/items/{ids['SIM']}", {"status": "arranged", "serial_number": "8991" + tag})
step(18, "IT Associate marks SIM as arranged", s == 200)
s, d = rec.call("GET", f"/api/candidates/{cid}/assets")
st = {i["asset_name"]: i["status"] for i in d["items"]}
step(19, f"Recruiter sees each asset's own status: {st}", st["Laptop"] == "provided" and st["SIM"] == "arranged" and st["Geotagging"] == "requested")
s, d = it.call("GET", f"/api/candidates/{cid}/activity")
blob = json.dumps(d)
step(20, "IT timeline shows asset work but not HR Head remarks", "Laptop Status Updated to Provided" in blob and "Please confirm CTC" not in blob)
s, d = head.call("GET", f"/api/candidates/{cid}/activity")
step(21, "HR Head still sees the send-back remarks", "Please confirm CTC" in json.dumps(d))
print("\nAll steps passed.")
