"""Exercise reentry and switching against two real local servers."""
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def run():
    with tempfile.TemporaryDirectory() as scratch, sync_playwright() as pw, ExitStack() as stack:
        root = Path(scratch)
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"),
                   WORLDROOM_CONFIG_DIR=str(root / "config"), WORLDROOM_RUNTIME_DIR=str(root / "runtime"))
        browser = pw.chromium.launch()
        stack.callback(browser.close)
        urls = []
        for name in ("Amber", "Indigo"):
            server = subprocess.Popen(
                [sys.executable, "-m", "world", "open", str(root / name), "--no-browser"],
                cwd=ROOT, env=env, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            )
            def stop(process=server):
                process.terminate()
                process.wait(timeout=10)
                process.stdout.close()
            stack.callback(stop)
            for line in server.stdout:
                if line.startswith("One-time browser link:"):
                    urls.append(line.split("link:", 1)[1].strip())
                    break
            else:
                raise RuntimeError(f"{name} did not start")

        origins = [f"{p.scheme}://{p.netloc}" for p in map(urlsplit, urls)]
        context = browser.new_context()
        page = context.new_page()
        page.goto(urls[0])
        expect(page.get_by_role("heading", name="Notebook", exact=True)).to_be_visible()
        page.get_by_role("button", name="Switch world").click()
        page.get_by_role("dialog").get_by_role("button", name="Indigo", exact=True).click()
        expect(page).to_have_url(origins[1] + "/#notebook")
        expect(page.get_by_role("heading", name="Notebook", exact=True)).to_be_visible()
        page.locator(".world-name").click()
        page.get_by_label("World title").fill("Blue World")
        page.get_by_role("button", name="Save world title").click()
        expect(page.locator(".world-name")).to_have_text("Blue World")
        session_cookies = [cookie["name"] for cookie in context.cookies()
                           if cookie["name"].startswith("worldroom-session-")]
        assert len(set(session_cookies)) == 2, session_cookies
        page.close()
        page = context.new_page()
        page.goto(origins[0])
        expect(page.get_by_role("heading", name="Notebook", exact=True)).to_be_visible()
        page.get_by_role("button", name="Switch world").click()
        page.get_by_role("dialog").get_by_role("button", name="Blue World", exact=True).click()
        expect(page).to_have_url(origins[1] + "/#notebook")
        page.get_by_role("button", name="Switch world").click()
        page.get_by_role("dialog").get_by_role("button", name="Amber", exact=True).click()
        expect(page).to_have_url(origins[0] + "/#notebook")
        assert page.request.get(origins[0] + "/v1/session").ok
        assert page.request.get(origins[1] + "/v1/session").ok
        assert all(origin.startswith("http://127.0.0.1:") for origin in origins)
        print("Two worlds switched and reopened in one browser profile without stopping either server.")


if __name__ == "__main__":
    run()
