# Operating HR Connect

## Every day, in 2 minutes
- The uptime check on `/healthz` is green.
- Render > Logs: no repeated `Unhandled error` lines. Each error shows a `request_id`. A user who sees "Something went wrong" can read you the same ID from the screen or the `X-Request-ID` header.

## Backups (set up before real data)
| Where | What to do |
|---|---|
| Supabase paid plan | Turn on daily backups (and Point-in-Time Recovery if offered). Check the Backups page shows recent entries. |
| Your own copy, weekly at least | From a trusted computer with `pg_dump` installed: `DATABASE_URL="..." ./scripts/backup_postgres.sh`. It checks the file reads back. Encrypt it and store it outside Render and Supabase. |
| SQLite (local use only) | `python manage.py backup` then `python manage.py verify-backup <file>` |

The backup holds personal data (names, phones, salaries, BGV results). Treat the file like the database itself.

**Restore drill, once before go-live and then every quarter:** create an empty scratch Supabase project, run
`pg_restore --no-owner --dbname="SCRATCH_URL" backup.dump`, point a local copy of the app at it
(`DATABASE_URL=SCRATCH_URL python manage.py check`), sign in and open a candidate. A backup you have never restored is a hope, not a backup.
Delete the scratch project afterwards.

## People
- **Add or remove a user:** User Management. Deactivating signs them out everywhere at once and blocks them in Supabase too.
- **Change my own password:** click your name in the top bar (profile menu), then **Change password**. It asks for the current password, shows the rules live and signs out every other device.
- **First sign-in:** a person whose account an administrator created, or whose password an administrator reset, must choose their own password before they can use anything. The server enforces it on every route, so it cannot be skipped. They may sign out without choosing, and are asked again next time.
- **Forgot password:** Super Admin or an HR user with edit rights on Users sets a new one (the person must then choose their own at next sign-in). All that person's sessions end.
- **Command line:** `reset-password` and `create-superadmin` do not force a change (the person at the keyboard chose it). Add `--temporary` to `reset-password` to force it.
- **Locked account** (5 wrong passwords, 15 minutes): User Management > Edit > Unlock.
- **Nobody can sign in as Super Admin (forgotten or mistyped password):** on a trusted computer with the production variables set, run
  `python manage.py reset-password <username>`. It talks to the database directly, asks for the new password twice, ends old sessions and unlocks the account.
  To check a password without opening the app: `python manage.py test-login`. Add `--visible` to see what you type (only when nobody is watching).
- **Someone leaves:** deactivate them, never delete (history must keep their name). Reassign their open asset and email tasks (Asset Management and IT & Email: bulk assign).

## Changing the system without a developer
| Need | Where |
|---|---|
| New field on the candidate form, new dropdown values | Form Builder, then **Publish** |
| Who sees or edits what | Settings > Role permissions; User Management > Permissions for one person |
| New asset type | Settings > Asset categories |
| New onboarding step | Settings > Onboarding activities |
| Who is told about what | Settings > Notification rules |
| Drop reasons | Settings > Drop reasons (add, rename, reorder, remove, then **Save reasons**). People already dropped keep their saved reason. |

## Releasing a new version
1. Tests pass in CI (SQLite and PostgreSQL).
2. Push. Render builds and starts the new version only if `/healthz` passes, so a broken release does not replace a working one.
3. Run `python manage.py check`. If the release notes say so, run `python manage.py sync-permissions`.
4. Rollback = redeploy the previous deploy in Render. Migrations only add, so this is safe.

## Rotating secrets
- **Supabase service key leaked or someone with access left:** Supabase > Project Settings > API > roll the key, update `SUPABASE_SERVICE_ROLE_KEY` in Render.
- **`HRC_SECRET_KEY` changed:** every user is signed out once. Nothing else is lost.
- **Database password:** reset in Supabase, update `DATABASE_URL`.

## Limits worth knowing
- Sign-in lockout is per account (5 tries, 15 minutes) and per network address (30 failed tries in 15 minutes).
- Reports: tested to answer in under 1.5 seconds with 1,500 candidates. The "Onboarding pending activities" report grows with the number of open candidates (about 1 ms each). Past about 5,000 open candidates, add a joining-date filter.
- Excel export is capped at 20,000 rows. The first export after a restart takes about a second longer.
- The first person to open notifications each day triggers the joining reminders. There is no separate scheduler.
- File upload fields are not available (nothing is stored on disk).
- Notifications are in the app only. There is no email or WhatsApp delivery.
- Session lasts 8 hours (`HRC_SESSION_HOURS` to change). There is no idle timeout inside that window.
- The page allows inline styles (`style-src 'unsafe-inline'`) because the interface uses them. Scripts are fully locked to the app's own file.
