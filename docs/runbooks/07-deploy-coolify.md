# Runbook 07: Deploy on Coolify

This runbook uses Coolify as its example; any container host will do. It assumes the lake runs behind a portal: an internal
application that signs people in, hosts other applications and tells each one who is calling. For a plain sign-on proxy see
[Another single sign-on proxy](#another-single-sign-on-proxy), and to build inside a firm's network see [Your own copy](../guides/own-copy.md).

The image builds the web app, installs the packages and copies `plugin/` (the curate skill the MCP server serves). One container, one worker, one volume.

The full set of checks (`CONTRIBUTING.md`), run before every merge and on GitHub before a release, builds this image and checks that it starts with production settings and works end to end: a new firm signs in, an assistant proposes, the person and a steward approve, and the baseline runs (`scripts/check_image.sh`). It is not published anywhere; Coolify builds its own copy.

## App settings

| Setting | Value |
|---|---|
| Source | `<owner>/ecl` repository, `Dockerfile` build pack |
| Build arg | `VITE_BASE_PATH=/ecl/` (must match `ECL_BASE_PATH`) |
| Path | `/ecl` (sub-path, prefix kept by the proxy; confirm the slug at registration) |
| Port | 8000 |
| Portal | sign-in required for this app, except on the routes listed below. Let IT control who may open it, because restricted data is possible |
| Volume | persistent volume on the host's own disk (not a network share) mounted at `/app/data`, writable by uid 10001, which the app runs as |
| Size | for 400 people and 30,000 pages: 2 GB of memory, one or two processor cores and 10 GB of disk including backups |
| Health | container `HEALTHCHECK` (`/healthz`, unprefixed) |
| Outbound traffic | none needed (nothing on the server calls a model or external API); block it if Coolify networking allows |

### What the portal must send

On every request that is not exempt below, the portal signs the person in and sets a few headers. Portals name them
differently, so `ECL_PORTAL_HEADER_PREFIX` says how the names start. With `X-Portal-` they are:

| Header | Value |
|---|---|
| `X-Portal-App` | the same text as `ECL_PORTAL_APP`. If they differ everyone is refused, and the log shows both |
| `X-Portal-Email` or `X-Portal-User` | the person's login, as it appears in the organisation file |

It must remove every header with that prefix that arrives from outside, or anyone could claim to be someone else. So use the
exact prefix your portal sends and protects, not the example here unless it is the same. The portal must also
cover `/ecl/docs` and `/ecl/openapi.json`, which the app itself serves to anyone.

### Routes the portal must let through (the app enforces `Bearer ecl_` tokens itself)

- `POST /mcp`
- `POST /mcp/`
- `GET /agent/v1/layers.md`
- `POST /agent/v1/memory/sync`
- `GET /agent/v1/memory/state`

Agents and skills without an MCP client also need these ([runbook 10](10-skills-that-propose.md)):

- `GET /agent/v1/tools`
- `GET /agent/v1/context`
- `GET /agent/v1/search`
- `GET /agent/v1/read`
- `GET /agent/v1/find-data`
- `GET /agent/v1/inbox`
- `GET /agent/v1/domain-work`
- `POST /agent/v1/notes`
- `POST /agent/v1/flags`
- `POST /agent/v1/proposals`
- `GET /agent/v1/proposals`
- `GET /agent/v1/proposals/{proposal_id}` and `POST /agent/v1/proposals/{proposal_id}/withdraw`, if the proxy accepts
  patterns. Otherwise leave them out: `GET /agent/v1/read?id=<proposal_id>` shows the same result.

The **Contribute** page needs these three ([guide](../guides/contribute.md)). Like the others,
they refuse anyone without a token of their own:

- `GET /agent/v1/contribute.txt`
- `GET /agent/v1/librarian.txt`
- `GET /agent/v1/skills.zip`

Hosted agents need these two ([guide](../guides/hosted-agents.md)). The app accepts only agent keys (`Bearer ecla_…`) there:

- `POST /agent-mcp`
- `POST /agent-mcp/`

Never exempt anything under `/api/v1/`: that is where people approve, signed in. Routes are app-relative and exact. Everything else, including all of `/api/v1/*`, stays behind the portal's sign-in.
Add `GET /mcp/` only if the MCP client opens an SSE stream (stateless JSON mode does not).

## Environment variables

| Variable | Value |
|---|---|
| `ENVIRONMENT` | `production` (image default) |
| `AUTH_MODE` | `portal` (image default; `mock` is refused in production). For another sign-in see [Sign-in modules](#sign-in-modules-optional) |
| `ECL_PORTAL_APP` | the name your portal gives this app, for example `<owner>/ecl` (required) |
| `ECL_PORTAL_HEADER_PREFIX` | how your portal's header names start, ending in a hyphen, for example `X-Portal-` (required, no default) |
| `ECL_BASE_PATH` | `/ecl` |
| `CONTEXT_LAKE_DB` | `/app/data/lake.sqlite3` (image default; required, `:memory:` refused) |
| `ECL_STORAGE` | leave unset for SQLite; see [runbook 09](09-change-database.md) for PostgreSQL |
| `CONTEXT_LAKE_RUNTIME_DIR` | `/app/data` (image default) |
| `CONTEXT_LAKE_SEED` | `none` (image default) |
| `ECL_ORG_CONFIG` | path to the mounted org YAML, e.g. `/app/data/org.yaml` (required: it lists who has access, and the app refuses to start without it) |
| `ECL_ASSISTANT_CHANGES` | leave unset (`confirm`): people approve what their assistant asks for. `direct` skips that step for team facts |
| `ECL_PUBLIC_URL` | the public origin, e.g. `https://<coolify-host>`. Set it if anyone uses an assistant: without it, the approval links shown in a chat do not open. Used with `ECL_BASE_PATH` to build the `web_url` links returned when an assistant is told to decide in the web inbox |
| `ECL_SKILL_PATH` | unset (optional). The image ships `plugin/`, and the MCP server serves `plugin/skills/ecl-curate/SKILL.md` as its `curate` prompt. Set this only to serve a different file |
| `CONTEXT_LAKE_APPROVAL_RULES` | unset (optional). Path to a replacement approval rules file; the built-in rules implement the auto-merge policy ([runbook 08](08-curation-operations.md)) |
| `ECL_FEATURES` | empty (no feature flags are currently defined) |

`CONTEXT_LAKE_SEED` is `none` in the image (an empty store); `demo` seeds the invented Meridian data into an empty store only. The app exits at start-up with a `Configuration error:` line when these are inconsistent.
Run a single worker only (the image does).

## Organisation file

Layers come from one YAML file (start from `config/org.example.yaml`). Mount it read-only as a Coolify file
mount at `/app/data/org.yaml` (or elsewhere) and point `ECL_ORG_CONFIG` at it. It lists the firm, business units,
teams (optionally labelled `fund`, `strategy` or `desk`), stewards, members and identities with their `wall_side`.
It is loaded once at start-up and validated (firm > business unit > team); a bad file stops the app with a
`Configuration error:` line. Changing it needs a redeploy or restart. Wall-side changes should be agreed with compliance.

Give at least one person in the `compliance-oversight` group `wall_side: above_the_wall` or `private_side`. Text that a
private-side person writes for the public side stays hidden from public-side people until compliance approves it, so a
public-side compliance member cannot see or approve it. The log warns at start-up when nobody can.

The same file can hold the firm's topics and other hierarchies ([guide](../guides/hierarchies.md)). Check it before the
first start with `docker run --rm -v <folder>/org.yaml:/tmp/org.yaml:ro <image> python -m context_api.hierarchies check /tmp/org.yaml`,
which also points out misspelt settings and people who are in a team but not under `identities`. Before each later
restart use `docker exec <container> python -m context_api.hierarchies check /app/data/org.yaml --lake`, which says what
would change. If a topic that has pages or viewers is missing from the file, the app stops and the log says what to add.
**Warning:** everyone in the firm, public side included, can read every topic name. Never name one after a private-side deal
or a confidential client. Ask compliance to read the list before the first deployment and whenever names are added.

**This file is the access list.** Everyone who should use the wiki must be named in it, as an identity, a member or a
steward. Someone who passes single sign-on but is not named, and has not been assigned as a viewer, is refused. Before
upgrading from a version without this rule, check that nobody who relies on the wiki is missing from the file.

## Viewers

Viewers have read-only access to a team, a business unit, a topic or the firm-wide pages. They do not need to be in the
organisation file, but they must be able to pass single sign-on. Team and business-unit stewards add viewers to their
own unit; firm stewards can add them anywhere. Viewers never see private-side material.
For people outside the organisation file, access ends after 90 days unless you set `expires_in_days` (365 at most).

- Add: `POST /api/v1/viewers` with `{"person": "name@adviser.example", "target_type": "topic", "target_id": "topic:rates", "note": "Q1 review", "expires_in_days": 90}`. Use `"target_type": "unit"` with a unit id. For the firm-wide pages the unit id is `firm`.
- List: `GET /api/v1/viewers` (add `?include_ended=true` for the full record).
- Someone locked out by mistake: search the container log for `Refused`, which gives the name they signed in with.
- End: `DELETE /api/v1/viewers/<assignment_id>`. It takes effect on the next request, including for their access tokens.

## Sign-in modules (optional)

The image signs people in through the portal and contains no OAuth code. To check Microsoft Entra tokens
in the app instead, build with `--build-arg EXTRAS=[signin-entra]` and set `AUTH_MODE=entra_jwt`, `ENTRA_JWKS_URL`,
`ENTRA_ISSUER` and `ENTRA_AUDIENCE`. Something in front of the app still has to run the login and send the token; use a
single-tenant issuer. For any other provider, install a small Python package with a `create(env)` function that returns
an object with `async sign_in(headers) -> SignedIn`, and set `AUTH_MODE=module` and
`ECL_SIGN_IN_MODULE=package.module:create`. A module only identifies people; the organisation file and viewer
assignments still decide what they see.

### Another single sign-on proxy

The image includes a module for any proxy that can add two headers to a request, such as oauth2-proxy with nginx, Traefik or Envoy.

| Variable | Value |
|---|---|
| `AUTH_MODE` | `module` |
| `ECL_SIGN_IN_MODULE` | `context_signin.proxy:create` |
| `ECL_PROXY_LOGIN_HEADER` | the header that carries the person's email, for example `X-Auth-Request-Email` |
| `ECL_PROXY_SECRET` | a random text of at least 32 characters, for example from `openssl rand -hex 32`. Keep it with your other secrets |

The two `ECL_PORTAL_` settings are not needed. The proxy must do three things on every request that is not exempt:

1. Sign the person in, and refuse the request if that fails.
2. Set the login header itself. A value that arrives from outside must be replaced, or anyone could claim to be someone else.
3. Set `X-ECL-Proxy-Secret` to the secret, again replacing any value from outside. The app refuses requests without it.

The exempt routes above apply to any proxy, and so does the rule not to publish the container port. This module was
tested with made-up requests, not with a real proxy, so work through the acceptance checklist below before anyone uses it.

## First login

1. Open `https://<coolify-host>/ecl/` through the portal. The header shows your identity and units (`/api/v1/me`).
2. Check the Rules page lists your team, business unit and firm. If you see "You don't have access yet", your login is not in the org file (add the email or an alias and restart).
3. As a firm steward, after step 6, ask your assistant to propose one rule for the whole firm. Approve it at the link it gives, have a second firm steward confirm it in their Inbox (with only one firm steward, add the rule yourself in the web app instead), and check that it appears on the Rules page.
4. Create a personal access token with "Connect your assistant" in the account menu (shown once) and keep it out of any file under version control.
5. Take the guided tour (question mark in the top bar) so stewards know the Inbox, where automatic merges and approvals appear.
6. Set `ECL_URL` and `ECL_TOKEN`, install the plugin and pull your layered briefing ([runbook 01](01-claude-code-mcp.md); Codex: [runbook 02](02-codex-mcp.md)).

## Upgrade and roll back

1. Back up: `docker exec <container> bash scripts/backup.sh`.
2. Deploy the new image on the same volume. The database is brought up to date at start-up; this takes seconds.
3. Check `/healthz`, then sign in and open a page.

To go back, deploy the previous image on the same volume. An older image opened an upgraded lake of 30,000 pages in our
test and lost nothing, but features it does not know are not shown. If anything looks wrong, restore the backup
([runbook 06](06-backup-restore.md)).

Logs go to the container's output: `docker logs <container>`, or the Logs tab in Coolify.

## Demo instance

To show the synthetic fixtures, deploy a second app from the same image with `CONTEXT_LAKE_SEED=demo` and its own
volume and slug. Never run demo seeding against the real instance.

## Personal access tokens

Tokens (`ecl_...`) are created in the web app (SSO surface) and used as `Authorization: Bearer ecl_...` against
`/mcp/*` and `/agent/v1/*` only. Set `ECL_URL=https://<coolify-host>/ecl` and `ECL_TOKEN=ecl_...` for
`scripts/ecl_sync.py`. Tokens expire after 90 days by default; revoke from the UI.

## Acceptance checklist

1. The container health check (`/healthz`, unprefixed) is green.
2. `GET https://<host>/ecl/` serves the UI; bare `/ecl` redirects to `/ecl/`.
3. An unauthenticated request to `/ecl/api/v1/me` is stopped by the portal (login page, not app data).
3a. Signed in, send the login header yourself, naming a colleague (your prefix followed by `Email`, such as `X-Portal-Email`, and `App` with the app's name; do the same with `User`, and check that a made-up `Roles` value does not appear under `roles`. With the proxy module, your `ECL_PROXY_LOGIN_HEADER`): `/ecl/api/v1/me` must still show you. If it shows the colleague, the portal or proxy is not replacing that header. Do not let anyone in until it does.
4. `curl -H "Authorization: Bearer ecl_..." -X POST https://<host>/ecl/mcp/` reaches the MCP gate, not the portal's login page; a request with no token returns 401 from the app.
5. A personal access token is refused on `/ecl/api/v1/*` (the SSO surface).
6. `GET /ecl/agent/v1/layers.md` with a token returns your layers; a second request with `If-None-Match` returns 304.
7. `python ecl_sync.py push --dry-run` then `push` creates private memories; `GET /agent/v1/memory/state?origin=claude-code` lists them.
8. A note containing a dummy password is rejected by the sync and by promotion.
9. Ask your assistant to promote a note to a team as a non-steward without corroboration: it answers `waiting_for_you` with a link. Open the link and approve: the change then waits for that team's stewards; after approval it appears in the team's section and carries a link to its source. A promotion of text on a sensitive topic (for example mentioning a named person's redundancy) is rejected with reasons.
9a. As a team steward, do the same with a durable public-side note to your own team: once you approve, it is saved at once, and appears under "Added automatically" in the Inbox with an Undo button.
9b. Sign in as someone who is not in the org file: every page is refused (403 `no_access`). Add them as a viewer of one topic: they see that topic only and cannot edit. End the assignment: they are refused again.
10. A public-side user cannot read private-side claims (404) and the read is receipted.
11. Settings guards: starting with `AUTH_MODE=mock` or an in-memory database under `ENVIRONMENT=production` exits with `Configuration error:`.
12. `scripts/backup.sh` produces a dated directory with the two database files; a restore into the demo app passes runbook 06 step 6.
13. `CONTEXT_LAKE_SEED=none` leaves the real instance without demo data; the demo instance is a separate app.

## Backups

Schedule `docker exec <container> bash scripts/backup.sh` nightly. It writes to `/app/data/backups/<date>` on the same volume, so copy that folder elsewhere too (see [runbook 06](06-backup-restore.md)); it backs up both database files (main store and version ledger).

## Security notes

- **Do not publish the container port.** The app trusts the portal's headers on people-facing routes. Port 8000 must only be reachable through the portal; anyone who can reach it directly can impersonate any user. Check this on the container host after the first deploy.
- **Keep `ENVIRONMENT=production`.** It is set in the image; without it the app falls back to local mock sign-in.
- **Token-only routes** (`/mcp`, `/agent/v1/*`) ignore the portal's headers and accept only personal access tokens (`Bearer ecl_…`). `/agent-mcp` ignores them too and accepts only agent keys (`Bearer ecla_…`), which work nowhere else.
- **Backups** are written owner-only (`umask 077`); copy them off the host only to sanctioned storage.
