# Deploying StudyPilot

Production is one Dokploy Compose app built from `infra/compose.prod.yml` on the VPS (`ARCHITECTURE.md` section 13). Dokploy's Traefik routes `https://STUDY_HOST/api` to `api` and everything else on that host to `web`.

| Service | Image | Notes |
|---|---|---|
| `postgres` | `pgvector/pgvector:pg17-trixie` | Databases `studypilot` and `studypilot_dbos`, the latter created by DBOS on first launch. Internal network only, never published. Named volume `pgdata`. |
| `migrate` | `backend/Dockerfile`, target `api` | Runs `alembic upgrade head` once; `api` and `worker` start only after it succeeds. |
| `api` | `backend/Dockerfile`, target `api` | uvicorn with 2 workers. Healthcheck `/api/ready` (database reachable, migrations current). |
| `worker` | `backend/Dockerfile`, target `worker` | DBOS and the outbox dispatcher. No healthcheck (DBOS serves no admin port here); `restart: unless-stopped` covers crashes. |
| `web` | `web/Dockerfile` | nginx on 8080 with the CSP and security headers (`AUTH_SECURITY.md` section 11). Healthcheck `/healthz`. |
| `backup` | `infra/backup/Dockerfile` | Encrypted dumps to R2 at start and every 24 hours. |

Every service except `postgres` runs non-root with a read-only root filesystem, no Linux capabilities and `no-new-privileges`. Log files are capped at 5 × 10 MB per container.

## One-time setup

1. VPS (`AUTH_SECURITY.md` section 17): SSH keys only, a firewall open on 80 and 443 only, unattended security upgrades, fail2ban, and the Dokploy admin behind authentication and an IP allowlist.
2. DNS: an `A` record for `study.<domain>` pointing at the VPS.
3. Cloudflare R2: two buckets, each with its own API token scoped to it (Object Read and Write).
   - `studypilot` for app objects (`SP_S3_*`).
   - `studypilot-backups` for dumps (`BACKUP_S3_*`). Add a lifecycle rule that deletes objects under `backups/` after 30 days.
   - The endpoint is `https://<account id>.r2.cloudflarestorage.com` and the region is `auto`.
4. Backup key, on your laptop: `age-keygen -o studypilot-backup.key`. Keep that file offline, in a password manager or on an encrypted drive. The `age1...` public key it prints goes into `BACKUP_AGE_RECIPIENT`. It never leaves the laptop except as the stdin of a restore (below).
5. Google OAuth client (`INTEGRATIONS.md` section 1):
   - Redirect URIs: `https://study.<domain>/api/auth/google/callback` and `https://study.<domain>/api/calendar/callback`.
   - Also enable the Calendar API.
6. Encryption keys: `SP_ENC_KEYS={"k1":"<openssl rand -base64 32>"}` and `SP_ENC_ACTIVE_KID=k1`. Store a copy offline. Without it, the encrypted refresh tokens in a restored backup are unreadable, and the user has to reconnect the calendar.
7. Dokploy: create a Compose app from the git repository with Compose Path `./infra/compose.prod.yml`. Leave Isolated Deployments off and do not add domains in the Domains tab: the Traefik labels are in the file, and the services join `dokploy-network` themselves.
8. Dokploy Environment: set the variables below. Compose refuses to start when a required one is missing.

```
STUDY_HOST=study.<domain>
POSTGRES_PASSWORD=<openssl rand -hex 24>
SP_ENC_KEYS={"k1":"..."}
SP_ENC_ACTIVE_KID=k1
SP_ALLOWED_GOOGLE_EMAILS=<your Google email>
GOOGLE_OAUTH_CLIENT_ID=...
GOOGLE_OAUTH_CLIENT_SECRET=...
ANTHROPIC_API_KEY=...
GEMINI_API_KEY=...                      # optional in Phase 0
SP_MONTHLY_BUDGET_USD=25                # optional; models.yaml has the default
SP_S3_ENDPOINT_URL=https://<account id>.r2.cloudflarestorage.com
SP_S3_BUCKET=studypilot
SP_S3_ACCESS_KEY_ID=...
SP_S3_SECRET_ACCESS_KEY=...
BACKUP_AGE_RECIPIENT=age1...
BACKUP_S3_ENDPOINT_URL=https://<account id>.r2.cloudflarestorage.com
BACKUP_S3_BUCKET=studypilot-backups
BACKUP_S3_ACCESS_KEY_ID=...
BACKUP_S3_SECRET_ACCESS_KEY=...
OTEL_EXPORTER_OTLP_ENDPOINT=...         # optional: Langfuse
OTEL_EXPORTER_OTLP_HEADERS=...
```

## Deploy

1. Deploy in Dokploy. It builds the images on the VPS, starts `postgres`, runs `migrate`, then starts `api`, `worker` and `web`. The `backup` service takes a backup as it starts.
2. Check `https://study.<domain>/api/ready`, which should return `{"status":"ready"}`. Then run the P0-15 demo: sign in, connect the calendar, capture a schedule, confirm it and see the events in Google Calendar.
3. Check the response headers on `/`, and run securityheaders.com.

If every route returns a 404 and Traefik's log says `API returned a 400`, Traefik is too old for the Docker engine. Docker 29 needs Traefik v3.6 or later. A local check with v3.5 failed exactly that way.

## Rollback

- Redeploy the previous commit in Dokploy.
- Migrations only go forward. So far every migration only adds tables, columns and indexes, so the previous release runs on the newer schema. Before deploying a migration that drops or rewrites data, take a backup first: open a terminal on the `backup` container and run `backup.sh`. Rolling back past such a migration means restoring that backup (below).

## Key rotation

- App encryption key:
  1. Add the new key next to the old one, `SP_ENC_KEYS={"k1":"...","k2":"..."}`, set `SP_ENC_ACTIVE_KID=k2` and redeploy.
  2. In a terminal on the `api` container, run `python -m studypilot.worker.rotate_keys`. It re-encrypts every stored secret with `k2`.
  3. Remove `k1` and redeploy. Keep the old key offline for 30 days, because backups from before the rotation still need it.
- Backup key: create a new pair, set `BACKUP_AGE_RECIPIENT` and redeploy. Keep the old private key for 30 days, until the last backup encrypted to it expires.
- Provider secrets (Google client secret, Anthropic, R2 tokens): rotate them at the provider, update the Dokploy Environment and redeploy. To end every session, use "Sign out everywhere" in the app.

## Backups and restore

Backups are `backups/<UTC stamp>/{studypilot,studypilot_dbos}.dump.age` in the backups bucket: `pg_dump -Fc`, encrypted with `age`. The `backup` service logs `backup uploaded: ...` for each file.

Weekly restore drill, on your laptop, so the private key stays there. Put the backups token in a local env file (`BACKUP_S3_*` lines) first:

```
docker build -t studypilot-backup infra/backup
docker network create sp-drill
docker run -d --name sp-drill-pg --network sp-drill -e POSTGRES_USER=sp -e POSTGRES_PASSWORD=drill \
  pgvector/pgvector:pg17-trixie
until docker exec sp-drill-pg pg_isready -U sp; do sleep 1; done
docker run --rm --network sp-drill -e PGHOST=sp-drill-pg -e PGUSER=sp -e PGPASSWORD=drill \
  --env-file ~/keys/studypilot-backups.env -v ~/keys/studypilot-backup.key:/run/identity:ro \
  studypilot-backup restore.sh /run/identity latest
docker rm -f sp-drill-pg && docker network rm sp-drill
```

It restores into `studypilot_restore` and `studypilot_dbos_restore` and prints the event count. Record each drill in `docs/IMPLEMENTATION_PLAN.md` under P0-17, or in your ops notes.

Full restore on the VPS (RPO 24 hours, RTO 4 hours, `AUTH_SECURITY.md` section 16):

1. Stop `api` and `worker` in Dokploy.
2. Stream the key over SSH into the backup container's memory-backed `/tmp`, so it never touches the VPS disk:

   ```
   ssh <vps> 'docker exec -i $(docker ps -qf name=studypilot-prod-backup) bash -c \
     "cat > /tmp/identity && restore.sh /tmp/identity <stamp|latest> --live; rm -f /tmp/identity"' \
     < ~/keys/studypilot-backup.key
   ```

   Check the container name with `docker ps` first. Dokploy may prefix it with the app name.
3. Start `api` and `worker`. DBOS resumes unfinished workflows from the restored `studypilot_dbos`. Check `/api/ready`.

## Provider data-retention review

Pending (P0-17): filled in from the providers' official pages.
