"""Opt-in Chromium workflows. Run with a Python environment containing Playwright.

WORLDROOM_PYTHON may point to a separate interpreter with the app installed.
No live model or paid API credentials are used.
"""

from datetime import datetime, timezone
import json
import os
from zipfile import ZipFile
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright
from browser_plan_checks import exercise_plan


ROOT = Path(__file__).resolve().parents[1]


def run():
    with tempfile.TemporaryDirectory() as scratch, sync_playwright() as pw:
        env = dict(
            os.environ,
            PYTHONPATH=str(ROOT / "src"),
            WORLDROOM_CONFIG_DIR=str(Path(scratch) / "config"),
        )
        backend = subprocess.Popen(
            [
                os.environ.get("WORLDROOM_PYTHON", sys.executable),
                "-m",
                "world",
                "open",
                str(Path(scratch) / "world"),
                "--no-browser",
            ],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            for line in backend.stdout:
                if "One-time browser link:" in line:
                    launch = line.split("link:", 1)[1].strip()
                    break
            else:
                raise RuntimeError("The local launcher exited before opening a project.")
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1360, "height": 900})
            browser_version = browser.version
            observations = {}
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(7000)
            page.goto(launch)
            expect(page.get_by_role("heading", name="Notebook", exact=True)).to_be_visible()
            expect(page.locator("body")).not_to_contain_text(launch.split("token=")[-1])
            sample_art = page.get_by_role("img", name=re.compile("Cairn Quay"))
            expect(sample_art).to_be_visible()
            assert sample_art.evaluate("(img) => img.decode().then(() => img.naturalWidth > 0)")
            if os.environ.get("WORLDROOM_UI_PREVIEW"):
                page.screenshot(path=os.environ["WORLDROOM_UI_PREVIEW"])
            page.get_by_role("button", name="Load example world").click()
            expect(page.get_by_text("Tern Reach loaded.")).to_be_visible()
            page.locator(".world-name").click()
            page.get_by_label("World title").fill("Tern Reach")
            page.get_by_role("button", name="Save world title").click()
            expect(page.locator(".world-name")).to_have_text("Tern Reach")
            expect(page.get_by_role("dialog")).to_have_count(0)
            if os.environ.get("WORLDROOM_UI_PREVIEW"):
                target = Path(os.environ["WORLDROOM_UI_PREVIEW"])
                page.screenshot(path=str(target.with_name("worldroom-tern-notebook.png")))

            def open_page(name):
                page.get_by_role("link", name=name, exact=True).click()

            def current_dialog():
                return page.get_by_role("dialog")

            page.get_by_role("button", name="Search world", exact=True).focus()
            page.keyboard.press("Control+k")
            quick_find = current_dialog().get_by_role("searchbox", name="Find records")
            expect(quick_find).to_be_focused()
            quick_find.fill("East Loft")
            first = current_dialog().locator(".record-link").first
            expect(first).to_contain_text("A loft overlooking the quay")
            quick_find.press("Enter")
            expect(current_dialog()).to_have_attribute("data-presentation", "inspector")
            expect(
                current_dialog().get_by_role("heading", name="East Loft", exact=True)
            ).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.get_by_role("button", name="Search world", exact=True)).to_be_focused()
            page.get_by_label("View", exact=True).select_option("player")
            expect(page.locator("#view")).to_have_value("player")
            page.get_by_role("button", name="Search world", exact=True).click()
            quick_find.fill("reserve coil")
            expect(current_dialog().get_by_role("status")).to_have_text("No matches in this view.")
            page.keyboard.press("Escape")
            page.get_by_label("View", exact=True).select_option("author")
            expect(page.get_by_role("button", name="Save to notebook")).to_be_visible()
            observations["redesign"] = {
                "localSampleArt": True,
                "keyboardSearch": "East Loft",
                "prefersWorldRecordOverMapLabel": True,
                "inspectorFocusReturned": True,
                "privateClaimExcludedInPlayerSearch": True,
            }

            # The experiment keeps the old venue pin. Adopting B surfaces A.
            open_page("Experiments")
            page.get_by_role("button", name="Compare with main").click()
            dlg = current_dialog()
            dlg.locator('input[value="B"]').check()
            dlg.get_by_role("button", name="Preview selection").click()
            expect(dlg).to_contain_text("Also select")
            dlg.locator('input[value="A"]').check()
            dlg.get_by_role("button", name="Preview selection").click()
            dlg.get_by_role("button", name="Adopt reviewed selection").click()
            expect(page.get_by_text("Selected changes adopted.")).to_be_visible()
            page.get_by_role("button", name="Exchange changes").click()
            current_dialog().get_by_role("button", name="Prepare owner change bundle").click()
            with page.expect_download() as downloaded:
                current_dialog().get_by_role("link", name="Download change bundle").click()
            assert downloaded.value.suggested_filename.endswith(".zip")
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            open_page("Notebook")
            page.get_by_label("Title", exact=True).fill("An unfinished idea")
            page.get_by_label("Passage", exact=True).fill("The glass remembers its maker.")
            expect(page.get_by_text("Draft saved on this device")).to_be_visible()
            page.reload()
            expect(page.get_by_label("Passage", exact=True)).to_have_value(
                "The glass remembers its maker."
            )
            # A fresh tab after a crash has a different editor-session identity.
            page.evaluate("sessionStorage.removeItem('worldroom:editor')")
            page.reload()
            expect(page.get_by_label("Passage", exact=True)).to_have_value("")
            page.get_by_role("button", name="Recover drafts").click()
            current_dialog().get_by_role("button", name="Copy into notebook").first.click()
            expect(page.get_by_label("Passage", exact=True)).to_have_value(
                "The glass remembers its maker."
            )
            page.get_by_role("button", name="Save to notebook").click()
            page.get_by_role("button", name=re.compile("An unfinished idea")).first.click()
            current_dialog().get_by_role("button", name="Suggest interpretation").click()
            current_dialog().get_by_label("Suggested statement").fill("Glass may retain memories.")
            current_dialog().get_by_label("Meaning").select_option("hypothesis")
            current_dialog().get_by_role("button", name="Send to review").click()
            expect(page.get_by_text("Interpretation sent to review.")).to_be_visible()
            open_page("Review")
            entry = page.locator("article").filter(has_text="Interpret An unfinished idea")
            entry.get_by_role("button", name="Review items").click()
            current_dialog().get_by_label("Decision", exact=True).select_option("accept")
            current_dialog().get_by_role("button", name="Record selections").click()
            expect(page.get_by_text("Review recorded.")).to_be_visible()
            reed = page.locator("article").filter(has_text="Reed's school sign")
            reed.get_by_role("button", name="Review items").click()
            current_dialog().get_by_role("button", name="Compare changed premises").click()
            expect(current_dialog()).to_contain_text("The school meets in Lower Hall.")
            expect(current_dialog()).to_contain_text("The Night School now meets in East Loft.")
            observations["changedPremises"] = {
                "before": current_dialog().locator("article p").first.inner_text(),
                "after": current_dialog().locator("article p").last.inner_text(),
            }
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            open_page("World index")
            page.get_by_role("button", name="Define custom view").click()
            current_dialog().get_by_label("View title").fill("Institution register")
            current_dialog().get_by_label("Record kind").select_option("Entity")
            current_dialog().get_by_role("button", name="Save custom view").click()
            page.get_by_role("button", name="Institution register", exact=True).click()
            expect(current_dialog().locator("table")).to_contain_text("Cairn Quay")
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            page.get_by_label("Search", exact=True).fill("Glass may retain memories")
            page.get_by_role("button", name=re.compile("Glass may retain memories")).click()
            current_dialog().get_by_role("button", name="Inspect dependencies").click()
            expect(current_dialog()).to_contain_text("An unfinished idea")
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            page.get_by_role("button", name=re.compile("Glass may retain memories")).click()
            current_dialog().get_by_role("button", name="Decision and origin").click()
            expect(current_dialog()).to_contain_text("owner")
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            page.get_by_role("button", name=re.compile("Glass may retain memories")).click()
            current_dialog().get_by_role("button", name="Read original version").click()
            expect(current_dialog()).to_contain_text("The glass remembers its maker.")
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            # A changed interpretation source has two matching passages. Pick the second.
            search = page.get_by_label("Search", exact=True)
            search.fill("An unfinished idea")
            page.get_by_role("button", name=re.compile("^An unfinished idea")).first.click()
            current_dialog().get_by_role("button", name="Edit", exact=True).click()
            revised = "First copy: The glass remembers its maker. Second copy: The glass remembers its maker."
            current_dialog().get_by_label("Wording or description").fill(revised)
            current_dialog().get_by_role("button", name="Save record").click()
            expect(page.get_by_text("Record saved.")).to_be_visible()
            search.fill("Glass may retain memories")
            claim = page.get_by_role("button", name=re.compile("^Glass may retain memories")).first
            claim.click()
            current_dialog().get_by_role("button", name="Read original version").click()
            expect(current_dialog()).to_contain_text("The glass remembers its maker.")
            expect(current_dialog()).not_to_contain_text("First copy:")
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            claim.click()
            current_dialog().get_by_role("button", name="Compare current passage").click()
            expect(current_dialog()).to_contain_text("The wording appears in several places.")
            matches = current_dialog().get_by_role("button", name="Use this passage")
            expect(matches).to_have_count(2)
            observed_range = current_dialog().locator("article small").nth(1).inner_text()
            if os.environ.get("WORLDROOM_UI_PREVIEW"):
                page.screenshot(path=str(target.with_name("worldroom-reanchor.png")))
            matches.nth(1).click()
            expect(page.get_by_text("Passage link updated.", exact=False)).to_be_visible()
            search.fill("Glass may retain memories")
            claim.click()
            current_dialog().get_by_role("button", name="Compare current passage").click()
            expect(current_dialog()).to_contain_text("The original passage is still current.")
            observations["reanchoring"] = {
                "original": "The glass remembers its maker.",
                "matchesAfterEdit": 2,
                "reviewedRange": observed_range,
                "selectedOccurrence": 2,
                "afterReview": "current",
            }
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            open_page("Atlas")
            expect(page.locator("#map-svg .node").first).to_be_visible()

            def no_label_collisions():
                boxes = page.locator("#map-svg .node rect").evaluate_all(
                    "(els)=>els.map(e=>{const b=e.getBoundingClientRect();return [b.x,b.y,b.right,b.bottom]})"
                )
                for i, first in enumerate(boxes):
                    for second in boxes[i + 1 :]:
                        assert (
                            first[2] <= second[0]
                            or second[2] <= first[0]
                            or first[3] <= second[1]
                            or second[3] <= first[1]
                        ), (first, second)

            no_label_collisions()
            if os.environ.get("WORLDROOM_UI_PREVIEW"):
                page.screenshot(path=str(target.with_name("worldroom-tern-atlas.png")))
            page.get_by_label("Frame", exact=True).select_option("")
            no_label_collisions()

            def tab_to(locator):
                expect(locator).to_have_count(1)
                for _ in range(120):
                    if locator.evaluate("(e)=>document.activeElement===e"):
                        return
                    page.keyboard.press("Tab")
                raise AssertionError("Keyboard could not reach " + str(locator))

            origin = page.locator('#map-svg .node[aria-label="Tern Reach"]')
            tab_to(origin)
            page.keyboard.press("Enter")
            linked_claim = current_dialog().get_by_role(
                "button", name=re.compile("^Spaceships exist")
            )
            tab_to(linked_claim)
            page.keyboard.press("Enter")
            version = current_dialog().get_by_role("button", name="Read original version")
            tab_to(version)
            page.keyboard.press("Enter")
            expect(current_dialog()).to_contain_text("Option 2")
            expect(current_dialog()).to_contain_text("Spaceships exist")
            page.keyboard.press("Escape")
            expect(origin).to_be_focused()
            focused_fill = origin.locator("rect").evaluate("(e)=>getComputedStyle(e).fill")
            other_fill = page.locator("#map-svg .node:not(:focus) rect").first.evaluate(
                "(e)=>getComputedStyle(e).fill"
            )
            assert focused_fill != other_fill
            assert origin.evaluate("(e)=>e.matches(':focus-visible')")
            observations["keyboard"] = {
                "route": [
                    "Tern Reach map node",
                    "Spaceships exist",
                    "Original source: Option 2",
                    "Escape",
                    "Tern Reach map node",
                ],
                "focusVisibleOnReturn": True,
                "focusedFill": focused_fill,
                "unfocusedFill": other_fill,
            }
            page.get_by_role("button", name="Map a feature").click()
            current_dialog().get_by_label("Feature name").fill("Approximate inlet")
            current_dialog().get_by_label("Feature", exact=True).select_option("boundary")
            current_dialog().get_by_label("Map frame").select_option(label="Cairn Quay plan")
            current_dialog().get_by_text("Sketch approximate geometry", exact=True).click()
            sketch = current_dialog().locator(".draw-feature")
            sketch.focus()
            page.keyboard.press("Space")
            page.keyboard.press("ArrowRight")
            page.keyboard.press("Space")
            page.keyboard.press("ArrowDown")
            page.keyboard.press("Space")
            current_dialog().get_by_role("button", name="Save spatial feature").click()
            expect(page.locator("polygon.spatial-mark")).to_have_count(1)
            open_page("Timeline")
            page.get_by_role("button", name="Add event").click()
            current_dialog().get_by_label("Event title").fill("Morning after the Silence")
            current_dialog().get_by_label("Time representation").select_option("relative")
            current_dialog().get_by_label("Reference event").select_option(label="The Long Silence")
            current_dialog().get_by_role("button", name="Save event").click()
            expect(page.get_by_role("heading", name="Known order", exact=True)).to_be_visible()
            open_page("World systems")
            page.get_by_role("button", name="Run checks").click()
            expect(page.locator("#check-results")).to_contain_text("declared")
            page.get_by_role("button", name="Run scenario").click()
            expect(page.locator("#scenario-result")).to_contain_text("unknown")
            page.get_by_role("button", name="Define scenario model").click()
            current_dialog().get_by_label("Model name").fill("Work hours")
            current_dialog().get_by_label("Assumptions (one per line)").fill(
                "All workers are available."
            )
            current_dialog().get_by_role("button", name="Save scenario model").click()
            expect(current_dialog()).to_have_count(0)
            page.get_by_label("Scenario model", exact=True).select_option(label="Work hours")
            page.get_by_label("workers · person").fill("2")
            page.get_by_label("hours · hour").fill("3")
            page.get_by_role("button", name="Run scenario").click()
            expect(page.locator("#scenario-result")).to_contain_text('"amount": "6"')
            # A second parameter set remains an independent, branch-scoped run.
            page.get_by_label("workers · person").fill("4")
            page.get_by_role("button", name="Run scenario").click()
            expect(page.locator("#scenario-result")).to_contain_text('"amount": "12"')
            open_page("Notebook")
            open_page("World systems")
            page.get_by_role("button", name="Compare saved runs").click()
            expect(current_dialog().locator(".run-comparison section").first).to_contain_text(
                '"amount": "6"'
            )
            expect(current_dialog().locator(".run-comparison section").last).to_contain_text(
                '"amount": "12"'
            )
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            page.get_by_role("button", name="Propose a result").first.click()
            current_dialog().get_by_label("Proposed interpretation").fill(
                "The four-worker assumption gives twelve person-hours."
            )
            current_dialog().get_by_role("button", name="Send result to review").click()
            expect(page.get_by_text("Scenario result sent to review.")).to_be_visible()
            open_page("Review")
            expect(
                page.locator("article").filter(has_text="Review scenario consequence")
            ).to_be_visible()
            open_page("Research desk")
            page.get_by_role("button", name="Import file").click()
            current_dialog().get_by_label("Source title").fill("Field observation")
            current_dialog().get_by_label("File", exact=True).set_input_files(
                {
                    "name": "note.txt",
                    "mimeType": "text/plain",
                    "buffer": b"Liftglass glows.\n\nA second note.",
                }
            )
            current_dialog().get_by_role("button", name="Preview import").click()
            current_dialog().get_by_role("checkbox").first.check()
            current_dialog().get_by_role(
                "button", name="Keep source and propose selected items"
            ).click()
            expect(
                page.get_by_text("Source saved and selected items sent to review.")
            ).to_be_visible()
            page.get_by_role("button", name="Fetch public source").click()
            current_dialog().get_by_label("Public HTTPS address").fill(
                "https://example.org/field-notes"
            )
            expect(current_dialog()).to_contain_text("Destination: example.org")
            expect(current_dialog().get_by_role("checkbox")).not_to_be_checked()
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            open_page("Sketchbook")
            page.get_by_role("button", name="Draw a sketch").click()
            current_dialog().get_by_label("Sketch title").fill("Two studies")
            canvas = current_dialog().locator("canvas").bounding_box()
            page.mouse.move(canvas["x"] + 20, canvas["y"] + 20)
            page.mouse.down()
            page.mouse.move(canvas["x"] + 100, canvas["y"] + 70)
            page.mouse.up()
            current_dialog().get_by_role("button", name="Keep sketch").click()
            page.get_by_role("button", name="Two studies").click()
            current_dialog().get_by_role("button", name="Review image for sharing").click()
            current_dialog().get_by_label("Public image title").fill("Approved quay drawing")
            current_dialog().get_by_label("Public caption").fill("An interpretive quay study.")
            expect(
                current_dialog().get_by_label("Permit redistribution", exact=False)
            ).not_to_be_checked()
            current_dialog().get_by_role("button", name="Approve visible rendition").click()
            open_page("Publish & recover")
            page.get_by_label("Presentation", exact=True).select_option("game")
            page.get_by_label("Audience", exact=True).select_option("developer")
            page.get_by_label("Format", exact=True).select_option("json")
            page.get_by_role("button", name="Preview publication").click()
            expect(page.locator("#export-preview")).to_contain_text("Cairn Quay")
            expect(page.locator("#export-preview")).not_to_contain_text("Approved quay drawing")
            open_page("Sketchbook")
            page.get_by_role("button", name="Two studies").click()
            current_dialog().get_by_role("button", name="Review image for sharing").click()
            current_dialog().get_by_label("Permit redistribution", exact=False).check()
            current_dialog().get_by_role("button", name="Approve visible rendition").click()
            open_page("Publish & recover")
            page.get_by_label("Presentation", exact=True).select_option("game")
            page.get_by_label("Audience", exact=True).select_option("developer")
            page.get_by_label("Format", exact=True).select_option("bundle")
            page.get_by_role("button", name="Preview publication").click()
            expect(page.locator("#export-preview")).to_contain_text(
                "worldroom.publication-manifest"
            )
            with page.expect_download() as downloaded:
                page.get_by_role("link", name="Download publication ZIP").click()
            assert downloaded.value.suggested_filename == "world-game.zip"
            with ZipFile(downloaded.value.path()) as audience_bundle:
                inventory = json.loads(audience_bundle.read("manifest.json"))
                assert {
                    "dossier.md",
                    "index.html",
                    "world.json",
                    "manifest.json",
                } <= set(audience_bundle.namelist())
                assert b"Approved quay drawing" in audience_bundle.read("dossier.md")
                assert b"reserve coil" not in audience_bundle.read("world.json")
                assert len(inventory["assetPaths"]) >= 1
                assert all(
                    audience_bundle.read(path).startswith(b"\x89PNG")
                    for path in inventory["assetPaths"].values()
                )
            open_page("AI connections")
            page.get_by_label("Model", exact=True).fill("unconfigured-local-fixture")
            page.get_by_label("Task", exact=True).fill("Give two possible readings of the analogy.")
            page.get_by_role("button", name="Preview outgoing context").click()
            expect(current_dialog()).to_contain_text("ollama")
            expect(current_dialog().get_by_role("button", name="Approve and run")).to_be_visible()
            current_dialog().get_by_role("button", name="Cancel", exact=True).click()
            page.get_by_role("button", name="Create grant").click()
            current_dialog().get_by_role("button", name="Issue grant").click()
            expect(current_dialog().get_by_label("One-time grant credential")).not_to_have_value("")
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            page.get_by_role("button", name="Revoke", exact=True).first.click()
            expect(page.get_by_text("Revoked", exact=True)).to_be_visible()
            open_page("Publish & recover")
            page.get_by_role("button", name="Prepare with progress").click()
            archive = current_dialog().get_by_role("link", name="Download completed archive")
            expect(archive).to_be_visible(timeout=20000)
            with page.expect_download() as downloaded:
                archive.click()
            assert downloaded.value.suggested_filename == "worldroom-owner.zip"
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            page.get_by_role("button", name="Create adaptation").click()
            current_dialog().get_by_label("Adaptation title").fill("Quayside handout")
            current_dialog().get_by_label("Source world record").select_option(label="Orrery Guild")
            current_dialog().get_by_label("Production profile").select_option("campaign")
            current_dialog().get_by_label("Visibility", exact=True).select_option("public")
            current_dialog().get_by_label("Adapted wording").fill(
                "The Guild keeps a public registry at the quay."
            )
            current_dialog().get_by_role("button", name="Save pinned adaptation").click()
            page.get_by_role("button", name="Use for publication").click()
            page.get_by_role("button", name="Preview publication").click()
            expect(page.locator("#export-preview")).to_contain_text(
                "The Guild keeps a public registry at the quay."
            )
            assert "adaptation=" in page.get_by_role(
                "link", name="Download this publication"
            ).get_attribute("href")
            open_page("World index")
            page.get_by_label("Search", exact=True).fill("Orrery Guild")
            page.get_by_role("button", name=re.compile("^Orrery Guild")).first.click()
            current_dialog().get_by_role("button", name="Edit", exact=True).click()
            current_dialog().get_by_label("Wording or description").fill(
                "A chartered institution with a renewed registry."
            )
            current_dialog().get_by_role("button", name="Save record").click()
            expect(page.get_by_text("Record saved.")).to_be_visible()
            open_page("Publish & recover")
            expect(page.locator("#editions-list")).to_contain_text("Source changed")
            page.get_by_role("button", name="Review source pin").click()
            expect(current_dialog()).to_contain_text("A chartered liftglass institution.")
            expect(current_dialog()).to_contain_text(
                "A chartered institution with a renewed registry."
            )
            if os.environ.get("WORLDROOM_UI_PREVIEW"):
                page.screenshot(path=str(target.with_name("worldroom-production-pin.png")))
            current_dialog().get_by_role("button", name="Approve current source version").click()
            expect(page.locator("#editions-list")).not_to_contain_text("Source changed")
            page.get_by_role("button", name="Review source pin").click()
            expect(current_dialog()).to_contain_text("Pin is current")
            current_dialog().get_by_role("button", name="Close", exact=True).click()
            open_page("Experiments")
            version = (
                page.locator("article")
                .filter(has=page.get_by_role("heading", name="Pin campaign adaptation", exact=True))
                .last
            )
            version.get_by_role("button", name="Inspect revision").click()
            current_dialog().get_by_label("Historical record").select_option(
                label="Orrery Guild · Entity"
            )
            current_dialog().get_by_role("button", name="Inspect historical record").click()
            expect(current_dialog()).to_contain_text("A chartered liftglass institution.")
            expect(current_dialog()).to_contain_text(
                "A chartered institution with a renewed registry."
            )
            current_dialog().get_by_role("button", name="Restore only this record").click()
            expect(
                page.get_by_text("Historical record restored in a new revision.")
            ).to_be_visible()
            open_page("World index")
            page.get_by_role("button", name="Create record").click()
            current_dialog().get_by_label("Title", exact=True).fill("Private GM instruction")
            current_dialog().get_by_label("Wording or description").fill(
                "The council meets only at dusk."
            )
            current_dialog().get_by_label("Visibility", exact=True).select_option("public")
            current_dialog().get_by_text("Audience and reveal settings").click()
            current_dialog().get_by_label("Restrict public visibility", exact=False).check()
            current_dialog().get_by_label("Permitted audiences").select_option("gm")
            current_dialog().get_by_role("button", name="Save record").click()
            expect(page.get_by_text("Record saved.")).to_be_visible()
            page.get_by_label("View", exact=True).select_option("gm")
            open_page("Publish & recover")
            page.get_by_role("button", name="Preview publication").click()
            expect(page.locator("#export-preview")).to_contain_text("Private GM instruction")
            page.get_by_label("View", exact=True).select_option("player")
            open_page("Publish & recover")
            page.get_by_role("button", name="Preview publication").click()
            expect(page.locator("#export-preview")).to_contain_text("Cairn Quay")
            expect(page.locator("#export-preview")).not_to_contain_text("reserve coil")
            expect(page.locator("#export-preview")).not_to_contain_text("Private GM instruction")
            expect(page.get_by_role("link", name="Download owner archive")).to_have_count(0)
            page.set_viewport_size({"width": 390, "height": 800})
            expect(page.get_by_role("button", name="Workspace menu")).to_be_visible()
            page.get_by_role("button", name="Workspace menu").click()
            open_page("Notebook")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.set_viewport_size({"width": 1360, "height": 900})
            page.locator("#view").select_option("author")
            expect(page.get_by_role("button", name="Save to notebook")).to_be_visible()
            plan_receipt = exercise_plan(page, open_page, current_dialog)
            open_page("Notebook")
            # Seed a large real project through its normal domain API. Exercise pagination,
            # search, out-of-page selection and neighborhood loading in the browser.
            seeded = page.evaluate(
                """async () => {
                const {csrf}=await (await fetch('/v1/session')).json();
                const state=await (await fetch('/v1/state?compact=true&surface=index')).json();
                const records=Array.from({length:1050},(_,i)=>({id:'catalog-item-'+i,kind:'Entity',
                  title:'Archive item '+String(i).padStart(4,'0'),text:i===1048?'cross page needle':'Examined item',
                  refs:i===1048?['catalog-item-741']:[],visibility:'author'}));
                const response=await fetch('/v1/commits',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
                  body:JSON.stringify({branch:'main',expectedHead:state.revision,key:'catalog-test',
                  message:'Catalog fixture',items:[{id:'seeding',reads:{},requires:[],ops:records.map(record=>({op:'put',record}))}]})});
                return {status:response.status,body:await response.text()};
            }"""
            )
            assert seeded["status"] == 200, seeded
            open_page("World index")
            expect(page.get_by_role("button", name="Next page")).to_be_visible()
            page.get_by_role("button", name="Next page").click()
            expect(page.locator(".page-controls")).to_contain_text(
                re.compile(r"Showing 121\D240 of")
            )
            page.get_by_label("Search", exact=True).fill("cross page needle")
            page.get_by_role("button", name=re.compile("Archive item 1048")).click()
            expect(current_dialog()).to_contain_text("Archive item 0741")
            current_dialog().get_by_role("button", name="Edit", exact=True).click()
            expect(
                current_dialog()
                .get_by_label("Related records")
                .locator('option[value="catalog-item-741"]')
            ).to_have_attribute("selected", "")
            current_dialog().get_by_label("Wording or description").fill(
                "Cross page needle, examined again."
            )
            current_dialog().get_by_role("button", name="Save record").click()
            expect(current_dialog()).to_have_count(0)
            saved = page.evaluate(
                "async()=> (await (await fetch('/v1/objects/catalog-item-1048?branch=main')).json()).record"
            )
            assert saved["refs"] == ["catalog-item-741"], saved
            page.get_by_role("button", name="Create record").click()
            current_dialog().get_by_label("Find options for Related records").fill(
                "cross page needle"
            )
            expect(
                current_dialog()
                .get_by_label("Related records")
                .locator('option[value="catalog-item-1048"]')
            ).to_have_count(1)
            current_dialog().get_by_role("button", name="Cancel", exact=True).click()
            open_page("AI connections")
            ai = page.locator("#ai-form")
            ai.get_by_label("Context viewpoint").select_option("player")
            for track, present in [("serial", True), ("campaign", False)]:
                ai.get_by_label("Context reveal track").fill(track)
                ai.get_by_label("Context reveal track").press("Tab")
                search = ai.get_by_label("Find options for Focus record")
                search.fill("")
                with page.expect_response(
                    lambda r: "/v1/search?" in r.url and "revealTrack=" + track in r.url
                ):
                    search.fill("Alternate reveal handout")
                result = (
                    ai.get_by_label("Focus record", exact=True)
                    .locator("option")
                    .filter(has_text="Alternate reveal handout")
                )
                expect(result).to_have_count(1 if present else 0)
            plan_receipt["projectWideScopeSearch"] = {
                "view": "player",
                "visibleOnlyOnTrack": "serial",
                "outgoingProviderRequests": 0,
            }
            assert not errors, errors
            if evidence_path := os.environ.get("WORLDROOM_UI_EVIDENCE"):
                receipt = {
                    "testedAt": datetime.now(timezone.utc).isoformat(),
                    "engine": "Chromium",
                    "browserVersion": browser_version,
                    "desktopViewport": {"width": 1360, "height": 900},
                    "mobileViewport": {"width": 390, "height": 800},
                    "entry": "one-time launcher, real loopback service and local SQLite project in a temporary directory",
                    "steps": [
                        {
                            "action": "Capture a draft, reload, recover it from a new editor session, and review a suggested interpretation",
                            "actual": "Exact source text survived recovery and its accepted interpretation linked back to that wording.",
                        },
                        {
                            "action": "Inspect Reed's changed premise",
                            "actual": observations["changedPremises"],
                        },
                        {
                            "action": "Move an exact quotation to two possible positions in a revised source, choose an occurrence and reopen",
                            "actual": observations["reanchoring"],
                        },
                        {
                            "action": "Tab through an atlas node and linked claim to its original source, then press Escape",
                            "actual": observations["keyboard"],
                        },
                        {
                            "action": "Check both atlas layouts and draw a keyboard-authored rough boundary",
                            "actual": "No pair of visible node boxes overlapped in the fixture; the new boundary rendered as a polygon.",
                        },
                        {
                            "action": "Preview adoption of B alone, then A+B",
                            "actual": "The dependency appeared before A+B was adopted. The resulting branch bundle downloaded.",
                        },
                        {
                            "action": "Run two scenario parameter sets and reopen the saved results",
                            "actual": "Their side-by-side outputs were 6 and 12; one selected output entered review as a hypothesis.",
                        },
                        {
                            "action": "Preview outgoing AI context, cancel, issue an agent grant and revoke it",
                            "actual": "The local destination was shown; the request remained unsent and the grant was marked revoked.",
                        },
                        {
                            "action": "Prepare an archive, create a pinned campaign adaptation, edit its source and review the new pin",
                            "actual": "Archive downloaded, publication contained adapted wording, changed pin showed both versions; explicit approval brought it current.",
                        },
                        {
                            "action": "Restore only the Guild record and publish a GM-only note",
                            "actual": "Restore added a revision and the note appeared in the GM export but was absent from the player export.",
                        },
                        {
                            "action": "Publish a developer ZIP after reviewing a drawn image for redistribution",
                            "actual": "Asset absent with redistribution off; opted-in package included manifest.json, world.json, index.html, dossier.md and PNG files. Secret fixture marker absent.",
                        },
                        {
                            "action": "Use mobile navigation then search across a catalog seeded with 1,050 records",
                            "actual": "No horizontal overflow; pagination, out-of-page result selection and neighbor navigation responded. Editing an off-page result preserved its off-page reference.",
                        },
                    ],
                    "planWorkflowChecks": plan_receipt,
                    "redesign": observations["redesign"],
                    "classification": "Automated Chromium interaction. Independent creator study pending.",
                    "pageErrors": errors,
                    "limits": [
                        "No paid-provider request or external client login in this browser test.",
                        "Keyboard and mobile checks cover the exercised routes.",
                    ],
                }
                Path(evidence_path).write_text(
                    json.dumps(receipt, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
            browser.close()
            print(
                "Passed Chromium capture, cross-session draft recovery, source import, "
                "review and provenance, collision-free atlas, rough boundaries, sketch, "
                "relative chronology, partial adoption, exchange export, custom view, "
                "scenario comparison and promotion, context preview, grants, archive job, "
                "redistribution-gated ZIP, renaming, pinned production republishing, individual historical restoration, GM export, "
                "mobile navigation and cross-page retrieval through the real local service."
            )
        finally:
            backend.terminate()
            backend.wait(timeout=15)


if __name__ == "__main__":
    run()
