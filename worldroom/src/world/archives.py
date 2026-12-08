"""Cancellable private archive generation with bounded temporary retention."""
from contextlib import suppress
from pathlib import Path
import re
import tempfile
import threading
import time
import uuid

from .domain import fail
from .storage import DomainError


def clean_abandoned_exports(store):
    """Caller holds the exclusive service lock. Remove only files from marked export sessions."""
    root = store.path / "cache" / "exports"
    if not root.is_dir() or root.resolve() != root:
        return
    for session in root.glob("session-*"):
        if not session.is_dir() or session.resolve().parent != root or session.resolve() != session:
            continue
        marker = session / ".worldroom-export-session"
        try:
            if marker.is_symlink() or marker.read_text(encoding="ascii") != store.project_id:
                continue
            files = list(session.iterdir())
            if not all(path.is_file() and not path.is_symlink() and (path==marker
                    or re.fullmatch(r"[a-fA-F0-9-]{36}\.zip",path.name)
                    or path.name.startswith(".worldroom-archive-incomplete-")) for path in files):
                continue
            for path in files:
                if path != marker:
                    path.unlink()
            marker.unlink()
            session.rmdir()
        except OSError:
            continue


class ArchiveJobs:
    def __init__(self,store):
        self.store=store
        self.jobs={}
        self.lock=threading.RLock()
        cache=store.path/"cache"/"exports"
        cache.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix="session-",dir=cache)
        (Path(self.temp.name)/".worldroom-export-session").write_text(store.project_id,encoding="ascii")

    def purge(self):
        for key,job in list(self.jobs.items()):
            if job["status"] in {"complete","failed","cancelled"} and time.monotonic()-job["updated"]>3600:
                with suppress(OSError): job["path"].unlink(missing_ok=True)
                self.jobs.pop(key,None)

    def describe(self,key):
        with self.lock:
            self.purge()
            job=self.jobs.get(key)
            if not job: fail("NOT_FOUND","Archive job not found.",404)
            return {k:job[k] for k in ("id","status","progress","error")}

    def start(self):
        with self.lock:
            self.purge()
            if any(job["status"]=="running" for job in self.jobs.values()):
                fail("BUSY","An archive job is already running.",429)
            if len(self.jobs)>=8:
                oldest=min(self.jobs.values(),key=lambda j:j["updated"])
                with suppress(OSError): oldest["path"].unlink(missing_ok=True)
                del self.jobs[oldest["id"]]
            key=str(uuid.uuid4())
            dest=Path(self.temp.name)/(key+".zip")
            cancelled=threading.Event()
            job={"id":key,"status":"running","progress":{"phase":"preparing","completed":0,"total":0,"unit":"records"},
                 "error":None,"updated":time.monotonic(),"path":dest,"cancel":cancelled}
            self.jobs[key]=job
            def progress(event):
                with self.lock: job.update(progress=event,updated=time.monotonic())
            def run():
                try:
                    self.store.archive_to(dest,progress=progress,cancelled=cancelled.is_set)
                    with self.lock: job.update(status="complete",updated=time.monotonic())
                except (DomainError,OSError) as exc:
                    status="cancelled" if cancelled.is_set() else "failed"
                    with self.lock: job.update(status=status,error=str(exc),updated=time.monotonic())
                except Exception:
                    with self.lock: job.update(status="failed",error="Archive could not be completed.",updated=time.monotonic())
            threading.Thread(target=run,daemon=True,name="worldroom-archive").start()
            return self.describe(key)

    def cancel(self,key):
        with self.lock:
            self.describe(key)
            self.jobs[key]["cancel"].set()
            return self.describe(key)

    def file(self,key):
        with self.lock:
            if self.describe(key)["status"]!="complete": fail("NOT_READY","Archive is not ready.",409)
            return self.jobs[key]["path"]

    def download_path(self):
        return Path(self.temp.name)/(str(uuid.uuid4())+".zip")
