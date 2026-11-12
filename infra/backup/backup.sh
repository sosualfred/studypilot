#!/usr/bin/env bash
# Dump both databases (pg_dump -Fc), encrypt each to the age public key and upload it to
# s3://$BACKUP_S3_BUCKET/backups/<UTC stamp>/<db>.dump.age. The bucket's lifecycle rule deletes
# backups after 30 days (infra/README.md). Reads PG* and BACKUP_* from the environment.
set -euo pipefail
: "${BACKUP_AGE_RECIPIENT:?}" "${BACKUP_S3_ENDPOINT_URL:?}" "${BACKUP_S3_BUCKET:?}"
: "${BACKUP_S3_ACCESS_KEY_ID:?}" "${BACKUP_S3_SECRET_ACCESS_KEY:?}"

stamp=$(date -u +%Y%m%dT%H%M%SZ)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

for db in studypilot studypilot_dbos; do
  file="$work/$db.dump.age"
  pg_dump -Fc --dbname "$db" | age --encrypt --recipient "$BACKUP_AGE_RECIPIENT" > "$file"
  key="backups/$stamp/$db.dump.age"
  curl --fail --silent --show-error --aws-sigv4 "aws:amz:${BACKUP_S3_REGION:-auto}:s3" \
    --user "$BACKUP_S3_ACCESS_KEY_ID:$BACKUP_S3_SECRET_ACCESS_KEY" \
    --upload-file "$file" "${BACKUP_S3_ENDPOINT_URL%/}/$BACKUP_S3_BUCKET/$key"
  echo "backup uploaded: $key ($(stat -c %s "$file") bytes)"
done
