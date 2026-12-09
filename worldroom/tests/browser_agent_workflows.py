"""Opt-in browser smoke test for selecting MCP workflow permissions."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def run():
    with tempfile.TemporaryDirectory() as scratch, sync_playwright() as pw:
        backend = subprocess.Popen(
            [sys.executable, "-m", "world", "open", str(Path(scratch) / "world"), "--no-browser"],
            cwd=ROOT,
            env=dict(os.environ, PYTHONPATH=str(ROOT / "src"),
                     WORLDROOM_CONFIG_DIR=str(Path(scratch) / "config")),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        )
        try:
            for line in backend.stdout:
                if line.startswith("One-time browser link:"):
                    launch = line.split("link:", 1)[1].strip()
                    break
            else:
                raise RuntimeError("The disposable Worldroom project did not launch.")
            page = pw.chromium.launch().new_page()
            page.set_default_timeout(7000)
            page.goto(launch)
            page.get_by_role("button", name="Load example world").click()
            expect(page.get_by_text("Tern Reach loaded.")).to_be_visible()
            page.get_by_role("link", name="AI connections", exact=True).click()
            page.get_by_role("button", name="Create grant").click()
            grant = page.get_by_role("dialog")
            grant.get_by_text("Agent workflows (author only)", exact=True).click()
            for label in ("Import supplied source text for review",
                          "Inspect own proposals, read original sources and run checks", "Preview audience views"):
                grant.get_by_label(label).check()
            grant.get_by_label("Branches allowed for comparison").select_option("Open Kiln")
            with page.expect_response(
                lambda response: response.url.endswith("/v1/agent/grants")
                and response.request.method == "POST"
            ) as issued:
                grant.get_by_role("button", name="Issue grant").click()
            assert issued.value.ok, issued.value.status
            scope = issued.value.request.post_data_json
            assert set(scope["actions"]) == {"read", "context", "propose", "import", "review", "audience", "compare"}
            assert scope["compareBranches"] == ["Open Kiln"]
            expect(page.get_by_role("dialog").get_by_label("One-time grant credential")).not_to_have_value("")
            expect(page.locator("#grants-list")).to_contain_text(", ".join(sorted(scope["actions"])))
            print("Agent workflow opt-ins issued from the browser; no auto-apply or outbound grant.")
        finally:
            backend.terminate()
            backend.wait(timeout=10)


if __name__ == "__main__":
    run()
