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
- Give each connected app (FansCut, Doblarr, an MCP client) its own API key with only the
  scopes it needs (`read`, `propose`, `review`, `run`), from Settings > Connected apps.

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
- **Webhooks** are signed with HMAC-SHA256 (`X-Marcarr-Signature`).

## Checks on every change

- CodeQL (Python, TypeScript, GitHub Actions) and a gitleaks secret scan on pull requests
  and on pushes to `dev` and `main`.
- `pip-audit` and `npm audit` in CI.
- Dependabot proposes dependency, Actions and Docker base image updates weekly, a week after
  each release (cooldown), into `dev`.
