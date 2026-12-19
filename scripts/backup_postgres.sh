#!/usr/bin/env sh
# Daily backup of the Supabase database. Run from a trusted machine, never from a shared one.
#   DATABASE_URL="postgresql://..." ./scripts/backup_postgres.sh [folder]
# The file holds personal data (names, phones, salaries). Encrypt it and keep it off the server.
set -eu
: "${DATABASE_URL:?set DATABASE_URL (the Supabase connection string)}"
dir="${1:-./backups}"
mkdir -p "$dir"
file="$dir/hrconnect-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump --dbname="$DATABASE_URL" --format=custom --no-owner --file="$file"
pg_restore --list "$file" > /dev/null          # proves the file can be read back
echo "Backup written and readable: $file"
echo "Next: encrypt it (for example: age -p -o \"$file.age\" \"$file\") and copy it somewhere else."
echo "Restore drill: create an empty scratch Supabase project, then: pg_restore --no-owner --dbname=SCRATCH_URL \"$file\""
