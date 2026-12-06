# 0008 Simple login (email + password or PIN), project roles, and Origin-check CSRF

**Context.** `POST /api/v1/identify` signed in anyone who typed an existing email (account takeover). The owner wants the
lightest possible fix (master plan W1): one screen, email plus a password or 4-digit PIN, a new email creates the account,
no email codes, OAuth, 2FA or long forms. Runtime packages should be avoided.

**Decision.**

- `POST /api/v1/auth/login {email, password}`: a new email registers with that password and is signed in; an existing email
  must match. Older accounts without a password (and accounts an admin reset) set it on their next login ("claim"); the
  claim bumps the session epoch so earlier cookies end. `POST /auth/logout`, `GET /me`, `POST /auth/change-password`
  (old + new, bumps the epoch, re-issues this browser's cookie). `/identify` exists only with `AUTH_REQUIRED=false`
  (tests, local dev; a production start with it off is refused) and its cookies are not accepted when `AUTH_REQUIRED=true`.
- Hashing: stdlib `hashlib.scrypt` (n=2^14, r=8, p=1, 16-byte random salt, 32-byte key), stored as
  `scrypt$n$r$p$salt$key`, compared with `hmac.compare_digest`. Stored parameters are bounded on verify.
- Minimum length `AUTH_MIN_PASSWORD_LENGTH` (default 4, the owner's choice for demo ease; raise it for real deployments).
  The minimum applies when a password is set, so raising it never locks out existing users.
- Brute force: 5 wrong tries per email inside 15 minutes lock it for 15 minutes (`429` + `Retry-After`), plus 20 login
  attempts per IP per minute (shared limiter, Redis when configured). With 5 guesses per 15 minutes a 4-digit PIN needs
  on average about 10 days of continuous guessing per account; every failure is logged (user id, truncated IP, never the
  password). The clock is a FastAPI dependency (`app.auth.clock.get_clock`) so tests move time instead of sleeping.
- Session cookie `pd_uid`: itsdangerous-signed `user:epoch:method`, `HttpOnly`, `SameSite=Lax`, `Secure` over https
  (`COOKIE_SECURE=auto|true|false`, honours `X-Forwarded-Proto`), 30 days.
- Roles per project: `owner` (creator; members, delete), `approver` (may confirm awards), `viewer` (read-only; may still
  ask questions and run what-if previews). Owners invite by email (`/projects/{id}/members`) people who have already
  signed in once (no placeholder accounts that a stranger could claim first). `own_project` returns 404
  to non-members and 403 to a viewer's write request; the award endpoint requires owner or approver.
- Admin console: a signed-in user whose email is in `ADMIN_EMAILS` (full) or `ADMIN_VIEW_EMAILS` (read-only) gets
  `/console` and `/api/v1/admin/*`; no secret URL, no extra login. The old secret-URL token works only with
  `AUTH_REQUIRED=false`. Admins can reset a user's password (clears it, ends sessions, audited).
- MCP: every tool call acts as `MCP_USER_EMAIL` (the HTTP bearer `MCP_AUTH_TOKEN` is tied to that user); a project is
  reachable only if that user is a member, and a viewer cannot use the write tool. Unset user = fail closed.

**CSRF choice.** Origin verification with standard headers (OWASP), as an ASGI middleware, on top of `SameSite=Lax`:
for POST/PUT/PATCH/DELETE under `/api/` and the console, `Sec-Fetch-Site: cross-site` is refused; otherwise the `Origin`
(or `Referer`) must be the API's own host or a configured origin (`CORS_ORIGINS`, `APP_BASE_URL`, `API_BASE_URL`);
requests with neither header come from non-browser clients, which carry no ambient cookies, and pass. It also covers
login CSRF.

**Alternatives.** Double-submit token: equally strong but needs every front-end call (and the vendor portal) to read a
cookie and echo a header; the Origin check needs no client change and the UI is served from the same origin.
bcrypt/argon2: stronger tuning options but runtime packages; scrypt is memory-hard and in the stdlib. Email codes /
OAuth / 2FA: rejected by the owner as too heavy for this product.

**Consequences.** No new runtime dependency. One additive migration (`b1a7c0de0008`: users.password_hash,
password_set_at, failed_attempts, first_failed_at, locked_until); older local SQLite files gain the columns on start.
A 4-digit PIN is a deliberately light credential: the lockout makes online guessing slow, but a leaked database would
let PINs be brute-forced offline quickly, so real deployments should raise `AUTH_MIN_PASSWORD_LENGTH`.
