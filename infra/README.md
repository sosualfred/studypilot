# Deploying StudyPilot

Production is one Dokploy Compose app built from `infra/compose.prod.yml` on the VPS (`ARCHITECTURE.md` section 13). Dokploy's Traefik routes `https://STUDY_HOST/api` to `api` and everything else on that host to `web`.

| Service | Image | Notes |
|---|---|---|
| `postgres` | `pgvector/pgvector:pg17-trixie` | Databases `studypilot` and `studypilot_dbos`, the latter created by DBOS on first launch. Internal network only, never published. Named volume `pgdata`. |
| `migrate` | `backend/Dockerfile`, target `api` | Runs `alembic upgrade head` once; `api` and `worker` start only after it succeeds. |
| `api` | `backend/Dockerfile`, target `api` | uvicorn with 2 workers. Healthcheck `/api/ready` (database reachable, migrations current). |
| `worker` | `backend/Dockerfile`, target `worker` | DBOS and the outbox dispatcher. No healthcheck (DBOS serves no admin port here); `restart: unless-stopped` covers crashes. Named volume `models` keeps the Docling, tokenizer and FastEmbed models, about 720 MB fetched from Hugging Face on the first ingest. |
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
   - Set the consent screen's publishing status to "In production". An app left in "Testing" gets refresh tokens that expire after 7 days, so the calendar would disconnect every week. A personal app can stay unverified: Google shows a warning screen at sign-in.
6. OpenAI: create an API key in its own project. Runs send `store: false`, so no response state is kept; abuse-monitoring logs still are (see the review below). If a role uses Gemini again, turn off project logging in Google AI Studio: projects created since 2026-10-26 log calls by default.
7. Encryption keys: `SP_ENC_KEYS={"k1":"<openssl rand -base64 32>"}` and `SP_ENC_ACTIVE_KID=k1`. Store a copy offline. Without it, the encrypted refresh tokens in a restored backup are unreadable, and the user has to reconnect the calendar.
8. Dokploy: create a Compose app from the git repository with Compose Path `./infra/compose.prod.yml`. Leave Isolated Deployments off and do not add domains in the Domains tab: the Traefik labels are in the file, and the services join `dokploy-network` themselves.
9. Dokploy Environment: set the variables below. Compose refuses to start when a required one is missing.

```
STUDY_HOST=study.<domain>
POSTGRES_PASSWORD=<openssl rand -hex 24>
SP_ENC_KEYS={"k1":"..."}
SP_ENC_ACTIVE_KID=k1
SP_ALLOWED_GOOGLE_EMAILS=<your Google email>
GOOGLE_OAUTH_CLIENT_ID=...
GOOGLE_OAUTH_CLIENT_SECRET=...
ANTHROPIC_API_KEY=...
OPENAI_API_KEY=...                      # the verifier; optional in Phase 0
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

Checked 2026-11-12 against each provider's own pages; re-check when a provider or plan changes. "Unconfirmed" means no official page said it.

| Provider (what it gets) | Retention | Training use | Opt-out or zero retention | Sources |
|---|---|---|---|---|
| Anthropic API (captures, course text) | Inputs and outputs deleted within 30 days. Batches 29 days; Files API until deleted. | No (Commercial Terms) | Zero data retention per organization, through sales | [retention](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data), [API docs](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention), [terms](https://www.anthropic.com/legal/commercial-terms) |
| OpenAI API (verifier questions, keys and cited passages), checked 2026-11-14 | Abuse-monitoring logs up to 30 days. Response state 30 days by default; runs send `store: false`, which stops it. | No, unless the organization opts in | Zero data retention or modified abuse monitoring per organization or project, after approval through sales | [data controls](https://developers.openai.com/api/docs/guides/your-data), [conversation state](https://developers.openai.com/api/docs/guides/conversation-state) |
| Gemini API, paid tier (unused since M-10; was the verifier) | Abuse-monitoring logs 55 days. AI Studio project logs 7 to 55 days, when on. | No, unless logs are shared into a dataset | No documented zero retention (Google points to Vertex AI). Project logging can be turned off. | [terms](https://aistudio.google.com/docs/terms), [abuse](https://aistudio.google.com/docs/usage-policies), [logs](https://aistudio.google.com/docs/logs-policy), [ZDR](https://aistudio.google.com/docs/zdr) |
| Langfuse Cloud (traces with prompts and outputs) | Kept until deleted. The plan's window (Hobby 30 days) limits viewing, not storage. | No | A retention policy on Pro and Enterprise only; otherwise manual deletion | [retention](https://langfuse.com/docs/administration/data-retention), [privacy](https://langfuse.com/security/privacy-faq) |
| Cloudflare R2 (objects, encrypted backups) | Until deleted or expired by a lifecycle rule | No training on customer content without consent | Customer-controlled; AES-256 at rest | [lifecycles](https://developers.cloudflare.com/r2/buckets/object-lifecycles/), [security](https://developers.cloudflare.com/r2/reference/data-security/), [AI](https://www.cloudflare.com/trust-hub/responsible-ai/) |
| Google OAuth and Calendar (the user's calendar) | No limit set for the app, which must honor deletion requests and encrypt tokens at rest | The app may not train AI models on Workspace API data. Google's own use: unconfirmed. | Limited Use: user-facing features only, no ads, no human reading without consent | [user data policy](https://developers.google.com/terms/api-services-user-data-policy), [Workspace policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy) |

- Anthropic keeps inputs and outputs flagged by its safety classifiers for up to 2 years, even under zero retention, and classifier scores for up to 7 years.
- Gemini: abuse logs may be reviewed by authorized Google staff. Project logging is on by default for projects created since 2026-10-26 (setup step 6 turns it off). Grounding with Google Search stores data for 30 days, but the verifier does not use it.
- Langfuse regions are isolated: EU in AWS Ireland, US in Oregon. Pick one when creating the project.
- R2 location hints are best effort. Only a jurisdiction (`eu`, `us`, `fedramp`), chosen when the bucket is created, guarantees where data stays. None is Canadian; Canadian residency is the V2 trigger in ADR-011.
- Google: calendar scopes are sensitive, so Limited Use applies. Calendar data may go to another provider, such as an LLM, only for a prominent user-facing feature the user agreed to. Check this before any feature sends calendar contents to a model.
