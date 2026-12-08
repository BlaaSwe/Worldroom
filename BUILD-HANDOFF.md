# Build handoff

**Implementation handoff · Windows 0.1.1.** For work on the existing product, start with the [implementation map](worldroom/PLAN-AUDIT.md), [source and launcher instructions](worldroom/README.md) and [open release gates](worldroom/RELEASE-GATES.md). The WP1 assignment below records the original build sequence. W11 now uses the native revisioned drawing editor with a verified editable subset of owner Excalidraw interchange.

**Planning baseline · 7 December 2026 · no application has been built or tested for this package**

Read this file first when assigned to build the product. The [product plan](PRODUCT-PLAN.md) defines the requirements, interaction design and Tern Reach fixture. The [technical design](TECHNICAL-DESIGN.md) specifies the canonical records, protocol examples, merge rules and research evidence. The [implementation plan](IMPLEMENTATION-PLAN.md) gives the backlog, measurements and release gates. Preserve the distinction between creator requirements, proposed defaults and questions still open.

## What the creator must be able to do

Start a world from an uncertain paragraph, source passage, sketch, institutional practice or question. Save it before deciding what it means. Explore it with any supported AI, inspect interpretations and adopt only selected changes. Follow an adopted detail from its original evidence through the decision, prose, institutions, events, maps and assets it affects. Try a different world in a named experiment, then carry chosen changes back. An author-known secret, an unanswered mystery and incompatible in-world testimony must survive that entire journey with their meanings intact.

| Requirements from the creator | Implementation obligation |
|---|---|
| R01–R08 · creation, ontology, authority, time, provenance | Store original material independently of interpretations. Use stable IDs and versioned, extensible types. Separate authority, editorial status, confidence and viewpoint. Preserve who decided, evidence and consequences. |
| R09–R11 · visuals, alternatives and history | Version artwork, layout, spatial assertions and design decisions independently within the same branchable state. Compare from a common ancestor and surface dependencies when adopting a subset. |
| R12–R15 · external agents, app-run models and checking | Support both AI paths through the same domain API. Use capability probes, scoped context and inspectable changes. Label deterministic results, uncertain AI findings and exploratory model outputs distinctly. |
| R16–R20 · privacy, ownership, outputs, extensions and exchange | Enforce authorization and disclosure across retrieval, metadata, assets and exports. Recover every retained branch and revision, with restrictive disclosure policies intact. Derive book, campaign and game presentations from referenced world records. Preserve an upgrade path to collaboration. |

These are genre-independent requirements. A world may have overlapping cultures, technologies without known mechanisms, schematic locations, or no known timescale. A direct author edit can be one undoable gesture. The review queue serves interpreted or consequential changes.

## Decisions for the initial build

- **Architecture recommendation.** Ship a local project service with a loopback browser UI. The service owns the single SQLite writer and serves static UI assets. A separate, thin stdio executable lets an existing AI client call that service with a scoped grant. App-run inference starts in M2 through adapters inside the service. No background inference is needed to open or edit a world.
- **Storage recommendation.** Use one SQLite database in WAL mode for immutable object versions, revision parentage, first-parent deltas, branch refs, review decisions, source text and durable work receipts. Use separately staged, hash-addressed files for binary content. A committed manifest/reference ties each asset version to bytes. Search, backlinks, head projections and checkpoints can be rebuilt from authoritative records. A backup captures the database consistently and every reachable binary. Markdown and other presentation exports are projections.
- **Initial workload assumption.** One trusted device owner, a local disk, a desktop browser and one service process per opened project. Several tabs or agent sessions may propose concurrently. The writer serializes commits and tests the expected head inside its transaction. A remote server, multiwriter file sync, shared credentials or real-time text collaboration would change the deployment design. SQLite WAL files belong on the local filesystem.
- **Dependency recommendation.** Baseline Python 3.14.10, FastAPI 0.165.2, Uvicorn 0.55.0, Pydantic 2.14.4, Python MCP SDK 2.3.0 and TypeScript 5.9.3. Compile TypeScript with `tsc`, use the DOM and SVG for the initial notebook and schematic. Serve bundled assets locally. Use Python's `sqlite3` binding with SQLite 3.54.1 as the target engine. Python's release number does not identify its linked SQLite version. Record the observed engine, compile options and capability probes. See the [dependency evidence and SDK wire targets](TECHNICAL-DESIGN.md).
- **Resolution rule for the first build.** Verify compatible wheels/runtime and the actual SQLite engine on the selected platform. Lock exact versions and transitive hashes, record upstream licenses and notices, and preserve the lock with the build. If the standard Python distribution links another engine, run the storage gates against that version and record a justified pin change or choose a tested runtime distribution. Use SQL parameters and migrations in source control. Optional embeddings, a canvas SDK, hosted identity, a graph database and a sync service have no role in the first workflow.

### Suggested repository layout

Allocate these responsibilities as their workflow ships. The first work package needs only its implementation, migrations and fixtures.

```text
src/world/
  domain/           versioned record and command types, invariants, validation
  application/      use cases, grant checks, review, context, commit coordination
  storage/          SQLite repositories, revisions, projections, CAS, backup/import
  transport/        local HTTP, browser session and pairing, MCP stdio bridge
  integrations/     app-run model adapters and durable jobs (M2)
  projections/      audience-filtered outputs, map and timeline view models
  analysis/         explicit constraints, findings and scenario runs (M4)
ui/                 TypeScript, HTML, local styles, SVG and equivalent list views
migrations/         numbered SQLite migrations and format compatibility metadata
tests/
  fixtures/         Tern Reach inputs, relationships, decisions and audience cases
  domain/           invariants and permission matrix
  storage/          races, replay, recovery, upgrade and round trips
  workflows/        API + UI + bridge through normal entry points
  live/             operator-run external clients and inference endpoints
```

In this layout, CAS means content-addressed storage for asset bytes. The browser and bridge submit commands. Only the service writes the project. Domain types have no dependency on the web framework, editor, MCP SDK, inference provider or disk path. Code that builds a view starts with an authorized revision and audience. Give asset delivery the same gate as text retrieval. Use the same records for both notebook links and visual features.

## First assignment when implementation is authorized

**WP1 · Save a passage, interpret one statement, and recover the decision.** Build this vertical slice before designing the complete editor. It establishes the transaction boundary that subsequent AI, map and branch workflows depend on.

1. Establish the project-format marker, migration/backup policy, stable-ID generator, actor and project/branch/revision references. Create the local service skeleton and an initially empty owner project. Add a health/readiness probe that verifies the linked SQLite engine and required storage features.
2. Record the opening Tern Reach sequence through r3 using the canonical command envelope in the [technical design](TECHNICAL-DESIGN.md). Save Q1, O1/O2 and T2 verbatim. Explicitly accept the chosen fact at r1a. Then capture T3 verbatim, keep the analogy distinct from the fact and leave its interpretation open. Reject the global technology cap. Exercise the same handlers from a small notebook/review surface and a transport test.
3. Implement immutable versions, atomic compare-and-swap branch moves, idempotency receipts, authorized reads and stable source anchors for these records. Store the actor, base, resulting head and decision references. Keep private model reasoning out of the contract. Show the previous wording and reason when undo creates a corrective revision.
4. Demonstrate reopen, replay and consistent recovery. Inject failures immediately before commit and after commit/before response. Retry the same request key. Verify either the previous complete head or the next complete head, with one receipt for the successful request. Drop disposable projections, rebuild and compare the logical state.

**WP1 exit evidence.** An operator can start with an empty project and keep the original conversation, including the answer “2.”, then inspect exactly which option it selected and which records the author endorsed. The ambiguous analogy remains searchable with its original context. Ordinary accepted-world retrieval omits the rejected cap. Two writers racing the same expected head cannot both advance it. The losing writer gets an inspectable stale result, and replaying the winning operation cannot reapply it. Tests cover historical reads, permission checks, duplicate request keys with altered bodies, process restart and anchor retrieval. A screen recording or brief walkthrough plus the redacted automated results belongs in the milestone report. A passing WP1 is an intermediate storage/editor slice.

**Finish M1 through the user's entry points.** Add scoped pairing, a real user-configured Codex stdio session, provenance-backed proposals and a review that advances the world. Link Cairn Quay and the Night School in a keyboard-accessible schematic and list. Import the courier sketch as a revision-linked asset whose antennae remain a candidate detail. Exercise the secret-filtered reader, concurrent proposal and full recovery/export gates. Preserve immutable history after a correction. Record the client version, selected project/grant, negotiated protocol and sanitized trace of read → propose → review → reopen. A protocol transcript, a model stub or a manually populated proposal covers a narrower contract and cannot close the live gate.

## Tern Reach reference sequence

Use the identifiers as fixture aliases. Generate stable production-format IDs behind them. Each checkpoint is deterministic except for the content of live model suggestions. Live runs pass on captured evidence, scope, shape and user outcome, never on a verbatim generated sentence.

| Checkpoint | Expected outcome |
|---|---|
| **r1 → r2** | Q1 asks “What is settled?” O1 says “Ships are a rumour”, O2 says “Spaceships exist”, T2 says “2.” r1 saves the exchange. The author endorses F1 at r1a, then adds T3, “more like the start of steam power.” At r2 the author records I1 as an analogy. Q2 about the intended resemblance is open. |
| **r3** | P-cap's global steam limit is rejected in D-cap. Repetition adds no authority. The ordinary factual context contains F1, with I1 available in author context and the rejection available for an explicit decision-history task. |
| **r4** | The Orrery Guild alone may renew liftglass. Cairn Quay's Night School meets in Lower Hall. The Guild calls the Long Silence a deliberate shutdown and the Ferry Choir calls it a failed coil. The cause is undecided. The reserve coil beneath the quay is separately known to the author. A fictional collection and translation lead to a courier design with adopted ridged ears. The linked sketch adds unaccepted antennae. |
| **Open Kiln x1** | Fork r4. A licenses the Night School alongside the Guild. B establishes a renewal circle and depends on A. C pins the circle at Lower Hall and requires B and the old venue. D speculates about dissolving the Guild. Store these changes with the branch and its source revision. |
| **main r5** | Move the school to East Loft. Reed, based at r4, proposes a Lower Hall sign. Its read set identifies the changed venue. Moss, based at r5, proposes an East Loft caption. Both remain proposals. |
| **main r6** | Compare r4, r5 and x1. Selecting B shows A as a required addition. After the author selects both, adopt A+B atomically against r5. Preserve East Loft and both institutions. C and D stay in x1. Revalidate Moss against r6 before applying its proposal. The Cairn Quay service listing follows the accepted permission. Player export at reveal 1 filters secrets, evidence, markers and unrevealed testimony. Owner restore retains both branches and the original rejected cap. |

## Delivery order and release discipline

| Milestone | Build only after | Demonstrable exit |
|---|---|---|
| **M1 · Capture to reviewed world** | WP1 establishes identity, source anchoring and commit/recovery behavior. | Real Codex stdio exploration, author-selected decisions, connected schematic, imported sketch, scoped context, stale guard, verified owner archive. Manual notebook creation remains usable with AI disconnected. |
| **M2 · Research with a chosen model** | Service grants, authority model, assets and context receipts from M1. | Real local inference with network denied, separately credentialed cloud API, second external client using Claude Code, endpoint switching over the same world, cancellation and bounded egress. Research preserves collection, translation and transformation. |
| **M3 · Experiment across media** | Whole-world record coverage, branch heads and M2 design/source provenance. | Open Kiln three-way comparison and A+B adoption. Verify conflicting spatial preconditions, schema changes, safe visual edits, audience exports and round trips. Exercise historical defaults with pre-migration records. |
| **M4 · Check a world system** | Explicit predicates, intervals, rule versions, scopes and dependency resolution. | Check only stated constraints. Report coverage and unknown inputs. Run a conditional liftglass scenario with its revision, mechanism, assumptions and outputs. A finding or run produces a proposal for a separate author decision. |
| **M5 · Publish and extend** | Tested disclosure filtering and versioned public formats. | Export a story/campaign/game adaptation without leaking owner history. Demonstrate a versioned extension through the same contracts. Revisit team service or sync only when observed workflows justify the additional authority and reconciliation design. |

Use the [implementation plan](IMPLEMENTATION-PLAN.md) for precise acceptance cases, workload, latency budgets and dependency ordering. For every release, run regression tests on the previous project format. Compare logical records and asset digests on round trip, including archived alternatives. Test restore to a fresh directory, a bad archive and a missing blob. Run authorization tests against APIs, connector responses, exports, search, metadata and asset bytes. Every audience-visible graph edge requires two visible endpoints and independently permitted edge content.

Separate automated contract results, hands-on UX checks and live external-client/provider results. Report each as passed, failed or unverified with the version and environment. Unavailable credentials, a missing local model or a failed platform package gate remain visible on the release report. An external agent can read files outside this service if the operator gives it filesystem access. Player-restricted testing requires OS isolation or a sanitized projection and should include a search for hidden names, IDs, captions and assets.

## Discovery, progress and remaining choices

For each completed slice report the following fields in the implementation chat or project tracker.

```text
Workflow and requirement IDs
Base project format, commit, OS/runtime, client/model/protocol
User-visible result and evidence location
Automated / hands-on / live results, with failures or unverified cases
Observed behavior that differs from the plan
Next dependency or decision and its impact
```

When a dependency, schema assumption or client behaves differently, record the reproducer, version, expected and observed behavior, affected requirement, candidate remedies and migration implications. Prefer a local, reversible substitution that preserves the public contracts. Update the design, backlog, fixture expectation and decision entry together when the choice changes. Seek creator direction for a change that redefines authority, breaks portable history, makes cloud use mandatory, alters disclosure, or commits the product to a materially different distribution or collaboration model.

The recommended sequence assumes a solo-first launch. Launch platforms, distribution/license and commercial terms, priority of live collaboration and first production audience remain open. Provider support beyond the initial tested clients, precise custom calendar libraries, image generation, advanced drawing, executable extensions and realtime sync are later work. Retain revision provenance and permission boundaries even in the smallest delivery.
