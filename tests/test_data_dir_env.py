"""Launchers set the data-dir env var even when a config path is already set."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_unix_launchers_set_data_dir_independently_of_config() -> None:
    sibling_ifs = """\
if [ -z "\\${${CONFIG_PREFIX}_CONFIG:-}" ]; then
  export ${CONFIG_PREFIX}_CONFIG="\\$HERE/config/config.yaml"
fi
if [ -z "\\${${DATA_DIR_ENV}:-}" ]; then
  export ${DATA_DIR_ENV}="\\$HERE/config/data"
fi
"""
    for rel in ("scripts/standalone/build.sh", "scripts/standalone/make-app.sh"):
        text = (ROOT / rel).read_text()
        assert sibling_ifs in text, f"{rel} must set DATA_DIR_ENV outside the CONFIG-unset block"


def test_default_data_dir_env_uses_python_module() -> None:
    for rel in (
        "scripts/standalone/build.sh",
        "scripts/standalone/make-app.sh",
        "scripts/standalone/smoke.sh",
    ):
        text = (ROOT / rel).read_text()
        assert "MODULE_PREFIX=$(printf '%s' \"$PYTHON_MODULE\"" in text, rel
        assert "DATA_DIR_ENV=${DATA_DIR_ENV:-${MODULE_PREFIX}_DATA_DIR}" in text, rel
