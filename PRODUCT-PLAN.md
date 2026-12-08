# A world a creator and an AI can work on together

**Product plan · 7 December 2026 · planning baseline for implementation**

**Implementation record · Windows 0.1.1.** The five workflows are present in the local workroom. The drawing surface uses a revisioned native editor with owner Excalidraw v2 interchange. This preserves project bindings and local disclosure controls. The five-creator evaluation remains open. See the [product requirement crosswalk and release evidence](worldroom/PLAN-AUDIT.md).

Read this first for intent, scope and the worked example. Continue to the [technical design](TECHNICAL-DESIGN.md) for executable contracts, the [implementation plan](IMPLEMENTATION-PLAN.md) for release gates, and the [build handoff](BUILD-HANDOFF.md) to start development.

## Product and audience

A creator can start with one line, a sketch, a source or a question. They can ask their chosen AI to follow an idea through the world, see what the answer rests on, try it in a named alternative and keep exactly what they decide. The same place can appear in a passage, a route, an institution's history and a painting. Opening it from any of those surfaces should explain the connection and take the creator back to its evidence.

The primary user is a solo worldbuilder returning to a setting over months or years. A novelist needs to distinguish an author's secret from what a character has learned. A game master needs a player-safe map and room for conflicting testimony. A game team needs stable identifiers and an adaptation layer for mechanics. A collaborator can contribute within an assigned scope. None of these journeys begins with a required character, plot, campaign system or manuscript.

**Creator requirements** are the R identifiers below. **Recommendations** are the workflow, architecture and sequence chosen here. **Planning assumptions** are a single trusted device owner, a desktop-sized browser for creation, local disk, intermittent network and optional paid AI. The distribution license, pricing, launch platform matrix, remote collaboration priority and intended audiences for publication remain creator decisions. The example world and all numerical targets are design fixtures or proposed gates.

## Capability map and priorities

P0 is the first usable workflow. P1 builds the complete individual creator workbench. P2 extends its reach to adaptations, teams and integrations. A row can have an initial slice and a later depth. Each row says how a feature reads or changes the shared world. Milestone identifiers refer to the [delivery backlog](IMPLEMENTATION-PLAN.md).

| ID · brief | Creator capability | Connection to the world model | Priority and delivery |
|---|---|---|---|
| R01 · 1 | Start or resume from conversation, prose, question, note, source, image or sketch | Save original blocks or bytes immediately, optionally link an existing ID. Suggestions are separate records. | P0 text, paste, image import M1 · P1 richer imports and drawing M2–M3 |
| R02 · 1,3 | Choose interpretations independently, retain uncertainty and prior decisions | Passage acceptance, claim decisions and author intent each have their own scope and history. Repetition adds no authority. | P0 M1 |
| R03 · 2 | Name things, add aliases, overlapping custom types and typed relations | Stable IDs, versioned predicates and scoped assertions drive links and forms. Species, physiology, culture, nationality, religion, work and affiliation can vary independently. | P0 generic types M1 · P1 schema editing M3 |
| R04 · 2,8 | Describe a process before quantifying it | Link inputs, actors, maintenance, outputs, dependencies and optional units or rules. Constraints execute only where declared. | P0 prose and links M1 · P1 systems M4 |
| R05 · 3 | Distinguish reality, author analogy, intentions, attributed belief, speculation, secret and open mystery | Assertions carry modality, holder, continuity and editorial status. Questions can have an undecided or restricted answer. | P0 M1 · P1 richer lenses M3 |
| R06 · 3,5 | Track change, testimony and reveals over time | Events and validity intervals reference calendars or partial order. Revision history and reveal tracks use separate orders. | P0 persist scopes M1 · P1 timeline M3 |
| R07 · 4 | Inspect research, passages, choices and transformations | Anchor to immutable source versions and record translation, collection, extraction, borrowing, change, combination and invention. | P0 anchors and option answers M1 · P1 research desk M2 |
| R08 · 4 | Understand agent edits, correct, undo and recover rejected options | Follow context manifests, calls, receipts, decisions and downstream links. Revert via a new revision. | P0 M1 · P1 cross-branch review M3 |
| R09 · 5 | Navigate and edit visual geography, networks and diagrams | Bind semantic features to places, routes, frames and events. Keep schematic positions and artwork separate. | P0 connected schematic M1 · P1 nested maps/sketches M3 |
| R10 · 5 | Compare visual concepts and adopt selected traits | Assets pin specifications, inputs and world revision. Candidate traits and stale-input notices link to the asset. | P0 imported image plus candidate M1 · P1 compare, drawing, generation M2–M3 |
| R11 · 6 | Branch the whole world, compare, restore and partially merge | One revision spans documents, claims, schemas, rules, features and assets. Selection closes over hard dependencies with review. | P0 storage and restore M1 · P1 experiment UI and merge M3 |
| R12 · 7 | Bring an existing agent | A scoped MCP bridge exposes revision-pinned reads, context and proposals through domain commands. | P0 one real client M1 · P1 second client M2 |
| R13 · 7 | Choose a provider or local model per task | App-run adapters negotiate capabilities. Context, review and world identities survive model changes. | P1 M2 |
| R14 · 4,7 | Delegate with progress, budgets and controlled autonomy | Jobs pin inputs, grants and limits. Human review, sandbox branches and bounded policy receipts use the same commands as the editor. | P0 read/propose and review M1 · P1 managed jobs M2, experiment grants M3 |
| R15 · 8 | Check declarations or investigate a surprising consequence | Deterministic reports, evidence-backed AI findings and scenario runs have independent types, assumptions and coverage. | P0 structural checks M1 · P1 M4 |
| R16 · 3,7,9 | Read, search, delegate and publish through a permitted viewpoint | Current access and disclosure filter projections, attachments, links, citations, snippets, counts, logs and outbound context. | P0 trust boundary M1 · P1 output views M3, P2 M5 |
| R17 · 9 | Own the project and recover work | Verified archives capture the revision graph and referenced bytes. Human-readable exports can be viewed without the app. | P0 backup and round trip M1 · P1 interoperability M2–M3 |
| R18 · 9 | Prepare book, campaign or game outputs | Adaptation records reference pinned world IDs and overrides. Each publication uses its audience, revision and reveal cutoff. | P1 safe dossier M3 · P2 M5 |
| R19 · 9 | Add schemas, views, checks and adapters | Namespaced, versioned descriptors use the same read and command contracts. Third-party code has a separate trust boundary. | P1 data extensions M3–M4 · P2 executable extensions M5 |
| R20 · 6,9 | Work concurrently and exchange changes | Local sessions use optimistic concurrency. Team service and sync add identity and exchange around the same history. | P0 stale detection M1 · P1 manual exchange M3 · P2 team decision M5 |

## The workspace in use

Open a world to the last working surface. At first launch the creator can write, drop material, or sketch from a blank sheet. A working title is enough. An explicit **Save to notebook** commits the passage or selected conversation turns. Autosave protects unfinished typing and shows “Draft saved on this device.” Selecting a passage opens **Explore**, **Link** or **Make a statement**. The first requires no schema choice. A creator writing for an hour need never open the inspector.

| Surface | Primary interaction | What the creator can inspect or decide |
|---|---|---|
| Notebook and conversation | Write in blocks, quote a source, answer an option, keep a paragraph | Resolve “2.” back to question and options. See proposed interpretations under the passage, with batch accept, individual edit, reject and leave open. |
| World index and inspector | Search names, aliases, passages or connections. Open a place from a drawing. | One readable entity page groups descriptions, attributed claims, events, assets and references. Select any statement for its speaker, scope, decision and evidence. |
| Atlas, sketchbook and timeline | Pan from overview to nested frame, compare two images or open an event | Toggle schematic, art and validity layers. Dragging a label changes layout. Moving a settlement between regions previews the geographic relationship and affected records. |
| Research desk | Clip a passage, attach a scan or translation, compare two sources | Preserve bibliographic context, rights and selectors. Link a transformation to its source and state what the author changed. |
| Systems and experiments | Start from “What if the school could renew liftglass?” | Fork a named experiment, see its starting point, vary availability, run a check or model and compare effects. Return to the main world in one action. |
| Review and history | Review one consequential decision or a related group | A diff pairs old and new meaning with evidence, dependencies and affected views. Show “already decided” and “based on an earlier revision.” Undo opens the resulting corrective diff. |
| Publish and connections | Select an audience or connect an AI | Preview the exact publication or permitted context. Display endpoint, allowed operations, cost limits, branch and disclosure scope before starting a delegated task. |

Keep world, branch and viewpoint visible in the workspace header. Show unobtrusive text badges where meaning differs (“Guild testimony”, “Author analogy”, “Proposed”, “Source changed”). Preserve a keyboard-accessible list or table equivalent for maps, graphs and timelines. A graph starts at the selected item with a bounded neighborhood. Offer a specific next action when there is no evidence, a source moved, a job was cancelled or the selected model lacks a capability.

**Review costs should match consequences.** Typing, linking known items and moving a layout label are direct, undoable creator edits. Accepting a batch of extracted facts is an explicit decision about the displayed items. Writers can delegate bounded classes of changes and review a receipt afterwards. Changing disclosure, resolving competing authoritative claims, or importing an experiment into the working continuity gets a focused preview. Speculation stays available in its branch or notebook without continually interrupting the creator.

## Tern Reach · the shared hypothetical fixture

The identifiers below are readable aliases for persistent IDs. All sources, institutions and events in this example are invented test data. The workroom has no plot. Its first question is whether spaceships exist.

| Revision or action | Data captured or changed | What the creator sees |
|---|---|---|
| **r1 · Capture** | Save Q1 “What is settled?”, options O1 “Ships are a rumour” and O2 “Spaceships exist”, and response T2 “2.” linked to O2. Preserve question order, original turns and wording. | The notebook shows the exchange intact. Keeping it has made no world assertion. |
| **r2 · Interpret** | First the author accepts F1, spaceships exist in the Reach continuity, citing Q1/O2/T2 (intermediate commit r1a). The author then adds T3, “more like the start of steam power.” Save the turn and record I1 as an author analogy citing T3 at r2. Q2 asks whether it concerns access, adoption, aesthetics or something else. | A reader of the world index sees spaceships. The author sees an open question beside the analogy. Both survive a model switch. |
| **r3 · Decide** | Reject proposal P-cap, “All technology is capped at steam power.” Decision D-cap cites T3 and lack of an endorsed interpretation. | Future brainstorming gets F1 and I1 in separate sections. A duplicate cap suggestion is linked to D-cap and suppressed from ordinary review. The author can reopen it. |
| **r4 · Connect** | Author adds Cairn Quay, its Lower Hall and East Loft, the Night School, Orrery Guild, Ferry Choir and the Long Silence. Only the Guild is licensed to renew liftglass. A direct author note N4 records the school's venue as Lower Hall. The Guild calls the Silence a deliberate shutdown. The Choir calls it a failed coil. Its cause is an open mystery. A separate author-only fact locates a reserve coil beneath the quay. | On the schematic, a venue link opens the school. On the timeline, incompatible testimony shares one event. The author can view the reserve coil. A player sees permitted testimony through their reveal point. |
| **r4 · Research and art** | A synthetic source collection includes a translated passage about a bell-eared courier. An extraction cites the translation. A transformed courier design adopts ridged ears and credits that change. A sketch linked to the design adds antennae incidentally. | “Ridged ears” opens its design decision and two source versions. Antennae appear under observed sketch details. Keeping the sketch creates no anatomical fact. |
| **x1 · Explore** | Fork **Open Kiln** at r4. Try A, license the Night School as well as the Guild. B, establish a school renewal circle requiring A. C, pin the circle at Lower Hall, requiring B and the old venue. D, record dissolution of the Guild as an optional hypothesis. | A service overlay for Cairn Quay gains a school circle. The proposal about the Guild stays inspectable. Running an example capacity model yields a conditional result. |
| **r5 · Concurrent work** | In main the author moves the school's venue to East Loft. Agent Reed began at r4 and proposes a Lower Hall sign. Agent Moss begins at r5 and proposes an East Loft caption. Both submissions keep their original read sets. | Reed's proposal is stale and identifies the moved venue. Moss's is current when submitted. Both are reviewable. Neither agent can move the main head with its proposal grant. |
| **r6 · Review and adopt** | Compare r4, r5 and x1. The creator selects B. The review explains that the circle needs A. The creator adds A, leaves C and D behind, and commits A+B against r5. | The Guild and School can renew liftglass. Cairn Quay gains a derived service entry. The current school venue remains East Loft. The old pin stays in the experiment. No Guild dissolution enters main. Moss's caption now needs a fresh review against r6. |
| **r6 · Share** | Export a player dossier at reveal 1, and separately make a full owner archive. Reopen the archive in a new project directory. | The dossier can show the Guild account and public settlement with no hidden markers. The archive restores both branches, original turns, rejected cap, sketch, decisions and secret under owner access. |

The model behind a visual deserves a decision of its own. At r6 a derived service listing can follow the school's new permission automatically. A hand-drawn Lower Hall sign still has its original source and can be marked for review. A drawing can stay valuable as historical art even after its specification changes.

## Journeys through the full product

1. **Find a foothold.** Write half a paragraph or draw two connected places. Preserve it. Ask for three readings or questions. Adopt one fact and return to writing with the rest open.
2. **Transform research.** Capture collection and translation separately. Highlight the borrowed trait, combine it with an invented one, pin the accepted design and compare sketches. Inspect source and rights when publishing.
3. **Follow a system.** Open a resource's maintenance process. Ask who can perform it, inspect which institutions depend on it, and try a new permission in an experiment. Distinguish a changed permission from a predicted social consequence.
4. **Investigate testimony.** Place statements by two groups next to one event, with separate sources, validity and reveal order. Keep the underlying cause unresolved or add a restricted answer when the author decides.
5. **Return to an old project.** Reopen the last branch, see decisions since a bookmark, identify stale assets and recover an earlier description. Follow a correction into dependent prose without rewriting quoted history.
6. **Hand off a view.** Preview the player's map, the book's reveal track or the game's mechanics override. Export the selected revision. A recipient can use the output without access to the owner's full archive.

## Delivery boundaries and decisions

**M1** ends when a creator takes rough input through a real external agent, reviews selected suggestions, sees a connected visual and reopens the reviewed work. **M2** adds app-run AI with local and provider endpoints, research and model switching. **M3** makes whole-world experiments, semantic merge, custom schemas and visual editing usable together. **M4** deepens rules, checks and scenario models. **M5** adds production outputs and gates investment in team services. Each milestone delivers a usable workflow and retains prior project data.

Start with one device and owner-controlled backups. Exchange archives or selected changes before investing in live cursors and multiplayer editing. Evidence that several creators must concurrently edit the same document while offline would change the storage and synchronization investigation. Commercial terms can wait while the core uses permissive components and export contracts. The already specified world semantics and creator control apply across all delivery options.
