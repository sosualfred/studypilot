# Auth and security

## 1. Decision

- Auth is built in-house in every phase, including the multi-user product (ADR-006). No Auth0, Clerk, WorkOS, Entra External ID or other auth vendor.
- v1: Google OIDC only, a single-user allowlist and no passwords.
- V2: passkeys, email magic links and optionally Microsoft OIDC. Still no passwords.
- Libraries: Authlib (OAuth 2.0 client, OIDC, JOSE for ID token verification), `cryptography` (AES-GCM), and the standard library (`secrets`, `hashlib`, `hmac`). V2 adds `py_webauthn` and `@simplewebauthn/browser`.

## 2. Identity model

- `users` has many `identities` keyed by `(provider, subject)`. Never key an account by email. Email is for the allowlist, display and recovery.
- Account linking (V2) happens only from a signed-in session after re-authentication. There is no automatic linking by email.

## 3. Web sign-in with Google (authorization code + PKCE + nonce)

`GET /api/auth/google/login?next=/path`
1. Generate `state`, `nonce`, a PKCE `code_verifier` and a browser `binding` value (32 random bytes each, base64url).
2. Insert an `oauth_states` row (purpose `login`, 10-minute expiry, `browser_binding_hash = sha256(binding)`).
3. Set the cookie `__Host-sp_oauth=<binding>` (Secure, HttpOnly, SameSite=Lax, Path=/, Max-Age=600).
4. Redirect to Google's authorization endpoint from the discovery document with `response_type=code`, `scope=openid email profile`, `state`, `nonce`, `code_challenge` (S256), `access_type=online` and `prompt=select_account`. The redirect URI is `{SP_BASE_URL}/api/auth/google/callback`; register it on the Google OAuth client. In dev it is `http://localhost:5173/api/auth/google/callback`, through the Vite proxy.

`GET /api/auth/google/callback?code=&state=`
1. Load the state row. It must be unused and unexpired, and its binding hash must match the `__Host-sp_oauth` cookie. Mark it used and clear the cookie.
2. Exchange the code with the `code_verifier`.
3. Verify the ID token:
   - signature against Google's JWKS (cached, refreshed on unknown `kid`)
   - `iss` in {`https://accounts.google.com`, `accounts.google.com`} and `aud == client_id`
   - `exp` and `iat` with 60 seconds of leeway
   - `nonce` matches and `email_verified` is true
4. Check the allowlist (`SP_ALLOWED_GOOGLE_EMAILS`). On failure: audit `sign_in_denied` and redirect to `/login?error=not_allowed`.
5. Upsert the identity, load or create the user and create a session (section 5). If the request carried a session cookie, revoke that session first.
6. Audit `sign_in`, then redirect to `next`. Accept `next` only if it is a relative path that starts with `/` and not `//`.

Errors never reveal details in the redirect. Use `error=failed` or `error=not_allowed`.

## 4. Calendar connect (incremental authorization)

- A separate flow with `purpose = calendar` that requires a signed-in session. Same state, binding and PKCE handling as section 3.
- Scopes:
  - `https://www.googleapis.com/auth/calendar.app.created` creates the Study calendar and manages its events.
  - `https://www.googleapis.com/auth/calendar.events.freebusy` reads availability across calendars.
  - Optional: `https://www.googleapis.com/auth/calendar.calendarlist.readonly`, so the user can pick busy calendars from a list instead of typing IDs.
- Parameters: `access_type=offline`, `include_granted_scopes=true`, `login_hint=<email>`. Send `prompt=consent` only when no active credential exists, because Google keeps at most 100 refresh tokens per account per client and silently invalidates the oldest.
- Callback: verify as in section 3; the handshake must belong to the signed-in user, and the ID token's `sub` must be that user's Google identity. The granted scopes must include the required ones. Encrypt (section 8), store in `oauth_credentials`, audit and emit `CalendarConnected`.
- Refresh token: connect sends `prompt=consent` whenever no active credential exists, so Google returns one; if it is still missing, the connect fails. A repeat consent on an active credential returns none, and the stored refresh token is kept.
- Access tokens are refreshed on demand. The access token is cached encrypted, with expiry minus 60 seconds. An `invalid_grant` response sets status `needs_reconnect`, emits `CalendarDisconnected` with reason `invalid_grant` and notifies the user.
- Disconnect: POST the refresh token to `https://oauth2.googleapis.com/revoke`, wipe the ciphertext, set status `revoked`, audit and emit `CalendarDisconnected`.
- Consent screen: External user type, published "In production". In "Testing" status, refresh tokens for these scopes expire after 7 days. The unverified-app warning is acceptable for personal use. V2 needs Google verification before more than 100 users.

## 5. Sessions

- The token is 32 bytes from `secrets.token_bytes`, sent base64url-encoded as the cookie value. The database stores only `sha256(token)`.
- Cookie: `__Host-sp_session`, Secure, HttpOnly, SameSite=Lax, Path=/, no Domain, with Max-Age set to the remaining absolute lifetime.
- Lifetimes: 14 days idle (sliding; write `last_seen_at` at most every 5 minutes) and 30 days absolute.
- A new session is created on every sign-in. Any session from the incoming cookie is revoked first, which prevents session fixation.
- On each request: look up by hash and reject if revoked or expired, then attach the user to the request state.
- Logout revokes the session and clears the cookie. "Sign out everywhere" revokes every session.
- Re-authentication freshness: account export, account delete and calendar disconnect need a sign-in within the last 10 minutes. The fresh sign-in uses Google with `max_age=0`.
- An hourly job purges expired sessions and OAuth states. It is the DBOS schedule `auth.purge_expired` (minute 0, UTC), applied by the worker at start (`auth/workflows.py`). It deletes sessions past either expiry and OAuth states past `expires_at`, used or not. A revoked session goes once its idle expiry passes, at most 14 days after revocation.
- Dev runs on `http://localhost` behind the Vite proxy. Chrome and Firefox accept Secure cookies on localhost. If one refuses, run Vite over HTTPS with mkcert.

## 6. CSRF and CORS

- Synchronizer token: `HMAC-SHA256(session token, "csrf")`, base64url, one per session. Deriving it from the session token lets `/api/me` and `/api/auth/csrf` return it again without storing it; `sessions.csrf_token_hash` stores its sha256. The SPA sends `X-CSRF-Token` on POST, PUT, PATCH and DELETE. `CurrentUser` compares hashes with `hmac.compare_digest`.
- Origin check: unsafe methods require `Origin == SP_BASE_URL`. When `Origin` is missing, use the `Referer` origin; when both are missing, reject. It runs as a dependency of the whole `/api` router, so it also covers unsafe routes without `CurrentUser`.
- SameSite=Lax is defense in depth. Login CSRF is blocked by `state` plus the binding cookie.
- CORS: none. The web app is same-origin.

## 7. Extension authentication (dropped)

Dropped on 2026-11-12 with the Chrome extension (`ARCHITECTURE.md` ADR-015). The session cookie is the only API credential. The number stays so references to later sections hold.

## 8. Encryption at rest

- AES-256-GCM (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`) with a random 96-bit nonce per encryption.
- AAD binds each ciphertext to its row: `f"{table}:{column}:{user_id}:{row_id}"`. A ciphertext copied into another row fails to decrypt.
- Key ring: `SP_ENC_KEYS` is JSON `{kid: base64(32 bytes)}`, and `SP_ENC_ACTIVE_KID` selects the key for new writes. Rows store `key_id`.
- Rotation: add a key, switch the active kid, run `just rotate-keys` to re-encrypt rows that use old kids, verify, then remove the old key.
- Encrypted values: Google refresh tokens, cached Google access tokens, ICS feed URLs. API keys stay in environment variables only. There are no passwords.
- Keep the keys in a password manager. Losing them means reconnecting Google and re-adding ICS feeds. Nothing else is lost.
- `core/crypto.py` tests: round trip; wrong AAD fails; tampered ciphertext fails; old-kid decryption works after rotation.

## 9. Authorization

- Every non-public route depends on `CurrentUser`. Repository functions take `user_id` explicitly, and there are no unscoped queries.
- Fetch by `(id, user_id)`. A miss returns 404, never 403.
- V1 has no admin role. V2 adds `users.role`, a separate admin router and an audit entry for every admin action.
- V2 row-level security: the app sets `SET LOCAL app.user_id = '<uuid>'` per transaction, and policies use `USING (user_id = current_setting('app.user_id')::uuid)`. The app role lacks BYPASSRLS, and migrations use a separate role.

## 10. Rate limiting and abuse

- Limits are in `API.md` section 8. Use the `limits` library with a moving window, in memory in v1 and Redis in V2. Keys are the IP for anonymous calls and `user_id` otherwise. Respond 429 with `Retry-After`.
- More than 20 denied sign-ins from one IP in an hour blocks that IP for 15 minutes.
- Implementation (`core/ratelimit.py`):
  - The limits are counted per API process. Production runs 2 uvicorn workers, so a client can get up to twice each limit until V2 moves them to Redis.
  - A denied sign-in is any callback that fails (bad state, Google error, consent cancelled) or ends `not_allowed`.
  - The block refuses every `/api/auth/*` call from that IP with 429, and `Retry-After` counts down the 15 minutes.
  - The IP is the client address uvicorn takes from Traefik's `X-Forwarded-For`.

## 11. Security headers and CSP

The web container (nginx) sends:

```
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data: blob: https://i.ytimg.com; font-src 'self'; connect-src 'self';
  frame-src https://www.youtube-nocookie.com; worker-src 'self' blob:; object-src 'none';
  base-uri 'none'; form-action 'self' https://accounts.google.com; frame-ancestors 'none';
  upgrade-insecure-requests
Strict-Transport-Security: max-age=31536000; includeSubDomains
X-Content-Type-Options: nosniff
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: camera=(), microphone=(), geolocation=()
Cross-Origin-Opener-Policy: same-origin
```

- `'unsafe-inline'` applies to styles only, because KaTeX and Radix set inline style attributes. Scripts stay strict. Bundle the PDF.js worker so it loads from `'self'`.
- User files (captures, materials, page images) stream through the API on the same origin, so no storage hostname appears in the CSP and no presigned URL reaches the page. File responses add `Content-Disposition: inline`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: sandbox` and `Cache-Control: private, max-age=300`. A saved web page (`text/html`) gets `sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:`, so it runs no script and loads nothing from its site.
- JSON responses with personal data send `Cache-Control: no-store`.
- Video embeds use `youtube-nocookie.com`.

## 12. Uploads

- Enforce the size limits in `API.md` section 9 while streaming, and stop reading once over the limit.
- Sniff MIME with `filetype` (magic numbers). The extension and the sniffed type must agree. Validate PPTX, DOCX and XLSX as zip packages with the expected content types, and reject macro formats (`.docm`, `.pptm`, `.xlsm` and the like). Text, code, CSV and web pages must be UTF-8. Docling never fetches what a web page links to (`enable_remote_fetch` and `enable_local_fetch` off).
- Images: decode with Pillow (`Image.MAX_IMAGE_PIXELS = 50_000_000`) and re-encode, which strips EXIF and GPS data and neutralizes polyglots. Convert HEIC with pillow-heif.
- PDFs are never rendered in the API. The worker renders them with pypdfium2, with per-page timeouts (10 seconds), page caps and a container memory limit.
- Storage keys: `u/{user_id}/{kind}/{id}/{uuid}.{ext}`. Original filenames are kept only as sanitized display metadata.
- Docling and transcription run in the worker container, which has no inbound ports.

## 13. Outbound HTTP (SSRF)

`core.http.safe_fetch(url)` is used for links pasted in an upload box (M-22), ICS feeds, resource metadata and saved URLs. It:
- allows `https` only (resource metadata may add `http` when it is built)
- resolves DNS itself and blocks private, loopback, link-local, CGNAT, multicast and cloud metadata addresses (including `169.254.169.254` and `fd00::/8`). A host with any such address is refused, and an IPv4 address inside IPv6 is judged as IPv4.
- connects to the validated IP while TLS still checks the host name (httpx's `sni_hostname` request extension), allows at most 3 redirects and re-validates each one
- uses a 10-second timeout per connect and read, a 120-second total, and a 5 MB cap by default (50 MB for link imports), counted on decompressed bytes
- sends no cookies or auth headers and ignores proxy variables and `.netrc`, with a fixed User-Agent
- never logs a URL, since a signed link is a credential. The httpx logger is at WARNING for the same reason.

## 14. LLM-specific controls

- Untrusted content handling, tool approvals, output validation and budgets are described in `AI.md` sections 9 to 11.
- Paid API tiers only. Never send course content to Gemini's free tier, where content may be used to improve Google's products. Review each model provider's API retention terms (Anthropic, OpenAI, and Google if a role uses Gemini) at setup and record the result in `infra/README.md`.
- Integrity guardrails: `AI.md` section 10, tested by the red-team eval suite.
- Langfuse exports mask images and student answers.

## 15. Logging, audit and privacy

- The structlog redaction processor is described in `ARCHITECTURE.md` section 12. A test asserts that tokens, cookies and secrets never appear in logs.
- `audit_log` records sign-ins, denials, sign-outs, calendar connect and disconnect, export and delete.
- The SPA has no third-party analytics or trackers.
- Account delete (V1):
  1. Revoke Google tokens.
  2. Delete the `u/{user_id}/` storage prefix.
  3. Delete database rows (cascade).
  4. Request deletion of the user's traces in Langfuse.
  5. Write a final audit entry without personal data. DBOS system records hold only IDs and are purged by workflow ID prefix.

## 16. Backups and recovery

- Nightly encrypted dumps and a weekly restore drill (`ARCHITECTURE.md` section 13). The `age` private key stays offline.
- Targets: data loss of at most 24 hours (RPO), and service back within 4 hours (RTO).

## 17. Supply chain and host

- Commit `uv.lock` and `pnpm-lock.yaml`. CI runs `pip-audit`, `pnpm audit --prod` and gitleaks. Renovate handles updates, and base images are pinned by digest.
- Containers run as non-root, with a read-only root filesystem where possible, dropped Linux capabilities and no Docker socket mounts.
- VPS: SSH keys only, a firewall with only 80 and 443 open, unattended security upgrades, fail2ban, the Dokploy admin behind authentication and an IP allowlist, and Postgres never published.

## 18. Threat model

| Asset | Threat | Mitigation |
|---|---|---|
| Session cookie | Theft through XSS | Strict script CSP, no raw HTML rendering, HttpOnly cookie |
| Session cookie | CSRF | Synchronizer token, Origin check, SameSite=Lax |
| Google refresh token | Database leak | AES-GCM with keys outside the database, AAD row binding, least-privilege scopes |
| Google account | Over-broad access | Only `calendar.app.created` and `calendar.events.freebusy` (plus optional calendar list read) |
| Uploads | Zip bombs, polyglots, parser exploits | Size and type checks, image re-encoding, parsing only in the worker with limits |
| Outbound fetches | SSRF | `safe_fetch` |
| LLM | Prompt injection from captured pages | Data-only handling, approval for side effects, output validation |
| LLM | Leaking assignment solutions | Integrity mode, red-team evals |
| Budget | Runaway cost | Per-run limits, monthly caps, hard stop |
| VPS | Compromise | Host hardening, minimal ports, non-root containers, off-box encrypted backups |
| Backups | Exposure | `age` encryption, private bucket, lifecycle expiry |

## 19. Multi-user readiness (V2, still in-house)

1. Sign-up by invite code behind `SP_MULTI_USER=true`, with per-user budgets and Redis-backed rate limits.
2. Sign-in methods:
   - Google OIDC, already in place.
   - Optional Microsoft OIDC through Authlib.
   - Passkeys through py_webauthn: user verification required, discoverable credentials, multiple passkeys per user.
   - Email magic links: a 32-byte token stored hashed, single use, valid 15 minutes, bound to the requesting browser by cookie, sent through a transactional email provider.
   - Never passwords.
3. Recovery: a lost passkey means a magic link to the verified email, then registering a new passkey. Every step is audited.
4. Account linking from settings, with re-authentication.
5. Row-level security (section 9).
6. Abuse controls: per-IP and per-account limits, sign-up throttling, and Cloudflare Turnstile on sign-up and magic-link requests.
7. Security notifications for new sign-ins and new devices.
8. Google OAuth verification for the calendar scopes, a privacy policy, terms and a data-deletion page.
9. Quebec Law 25 and PIPEDA:
   - a person in charge of protecting personal information
   - a published privacy policy
   - a privacy impact assessment before transferring personal information outside Québec (model providers)
   - consent records
   - an incident register and breach notification process
   - a retention schedule
   - handling of access, correction, deletion and portability requests
10. Evaluate a Canadian-region inference option per provider.
11. An OWASP ASVS Level 2 review before opening sign-ups.

## 20. Release security checklist

- [ ] import-linter, pip-audit, pnpm audit and gitleaks are clean
- [ ] Every new endpoint has an auth dependency, a user-scoping test, and a CSRF test for unsafe methods
- [ ] The log redaction test passes
- [ ] CSP is unchanged or was reviewed
- [ ] Upload limit tests pass
- [ ] The integrity red-team suite passes when AI features changed
- [ ] A backup ran in the last 24 hours and the last restore drill passed
