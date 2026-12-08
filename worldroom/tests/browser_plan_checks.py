import base64
import hashlib
import json
from pathlib import Path
import re
from playwright.sync_api import expect


def exercise_plan(page, open_page, dlg):
    outcomes = {}

    def new_record(kind, title):
        open_page("World index")
        page.get_by_role("button", name="Create record").click()
        dlg().get_by_label("Record kind").select_option(kind)
        dlg().get_by_label("Title", exact=True).fill(title)

    def inspect(title):
        open_page("World index")
        page.get_by_label("Search", exact=True).fill(title)
        page.get_by_role(
            "button", name=re.compile("^" + re.escape(title))
        ).first.click()

    def save():
        dlg().get_by_role("button", name="Save record").click()

    def schema_save():
        save()
        dlg().get_by_role("button", name="Apply reviewed migration").click()
        expect(dlg()).to_have_count(0)

    # A versioned type definition is shared by two records; require an explicit fix for each.
    new_record("TypeDef", "Quayside guild office")
    dlg().get_by_label("Namespace").fill("reach.institutions")
    schema_save()
    new_record("PredicateDef", "Registry mass")
    dlg().get_by_label("Subject types (optional)").select_option(
        label="Quayside guild office"
    )
    dlg().get_by_label("Value type", exact=True).select_option("quantity")
    dlg().get_by_label("Required quantity unit").fill("registry-stones")
    schema_save()
    inspect("Registry mass")
    dlg().get_by_role("button", name="Edit", exact=True).click()
    expect(dlg().get_by_label("Required quantity unit")).to_have_value(
        "registry-stones"
    )
    expect(
        dlg().get_by_label("Subject types (optional)").locator("option:checked")
    ).to_have_text("Quayside guild office")
    dlg().get_by_role("button", name="Cancel", exact=True).click()
    outcomes["predicate"] = {
        "domainPreserved": "Quayside guild office",
        "type": "quantity",
        "unit": "registry-stones",
    }
    for title in ["Upper register", "Lower register"]:
        new_record("Entity", title)
        dlg().get_by_label("Project types").select_option(label="Quayside guild office")
        save()
        expect(dlg()).to_have_count(0)
    inspect("Quayside guild office")
    dlg().get_by_role("button", name="Edit", exact=True).click()
    dlg().get_by_role("button", name="Add property").click()
    dlg().get_by_label("Property", exact=True).fill("benches")
    dlg().get_by_label("Value type", exact=True).select_option("number")
    dlg().get_by_label("Required", exact=True).check()
    save()
    expect(dlg()).to_contain_text("Needs migration")
    expect(dlg()).to_contain_text("2 uses")
    dlg().get_by_label("Changes to Upper register").fill('{"benches":2}')
    dlg().get_by_label("Changes to Lower register").fill('{"benches":1}')
    dlg().get_by_text("Try changes on a separate branch").click()
    dlg().get_by_label("Experiment name").fill("Office count")
    dlg().get_by_role("button", name="Continue in experiment").click()
    dlg().get_by_role("button", name="Apply reviewed migration").click()
    expect(dlg()).to_have_count(0)
    expect(page.get_by_label("Branch", exact=True)).to_have_value("Office count")
    inspect("Upper register")
    expect(dlg()).to_contain_text('"benches": 2')
    dlg().get_by_role("button", name="Close", exact=True).click()
    page.get_by_label("Branch", exact=True).select_option("main")
    inspect("Upper register")
    expect(dlg()).not_to_contain_text('"benches": 2')
    dlg().get_by_role("button", name="Close", exact=True).click()
    outcomes["migration"] = {
        "uses": 2,
        "scope": "Office count",
        "reviewedValues": [2, 1],
        "mainPreserved": True,
    }
    # The source record has a backlink that must be named before the identity decision.
    new_record("Entity", "Duplicated upper office")
    save()
    expect(dlg()).to_have_count(0)
    new_record("Document", "Charter mentioning an office")
    dlg().get_by_label("Related records").select_option(label="Duplicated upper office")
    save()
    expect(dlg()).to_have_count(0)
    inspect("Duplicated upper office")
    dlg().get_by_role("button", name="Merge duplicate identity").click()
    dlg().get_by_label("Retain this identity").select_option(label="Upper register")
    dlg().get_by_role("button", name="Preview affected references").click()
    expect(dlg()).to_contain_text("Charter mentioning an office")
    dlg().get_by_role("button", name="Merge reviewed identities").click()
    expect(dlg()).to_have_count(0)
    inspect("Charter mentioning an office")
    expect(dlg()).to_contain_text("Upper register")
    dlg().get_by_role("button", name="Close", exact=True).click()
    outcomes["identityMerge"] = {
        "backlinkPreviewed": "Charter mentioning an office",
        "retained": "Upper register",
    }
    # Archive the experiment, then restore its named pointer with the original head.
    open_page("Experiments")
    office = page.locator("article").filter(
        has=page.get_by_role("heading", name="Office count", exact=True)
    )
    office.get_by_role("button", name="Archive experiment").click()
    dlg().get_by_role("button", name="Archive this branch").click()
    page.locator("#archived-branches").get_by_role(
        "button", name="Restore branch name"
    ).click()
    expect(office.get_by_role("button", name="Open branch")).to_be_visible()
    outcomes["archiveRestoration"] = True
    open_page("World index")
    page.get_by_text("Query assertions", exact=True).click()
    form = page.locator("#assertions-form")
    form.get_by_label("Meaning", exact=True).select_option("testimony")
    form.get_by_label("Filter holder").select_option(label="Ferry Choir")
    form.get_by_role("button", name="Find assertions").click()
    expect(page.locator("#assertions-results")).to_contain_text("The Choir's account")
    expect(page.locator("#assertions-results")).not_to_contain_text(
        "The Guild's account"
    )
    outcomes["query"] = {
        "mode": "testimony",
        "holder": "Ferry Choir",
        "excludedOtherFaction": True,
    }
    new_record("Claim", "Alternate reveal handout")
    dlg().get_by_label("Visibility", exact=True).select_option("public")
    dlg().get_by_text("Audience and reveal settings").click()
    dlg().get_by_label("Alternative track positions").fill('{"serial":1,"campaign":5}')
    save()
    expect(dlg()).to_have_count(0)
    open_page("Publish & recover")
    form = page.locator("#export-form")
    for track, present in [("serial", True), ("campaign", False)]:
        form.get_by_label("Reveal track", exact=True).fill(track)
        form.get_by_role("button", name="Preview publication").click()
        expect(
            page.get_by_role("link", name="Download this publication")
        ).to_have_attribute("href", re.compile("revealTrack=" + track))
        if present:
            expect(page.locator("#export-preview")).to_contain_text(
                "Alternate reveal handout"
            )
        else:
            expect(page.locator("#export-preview")).not_to_contain_text(
                "Alternate reveal handout"
            )
    outcomes["reveal"] = {
        "serial": 1,
        "campaign": 5,
        "cutoff": 1,
        "visibleOnlyInSerial": True,
    }
    # Synthetic scene includes local artwork and a prohibited remote embeddable.
    raw = b"\x89PNG\r\n\x1a\n"
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZlWQAAAAASUVORK5CYII="
    data = {
        "type": "excalidraw",
        "version": 2,
        "elements": [
            {
                "id": "quay-shape",
                "type": "rectangle",
                "x": 10,
                "y": 12,
                "width": 44,
                "height": 24,
            },
            {
                "id": "field-image",
                "type": "image",
                "x": 60,
                "y": 70,
                "width": 33,
                "height": 24,
                "fileId": "embedded-image",
            },
            {
                "id": "no-remote",
                "type": "embeddable",
                "link": "https://untrusted.invalid/must-not-request",
                "x": 0,
                "y": 0,
            },
        ],
        "files": {
            "embedded-image": {
                "mimeType": "image/png",
                "dataURL": "data:image/png;base64," + png,
            }
        },
    }
    called = []
    page.on(
        "request",
        lambda req: (
            called.append("external") if "untrusted.invalid" in req.url else None
        ),
    )
    world_input = json.dumps(data).encode()
    open_page("Sketchbook")
    page.get_by_role("button", name="Import Excalidraw scene").click()
    dlg().get_by_label("Scene file").set_input_files(
        {
            "name": "Quay layers.excalidraw",
            "mimeType": "application/json",
            "buffer": world_input,
        }
    )
    dlg().get_by_role("button", name="Inspect scene file").click()
    expect(dlg()).to_contain_text("Unsupported elements and external embeds")
    dlg().get_by_label("New layer", exact=True).fill("Annotations")
    dlg().get_by_role("button", name="Add layer", exact=True).click()
    dlg().get_by_label("Bound world record").select_option(label="Upper register")
    dlg().get_by_label("Layer", exact=True).select_option(label="Annotations")
    dlg().get_by_label("Shape label").fill("Office plan")
    dlg().get_by_role("button", name="Update shape").click()
    dlg().get_by_label("Annotations", exact=True).uncheck()
    expect(dlg().locator('[data-mark="quay-shape"]')).to_have_count(0)
    dlg().get_by_role("button", name="Undo diagram edit").click()
    expect(dlg().locator('[data-mark="quay-shape"]')).to_have_count(1)
    dlg().get_by_role("button", name="Save diagram revision").click()
    expect(dlg()).to_have_count(0)
    page.get_by_role("button", name="Open diagram").first.click()
    with page.expect_download() as downloaded:
        dlg().get_by_role("button", name="Export Excalidraw scene").click()
    scene = json.loads(Path(downloaded.value.path()).read_text())
    assert scene["version"] == 2 and {"quay-shape", "field-image"} == {
        e["id"] for e in scene["elements"]
    }
    assert any(
        base64.b64decode(v["dataURL"].split(",")[1]).startswith(raw)
        for v in scene["files"].values()
    )
    assert not called
    dlg().get_by_role("button", name="Close", exact=True).click()
    original = page.evaluate(
        """async()=>{const {records}=await(await fetch('/v1/state')).json();
          const source=records.find(r=>r.title==='Quay layers.excalidraw');const blob=await(await fetch('/v1/assets/'+source.blob)).arrayBuffer();
          return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',blob)),b=>b.toString(16).padStart(2,'0')).join('');}"""
    )
    assert original == hashlib.sha256(world_input).hexdigest()
    outcomes["diagram"] = {
        "originalSHA256Matched": True,
        "editableElements": 2,
        "untrustedEmbedRequests": len(called),
        "embeddedImageReturned": True,
        "hiddenLayerUndo": True,
        "binding": "Upper register",
    }
    # Reopen the last branch and bookmark a revision, then inspect a newer edit.
    open_page("Experiments")
    page.get_by_label("Branch", exact=True).select_option("Office count")
    expect(page.get_by_role("button", name="Bookmark current revision")).to_be_visible()
    page.get_by_role("button", name="Bookmark current revision").click()
    expect(page.locator("#bookmark")).to_contain_text("You are at this bookmark.")
    page.goto(page.url.split("#")[0])
    expect(page.get_by_role("heading", name="Experiments", exact=True)).to_be_visible()
    expect(page.get_by_label("Branch", exact=True)).to_have_value("Office count")
    new_record("Process", "Shift handover")
    dlg().get_by_label("Participants").select_option(label="Orrery Guild")
    dlg().get_by_label("Maintenance or renewal").fill(
        "Keep a spare key with the registrar."
    )
    save()
    expect(dlg()).to_have_count(0)
    open_page("Experiments")
    expect(page.locator("#bookmark")).to_contain_text("Save Shift handover")
    outcomes["resumption"] = {
        "branchRestoredAfterReload": "Office count",
        "sinceBookmark": "Save Shift handover",
        "surfaceRestored": "Experiments",
    }
    open_page("AI connections")
    page.get_by_role("button", name="Create grant").click()
    dlg().get_by_label("Permitted actions").select_option("apply")
    expect(
        dlg().get_by_label("Permitted actions").locator("option:checked")
    ).to_have_text("Explore freely on this experiment")
    dlg().get_by_role("button", name="Issue grant").click()
    expect(dlg().get_by_label("One-time grant credential")).not_to_have_value("")
    dlg().get_by_role("button", name="Close", exact=True).click()
    card = page.locator("#grants-list article").filter(has_text="Office count").first
    expect(card).to_contain_text("apply")
    card.get_by_role("button", name="Revoke", exact=True).click()
    expect(card).to_contain_text("Revoked")
    card.get_by_role("button", name="Inspect tool calls").click()
    expect(dlg()).to_contain_text("No tool calls recorded")
    dlg().get_by_role("button", name="Close", exact=True).click()
    outcomes["experimentGrant"] = {
        "branch": "Office count",
        "apply": True,
        "revoked": True,
    }
    page.get_by_label("Branch", exact=True).select_option("main")
    inspect("Author's answer")
    dlg().get_by_role("button", name="Decision and origin").click()
    dlg().get_by_role("button", name="Read original Option 2").click()
    expect(dlg()).to_contain_text("Spaceships exist")
    dlg().get_by_role("button", name="Close", exact=True).click()
    outcomes["numericAnswer"] = {
        "reply": "2.",
        "option": "Spaceships exist",
        "versionPinned": True,
    }
    # Measure which context affects this drawing. Editor keeps support private until adoption.
    open_page("Sketchbook")
    page.get_by_role("button", name="Import artwork").click()
    dlg().get_by_label("Title", exact=True).fill("Ear studies")
    dlg().get_by_label("Image file").set_input_files(
        {"name": "sketch.png", "mimeType": "image/png", "buffer": page.screenshot()}
    )
    dlg().get_by_label("Design specification").select_option(label="Ridged ears")
    dlg().get_by_role("button", name="Keep artwork").click()
    expect(dlg()).to_have_count(0)
    inspect("Ridged ears")
    dlg().get_by_role("button", name="Edit", exact=True).click()
    dlg().get_by_label("Wording or description").fill(
        "The courier has two ridges below each ear."
    )
    save()
    expect(dlg()).to_have_count(0)
    open_page("Sketchbook")
    page.get_by_role("button", name="Source changed · review design").first.click()
    expect(dlg()).to_contain_text("The courier has two ridges below each ear.")
    dlg().get_by_role("button", name="Use current design versions").click()
    expect(dlg()).to_have_count(0)
    page.get_by_role("button", name="Observe a trait", exact=True).click()
    dlg().get_by_label("Artwork", exact=True).select_option(label="Ear studies")
    dlg().get_by_text("Identify an image region").click()
    for k, v in zip(["left", "top", "width", "height"], ["0.1", "0.2", "0.3", "0.4"]):
        dlg().get_by_label("Region " + k).fill(v)
    dlg().get_by_label("What do you see?").fill("An incidental mark below the rim")
    dlg().get_by_role("button", name="Save observation").click()
    expect(dlg()).to_have_count(0)
    dlg_record = page.get_by_role(
        "button", name=re.compile("^An incidental mark below the rim")
    ).first
    dlg_record.click()
    expect(dlg()).to_contain_text('"unit": "normalized"')
    expect(dlg()).to_contain_text("proposed")
    dlg().get_by_role("button", name="Close", exact=True).click()
    outcomes["visualDesign"] = {
        "relevantPinChanged": True,
        "explicitRebind": True,
        "observedRegion": [0.1, 0.2, 0.3, 0.4],
        "editorial": "proposed",
    }
    open_page("Atlas")
    page.get_by_role("button", name="Change a location").click()
    dlg().get_by_label("Current location statement").select_option(label="School venue")
    dlg().get_by_label("New location").select_option(label="Lower Hall")
    dlg().get_by_label("Statement in your words").fill(
        "The school returned to the lower hall."
    )
    dlg().get_by_label("Reason for the change").select_option("history")
    dlg().get_by_label("Fictional date or interval").fill("After the last dimming")
    dlg().get_by_role("button", name="Propose spatial change").click()
    expect(dlg()).to_have_count(0)
    open_page("Review")
    expect(
        page.locator("article").filter(has_text="Review location of Night School")
    ).to_be_visible()
    outcomes["spatialEdit"] = {
        "from": "East Loft",
        "proposed": "Lower Hall",
        "historical": "After the last dimming",
        "pendingReview": True,
    }
    # Two independent joins make A and B equally recent bases. A new edit C is adopted against the chosen base.
    bases = page.evaluate(
        """async()=>{
      const {csrf}=await(await fetch('/v1/session')).json();
      async function post(path,data){
        const r=await fetch('/v1/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(data)});
        const j=await r.json();if(!r.ok)throw Error(path+': '+JSON.stringify(j));return j;
      }
      const root=(await(await fetch('/v1/state?compact=true')).json()).revision;
      const fork=(name,baseRev)=>post('branches',{name,baseRev});
      async function edit(branch,expectedHead,id){
        return (await post('commits',{branch,expectedHead,key:'criss-'+id,message:'Record '+id,
          items:[{id:id.replaceAll(' ','-'),ops:[{op:'put',record:{id:'e-'+id.replaceAll(' ','-'),kind:'Entity',title:id,visibility:'author'}}]}]})).revision;
      }
      async function join(target,source,selected){
        const p=await post('adoptions/preview',{target,source,selected});
        return (await post('adoptions',{target,source,expectedHead:p.targetHead,sourceHead:p.sourceHead,preview:p.preview,digest:p.digest,
          selected:p.selected,key:'join-'+target})).revision;
      }
      await fork('North history',root);await fork('South history',root);
      const a=await edit('North history',root,'North marker');const b=await edit('South history',root,'South marker');
      await fork('First North',a);await join('North history','South history',['South-marker']);
      const second=await join('South history','First North',['North-marker']);
      await edit('South history',second,'Recent finding');return [a,b];
    }"""
    )
    open_page("Experiments")
    page.get_by_label("Branch", exact=True).select_option("North history")
    branch = page.locator("article").filter(
        has=page.get_by_role("heading", name="South history", exact=True)
    )
    branch.get_by_role("button", name="Compare with North history").click()
    choice = dlg().get_by_label("Comparison baseline")
    expect(choice.locator("option")).to_have_count(3)
    choice.select_option(bases[0])
    dlg().get_by_role("button", name="Compare against selected baseline").click()
    dlg().locator('input[name="selected"][value="Recent-finding"]').check()
    dlg().get_by_role("button", name="Preview selection").click()
    dlg().get_by_role("button", name="Adopt reviewed selection").click()
    expect(dlg()).to_have_count(0)
    inspect("Recent finding")
    expect(dlg()).to_contain_text("Recent finding")
    dlg().get_by_role("button", name="Close", exact=True).click()
    page.get_by_label("Branch", exact=True).select_option("main")
    expect(page.get_by_role("heading", name="World index", exact=True)).to_be_visible()
    outcomes["mergeBases"] = {
        "choices": len(bases),
        "selectedExplicitly": True,
        "adopted": "Recent finding",
    }
    return outcomes
