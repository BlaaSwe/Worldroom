"""Write a standalone audience package from a previously scoped world view."""

from hashlib import sha256
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import projections
from .domain import canonical


def write_package(destination, data, profile, media):
    import json

    with ZipFile(destination, "w", compression=ZIP_DEFLATED, compresslevel=5) as archive:
        content, _ = projections.publication(data, profile, "json")
        production = json.loads(content)
        manifest = production["manifest"]
        files = []

        def member(name, data):
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)

        def write(name, raw):
            if isinstance(raw, str):
                raw = raw.encode("utf-8")
            member(name, raw)
            files.append({"path": name, "bytes": len(raw), "sha256": sha256(raw).hexdigest()})

        paths = {}
        for r in production["records"]:
            if r["kind"] == "Asset" and (r.get("assetHandle") or r.get("blob")):
                binary = media(r)
                if binary:
                    name = "assets/" + sha256(binary).hexdigest() + ".png"
                    if name not in paths.values():
                        write(name, binary)
                    paths[r["id"]] = name
        # Replace data URIs with internal relative paths. Reuse the image bytes
        # already emitted so that each HTML figure resolves to its inventory file.
        html, _ = projections.publication(data, profile, "html", media_path=paths)
        write("index.html", html)
        write("dossier.md", projections.publication(data, profile, "markdown")[0])
        write("world.json", canonical(production))
        member("manifest.json", canonical({**manifest, "files": files, "assetPaths": paths}))
