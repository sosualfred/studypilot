#!/usr/bin/env bash
# Restore a backup into scratch databases <db>_restore and check them (the restore drill), or
# with --live into the real databases (stop api and worker first). The age identity (private
# key) stays offline: pass its path, from a laptop or a one-off container.
#   restore.sh <identity file> [<UTC stamp>|latest] [--live]
set -euo pipefail
identity=${1:?usage: restore.sh <identity file> [stamp|latest] [--live]}
stamp=${2:-latest}
live=${3:-}
: "${BACKUP_S3_ENDPOINT_URL:?}" "${BACKUP_S3_BUCKET:?}"
: "${BACKUP_S3_ACCESS_KEY_ID:?}" "${BACKUP_S3_SECRET_ACCESS_KEY:?}"
s3() {
  curl --fail --silent --show-error --aws-sigv4 "aws:amz:${BACKUP_S3_REGION:-auto}:s3" \
    --user "$BACKUP_S3_ACCESS_KEY_ID:$BACKUP_S3_SECRET_ACCESS_KEY" "$@"
}
bucket="${BACKUP_S3_ENDPOINT_URL%/}/$BACKUP_S3_BUCKET"

if [[ $stamp == latest ]]; then
  # ponytail: one page of ListObjectsV2 (1,000 keys, ~500 days at 2 per night); page past it if needed.
  stamp=$(s3 "$bucket?list-type=2&prefix=backups/" | grep -o '<Key>backups/[^/]*/' \
    | sed 's|<Key>backups/||; s|/$||' | sort -u | tail -n 1)
  [[ -n $stamp ]] || { echo "no backups found" >&2; exit 1; }
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

for db in studypilot studypilot_dbos; do
  s3 --output "$work/$db.dump.age" "$bucket/backups/$stamp/$db.dump.age"
  age --decrypt --identity "$identity" --output "$work/$db.dump" "$work/$db.dump.age"
  target=$db
  if [[ $live != --live ]]; then
    target="${db}_restore"
    dropdb --if-exists "$target"
    createdb "$target"
  fi
  pg_restore --clean --if-exists --no-owner --exit-on-error --dbname "$target" "$work/$db.dump"
  echo "restored $stamp/$db into $target"
done

check=studypilot_restore
[[ $live == --live ]] && check=studypilot
events=$(psql --tuples-only --no-align --dbname "$check" --command "select count(*) from events")
echo "check: $events events in the restored app database"
