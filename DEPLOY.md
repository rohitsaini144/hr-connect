# Deploying HR Connect with Supabase: from nothing to live

How the parts fit:

```
Browser  ->  HR Connect web service (Flask + gunicorn, on Render)  ->  Supabase Postgres (data)
                                                                   ->  Supabase Auth (passwords)
```
The browser only talks to your web service. The service holds the Supabase keys, checks passwords with Supabase Auth,
keeps its own signed HTTP-only session, and enforces every permission itself. Supabase tables have Row Level Security
switched on with no policies, so the public Supabase API cannot read them.

**Not yet proven:** these steps have never been run against a real Supabase or Render account (none was available while building).
The app, the SQL and the migrations are tested on a real PostgreSQL server. Treat your first deploy as a rehearsal: do it with
a scratch Supabase project and fake data, then repeat for the real one.

## Step 1. Create the Supabase project
1. supabase.com > **New project**. Pick a region near your users and a strong **database password**. Save it in a password manager.
2. Wait about 2 minutes until it is ready.

## Step 2. Collect four values
| Value | Where in Supabase |
|---|---|
| `SUPABASE_URL` | Project URL (shown on the project's home page, or Project Settings > Data API) |
| `SUPABASE_ANON_KEY` | Project Settings > **API Keys** > tab "Publishable and secret API keys" > the **publishable** key (`sb_publishable_...`). Older projects: the `anon` key. |
| `SUPABASE_SERVICE_ROLE_KEY` | Same page > the **secret** key (`sb_secret_...`). Click Reveal, copy it. Older projects: the `service_role` key. (**secret**) |
| `DATABASE_URL` | **Connect** > **Session pooler** string, with your database password in place of `[YOUR-PASSWORD]` |

Use the **Session pooler** string. The direct connection is IPv6 only and most hosts cannot reach it.
Special characters in the password (`@ : / ?`) must be percent-encoded in the URL, or pick a password with letters and digits only.

## Step 3. Lock down sign-up
Authentication > Sign In / Providers > Email: turn **off** "Allow new users to sign up". Only admins create users, inside HR Connect.

## Step 4. Rehearse on your own computer
```
cd hr-connect
pip install -r requirements.txt
$env:DATABASE_URL="..."; $env:SUPABASE_URL="..."; $env:SUPABASE_ANON_KEY="..."; $env:SUPABASE_SERVICE_ROLE_KEY="..."
$env:HRC_SECRET_KEY="paste-64-random-characters"       # python -c "import secrets;print(secrets.token_hex(32))"
python manage.py create-superadmin                      # asks for username, name, email, password
python manage.py check                                  # every line should say OK, except the ones about production and HTTPS
python manage.py run                                    # http://127.0.0.1:5050
```
The first start creates every table and applies migrations in Supabase by itself (Table Editor shows them).
If you prefer to create them by hand, paste the output of `python manage.py print-schema pg` into the **SQL Editor**. It is safe to run twice.
Sign in, then create the HR Head, HR Admins, Recruiters, IT Admin and IT Associates in **User Management**.
**Never run `seed-dev` against a real project.** It makes users with a known password. In production it refuses to run.

## Step 5. Put the code in a private Git repository
Create a private GitHub repo and push the `hr-connect` folder. `.gitignore` already keeps `.env`, the local database and keys out.
The included `.github/workflows/ci.yml` runs all tests on SQLite and PostgreSQL and scans dependencies on every push.

## Step 6. Deploy on Render
**Fast way (blueprint):** Render > **New** > **Blueprint** > pick the repo. It reads `render.yaml`, creates the service with the right
settings and asks you for the four Supabase values. `HRC_SECRET_KEY` is generated for you.

**By hand:** **New** > **Web Service** > Docker. Choose a paid instance (free ones sleep). Set Health Check Path to `/healthz`.
Environment variables:

| Name | Value |
|---|---|
| `HRC_ENV` | `production` |
| `HRC_SECURE_COOKIES` | `1` |
| `HRC_PROXY_HOPS` | `1` (Render has one proxy in front) |
| `HRC_SECRET_KEY` | 64 random characters |
| `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY` | from Step 2 |

With `HRC_ENV=production` the app **refuses to start** if cookies are not secure, the secret is short, or the database is not PostgreSQL.
That is on purpose: a half-safe deploy is worse than one that will not start.
Other hosts (Railway, Fly.io, Azure, a VPS) work the same way: run the Dockerfile with the same variables.

## Step 7. Check the live site
1. Open `https://YOUR-APP.onrender.com/healthz`. It must show `{"status":"ok"}`.
2. In the Render shell (or locally with the same variables): `python manage.py check`. All lines must say OK.
3. Sign in as Super Admin. Create a **second** Super Admin as a spare.
4. Follow the "Before real data" list below.

## Step 8. Your own address
Render > Settings > Custom Domains > add `hrconnect.yourcompany.com`, then create the CNAME it shows at your DNS provider. The certificate is automatic.

## Before real data goes in
- [ ] `python manage.py check` is all OK. Two Super Admins exist.
- [ ] Sign-up is off in Supabase (Step 3).
- [ ] Business Head and Reporting Manager lists hold real names (Form Builder > edit the field > options > Publish).
- [ ] Notification rules and onboarding activities match how your teams work (Settings).
- [ ] **Backups are running** and one **restore drill** has succeeded (see `OPERATIONS.md`). Free Supabase projects have no automatic backups and pause after a week of no use: use a paid plan.
- [ ] Monitoring: an uptime check on `/healthz` that emails you (UptimeRobot, Better Stack, or Render's alerts).
- [ ] `SUPABASE_SERVICE_ROLE_KEY` is only in Render's settings: never in Git, chat, screenshots or the browser.
- [ ] Everyone who will use it has been told the password rules (10+ characters with upper case, lower case and a digit).

## Updating
Push to the repo and Render redeploys. New tables and column changes apply on start (`schema_migrations` records them).
Existing data stays. If a release adds default permissions, run `python manage.py sync-permissions` once; it only adds, never removes.
Rolling back: Render > Deploys > redeploy the previous one. Migrations only ever add things, so an older release still runs on a newer database.
