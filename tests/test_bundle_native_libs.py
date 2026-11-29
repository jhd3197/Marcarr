"""Unit tests for scripts/standalone/bundle-native-libs.py (musl packager)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts" / "standalone" / "bundle-native-libs.py"

spec = importlib.util.spec_from_file_location("bundle_native_libs", HELPER)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


SAMPLE_LDD = """\
	linux-vdso.so.1 (0x0000)
	libjpeg.so.8 => /usr/lib/libjpeg.so.8 (0x7f00)
	libpng.so.16 => /usr/lib/libpng16.so.16 (0x7f01)
	libc.musl-aarch64.so.1 => /lib/ld-musl-aarch64.so.1 (0x7f02)
	/lib/ld-musl-aarch64.so.1 (0x7f03)
	libmissing.so.1 => not found
"""


def test_parse_ldd_skips_not_found_and_keeps_real_paths(tmp_path, monkeypatch):
    jpeg = tmp_path / "libjpeg.so.8"
    png = tmp_path / "libpng16.so.16"
    loader = tmp_path / "ld-musl-aarch64.so.1"
    jpeg.write_bytes(b"x")
    png.write_bytes(b"x")
    loader.write_bytes(b"x")
    text = SAMPLE_LDD
    text = text.replace("/usr/lib/libjpeg.so.8", str(jpeg))
    text = text.replace("/usr/lib/libpng16.so.16", str(png))
    text = text.replace("/lib/ld-musl-aarch64.so.1", str(loader))
    paths = mod.parse_ldd(text)
    assert jpeg in paths
    assert png in paths
    assert loader in paths
    assert all(p.name != "libmissing.so.1" for p in paths)


def test_should_skip_loader_and_vdso(tmp_path):
    loader = tmp_path / "ld-musl-aarch64.so.1"
    glibc = Path("/lib/ld-linux-aarch64.so.1")
    jpeg = tmp_path / "libjpeg.so.8"
    loader.write_bytes(b"x")
    jpeg.write_bytes(b"x")
    assert mod.should_skip(loader) is True
    assert mod.should_skip(glibc) is True
    # Windows separators must not hide the loader name (CI on windows-latest).
    assert mod.should_skip(Path(r"C:\lib\ld-linux-aarch64.so.1")) is True
    assert mod.should_skip(Path("linux-vdso.so.1")) is True
    assert mod.should_skip(jpeg) is False


def test_is_shared_object_names():
    assert mod.is_shared_object("cv2.cpython-312-x86_64-linux-musl.so")
    assert mod.is_shared_object("libjpeg.so.8")
    assert mod.is_shared_object("libfoo.so")
    assert not mod.is_shared_object("readme.txt")
    # Same glob as find: -name '*.so' -o -name '*.so.*'
    assert mod.is_shared_object("something.so.bak")


def test_bundle_copies_transitive_libs(tmp_path, monkeypatch):
    tree = tmp_path / "tree"
    py_so = tree / "python" / "lib" / "cv2.so"
    py_so.parent.mkdir(parents=True)
    py_so.write_bytes(b"elf")
    syslib = tmp_path / "sys"
    syslib.mkdir()
    jpeg = syslib / "libjpeg.so.8"
    turbo = syslib / "libturbojpeg.so.0"
    jpeg.write_bytes(b"jpeg")
    turbo.write_bytes(b"turbo")

    mapping = {
        py_so: [jpeg],
        jpeg: [turbo],
        turbo: [],
        # after copy, ldd of the copies returns the same
    }

    def fake_ldd(path: Path):
        src = path
        # copied libs live in tree/lib under the same basename
        for original in (jpeg, turbo, py_so):
            if path.name == original.name:
                src = original
                break
        return mapping.get(src, [])

    monkeypatch.setattr(mod, "ldd_paths", fake_ldd)
    assert mod.bundle(tree) == 0
    assert (tree / "lib" / "libjpeg.so.8").is_file()
    assert (tree / "lib" / "libturbojpeg.so.0").is_file()
    assert (tree / "lib" / "libjpeg.so.8").read_bytes() == b"jpeg"
