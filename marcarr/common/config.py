"""A config.yaml as a pydantic model: secrets, masking, env overrides, safe saves.

Subclass ConfigBase and describe the app in class variables:

    class Config(ConfigBase):
        ENV_FIELDS = {"MYAPP_PLEX_TOKEN": "plex.token"}   # env var -> dotted path
        READ_ONLY = ("server.port",)                       # the settings API may not change
        SECRET_MAPS = ("ai.keys",)                         # dicts whose every value is secret
        OPAQUE = ("analysis.steps",)                       # dicts replaced whole, not merged
        SECRET_TARGETS = {"plex.url": ("plex.token",)}     # a new URL needs its secret again
        plex: PlexCfg = Field(default_factory=PlexCfg)

        ECHOED = ("faces.models",)                         # extras the settings API adds
        CONFIG_MIGRATIONS = [m1, m2]                       # file layout steps (config_version)
        BACKUPS = 5                                        # timestamped copies kept on save
        plex: PlexCfg = Field(default_factory=PlexCfg)

    cfg = Config.load("config.yaml")        # runs pending file migrations first
    cfg.save("config.yaml")                 # atomic, mode 0600, the old file backed up;
                                            # env-provided values are not written
    cfg.masked()                            # secrets as "••••" for a settings page
    cfg = cfg.merge_update(body)            # a "••••" sent back keeps the stored secret
    cfg = cfg.merge_update(body, view=shown)    # ...and extras echoed back unchanged are fine
    cfg = cfg.merge_update(change, caller="local")  # in-process: READ_ONLY does not apply

A field is secret when declared with Secret(). Each ENV_FIELDS variable may also be
given as <NAME>_FILE, a path to read the value from (Docker secrets).

The file carries ``config_version``: the number of CONFIG_MIGRATIONS it has been
through. Each step takes the raw mapping at version N-1 and returns it at version N
(so a renamed key keeps its value). load() runs the missing steps, keeps the file
as it was in ``<name>.pre-migrate.bak`` and writes the migrated one; a file from a
newer version of the app is refused rather than silently rewritten.
"""

from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import logging
import os
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, ClassVar, Literal, TypeVar
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, Field, PrivateAttr, ValidationError

from .errors import ConfigError
from .fileio import atomic_write

log = logging.getLogger("marcarr.common.config")

MASK = "••••"
VERSION_KEY = "config_version"
Caller = Literal["http", "local"]
BadFile = Literal["raise", "reset"]
FileMigration = Callable[[dict[str, Any]], dict[str, Any]]
_MISSING = object()

C = TypeVar("C", bound="ConfigBase")


def Secret(default: str = "") -> Any:  # noqa: N802 - reads like a type in the models
    """A str field that the settings API masks and logs must not show."""
    return Field(default=default, json_schema_extra={"secret": True})


def secret_paths(model: type[BaseModel], prefix: str = "") -> list[str]:
    """Dotted paths of every Secret() field, nested models included."""
    out: list[str] = []
    for name, f in model.model_fields.items():
        key = f.alias or name
        extra = f.json_schema_extra
        if isinstance(extra, dict) and extra.get("secret"):
            out.append(prefix + key)
        ann = f.annotation
        if isinstance(ann, type) and issubclass(ann, BaseModel):
            out += secret_paths(ann, f"{prefix}{key}.")
    return out


def dig(d: dict[str, Any], path: str) -> tuple[dict[str, Any], str]:
    """The dict holding a dotted path's leaf (created on the way), and the leaf's name."""
    *parents, leaf = path.split(".")
    for k in parents:
        d = d.setdefault(k, {})
    return d, leaf


def lookup(d: Any, path: str) -> Any:
    for k in path.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def env_overrides(fields: dict[str, str]) -> dict[str, str]:
    """{dotted path: value} for each variable that is set, directly or as <NAME>_FILE."""
    out: dict[str, str] = {}
    for name, path in fields.items():
        val = os.environ.get(name, "").strip()
        file = os.environ.get(f"{name}_FILE", "").strip()
        if not val and file:
            try:
                val = Path(file).read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise ConfigError(f"{name}_FILE: cannot read {file}: {exc.strerror}") from exc
        if val:
            out[path] = val
    return out


def url_origin(url: Any) -> str:
    """scheme://host:port of a URL, lower case ("" for none), to tell servers apart."""
    s = str(url or "").strip()
    if not s:
        return ""
    try:
        u = urlsplit(s if "://" in s else "http://" + s)
        port = u.port or {"http": 80, "https": 443}.get(u.scheme, 0)
    except ValueError:
        return s.lower()
    return f"{u.scheme}://{(u.hostname or '').lower()}:{port}"


def url_server(url: Any) -> str:
    """scheme://host of a URL, lower case ("" for none): the server a saved secret
    belongs to. The port and path are left out: Plex moved to another port, or an AI
    endpoint's path changed, is still the same machine. A URL that does not parse is
    returned whole, so it only matches itself."""
    s = str(url or "").strip()
    if not s:
        return ""
    try:
        u = urlsplit(s if "://" in s else "http://" + s)
        u.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError:
        return s.lower()
    host = (u.hostname or "").lower().rstrip(".")
    if not host:
        return s.lower()
    return f"{u.scheme.lower()}://{host}"


def same_server(a: Any, b: Any) -> bool:
    """Do two URLs reach the same server (scheme and host; any port and path)?"""
    return url_server(a) == url_server(b)


def read_yaml(p: Path) -> dict[str, Any]:
    """A YAML mapping from a file ({} when the file is missing or empty)."""
    if not p.is_file():
        return {}
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        raise ConfigError(f"{p}: invalid YAML{where}") from exc
    if raw is not None and not isinstance(raw, dict):
        raise ConfigError(f"{p}: top level must be a mapping")
    return raw or {}


def _section_model(model: type[BaseModel], key: str) -> type[BaseModel] | None | Literal[False]:
    """The nested model under `key` (by alias or name), None for a plain field, False
    when the model has no such field."""
    for name, f in model.model_fields.items():
        if key in (name, f.alias):
            ann = f.annotation
            return ann if isinstance(ann, type) and issubclass(ann, BaseModel) else None
    return False


def split_unknown(model: type[BaseModel], raw: dict[str, Any]) -> dict[str, Any]:
    """Remove from `raw` (in place) every key `model` does not know, at any depth of its
    nested section models, and return them as a tree of the same shape."""
    out: dict[str, Any] = {}
    for key in list(raw):
        sub = _section_model(model, str(key))
        if sub is False:
            out[key] = raw.pop(key)
        elif sub is not None and isinstance(raw[key], dict):
            inner = split_unknown(sub, raw[key])
            if inner:
                out[key] = inner
    return out


def _put_back(data: dict[str, Any], extra: dict[str, Any]) -> None:
    for key, val in extra.items():
        if isinstance(val, dict) and isinstance(data.get(key), dict):
            _put_back(data[key], val)
        elif key not in data:
            data[key] = copy.deepcopy(val)


def _leaves(d: Any, prefix: str = "", opaque: frozenset[str] = frozenset()) -> dict[str, Any]:
    if not isinstance(d, dict) or not d or prefix.rstrip(".") in opaque:
        return {prefix.rstrip("."): d} if prefix else {}
    out: dict[str, Any] = {}
    for k, v in d.items():
        out.update(_leaves(v, f"{prefix}{k}.", opaque))
    return out


def _drop_path(raw: dict[str, Any], loc: Sequence[Any]) -> str | None:
    """Delete the value a validation error points at (a list field goes whole);
    the dotted path deleted, or None when it is not in the file."""
    keys: list[str] = []
    for part in loc:
        if not isinstance(part, str):
            break
        keys.append(part)
    if not keys:
        return None
    d: Any = raw
    for k in keys[:-1]:
        d = d.get(k) if isinstance(d, dict) else None
    if not isinstance(d, dict) or keys[-1] not in d:
        return None
    del d[keys[-1]]
    return ".".join(keys)



class ConfigBase(BaseModel):
    ENV_FIELDS: ClassVar[dict[str, str]] = {}
    READ_ONLY: ClassVar[tuple[str, ...]] = ()
    SECRET_MAPS: ClassVar[tuple[str, ...]] = ()
    OPAQUE: ClassVar[tuple[str, ...]] = ()
    # URL field -> the secrets sent to it. Pointing the URL at another server (another
    # scheme or host) while keeping a stored secret (sent back masked) is refused: the
    # secret must be typed again, so a settings change cannot ship a saved token to a
    # new host. A new port or path on the same scheme and host keeps it.
    SECRET_TARGETS: ClassVar[dict[str, tuple[str, ...]]] = {}
    # Dotted paths the settings API adds to what it shows (counts, computed values):
    # a PUT that sends them back has them dropped instead of refused.
    ECHOED: ClassVar[tuple[str, ...]] = ()
    # The file's layout steps; config_version is their count. Never edit a released
    # step; append a new one.
    CONFIG_MIGRATIONS: ClassVar[Sequence[FileMigration]] = ()
    # Timestamped copies of the previous file kept by save() (0: none).
    BACKUPS: ClassVar[int] = 5
    # A config.yaml that cannot be read: "raise" (ConfigError; the app does not start) or
    # "reset": keep it as <name>.corrupt-<stamp>.bak, drop the values that do not fit
    # (or start from the defaults), log a warning and carry on.
    ON_BAD_FILE: ClassVar[BadFile] = "raise"
    # Keep keys the model does not know (a newer version's, a hand-written note) and
    # write them back on save, instead of dropping them.
    KEEP_UNKNOWN: ClassVar[bool] = False

    _unknown: dict[str, Any] = PrivateAttr(default_factory=dict)
    _load_warnings: list[str] = PrivateAttr(default_factory=list)

    # -- loading and saving -------------------------------------------------------------
    @classmethod
    def config_version(cls) -> int:
        return len(cls.CONFIG_MIGRATIONS)

    @classmethod
    def parse(cls: type[C], raw: dict[str, Any] | None) -> C:
        data = {k: v for k, v in (raw or {}).items() if k != VERSION_KEY}
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            raise ConfigError(str(exc)) from exc

    @classmethod
    def migrate(cls, raw: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """The raw file brought to config_version(), and whether a step changed it.
        A no-op step does not count, so a hand-written file is not rewritten for it.
        Override to add checks; call super() to run the steps."""
        raw = copy.deepcopy(raw)
        have = raw.pop(VERSION_KEY, 0)
        if not isinstance(have, int) or isinstance(have, bool) or have < 0:
            have = 0
        want = cls.config_version()
        if have > want:
            raise ConfigError(f"{VERSION_KEY} {have} is newer than this program understands "
                              f"({want}); update it before using this config")
        before = copy.deepcopy(raw)
        for step in list(cls.CONFIG_MIGRATIONS)[have:]:
            raw = step(raw)
            if not isinstance(raw, dict):
                raise ConfigError("a config migration step must return a mapping")
        return raw, raw != before

    @classmethod
    def env_overrides(cls) -> dict[str, str]:
        return env_overrides(cls.ENV_FIELDS)

    @classmethod
    def load(cls: type[C], path: Path | str, *, on_bad_file: BadFile | None = None) -> C:
        """The file (missing = all defaults), migrated, with the environment on top.

        on_bad_file (default ON_BAD_FILE): "raise" refuses a file that is not YAML, not a
        mapping or holds invalid values; "reset" keeps a copy of it and loads what it can
        (see load_warnings). A file from a newer version is always refused."""
        p = Path(path)
        mode = on_bad_file or cls.ON_BAD_FILE
        warnings: list[str] = []
        try:
            file_raw = read_yaml(p)
        except ConfigError as exc:
            if mode != "reset":
                raise
            cls._keep_bad(p, warnings, str(exc))
            file_raw = {}
        raw, changed = cls.migrate(file_raw)
        if changed and p.is_file():
            # keep the file as it was, then write the migrated layout
            try:
                migrated = cls._lenient(raw, mode, [], None)
                atomic_write(p.with_name(p.name + ".pre-migrate.bak"), p.read_bytes(),
                             mode=0o600)
                atomic_write(p, migrated._render(p, raw_env={}), mode=0o600)
            except OSError:
                pass  # a read-only config still loads, migrated in memory
        raw = copy.deepcopy(raw)
        unknown = split_unknown(cls, raw) if cls.KEEP_UNKNOWN else {}
        for path_, val in cls.env_overrides().items():
            d, leaf = dig(raw, path_)
            d[leaf] = val
        cfg = cls._lenient(raw, mode, warnings, p)
        cfg._unknown = unknown
        cfg._load_warnings = warnings
        return cfg

    @property
    def load_warnings(self) -> list[str]:
        """What load() had to drop or reset (on_bad_file="reset"); empty when the file
        was fine."""
        return list(self._load_warnings)

    @classmethod
    def _keep_bad(cls, p: Path, warnings: list[str], why: str) -> None:
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest = p.with_name(f"{p.name}.corrupt-{stamp}.bak")
        try:
            shutil.copy2(p, dest)
            with contextlib.suppress(OSError):
                os.chmod(dest, 0o600)
            kept = f"; the file was kept as {dest.name}"
        except OSError:
            kept = ""
        msg = f"{why}: loading the defaults instead{kept}"
        warnings.append(msg)
        log.warning("config: %s", msg)

    @classmethod
    def _lenient(cls: type[C], raw: dict[str, Any], mode: BadFile, warnings: list[str],
                 p: Path | None) -> C:
        """parse(), or with mode "reset" the values that do not validate dropped one by
        one (each warned); the defaults when that is not enough."""
        if mode != "reset":
            return cls.parse(raw)
        data = {k: v for k, v in copy.deepcopy(raw).items() if k != VERSION_KEY}
        for _ in range(100):
            try:
                return cls.model_validate(data)
            except ValidationError as exc:
                dropped = False
                for err in exc.errors():
                    where = _drop_path(data, err.get("loc", ()))
                    if where:
                        dropped = True
                        msg = f"{where}: {err.get('msg', 'invalid')}; using the default"
                        warnings.append(msg)
                        log.warning("config: %s", msg)
                if not dropped:
                    break
        if p is not None and p.is_file():
            cls._keep_bad(p, warnings, f"{p}: invalid settings")
        return cls.parse({})

    def dump(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True)

    def save(self, path: Path | str, *, only: Sequence[str] | None = None,
             minimal: bool = False) -> None:
        """Write the file atomically (mode 0600), first keeping the old one as a
        timestamped backup (the last BACKUPS are kept). Values that came from the
        environment are not written: the file keeps what it had for them.

        only: dotted paths or whole sections to write from this object; everything else
        stays as it is in the file now (another process's change to another section
        survives). minimal: leave out values equal to the defaults."""
        p = Path(path)
        data = self._render_data(p, raw_env=None)
        if minimal:
            data = self._minimal(data)
        if only is not None:
            data = self._only(p, data, only)
        text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
        try:
            if p.is_file() and p.read_text(encoding="utf-8") == text:
                return  # nothing changed: no write, no backup
        except (OSError, UnicodeDecodeError):
            pass
        self._backup(p)
        atomic_write(p, text, mode=0o600)

    def _only(self, p: Path, data: dict[str, Any], only: Sequence[str]) -> dict[str, Any]:
        try:
            out = read_yaml(p)
        except ConfigError:
            out = {}
        for path_ in only:
            parent: Any = data
            *parents, last = path_.split(".")
            for k in parents:
                parent = parent.get(k) if isinstance(parent, dict) else None
            if not isinstance(parent, dict) or last not in parent:
                raise ConfigError(f"unknown setting {path_!r}")
            d, leaf = dig(out, path_)
            d[leaf] = copy.deepcopy(parent[last])
        if VERSION_KEY in data:
            out = {VERSION_KEY: data[VERSION_KEY], **{k: v for k, v in out.items()
                                                       if k != VERSION_KEY}}
        return out

    def _minimal(self, data: dict[str, Any]) -> dict[str, Any]:
        try:
            defaults = type(self).parse({}).dump()
        except ConfigError as exc:
            raise ConfigError("minimal save needs every setting to have a default") from exc

        def strip(d: dict[str, Any], dflt: Any, top: bool) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for k, v in d.items():
                if top and k == VERSION_KEY:
                    out[k] = v
                    continue
                base = dflt.get(k, _MISSING) if isinstance(dflt, dict) else _MISSING
                if isinstance(v, dict) and isinstance(base, dict) and v:
                    inner = strip(v, base, False)
                    if inner:
                        out[k] = inner
                elif v != base:
                    out[k] = v
            return out

        return strip(data, defaults, True)

    def diff(self, other: ConfigBase) -> dict[str, tuple[Any, Any]]:
        """{dotted path: (value here, value in other)} for every setting that differs."""
        opaque = frozenset(self.OPAQUE) | frozenset(self.SECRET_MAPS)
        a, b = _leaves(self.dump(), "", opaque), _leaves(other.dump(), "", opaque)
        return {k: (a.get(k), b.get(k)) for k in sorted(set(a) | set(b))
                if a.get(k, _MISSING) != b.get(k, _MISSING)}

    def with_overrides(self: C, changes: dict[str, Any]) -> C:
        """A validated copy with some settings changed, for one job; never saved.
        `changes` maps dotted paths (or sections) to values. An unknown path or a bad
        value raises ConfigError. READ_ONLY does not apply: this is the app's own code."""
        data = self.dump()
        for path_, val in changes.items():
            d, leaf = dig(data, path_)
            if leaf not in d:
                raise ConfigError(f"unknown setting {path_!r}")
            d[leaf] = copy.deepcopy(val)
        out = type(self).parse(data)
        out._unknown = copy.deepcopy(self._unknown)
        return out

    def backups(self, path: Path | str) -> list[Path]:
        """The backups save() made of this file, oldest first."""
        p = Path(path)
        return sorted((b for b in p.parent.glob(f"{p.name}.*.bak")
                       if not b.name.endswith(".pre-migrate.bak")
                       and not b.name.startswith(f"{p.name}.corrupt-")),
                      key=lambda b: b.name)  # the stamp sorts by time

    def _backup(self, p: Path) -> None:
        if self.BACKUPS <= 0 or not p.is_file():
            return
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest = p.with_name(f"{p.name}.{stamp}.bak")
        with contextlib.suppress(OSError):
            shutil.copy2(p, dest)
            with contextlib.suppress(OSError):
                os.chmod(dest, 0o600)  # it holds the same secrets as the file
        for old in self.backups(p)[:-self.BACKUPS]:
            with contextlib.suppress(OSError):
                old.unlink()

    def _render(self, p: Path, raw_env: dict[str, str] | None) -> str:
        """The YAML save() writes. raw_env None: leave out the environment's values."""
        return yaml.safe_dump(self._render_data(p, raw_env), sort_keys=False,
                              allow_unicode=True)

    def _render_data(self, p: Path, raw_env: dict[str, str] | None) -> dict[str, Any]:
        data = self.dump()
        try:
            old = read_yaml(p) if p.is_file() else {}
        except ConfigError:
            old = {}  # a broken file being replaced (on_bad_file="reset")
        env = self.env_overrides() if raw_env is None else raw_env
        for path_ in env:
            d, leaf = dig(data, path_)
            prev = lookup(old, path_)
            d[leaf] = prev if isinstance(prev, str) else ""
        # An env secret copied into a secret map (e.g. an AI key filed under its
        # provider) is not written either; the file keeps its own, different value.
        env_values = {v for v in env.values() if v}
        for path_ in self.SECRET_MAPS:
            d, leaf = dig(data, path_)
            entries = d.get(leaf)
            if not isinstance(entries, dict):
                continue
            prev_map = lookup(old, path_) if isinstance(lookup(old, path_), dict) else {}
            for name, val in list(entries.items()):
                if val in env_values:
                    prev = prev_map.get(name)
                    if isinstance(prev, str) and prev and prev not in env_values:
                        entries[name] = prev
                    else:
                        del entries[name]
        if self.KEEP_UNKNOWN and self._unknown:
            _put_back(data, self._unknown)
        if self.CONFIG_MIGRATIONS:
            data = {VERSION_KEY: self.config_version(), **data}
        return data

    def secret_values(self) -> list[str]:
        """Every secret this config holds (for log and error scrubbing)."""
        d = self.dump()
        paths = self.secret_paths()
        out = [lookup(d, p) for p in paths]
        for p in self.SECRET_MAPS:
            out += list((lookup(d, p) or {}).values())
        out += [v for k, v in self.env_overrides().items() if k in paths]
        return [v for v in out if isinstance(v, str) and v]

    # -- the settings API ---------------------------------------------------------------
    @classmethod
    def secret_paths(cls) -> tuple[str, ...]:
        return tuple(secret_paths(cls))

    def masked(self) -> dict[str, Any]:
        """The config with every set secret shown as MASK (empty ones stay empty)."""
        d = self.dump()
        for path in self.secret_paths():
            parent, leaf = dig(d, path)
            if parent.get(leaf):
                parent[leaf] = MASK
        for path in self.SECRET_MAPS:
            parent, leaf = dig(d, path)
            parent[leaf] = {k: MASK for k, v in (parent.get(leaf) or {}).items() if v}
        return d

    def merge_update(self: C, incoming: dict[str, Any], *, caller: Caller = "http",
                     view: dict[str, Any] | None = None) -> C:
        """Apply a settings payload (any subset of sections). A masked secret keeps its
        stored value and unknown keys are refused. In a SECRET_MAPS dict the mask
        keeps an entry, "" removes it and text sets it.

        caller="http" (the settings API) refuses a change to a READ_ONLY field;
        sending its current value back is fine. caller="local" (the app's own code,
        the CLI) may change them.

        ECHOED paths and config_version are dropped. With `view` (what the settings
        API showed), any other key the model does not have, or a READ_ONLY value,
        that comes back exactly as shown is ignored too; a changed one is still refused."""
        merged = self.dump()
        maps, opaque = set(self.SECRET_MAPS), set(self.OPAQUE)
        read_only = set(self.READ_ONLY) if caller == "http" else set()
        echoed = set(self.ECHOED) | {VERSION_KEY}

        def shown(path: str) -> Any:
            if view is None:
                return _MISSING
            d: Any = view
            for k in path.split("."):
                if not isinstance(d, dict) or k not in d:
                    return _MISSING
                d = d[k]
            return d

        def walk(dst: dict[str, Any], src: dict[str, Any], prefix: str) -> None:
            for k, v in src.items():
                path = prefix + str(k)
                if path in echoed:
                    continue
                if path in maps and isinstance(v, dict):
                    keys = dict(dst.get(k) or {})
                    for name, val in v.items():
                        if val == MASK:
                            continue
                        if val:
                            keys[str(name)] = str(val).strip()
                        else:
                            keys.pop(str(name), None)
                    dst[k] = keys
                    continue
                if k not in dst:
                    if v == shown(path):
                        continue  # an extra the settings API showed, sent back as it was
                    raise ConfigError(f"unknown setting {path!r}")
                if isinstance(v, dict) and isinstance(dst.get(k), dict) and path not in opaque:
                    walk(dst[k], v, path + ".")
                elif v != MASK:
                    if path in read_only and v != dst[k]:
                        if v == shown(path):
                            continue  # shown differently (e.g. resolved), not changed
                        raise ConfigError(f"{path} can only be changed in config.yaml")
                    dst[k] = copy.deepcopy(v)

        walk(merged, incoming, "")
        self._check_secret_targets(merged, incoming)
        out = type(self).parse(merged)
        out._unknown = copy.deepcopy(self._unknown)
        return out

    def _check_secret_targets(self, merged: dict[str, Any], incoming: dict[str, Any]) -> None:
        current = self.dump()
        for url_path, secrets in self.SECRET_TARGETS.items():
            before, after = lookup(current, url_path), lookup(merged, url_path)
            if not before or same_server(before, after):
                continue  # same scheme and host: a new port or path keeps the secret
            for sp in secrets:
                sent = lookup(incoming, sp)
                if lookup(current, sp) and (sent is None or sent == MASK):
                    raise ConfigError(f"{url_path} points at a different server: enter "
                                      f"{sp} again (the saved one is only sent to the old address)")
