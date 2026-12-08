"""Build a relocatable Windows x64 zip using the verified interpreter and lock."""

import argparse
from hashlib import sha256
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
import sys
import sysconfig
from zipfile import ZipFile, ZIP_DEFLATED


def build(destination):
    root = Path(__file__).resolve().parents[1]
    base = Path(sys.base_prefix)
    if (
        sys.platform != "win32"
        or sys.version_info[:3] != (3, 14, 10)
        or sqlite3.sqlite_version != "3.54.1"
    ):
        raise SystemExit(
            "Use the verified Windows CPython 3.14.10 distribution with SQLite 3.54.1."
        )
    if not (root / "ui/dist/app.js").is_file():
        raise SystemExit("Compile the browser modules first.")
    site = Path(sysconfig.get_path("purelib")).resolve()
    pins = re.findall(
        r"^([a-zA-Z0-9_.-]+)==([^\s;]+)", (root / "requirements-windows.lock").read_text(), re.M
    )
    files = {}
    manifest = []

    def include(path, name):
        if (
            path.is_file()
            and "__pycache__" not in path.parts
            and path.suffix not in {".pyc", ".pyo"}
        ):
            files[name.replace("\\", "/")] = path

    for package, version in pins:
        dist = metadata.distribution(package)
        if dist.version != version:
            raise SystemExit(f"{package} is {dist.version}, lock requires {version}.")
        manifest.append(
            {
                "name": package,
                "version": version,
                "license": dist.metadata.get("License-Expression")
                or next(
                    iter(dist.metadata.get_all("License-File") or []),
                    "See installed distribution metadata",
                ),
                "metadata": dist.metadata.get("Project-URL", dist.metadata.get("Home-page", "")),
            }
        )
        for entry in dist.files or []:
            path = Path(dist.locate_file(entry)).resolve()
            if path.is_relative_to(site):
                include(path, "runtime/Lib/site-packages/" + path.relative_to(site).as_posix())
    for path in base.rglob("*"):
        rel = path.relative_to(base)
        if rel.parts[0] in {"include", "libs", "Scripts"} or rel.parts[:2] in {
            ("Lib", "site-packages"),
            ("Lib", "test"),
        }:
            continue
        include(path, "runtime/" + rel.as_posix())
    for directory in ("src", "ui", "tests", "tools", "examples", "verification"):
        for parent, dirs, names in os.walk(root / directory, followlinks=False):
            dirs[:] = [
                d
                for d in dirs
                if not d.endswith(".egg-info")
                and d not in {"node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".git"}
            ]
            for name in names:
                path = Path(parent) / name
                include(path, path.relative_to(root).as_posix())
    for filename in (
        "Start-Worldroom.cmd",
        "README.md",
        ".impeccable.md",
        "VERIFICATION.md",
        "PLAN-AUDIT.md",
        "RELEASE-GATES.md",
        "pyproject.toml",
        "requirements.in",
        "requirements-windows.lock",
    ):
        include(root / filename, filename)
    for name in (
        "PRODUCT-PLAN.md",
        "TECHNICAL-DESIGN.md",
        "IMPLEMENTATION-PLAN.md",
        "BUILD-HANDOFF.md",
    ):
        source = root / "plans" / name
        include(source if source.exists() else root.parent / name, "plans/" + name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "w", compression=ZIP_DEFLATED, compresslevel=5) as archive:
        for name, path in sorted(files.items()):
            if name.startswith("plans/") and path.parent == root.parent:
                # The planning package sits next to the source directory in the workspace.
                body = path.read_text(encoding="utf-8").replace("](worldroom/", "](../")
                archive.writestr("Worldroom/" + name, body)
            else:
                archive.write(path, "Worldroom/" + name)
        archive.writestr(
            "Worldroom/runtime/Lib/site-packages/worldroom-source.pth", "../../../src\n"
        )
        archive.writestr(
            "Worldroom/runtime-manifest.json",
            json.dumps(
                {
                    "python": platform.python_version(),
                    "sqlite": sqlite3.sqlite_version,
                    "sqliteSourceId": sqlite3.connect(":memory:")
                    .execute("select sqlite_source_id()")
                    .fetchone()[0],
                    "platform": platform.platform(),
                    "packages": manifest,
                },
                indent=2,
            ),
        )
    print(
        destination,
        destination.stat().st_size,
        "bytes; sha256",
        sha256(destination.read_bytes()).hexdigest(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)
