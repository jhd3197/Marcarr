# Security

## Reporting a problem

Please report vulnerabilities privately, not in a public issue: on the repo, go to
**Security → Report a vulnerability** (GitHub private vulnerability reporting). This is a
solo side project, so there is no SLA, but reports are read and fixed first.

## Supported versions

Only the latest release gets fixes. Upgrade with `pip install -U "marcarr[all]"`, a new
Docker image, or a new Windows zip.

## How to run Marcarr safely

Marcarr is a self-hosted, single-user app for a trusted network.

- **Do not expose it to the internet directly.** For remote access use a VPN, or a reverse
  proxy that does its own authentication, and list the proxy's host name in
  `MARCARR_ALLOWED_HOSTS`.
- By default `marcarr serve` listens on `127.0.0.1` only. The Docker image listens on
  `0.0.0.0` inside the container; publish the port only where you need it
  (`-p 127.0.0.1:7470:7470` keeps it on the host).
- Keep the admin key somewhere safe (a password manager). Renew it from Settings >
  Connected apps if it leaks: every other signed-in browser is signed out.
- Give each connected app (FansCut, Doblarr, an MCP client) its own API key with only the
  scopes it needs, from Settings > Connected apps:

  | Scope | What it may do |
  |---|---|
  | `read` | GET: titles, scenes, tags, jobs, registered apps, modules (any of the data scopes below also includes reading) |
  | `propose` | Add a tag on a scene, mark a cut, and add a custom tag (`POST /tags/mine`). Editing or deleting "My tags" stays with the person |
  | `review` | Keep and drop tags and cuts |
  | `run` | Start analysis, cancel a job, pause and resume |
  | `apps:register` | Only `POST /apps/register` (the heartbeat). Not even reading. Safe to leave in a container's env |

  Settings, keys, webhooks and backups need the admin key (or a signed-in browser).

## Signing in (since 0.2.0)

Who may use Marcarr:

| Caller | Gets in with |
|---|---|
| A browser or script on another machine | the **admin key** (`X-Api-Key` or `Authorization: Bearer`), or a web session made with it |
| A connected app | its **app key**, held to its scopes (every data key may read, an `apps:register`-only key may not; settings, keys, webhooks and backups need the admin key) |
| This machine itself (loopback, not through a proxy) | nothing, unless `server.trust_localhost: false` |

**First run.** Until there is an admin key only this machine gets in. The setup screen makes
the admin key, shows it once and signs the browser in with an HttpOnly, SameSite=Strict
session cookie (an HMAC-signed expiry, 30 days; never the key). From another machine, for
example through Docker's port forwarding, the setup screen asks for the **setup code**
Marcarr prints in its log at start (`docker logs marcarr`). Other ways to get the key:

- `MARCARR_ADMIN_KEY` (or `MARCARR_ADMIN_KEY_FILE` for Docker secrets): used as an admin key
  as long as it is set; never written to disk.
- `marcarr admin-key` (Docker: `docker exec -it marcarr marcarr admin-key`): prints a new
  admin key; the old one and every web session stop working. Use it if you lose the key.

**Upgrading from 0.1.x.** Nothing locks you out silently. While there is no admin key the
log says so at every start, with the setup code; the web page shows the setup screen; and
calls without a key from other machines get HTTP 401 explaining the options above. App keys
made before keep working. `server.require_key` is gone (other machines always need a key;
old files still load). The `?apikey=` query parameter is refused (HTTP 400): send the
header. A request whose `Origin` matches the host no longer counts as the web page.

**Reverse proxies.** A proxy on the same machine connects from loopback, so Marcarr does not
treat a loopback request carrying `X-Forwarded-For`, `X-Real-IP` or `Forwarded` as local.
List the proxy in `server.trusted_proxies` or `MARCARR_TRUSTED_PROXIES` (IPs or CIDRs) so
the real caller's address is used for rate limits and the loopback check; anyone it forwards
still needs the admin key or a session. To make this machine sign in too, set
`server.trust_localhost: false`. Both settings change only in `config.yaml`.

Keys are compared in constant time. Wrong keys, sign-in and setup attempts are rate limited
per client.

## What Marcarr protects

- **Host check (DNS rebinding).** Marcarr answers only to host names a stranger's domain
  cannot be: `localhost`, LAN IPs, single-word names (`marcarr`, `nas`) and LAN names
  (`.local`, `.lan`, `.home.arpa`, `.internal`). Other names, such as a reverse proxy's
  domain or a public IP, go in `server.allowed_hosts` or `MARCARR_ALLOWED_HOSTS`;
  anything else gets HTTP 421.
- **Cross-site requests.** A state-changing request that a browser marks as coming from
  another site (`Sec-Fetch-Site`, `Origin`) is refused, so a web page you visit cannot
  change your Marcarr.
- **Rate limits** on key minting, connection tests, wrong API keys and the media routes.
- **Secrets** (Plex token, AI keys, TMDB key) can come from `config.yaml` or from the
  environment (`MARCARR_PLEX_TOKEN`, `MARCARR_AI_API_KEY`, `MARCARR_TMDB_API_KEY`, each also
  as `..._FILE` for Docker secrets). The settings API returns them masked (`••••`) and keeps
  the stored value when the mask comes back.
- **API keys** are stored as SHA-256 hashes and shown once, when made or renewed.
- **Secrets stay out of logs and job errors**: known secret values and token-looking strings
  are replaced with `••••`. `config.yaml` is written atomically with mode 0600, and secrets
  from the environment are never written to it. Pointing the Plex address or the AI base URL
  at another server (a different scheme or host) needs the token or key typed again, so a
  changed address cannot receive the old secret. A new port or path on the same scheme and
  host keeps it.
- **Outgoing URLs** (webhooks, Plex, the AI base URL, images) are checked before each call:
  link-local and cloud metadata addresses (`169.254.0.0/16`, `fd00:ec2::254`, ...) are
  refused, names are resolved and re-checked, and redirects are not followed. LAN and
  loopback addresses are allowed (Plex is usually there). To allow a blocked address, list
  it in `server.outbound_allow` or `MARCARR_OUTBOUND_ALLOW`.
- **Webhooks** are signed: `X-Marcarr-Signature-V2` is HMAC-SHA256 of
  `<X-Marcarr-Timestamp>.<body>` (reject old timestamps to stop replays;
  `marcarr.client.verify_webhook` does both). The older `X-Marcarr-Signature` (body only)
  is still sent. The secret is shown when the webhook is made or renewed ("New secret").

## Checks on every change

- CodeQL (Python, TypeScript, GitHub Actions) and a gitleaks secret scan on pull requests
  and on pushes to `dev` and `main`.
- `pip-audit` and `npm audit` in CI.
- Dependabot proposes dependency, Actions and Docker base image updates weekly, a week after
  each release (cooldown), into `dev`.
