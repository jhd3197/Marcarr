# Marcarr

*marcar*: to mark.

Marcarr is a self-hosted service that runs next to Plex. It looks at each film
or episode once and records what is in it: camera cuts, subtitle lines, scenes,
measured signals, faces, cast and tags ("christmas", "rain", "a cave"). Other
apps ask Marcarr instead of analysing the file again.

Its first two clients are [FansCut](https://github.com/jhd3197/FansCut), which
builds cuts from tagged scenes, and [Doblarr](https://github.com/jhd3197/Doblarr),
which dubs and needs to know where a line is said and who is on screen.

## On its own

You don't need FansCut or Doblarr to use Marcarr. Point it at your Plex server
and it gives you:

- **Scene search across your library**: every rain scene, every Christmas
  dinner, every scene with a given actor, with the film and the time it starts.
- **Plex labels and collections**: films with a tag get a label (`marcarr:christmas`),
  so a Kometa or smart-collection rule can build a "Christmas scenes" row.
- **A review page**: accept, fix or reject what the AI proposed, scene by scene.
- **Tools for AI clients**: an MCP server, so an assistant can ask "where does
  this happen?" or tag a scene itself.
- **An API and one JSON file per video**: for any other tool that wants to know
  what is in a file without decoding it.

## Install

Marcarr needs **ffmpeg** (the Docker image and the Windows bundle include it) and, for
analysis, access to the same video files Plex sees. It listens on port **7470**; the first
run opens a setup page for Plex.

### Docker (Linux, macOS, Windows, NAS)

```
mkdir -p config && chown -R 1000:1000 config      # the container runs as uid 1000
docker run -d --name marcarr -p 7470:7470 \
  -v ./config:/config \
  -v /path/to/media:/data:ro \
  ghcr.io/jhd3197/marcarr:latest
```

Or with Compose: download [docker-compose.yml](docker-compose.yml), edit the media path and
`MARCARR_PLEX_URL`, then `docker compose up -d`. Open http://localhost:7470.

**First start (0.2.0+):** the setup screen makes Marcarr's admin key, shown once, and signs
your browser in. Docker's port forwarding makes your browser count as another machine, so the
screen asks for the **setup code** printed in `docker logs marcarr`. Or set
`MARCARR_ADMIN_KEY`, or run `docker exec -it marcarr marcarr admin-key`. See
[SECURITY.md](SECURITY.md). Upgrading from 0.1.x? Read the [CHANGELOG](CHANGELOG.md) first.

- `/config` holds `config.yaml` and Marcarr's data (database, caches, face models, log).
- Mount your media where Plex sees it (the compose file uses `/data`), or map Plex's paths to
  the container's in Settings > Plex.
- Secrets can come from the environment: `MARCARR_PLEX_TOKEN`, `MARCARR_AI_API_KEY`,
  `MARCARR_TMDB_API_KEY` (each also as `..._FILE` for Docker secrets).
- Marcarr answers only to host names that cannot be someone else's domain: `localhost`, LAN IPs,
  single-word names like `marcarr` and LAN names like `nas.local`. Behind a reverse proxy or on a
  public IP, list the name in `MARCARR_ALLOWED_HOSTS` (comma-separated), or you get HTTP 421.
- Images are `linux/amd64` and `linux/arm64`. Tags: `latest`, `0.3.2` and `0.3` for each release.
  To build it yourself: `docker compose up -d --build`.

### Windows, Linux, and macOS (standalone)

Download the build for your OS from the
[latest release](https://github.com/jhd3197/Marcarr/releases/latest). Names look like
`Marcarr.main.<version>.win-x64.zip` or `Marcarr.main.<version>.linux-x64.tar.gz`.
Each file has a `.sha256`, and the release also has a combined `SHA256SUMS`.

- **Windows:** unzip and double-click `Marcarr.bat`, or run the `win-x64-installer`.
  Python and ffmpeg are inside; settings and data stay in the `config` folder next
  to the launcher.
- **Linux and macOS:** unpack the `tar.gz` and run `./marcarr serve`. There is also
  an unsigned `.app` zip on macOS (Gatekeeper will warn until the app is signed).

Releases through 0.3.2 only shipped `Marcarr-<version>-windows-x64.zip`.

### pip / pipx (any OS)

```
pipx install "marcarr[all]"        # or: pip install "marcarr[all]"
marcarr serve                      # http://127.0.0.1:7470
```

The extras:

| Install | What you get |
| --- | --- |
| `marcarr` | the shared parts other apps build on (`marcarr.common`, `marcarr.client`, `marcarr.api`); light, no video libraries |
| `marcarr[analysis]` | what `marcarr serve` and `marcarr analyse` need: numpy, Pillow, Prompture (media + OpenAI) |
| `marcarr[faces]` | who is on screen (OpenCV) |
| `marcarr[mcp]` | `marcarr mcp` |
| `marcarr[all]` | all of the above: the full app, as in the Docker image and the Windows bundle |

Without `[analysis]`, `marcarr serve` and `marcarr analyse` stop and say what to install.

Install ffmpeg first (`winget install Gyan.FFmpeg`, `brew install ffmpeg`, `apt install ffmpeg`).
Config is `./config.yaml`, or
the path in `$MARCARR_CONFIG`.

### From source

```
python -m venv .venv && .venv/Scripts/pip install -e ".[all,dev]"   # or bin/pip
cd ui && npm install && npm run build && cd ..
marcarr serve                      # http://127.0.0.1:7470
```

Settings are in `config.yaml` (see `config.example.yaml`); the Settings page edits it.

Other commands: `marcarr scan` (read Plex once), `marcarr analyse <file>`
(one file, no Plex), `marcarr mcp` (MCP server on stdio), `marcarr status`.

For UI work without Plex: `python scripts/seed_demo.py --config demo/config.yaml video.mp4`,
then `marcarr --config demo/config.yaml serve`, and `npm run dev` in `ui/`
(proxies `/api` to port 7470).

## Layout

- `marcarr/stages/`: the analysis code taken from FansCut (subtitles, scenes,
  signals, cast, faces, the tagger and its prompts, the 130-tag list).
- `marcarr/pipeline.py`: the seven steps per video, states, staleness, cost.
- `marcarr/routes/`: the v1 API. `ui/src/api/types.ts` is the contract.
- `ui/`: React + Vite, built from the design in `docs/design/`.

Connecting FansCut and Doblarr: [docs/CLIENTS.md](docs/CLIENTS.md). Building on Marcarr:
[docs/API.md](docs/API.md) (embedding) and [docs/COMMON.md](docs/COMMON.md) (shared infrastructure).
The plan: [docs/PLAN.md](docs/PLAN.md). Cutting a release: [docs/RELEASING.md](docs/RELEASING.md). Shared settings pages: [docs/SETTINGS-SPEC.md](docs/SETTINGS-SPEC.md).

## Releases

The process is in [docs/RELEASING.md](docs/RELEASING.md). Short version: bump
`__version__`, merge `dev` into `main` with a regular merge, and push a `v<version>`
tag. [release.yml](.github/workflows/release.yml) (as `github-actions[bot]`)
verifies the tag is on a verified `main` commit, writes Sonarr-style notes, attaches
standalone builds for Windows, Linux (gnu and musl, x64 and arm64) and macOS, and
publishes the package to PyPI and the images to GHCR (`ghcr.io/jhd3197/marcarr`).
To also publish to Docker Hub, add the `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`
secrets. To test the full matrix without publishing, run **Release** from the
Actions tab (a dry run).

[ci.yml](.github/workflows/ci.yml) runs on every pull request and on pushes to `dev` and
`main`: ruff and pytest (Linux Python 3.11 and 3.12, Windows 3.12), mypy (once, on Linux 3.12), the web UI typecheck, tests
and build, a Docker build with a start-up check, and a full build and start-up check of the
Windows bundle. The full standalone matrix is release/dry-run only, so pull requests
do not pay for it.
