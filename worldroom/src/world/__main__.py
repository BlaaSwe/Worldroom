"""Launch one local project, restore an owner archive, or make a verified backup."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import socket
import sys
import webbrowser

from . import lifecycle
from .storage import Store, DomainError


@contextmanager
def process_lock(project):
    project.mkdir(parents=True, exist_ok=True)
    stream = (project / ".worldroom.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            stream.seek(0, 2)
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stream.close()
        raise SystemExit("This project is open in another Worldroom service.")
    try:
        yield
    finally:
        stream.close()


def _serve(args):
    with process_lock(args.project), socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        store = Store(args.project)
        listener.bind(("127.0.0.1", args.port))
        listener.listen(128)
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        token = secrets.token_urlsafe(36)
        secret = secrets.token_urlsafe(36)
        print("Worldroom project:", store.path, flush=True)
        print("Local address:", origin, flush=True)
        if args.action == "open":
            # Explicit foreground mode preserves the one-time link for test and manual setup.
            print("One-time browser link:", origin + "/#token=" + token, flush=True)
        from .api import create_app
        from .application import stable
        from .archives import clean_abandoned_exports
        import uvicorn

        clean_abandoned_exports(store)
        app = create_app(store, origin, token, launcher_token=secret)
        if args.demo and not store.state():
            from .fixture import load_demo

            load_demo(app.state.workroom, "main", store.head())
        server = uvicorn.Server(
            uvicorn.Config(app, access_log=False, log_level="warning", workers=1)
        )
        project_info = store.lookup("main", stable(store.project_id, "project-info")) or {}
        lifecycle.record_world(args.project, origin, secret, name=project_info.get("title"))
        try:
            server.run(sockets=[listener])
        finally:
            lifecycle.record_world(args.project, None, None)


def main():
    parser = argparse.ArgumentParser(prog="worldroom")
    sub = parser.add_subparsers(dest="action", required=True)
    serve = sub.add_parser("open", help="Open a local world in your browser.")
    serve.add_argument("project", type=Path)
    serve.add_argument("--port", default=0, type=int)
    serve.add_argument("--no-browser", action="store_true")
    serve.add_argument(
        "--demo",
        action="store_true",
        help="Seed an empty project with the fictional Tern Reach fixture.",
    )
    run = sub.add_parser("_serve", help=argparse.SUPPRESS)
    run.add_argument("project", type=Path)
    run.add_argument("--port", default=0, type=int)
    run.add_argument("--demo", action="store_true")
    restore = sub.add_parser("import", help="Restore a portable archive into a new directory.")
    restore.add_argument("archive", type=Path)
    restore.add_argument("destination", type=Path)
    backup = sub.add_parser("backup", help="Create a verified native backup in a new directory.")
    inspect = sub.add_parser(
        "inspect", help="Read format metadata from a project or portable archive."
    )
    inspect.add_argument("path", type=Path)
    backup.add_argument("project", type=Path)
    backup.add_argument("destination", type=Path)
    gc = sub.add_parser("collect-blobs", help="Inspect or remove old unreferenced staged assets.")
    gc.add_argument("project", type=Path)
    gc.add_argument("--retention-days", type=int, default=7)
    gc.add_argument(
        "--apply", action="store_true", help="Remove eligible bytes after reviewing the dry run."
    )
    args = parser.parse_args()
    if args.action == "inspect":
        import json

        metadata = (
            Store.inspect_format(args.path)
            if args.path.is_dir()
            else Store.inspect_archive(args.path)
        )
        print(json.dumps(metadata, indent=2))
        return
    if args.action == "collect-blobs":
        if not (args.project / "project.sqlite").is_file():
            parser.error("Choose an existing Worldroom project.")
        with process_lock(args.project):
            import json

            print(
                json.dumps(
                    Store(args.project).collect_blobs(
                        args.retention_days * 86400, dry_run=not args.apply
                    ),
                    indent=2,
                )
            )
        return
    if args.action == "import":
        Store.import_archive(args.destination, args.archive)
        print("Restored project:", args.destination.resolve())
        return
    if args.action == "backup":
        if not (args.project / "project.sqlite").is_file():
            parser.error("Choose an existing Worldroom project.")
        print(Store(args.project).backup(args.destination))
        return
    if args.action == "_serve" or args.no_browser:
        _serve(args)
        return
    try:
        url = lifecycle.project_open_link(args.project, port=args.port, demo=args.demo)
    except lifecycle.LauncherError as exc:
        parser.exit(1, f"{exc}\n")
    print("Worldroom project:", args.project.resolve(), flush=True)
    print("Local address:", url.split("/#", 1)[0], flush=True)
    if not webbrowser.open(url):
        parser.exit(1, "Worldroom is running, but your system could not open the browser.\n")


if __name__ == "__main__":
    try:
        main()
    except DomainError as exc:
        sys.exit(f"{exc.code}: {exc}")
