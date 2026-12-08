"""Reproducible, explicitly fictional authoring fixture. Loaded only on request."""

from io import BytesIO

from PIL import Image, ImageDraw

from .application import stable
from .domain import fail, stripped


def courier_sketch(antennae=True):
    image = Image.new("RGB", (640, 360), "#eee6d4")
    pen = ImageDraw.Draw(image)
    ink = "#334c4a"
    for tri in [[(237, 178), (154, 60), (290, 130)], [(339, 128), (472, 54), (403, 187)]]:
        pen.polygon(tri, fill="#b6bc9d", outline=ink, width=4)
    for n in range(4):
        pen.line([(173 + n * 13, 78 + n * 8), (249 + n * 8, 149)], fill=ink, width=2)
        pen.line([(448 - n * 13, 76 + n * 8), (380 - n * 7, 149)], fill=ink, width=2)
    pen.ellipse((227, 122, 413, 292), fill="#c9bc96", outline=ink, width=4)
    for x in (275, 360):
        pen.ellipse((x - 6, 184, x + 6, 195), fill=ink)
    pen.line([(295, 235), (317, 247), (340, 234)], fill=ink, width=3)
    for x, dx in [(288, -23), (349, 25)] if antennae else []:
        pen.line([(x, 138), (x + dx, 58), (x + dx * 2, 39)], fill=ink, width=3)
        pen.ellipse((x + dx * 2 - 4, 35, x + dx * 2 + 4, 43), fill=ink)
    data = BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


def load_demo(room, branch, expected):
    s = room.store
    with room.lock:
        if s.head(branch) != expected:
            fail("STALE_HEAD", "The branch changed.", 409)
        name_record = s.lookup(branch, stable(s.project_id, "project-info"))
        if any(r["kind"] != "ProjectInfo" for r in s.state(branch).values()) or branch != "main":
            fail("NOT_EMPTY", "Load Tern Reach into an empty main branch.", 409)
        ident = lambda k: stable(s.project_id, "tern", k)

        def rec(k, kind, title, text="", public=False, links=(), **extra):
            if kind in {"Turn", "Option", "Source", "Translation"}:
                extra.update(
                    blob=s.stage_blob(text.encode("utf-8")),
                    encoding="utf-8",
                    originalBytes=len(text.encode("utf-8")),
                )
            return {
                "id": ident(k),
                "kind": kind,
                "title": title,
                "text": text,
                "visibility": "public" if public else "author",
                "refs": [ident(v) for v in links],
                "fixtureAlias": k,
                **extra,
            }

        def item(key, *records, requires=(), reads=None):
            return {
                "id": key,
                "title": records[0]["title"],
                "ops": [{"op": "put", "record": r} for r in records],
                "requires": list(requires),
                "reads": reads or {},
            }

        revisions = {}

        def add(alias, message, items, b="main"):
            rev = s.commit(b, s.head(b), items, "fixture-author", "tern-" + alias, message)[
                "revision"
            ]
            revisions[alias] = rev
            return rev

        add(
            "r1",
            "Save the original exchange",
            [
                item(
                    "exchange",
                    rec("Q1", "Turn", "What is settled?", "What is settled?"),
                    rec("O1", "Option", "Option 1", "Ships are a rumour", links=["Q1"]),
                    rec("O2", "Option", "Option 2", "Spaceships exist", links=["Q1"]),
                    rec(
                        "T2",
                        "Turn",
                        "Author's answer",
                        "2.",
                        links=["Q1", "O2"],
                        selectedOption=ident("O2"),
                    ),
                )
            ],
        )
        o2 = s.state(branch)[ident("O2")]

        def anchor(r, quote):
            start = r["text"].index(quote)
            return {
                "sourceId": r["id"],
                "version": r["version"],
                "quote": quote,
                "start": start,
                "end": start + len(quote),
            }

        add(
            "r1a",
            "Establish spaceships in this continuity",
            [
                item(
                    "ships",
                    rec(
                        "Reach",
                        "Entity",
                        "Tern Reach",
                        "A world of liftglass and distant vessels.",
                        True,
                    ),
                    rec(
                        "Continuity",
                        "Continuity",
                        "The Reach continuity",
                        "The continuity used by this draft and its experiments.",
                        True,
                    ),
                    rec(
                        "F1",
                        "Claim",
                        "Spaceships exist",
                        "Spaceships exist.",
                        True,
                        ["Reach", "O2", "T2"],
                        mode="world",
                        subject=ident("Reach"),
                        predicate="hasSpaceships",
                        continuity=ident("Continuity"),
                        valid={"kind": "unspecified"},
                        value=True,
                        editorial="accepted",
                        decision=ident("D1"),
                        anchors=[anchor(o2, "Spaceships exist")],
                        approvedExtract=True,
                        publicText="Spaceships exist.",
                    ),
                    rec(
                        "D1",
                        "Decision",
                        "Accept the existence of spaceships",
                        "The author selected option 2.",
                        links=["F1", "T2"],
                        disposition="accepted",
                    ),
                )
            ],
        )
        add(
            "r2-source",
            "Keep the original second thought",
            [
                item(
                    "source",
                    rec("T3", "Turn", "A second thought", "more like the start of steam power."),
                )
            ],
        )
        thought = s.lookup(branch, ident("T3"))
        add(
            "r2",
            "Keep the analogy and leave its meaning open",
            [
                item(
                    "analogy",
                    rec(
                        "I1",
                        "Intent",
                        "An early steam-power analogy",
                        "more like the start of steam power.",
                        links=["T3", "F1"],
                        mode="analogy",
                        anchors=[anchor(thought, thought["text"])],
                    ),
                    rec(
                        "Q2",
                        "Question",
                        "What does the analogy describe?",
                        "Adoption, access, appearance, or something else?",
                        links=["I1"],
                        answerState="undecided",
                    ),
                )
            ],
        )
        cap = rec(
            "P-cap",
            "Claim",
            "Global steam technology limit",
            "All technology is capped at steam power.",
            links=["T3"],
            mode="world",
        )
        proposal = room.propose(
            {
                "branch": branch,
                "baseRev": s.head(branch),
                "key": "tern-cap",
                "title": "A possible reading of the analogy",
                "items": [item("cap", cap)],
            },
            "fixture-agent",
        )
        revisions["r3"] = room.review(
            {
                "branch": branch,
                "expectedHead": s.head(branch),
                "key": "tern-reject-cap",
                "proposal": proposal["id"],
                "accept": [],
                "reject": ["cap"],
                "reason": "The analogy has no accepted global scope.",
            }
        )["revision"]
        world = [
            {
                "id": stable(s.project_id, "project-info"),
                "kind": "ProjectInfo",
                "title": name_record["title"] if name_record else "Tern Reach",
                "visibility": "author",
                "fixtureAlias": "WorldInfo",
            },
            rec("Guild", "Entity", "Orrery Guild", "A chartered liftglass institution.", True),
            rec("Choir", "Entity", "Ferry Choir", "Keepers of the quay's crossing songs.", True),
            rec(
                "NightSchool",
                "Entity",
                "Night School",
                "An institution for practical education.",
                True,
            ),
            rec("Quay", "Entity", "Cairn Quay", "A settlement of linked halls and moorings.", True),
            rec(
                "LowerHall",
                "Entity",
                "Lower Hall",
                "The lower teaching hall of Cairn Quay.",
                True,
                ["Quay"],
            ),
            rec("EastLoft", "Entity", "East Loft", "A loft overlooking the quay.", True, ["Quay"]),
            rec("N4", "Source", "Venue note", "The school meets in Lower Hall.", True),
            rec(
                "Venue",
                "Claim",
                "School venue",
                "The school meets in Lower Hall.",
                True,
                ["N4", "Quay"],
                subject=ident("NightSchool"),
                predicate="meetsAt",
                value={"ref": ident("LowerHall")},
                mode="world",
            ),
            rec(
                "DimmingCalendar",
                "Calendar",
                "Reach dimmings",
                "Order is counted by local dimmings.",
                True,
            ),
            rec(
                "LastDimming",
                "Event",
                "Last dimming",
                "The last dimming in the quay accounts.",
                True,
            ),
            rec(
                "Silence",
                "Event",
                "The Long Silence",
                "After the last dimming, the signal stopped.",
                True,
                ["LastDimming", "DimmingCalendar"],
                when={
                    "kind": "relative",
                    "sourceText": "after the last dimming",
                    "calendar": ident("DimmingCalendar"),
                    "event": ident("LastDimming"),
                    "relation": "after",
                },
            ),
            rec(
                "BG",
                "Claim",
                "The Guild's account",
                "The Orrery Guild says the signal was deliberately shut down.",
                True,
                ["Silence", "Guild"],
                mode="testimony",
                holder=ident("Guild"),
                subject=ident("Silence"),
                predicate="cause",
                value="deliberate shutdown",
                continuity=ident("Continuity"),
                reveal=1,
            ),
            rec(
                "BC",
                "Claim",
                "The Choir's account",
                "The Ferry Choir says a coil failed.",
                True,
                ["Silence", "Choir"],
                mode="testimony",
                holder=ident("Choir"),
                subject=ident("Silence"),
                predicate="cause",
                value="failed coil",
                continuity=ident("Continuity"),
                reveal=2,
            ),
            rec(
                "Q-cause",
                "Question",
                "What caused the Long Silence?",
                "The cause remains undecided.",
                links=["Silence"],
                answerState="undecided",
            ),
            rec(
                "S-coil",
                "Claim",
                "The reserve coil",
                "A reserve coil lies beneath Cairn Quay.",
                links=["Quay"],
                mode="world",
            ),
            rec(
                "Renewal",
                "Process",
                "Liftglass renewal",
                "Renew the glass used in the settlement's equipment.",
                True,
            ),
            rec(
                "License",
                "Register",
                "Renewal licenses",
                "Only the Guild is licensed to renew liftglass.",
                True,
                ["Guild", "Renewal"],
                members=[ident("Guild")],
                complete=True,
                practiceId=ident("Renewal"),
                continuity=ident("Continuity"),
            ),
            rec(
                "Rule",
                "Rule",
                "Circle operating license",
                "Operating circles require a licensed institution.",
                check={
                    "op": "licensed",
                    "kind": "RenewalCircle",
                    "register": ident("License"),
                    "operatorField": "operatorId",
                    "practiceId": ident("Renewal"),
                    "continuity": ident("Continuity"),
                },
            ),
            rec(
                "Map",
                "Frame",
                "Cairn Quay plan",
                "Schematic. Distances are unknown.",
                True,
                ["Quay"],
                space="schematic",
                represents=ident("Quay"),
            ),
            rec(
                "S0",
                "Source",
                "Quayside courier collection",
                "A fictional collected account of the courier.",
                language="invented",
                collector="Synthetic quay collector",
                collectionDate={"kind": "unknown"},
                rights="Synthetic fixture",
            ),
            rec(
                "S1",
                "Translation",
                "Courier passage",
                "The courier heard the bell through its bell-shaped ears.",
                links=["S0"],
                language="en",
                translator="Synthetic translator",
                derivedFrom=ident("S0"),
                rights="Synthetic fixture",
            ),
            rec(
                "T-ridge",
                "DesignSpec",
                "Ridged ears",
                "The courier has ridged ears. The bell shape was transformed.",
                links=["S1"],
                derivation="transformed",
            ),
            rec(
                "Art",
                "Asset",
                "Courier concept sketch",
                "The sketch includes ridged ears and unadopted antennae.",
                links=["T-ridge"],
                blob=s.stage_blob(courier_sketch()),
                media="image/png",
            ),
            rec(
                "Antennae",
                "TraitObservation",
                "Antennae in the sketch",
                "The sketch includes antennae. The author has not adopted them.",
                links=["Art"],
                editorial="proposed",
                region={"space": "normalized-image", "rect": [0.24, 0.12, 0.19, 0.16]},
            ),
            rec(
                "CourierPlate",
                "Asset",
                "Courier profile",
                "Reviewed courier profile.",
                True,
                ["T-ridge"],
                blob=s.stage_blob(courier_sketch(False)),
                media="image/png",
                approvedRendition=True,
                approvedExtract=True,
                publicText="Reviewed courier profile.",
                audiences=["player", "reader"],
                redistributable=False,
            ),
        ]
        for key, x, y in [("LowerHall", 110, 150), ("EastLoft", 365, 65), ("Quay", 235, 245)]:
            world.append(
                rec(
                    key + "-label",
                    "SceneElement",
                    next(r["title"] for r in world if r["id"] == ident(key)),
                    "",
                    True,
                    [key, "Map"],
                    layout={"x": x, "y": y},
                    binds=ident(key),
                    frame=ident("Map"),
                )
            )
        originals = [r for r in world if r["fixtureAlias"] in {"S0", "S1", "N4"}]
        add(
            "r3s",
            "Preserve the collection, translation and original venue note",
            [item("sources", *originals)],
        )
        sources = s.state(branch)
        extraction = rec(
            "E1",
            "Research",
            "Extracted courier trait",
            "The translated account mentions bell-shaped ears.",
            links=["S1"],
            derivation="borrowed",
            anchors=[anchor(sources[ident("S1")], "bell-shaped ears")],
        )
        world = [r for r in world if r not in originals]
        world.append(extraction)
        spec = next(r for r in world if r["fixtureAlias"] == "T-ridge")
        spec["refs"] = [ident("E1")]
        spec["decision"] = ident("D-ridges")
        world.append(
            rec(
                "D-ridges",
                "Decision",
                "Adopt the ridged-ear design",
                "Transform the source trait into ridged ears.",
                links=["T-ridge", "E1"],
                disposition="accepted",
            )
        )
        venue_record = next(r for r in world if r["fixtureAlias"] == "Venue")
        venue_record["anchors"] = [anchor(sources[ident("N4")], "Lower Hall")]
        world.append(
            rec(
                "ServiceView",
                "Extension",
                "Quay service listing",
                "Show the renewal circles in this view.",
                contract="worldroom.view/1",
                select={"kind": "RenewalCircle", "fields": ["id", "title", "text"]},
            )
        )
        add(
            "r4",
            "Connect Cairn Quay, its research, institutions and artwork",
            [item("world", *world)],
        )
        r4 = s.state(branch)
        s.fork("Open Kiln", revisions["r4"])
        lic = {
            **stripped(r4[ident("License")]),
            "members": [ident("Guild"), ident("NightSchool")],
            "refs": [ident("Renewal"), ident("Guild"), ident("NightSchool")],
            "text": "The Guild and Night School may renew liftglass.",
        }
        add(
            "x1",
            "Try opening the renewal practice",
            [
                item("A", lic),
                item(
                    "B",
                    rec(
                        "Circle",
                        "RenewalCircle",
                        "School renewal circle",
                        "A renewal circle serving Cairn Quay.",
                        True,
                        ["Quay", "NightSchool", "License"],
                        operatorId=ident("NightSchool"),
                        practiceId=ident("Renewal"),
                        continuity=ident("Continuity"),
                    ),
                    requires=["A"],
                ),
                item(
                    "C",
                    rec(
                        "Sign",
                        "SceneElement",
                        "Lower Hall renewal sign",
                        "",
                        True,
                        ["Map", "LowerHall", "Circle"],
                        binds=ident("LowerHall"),
                        frame=ident("Map"),
                        layout={"x": 110, "y": 175},
                    ),
                    requires=["B"],
                    reads={ident("Venue"): r4[ident("Venue")]["version"]},
                ),
                item(
                    "D",
                    rec(
                        "Dissolve",
                        "Claim",
                        "Could the Guild dissolve?",
                        "The Guild might dissolve if its role changes.",
                        links=["Guild"],
                        mode="hypothesis",
                        editorial="proposed",
                    ),
                ),
            ],
            "Open Kiln",
        )
        venue = {
            **stripped(r4[ident("Venue")]),
            "text": "The Night School now meets in East Loft.",
            "value": {"ref": ident("EastLoft")},
            "refs": [ident("Quay")],
            "anchors": [],
        }
        add("r5", "Move the Night School to East Loft", [item("move", venue)])
        for agent, alias, place in [("Reed", "r4", "LowerHall"), ("Moss", "r5", "EastLoft")]:
            base = s.state(branch, revisions[alias])
            room.propose(
                {
                    "branch": branch,
                    "baseRev": revisions[alias],
                    "key": "caption-" + agent,
                    "title": agent + "'s school sign",
                    "items": [
                        item(
                            "caption",
                            rec(
                                agent + "-sign",
                                "SceneElement",
                                agent + "'s venue caption",
                                base[ident(place)]["title"],
                                links=[place, "Venue"],
                                binds=ident(place),
                            ),
                            reads={ident("Venue"): base[ident("Venue")]["version"]},
                        )
                    ],
                },
                agent,
            )
        room.save("fixture", "tern", {"id": "tern", "revisions": revisions})
        return {"branch": branch, "revision": s.head(branch), "revisions": revisions}
