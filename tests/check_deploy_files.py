"""Static checks of the Oracle deployment files (no Docker or Oracle needed).  python tests/check_deploy_files.py"""
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, "deploy", "oracle")
bad = []


def check(ok, text):
    print(("OK    " if ok else "FAIL  ") + text)
    if not ok:
        bad.append(text)


# 1. line endings: Linux files must not contain carriage returns
for name in ("setup.sh", "docker-compose.yml", "Caddyfile", ".env.example"):
    data = open(os.path.join(D, name), "rb").read()
    check(b"\r" not in data, f"{name} has Linux line endings")

# 2. shell syntax (needs any bash, for example the one that comes with Git for Windows)
bash = shutil.which("bash") or next((p for p in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe") if os.path.exists(p)), None)
if bash:
    r = subprocess.run([bash, "-n", os.path.join(D, "setup.sh")], capture_output=True, text=True)
    check(r.returncode == 0, "setup.sh passes the shell syntax check" + ("" if r.returncode == 0 else ": " + r.stderr.strip()[:200]))
else:
    print("SKIP  no bash found, setup.sh syntax not checked")

# 3. compose structure
try:
    import yaml
    c = yaml.safe_load(open(os.path.join(D, "docker-compose.yml"), encoding="utf-8"))
    app, caddy = c["services"]["app"], c["services"]["caddy"]
    check(os.path.isfile(os.path.normpath(os.path.join(D, app["build"]["context"], "Dockerfile"))), "compose build context points at the folder with the Dockerfile")
    check("ports" not in app and app.get("expose") == ["8000"], "the app is not published to the internet (only Caddy is)")
    check(caddy["ports"] == ["80:80", "443:443"], "Caddy publishes 80 and 443")
    env = app["environment"]
    check(env["HRC_ENV"] == "production" and env["HRC_SECURE_COOKIES"] == "1" and env["HRC_PROXY_HOPS"] == "1", "production, secure cookies and one proxy hop are set")
    check(caddy["depends_on"]["app"]["condition"] == "service_healthy", "Caddy waits until the app is healthy")
except ImportError:
    print("SKIP  PyYAML not installed, compose structure not checked (pip install pyyaml)")

# 4. every variable the app needs is in .env.example, and the Caddyfile uses the same name compose passes
example = open(os.path.join(D, ".env.example"), encoding="utf-8").read()
names = set(re.findall(r"^([A-Z_]+)=", example, re.M))
needed = {"SITE_ADDRESS", "DATABASE_URL", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "HRC_SECRET_KEY", "WEB_CONCURRENCY"}
check(needed <= names, f".env.example lists every needed setting (missing: {sorted(needed - names) or 'none'})")
check("{$SITE_ADDRESS}" in open(os.path.join(D, "Caddyfile"), encoding="utf-8").read(), "Caddyfile reads SITE_ADDRESS")
check(not re.search(r"sb_secret_[A-Za-z0-9_\-]{12,}|postgresql://[^:\s]+:(?!YOURPASSWORD)[^@\s]{6,}@", example), "no real key or password in .env.example")

# 5. the image must not carry deployment helpers or secrets
di = open(os.path.join(ROOT, ".dockerignore"), encoding="utf-8").read()
check(all(x in di for x in (".env", "instance/", "deploy/", "tests/")), ".dockerignore keeps .env, instance, deploy and tests out of the image")
sys.exit(1 if bad else 0)
