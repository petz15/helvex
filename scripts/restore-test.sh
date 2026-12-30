#!/usr/bin/env bash
# Restores the newest production backup into a throwaway Postgres on a private Linux server, checks
# it and deletes it again. It only reads from the backup storage and never touches the cluster.
# Setup and schedule: RUNBOOK.md section 3c. NEVER run it on GitHub: the copy holds customer data.
set -euo pipefail

CONFIG=/etc/helvex-restore-test.env # S3_ACCESS_KEY, S3_SECRET_KEY, WORK_DIR, optional PING_URL
NAME=helvex-restore-test

# Same as postgres.* in infra/environments/prod.yaml. The image is version 16.4, with barman and pgvector.
IMAGE=ghcr.io/cloudnative-pg/postgresql@sha256:99be063781d171d3971089b49c992706bdab9ccbd2b57cdf126c7542773aedfe
BACKUPS=s3://helvex-backups/pg-prod/
LINEAGE=helvex-pg
S3=(--cloud-provider aws-s3 --endpoint-url https://nbg1.your-objectstorage.com)

MIN_FREE_GB=200         # the database is over 100 GB, plus room for the server itself
MAX_HOURS=12            # stop a run that hangs
MAX_BACKUP_AGE_HOURS=104 # backups run Tuesday and Saturday
MAX_DATA_AGE_HOURS=24
MIN_COMPANIES=600000    # production has about 700,000

say() { echo "$(date -u +%H:%M:%S) $*"; }
fail() { say "FAILED: $*"; exit 1; }

# ---- in the container ----------------------------------------------------------------------------

# Postgres takes any error below 128 as "end of the backup". Only a file that does not exist (1) is
# the end; a network problem must not pass for a complete restore.
fetch_wal() {
  local rc try
  for try in 1 2 3 4 5; do
    rc=0
    barman-cloud-wal-restore "${S3[@]}" "$BACKUPS" "$LINEAGE" "$1" "$2" || rc=$?
    [ "$rc" -le 1 ] && exit "$rc"
    sleep $((try * 10))
  done
  exit 255
}

query() { psql -h /tmp -U postgres -d helvex -v ON_ERROR_STOP=1 -Atqc "$1"; }

problems=0
problem() { say "PROBLEM: $*"; problems=$((problems + 1)); }

restore() {
  local data=/work/data finished id day time age pid
  finished=$(barman-cloud-backup-list "${S3[@]}" "$BACKUPS" "$LINEAGE" | grep -E '^[0-9]{8}T[0-9]{6} ') ||
    fail "cannot list the backups, or none is finished"
  read -r id day time _ <<<"$(tail -n 1 <<<"$finished")"
  age=$((($(date +%s) - $(date -u -d "$day $time" +%s)) / 3600))
  say "$(wc -l <<<"$finished") finished backups, newest $id is $age hours old"
  [ "$age" -le "$MAX_BACKUP_AGE_HOURS" ] || problem "the newest backup is older than $MAX_BACKUP_AGE_HOURS hours"

  mkdir -m 700 "$data"
  barman-cloud-restore "${S3[@]}" "$BACKUPS" "$LINEAGE" "$id" "$data" || fail "cannot download the backup"
  say "downloaded after $((SECONDS / 60)) minutes, now replaying the changes since then"

  # Replace production's settings: no network access and, above all, no archiving into the live backups.
  : >"$data/postgresql.auto.conf"
  echo "local all all trust" >"$data/pg_hba.conf"
  cat >"$data/postgresql.conf" <<CONF
listen_addresses = ''
unix_socket_directories = '/tmp'
archive_mode = off
hot_standby = off
shared_buffers = 1GB
max_wal_size = 4GB
restore_command = 'bash /restore-test.sh fetch-wal %f %p'
CONF
  rm -f "$data/standby.signal" "$data/postmaster.pid"
  touch "$data/recovery.signal"

  postgres -D "$data" &
  pid=$!
  until pg_isready -q -h /tmp -U postgres; do
    kill -0 "$pid" 2>/dev/null || fail "Postgres stopped during the restore, see the messages above"
    sleep 30
  done
  say "database is up after $((SECONDS / 60)) minutes"
  check
}

check() {
  local age count table
  age=$(query "SELECT coalesce(extract(epoch FROM now() - pg_last_xact_replay_timestamp())::int / 3600, 999999)")
  say "newest change in the copy: $(query "SELECT pg_last_xact_replay_timestamp()") ($age hours old)"
  [ "$age" -le "$MAX_DATA_AGE_HOURS" ] || problem "the newest change is older than $MAX_DATA_AGE_HOURS hours"

  say "size $(query "SELECT pg_size_pretty(pg_database_size('helvex'))"), migration $(query "SELECT version_num FROM alembic_version")"
  for table in companies users organizations; do
    count=$(query "SELECT count(*) FROM $table")
    say "$table: $count"
    [ "$count" -gt 0 ] || problem "$table is empty"
    [ "$table" != companies ] || [ "$count" -ge "$MIN_COMPANIES" ] || problem "fewer than $MIN_COMPANIES companies"
  done

  say "reading every row of every table once"
  pg_dump -h /tmp -U postgres helvex >/dev/null || problem "some data cannot be read"

  [ "$problems" -eq 0 ] || fail "$problems problem(s), see above"
  say "OK: the backup can be restored, took $((SECONDS / 60)) minutes in total"
}

# ---- on the server -------------------------------------------------------------------------------

clean_up() {
  "$engine" rm -f "$NAME" >/dev/null 2>&1 || true
  rm -rf -- "${WORK_DIR:?}/$NAME".*
}

finish() {
  local rc=$?
  clean_up
  say "the copy is deleted"
  # Tells a monitoring service only "worked" or "failed"; it also warns when no test ran at all.
  if [ -n "${PING_URL:-}" ]; then
    [ "$rc" -eq 0 ] || PING_URL="$PING_URL/fail"
    curl -fsS -m 20 --retry 3 -o /dev/null "$PING_URL" || say "could not reach the monitoring service"
  fi
}

run() {
  local dir free
  [ "$(id -u)" -eq 0 ] || fail "run this with sudo"
  [ "$(stat -c %U:%a "$CONFIG")" = root:600 ] || fail "$CONFIG must belong to root with mode 600"
  # shellcheck source=/dev/null
  . "$CONFIG"
  : "${S3_ACCESS_KEY:?}" "${S3_SECRET_KEY:?}"
  [[ "${WORK_DIR:-}" = /?* && -d "$WORK_DIR" ]] || fail "WORK_DIR must be an existing folder"
  engine=$(command -v podman || command -v docker) || fail "install podman"
  exec 9>"/run/$NAME.lock"
  flock -n 9 || fail "a restore test is already running"

  trap finish EXIT
  trap 'exit 130' INT TERM
  clean_up # leftovers, for example after a power cut
  free=$(($(df -Pk "$WORK_DIR" | awk 'NR==2{print $4}') / 1048576))
  [ "$free" -ge "$MIN_FREE_GB" ] || fail "$free GB free in $WORK_DIR, $MIN_FREE_GB GB needed"
  dir=$(mktemp -d "$WORK_DIR/$NAME.XXXXXX")
  chown 26:26 "$dir" # the image's postgres user

  export AWS_ACCESS_KEY_ID=$S3_ACCESS_KEY AWS_SECRET_ACCESS_KEY=$S3_SECRET_KEY
  # In the background, so that Ctrl+C cleans up at once.
  timeout "${MAX_HOURS}h" "$engine" run --rm --name "$NAME" \
    --cpus 2 --memory 4g --shm-size 256m --cap-drop ALL --security-opt no-new-privileges \
    -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY \
    -v "$dir:/work" -v "$(realpath "$0"):/restore-test.sh:ro" \
    --entrypoint bash "$IMAGE" /restore-test.sh restore &
  wait $!
}

case "${1:-run}" in
  run) run ;;
  restore) restore ;;
  fetch-wal) fetch_wal "$2" "$3" ;;
  *) fail "unknown command: $1" ;;
esac
