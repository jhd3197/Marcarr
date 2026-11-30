# fixtureapp

A minimal package used only to exercise Marcarr's reusable release workflow
the way FansCut or Doblarr would call it: a different module name, no pip
extras, a custom UI directory, and a health path that is not Marcarr's.

Not published. See `docs/RELEASING.md` and `.github/workflows/release-fixture-dryrun.yml`.

A `Dockerfile` is included so the fixture caller can dry-run the
`simulate_dev_push` / docker-only path (`linux/amd64` only). That build is
never pushed.

The root `package.json` / `package-lock.json` exist so a dry run with
`ui_package_dir: "."` exercises npm cache path normalization. The UI is still
the static page in `web/`; there is no `npm run build`.
