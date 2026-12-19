# HR Connect (Phase 1 + Phase 2)

HR and IT onboarding platform. This delivery covers Phase 1 (foundation) and Phase 2 (candidate management).

## Architecture decision
Python 3.12, Flask, SQLite (WAL, foreign keys on). The host has no PostgreSQL and very little free memory,
so the React/Node/Prisma stack in the brief was not used. The schema is plain SQL (`hrconnect/db.py`) and ports
to PostgreSQL. The UI is a no-build single page app in `hrconnect/static`.
The existing `staffing-portal` folder is an unrelated project and was not touched.

## Run
```
pip install -r requirements.txt
python manage.py seed-dev          # development users only
python manage.py run               # http://127.0.0.1:5050
python -m unittest tests.test_phase1_2   # 25 tests, about 90 s (password hashing is slow on purpose)
```

## Development logins (password for all: `HrConnect#2026`)
admin (Super Admin), hrhead, hradmin1, hradmin2, recruiter1-3, itadmin, itassoc1.
Production: do NOT run `seed-dev`. Run `python manage.py create-superadmin`, then add users in User Management.

## Configuration (environment)
`HRC_SECRET_KEY` (else generated in `instance/secret.key`), `HRC_SECURE_COOKIES=1` behind HTTPS,
`HRC_DATABASE` (path), `HRC_HOST`, `HRC_PORT`. Backup: `python manage.py backup [dir]`.
For production serve with a WSGI server behind HTTPS (for example `waitress-serve --call hrconnect:create_app`).

## What exists
- Login, 8 h sessions, lockout after 5 failures (15 min), password policy, hashed passwords, CSRF header, security headers.
- Roles and a permission engine: role defaults in the database, per-user overrides, actions
  view/create/edit/approve/delete/export/view_all/edit_all. Checked on every API call. Super Admin edits both in the UI.
- User management: create, edit, deactivate, unlock, reset password, last-Super-Admin protection.
- Dynamic, versioned candidate form (`form_definitions`, `form_versions`, `form_fields`, `candidate_field_values`):
  20 field types supported by the engine, conditional fields, required rules, field-level view roles (CTC hidden from IT),
  auto monthly CTC and hike, new version on every change, old values kept. Edited with `PUT /api/form/candidate` (Super Admin).
- Candidate submit, duplicate warning (email, mobile), HR Head approve / reject / send back (remarks enforced),
  edit and resubmit, search, filter, sort, pagination, three-dot menu, detail drawer, activity timeline.
- History tables are append-only (database triggers block UPDATE and DELETE). Confidential entries only for Super Admin.
- In-app notifications with read state. Role dashboards with clickable counts.

## Not built yet
Phase 3 assets, 4 employee code and email, 5 onboarding, BGV, drop, DOJ change, 6 form builder screen,
notification rules, 7 reports and Excel, 8 hardening and deployment. Three-dot items for those phases are shown disabled.
File upload fields are accepted by the form engine but file storage is not implemented.
Business Head and Reporting Manager lists hold sample values; replace them through `PUT /api/form/candidate`
until the Phase 6 builder screen exists.

## Test report (Phase 1 + 2)
25 automated tests pass. They cover brief test cases 1, 2, 3, 4 (approval half), 17, 18, 19, 20, 21, 22, plus lockout, CSRF,
password hashing, deactivation, user overrides, immutability, calculations, conditional fields, duplicates, search and
SQL-injection strings. `tests/demo_walkthrough.py` runs the same flow against a live server.


## Update: Phases 3, 4 and 5
- **Assets** (one row per candidate): HR raises a request after approval; IT updates all of a candidate's assets in one save.
  Tick = Provided. Dates are never typed: the day a status is set is recorded for reporting.
- **Employee code and email** (Phase 4): HR Admin enters the code, IT gets an email task, edits are tracked, DOJ changes keep history.
- **Onboarding** (Phase 5): checklist per approved candidate. Automatic items (approval, assets, employee code, email, BGV) follow the real work;
  manual items (induction, HR One, TalentRecruit) are ticked by the responsible team. Super Admin can add activities and change who is responsible.
  Under Process / Complete / Blocked is computed in one place (`hrconnect/onboarding.py`) with an append-only status history.
- **BGV**: HR Head records Pending / Positive / Negative (remarks required for Negative, received date automatic).
  Pending or Positive never blocks completion; Negative blocks it, also for people already complete. IT never sees BGV results.
- **Dropped**: needs the `delete` action on Candidates (HR Head and HR Admin by default). Reason comes from a list
  (`PUT /api/config/drop_reasons` to change it). The candidate leaves every queue; nothing is deleted.
- Tests: `python -m unittest discover -s tests` (61) and `python tests/run_on_postgres.py` (same 61 on real PostgreSQL).
- Existing databases keep their old role permissions. For new defaults (e.g. `delete`, IT Admin `assign` on email) tick them in Settings.

## Update: Phase 6 and 7
- **Form Builder** (Super Admin): add, edit, reorder and switch off fields; options, show-when rules, who sees and edits each field.
  Publishing makes a new version; saved candidates keep all their values.
- **Notification rules** (Super Admin, Settings): 20 events, each with on/off, roles, owner and assignee. Confidential events can never reach IT roles.
  Joining reminders run once a day when someone opens notifications, or from Settings.
- **Reports and Analytics**: 15 reports with filters (joining dates, submitted dates, recruiter, department, Business Head, Reporting Manager,
  candidate status, onboarding, BGV, asset status), paging, and Excel export (separate Export permission, audited, formula-safe).
  Every report starts from the user's own access scope. BGV and blocked status stay hidden from roles without BGV access.
- **Dashboards**: charts (department, monthly trend, recruiter, IT associate load) plus new cards: Induction pending, HR One pending, assets ready/waiting.
- Excel export needs `openpyxl` (in `requirements.txt`). Export is capped at 20,000 rows per file.

## Update: Phase 8 (hardening and deployment)
- **Security:** sign-in limit per network address as well as per account, sessions end on password change, reset, deactivation or role change,
  stricter headers (HSTS, strict content policy), `/healthz` for monitoring, request IDs on errors, no query strings in server logs.
- **Production guard:** with `HRC_ENV=production` the app will not start without HTTPS cookies, a 32+ character secret and PostgreSQL.
- **Upgrades:** `schema_migrations` table and an ordered migration list in `hrconnect/db.py`. Existing databases upgrade on start.
  `python manage.py check`, `sync-permissions`, `verify-backup` are new.
- **Deployment files:** `Dockerfile`, `gunicorn.conf.py`, `render.yaml`, `.github/workflows/ci.yml`, `scripts/backup_postgres.sh`.
- **Documents:** `DEPLOY.md` (first deploy), `OPERATIONS.md` (daily care, backups, restore drill, rollback), `TESTING.md` (test report and the honest list of what is untested).
