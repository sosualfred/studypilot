# Nightly encrypted dumps (ARCHITECTURE.md 13). Built on the database's own image, so pg_dump
# matches the server; adds age for encryption and curl, whose SigV4 signing uploads to R2.
FROM pgvector/pgvector:pg17-trixie@sha256:01215e09bd4bd582d20230e025b6c971deeeffee49ceef1aae167e839cb62a7e
RUN apt-get update \
 && apt-get install -y --no-install-recommends age ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*
COPY --chmod=0755 backup.sh restore.sh /usr/local/bin/
USER postgres
ENTRYPOINT []
# Once at start (so every deploy leaves a fresh backup), then every 24 hours: an RPO of a day.
CMD ["bash", "-c", "while true; do backup.sh || echo 'backup failed' >&2; sleep 86400; done"]
