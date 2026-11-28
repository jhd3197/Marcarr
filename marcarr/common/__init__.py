"""Shared infrastructure for Marcarr and the apps built next to it (FansCut, Doblarr).

Everything here imports with a plain ``pip install marcarr``: no numpy, Pillow or
Prompture. The pieces:

* ``errors``: the exception hierarchy (``MarcarrError`` and friends).
* ``db``: one SQLite connection behind a lock, WAL, a migration runner.
* ``jobs``: a job queue in SQLite with worker lanes (``JOBS_TABLE`` is its schema).
* ``config``: ``ConfigBase`` for a config.yaml: secrets, masking, env overrides, safe saves.
* ``clients``: an HTTP base with retries, Plex, and Sonarr/Radarr (``ArrClient``).
* ``fileio``: atomic writes. ``logs``: console + rotating file logging.
* ``security``: the request guard (Host check, cross-site blocking, headers) and rate limits.

These are the stable names; anything prefixed with ``_`` may change.
"""
