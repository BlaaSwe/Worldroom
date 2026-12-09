# Agent workflow parity

Worldroom's agent should be able to carry out the same **worldbuilding workflows**
as a person in the app. It should not need browser automation, owner cookies,
database access or access to the project directory. Tool availability and
permission to execute are separate: an agent can prepare a publishable edition
without being delegated the decision to release it.

## Using the parity branch

Start Worldroom from this checkout and run the MCP bridge from the **same**
version. A published Windows package does not pick up a source branch
automatically. In **AI connections → Create grant → Agent workflows**, opt in
to source intake, proposal inspection and audience preview as needed. For
comparison, select only the other branches the agent needs. Existing grants do
not gain new write, cross-branch, or audience-preview permissions.

| Capability | MCP tools |
|---|---|
| Browse a granted view | `world_capabilities`, `world_catalog`, `world_search`, `world_neighborhood`, `world_timeline` |
| Preserve sources | `source_import_preview`, `source_import`, `source_excerpt`, `source_coverage` |
| Prepare and inspect reviews | `changes_propose`, `review_list`, `review_read` |
| Compare and preview | `experiment_compare`, `audience_preview` |
| Check the current world without saving a report | `world_check` (author grant with proposal inspection, source and checks opt-in) |

For a source, start with the dry-run preview of the supplied text or bytes.
Use `context_build` to obtain the branch revision and receipt, then request the
original as a proposal. After the owner accepts the source, fetch fresh context
and propose selected interpretations from the exact same bytes. Retain the
source version and exact passage when citing it; do not pretend long-source
spans outside the record's anchorable text are anchored. Compare experiments
and preview audiences without adopting changes or publishing.

This is not yet a replacement for every owner workflow. The agent cannot create
or adopt branches through these tools, publish or export files, change grants,
or use the drawing editor end-to-end. Use the existing owner interface for
those steps. The table below describes the target, not shipped capabilities.

## Acceptance journey

Use a disposable world and a synthetic long-form reference. From a real MCP client:

1. Bring in the source without collapsing it into a summary. Verify the original
   wording is still recoverable, then link derived records to the relevant passages.
2. Find an institution and follow its connections to a rule, place, event and
   character. Check the same canon through a reader view before and after a reveal.
3. Try a change on an experiment without modifying main. Compare both versions
   and preview which prerequisites a selective adoption would bring with it.
4. Submit a review showing the evidence, change, unknowns, and what is deliberately
   left untouched. Accept only the intended change from the owner interface.
5. Produce a local audience-scoped output. Verify that hidden sources, history,
   private assets and spoilers do not appear in it.

The same journey should handle a real world with several existing documents, not
just a one-scene demo. Test that scope, read-only grants, limits, stale revisions
and revoked access still work at every step. Keep personal world content out of
the repository and its tests.

## Verify the implementation

From the Worldroom source directory:

    python -m pytest -q
    npm --prefix ui ci
    npm --prefix ui run check

With Playwright and its Chromium build available, also run
`python tests/browser_agent_workflows.py`. It starts a disposable project,
creates an opt-in grant through the actual browser form, and verifies that the
grant allows only the selected workflows. No private world or model accounts
are needed.

## Where more tools help

| Workflow | Useful agent capability |
|---|---|
| Source intake and Notebook | Preview intake, preserve and deduplicate original files, pin exact passages, draft a source-coverage report before proposing changes. |
| Explore the world | Scoped search, record links, chronology, map/scene records, exact evidence, and revision-pinned cursors. |
| Experiment | Create or work in a specifically delegated experiment, compare it to an authorized baseline, and preview dependencies with no change to main. |
| Review | Inspect proposal status, stale premises and evidence; surface conflicts and prepare a review without choosing on the author's behalf. |
| Check | Run the same consistency checks and scenario calculations as the app; report assumptions and unresolved questions, without silently changing canon. |
| Visual and production work | Inspect and edit map/scene objects, attach approved assets, preview audience-specific editions and render outputs without bypassing disclosure checks. |
| Administration | Keep grant changes, owner archives, destructive actions, outbound calls and release/publication behind explicit authorization. Never substitute an owner API proxy for scoped domain tools. |

Implement against the same validation, revision and disclosure rules the app uses.
Prefer task-oriented commands over one tool per button. Keep capabilities small
enough to audit and do not silently widen existing grants.
