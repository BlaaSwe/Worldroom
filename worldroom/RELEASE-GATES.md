# Worldroom release gates

**Candidate 0.1.1 · Windows x64 · 7 December 2026.** The five workflows are present. Engineering runs established the local revision, agent, publication and recovery paths listed below. Independent creator comprehension, independently labelled retrieval, the exact reference laptop and separately credentialed model paths still require sign-off. Tern Reach is a hypothetical world. All repository observations concern disposable projects. [Plan-to-release audit](PLAN-AUDIT.md) · [Verification overview](VERIFICATION.md)

## Sign-off ledger

| Input from the release owner | What closes it |
|---|---|
| An authenticated native Claude Code installation on the test machine, plus approval for one Tern Reach session | Select the native session ceiling, proposed **US$0.25**. The test must read authorized context, submit a proposal and recover the author's reviewed result. Credentials stay in the client. |
| One separately billed provider, an enabled model ID and its locally configured API key | Choose OpenAI Responses or Anthropic Messages. Authorize one text/model-switch request and one cancellation request. Each has a maximum of **16,000 input bytes, 512 output tokens and zero automatic retries**. A metadata probe precedes inference. Two requests together cap the text units at 32,000 input bytes and 1,024 output tokens. A hard currency ceiling on the vendor API requires independently enforceable billing controls. Under a strict dollar-only condition the supplied runner stops at preflight. |
| Five intended creators and 30 independently prelabelled Tern Reach questions | Supply access to consenting participants or return the anonymized observations and labels using the formats below. Include a world-first creator and a GM. The same cohort can contribute both. Record concrete collaboration and accessibility observations during those sessions. |
| A physical four-core Windows x64 laptop with 16 GB RAM and a local SSD, if the release is to claim the reference configuration | Supply a test machine or a run of the supplied harness. Alternatively, sign off the narrower published claim for the constrained Windows process and its host filesystem cache. |

Configure the provider credential locally in **AI connections → Provider credentials**, or in the service environment as `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`. Supply the provider name and exact streaming text model ID to the verifier. Keep the key and Claude sign-in tokens on the test machine.

These are the sign-off inputs for the individual-creator Windows release. Additionally advertising a specific paid vision, tool, embedding or image-generation model requires the matching account permission and a separate unit approval. Broader OS, screen-reader or hosted-team claims require the corresponding environments and participants. Public distribution under a chosen commercial license is a separate owner decision. [Per-provider commands and allowances](verification/INTEGRATIONS.md)

| Gate | Recorded evidence | Decision still required |
|---|---|---|
| M1, rough input to a reviewed world | Codex 0.174.0-alpha.17 performed an authenticated stdio read and proposed changes. The owner selected meanings and verified them after reopening. The original “2.” retains its question and option even after later edits. Keyboard navigation reached an immutable source from a map and returned focus. Service-kill tests preserved accepted history and autosaved drafts. [Native Codex receipt](verification/native-codex-current.json) · [Keyboard route](verification/browser.json) · [Fault drills](verification/blob-backup-crash.json) | Five-person M1 study, independently labelled retrieval and an exact-hardware performance run. |
| M2, research to model-assisted options | A real HTTPS research fetch saved original bytes. Two identified Ollama models ran under network isolation on the same permitted packet. Separate receipts cover streaming cancellation, embeddings and Moondream vision. The vision model described a synthetic blue square and invented a white border, illustrating why visual traits need review. Claude Code connected to the bridge. [Research fetch](verification/research-fetch.json) · [Integration matrix and commands](verification/INTEGRATIONS.md) · [Visual observation to private proposal](verification/offline-visual-trait-current.json) | Native authenticated Claude inference and one authorized app-managed, separately billed provider-to-local switch. Close hosted tool, vision, embedding or image claims individually for the provider/model offered. Record actual remote cancellation acknowledgment when the endpoint exposes it. |
| M3, whole-world experiment to scoped publication | Open Kiln retained C and D while A+B advanced main. Browser tests exercised archive restore, migration, reveal tracks and publication. Storage checks cover nontrivial merge bases, changed prerequisites, repeated bundle import, additional withdrawals and metadata-safe references. [Browser workflow](verification/browser.json) · [Storage evidence](verification/STORAGE.md) | Five-person M3 study, independently labelled retrieval, reference hardware and broader independent accessibility testing. |
| M4, declared mechanism to conditional findings | Deterministic runs at the two fixture revisions produced two and four batches per shift under recorded assumptions. Missing inputs remained unknown. Two local models and a real external Codex run investigated consequences with different output quality. Human acceptance is a separate operation. [Finding traces](verification/codex-investigation.json) · [Scenario and exception cases](tests/test_production.py) | Review proposed findings for creative usefulness with actual creators. Displayed citations and arithmetic establish specific observable behavior. Trustworthiness of arbitrary model predictions has no universal release score. |
| M5, production outputs and extension boundary | Tests opened audience ZIPs independently, compared pinned editions, applied withdrawals and ran the sample read-only extension in a restricted local Docker container. W16 defers shared hosting and live coediting. [Production tests](tests/test_production.py) · [Sample extension](examples/service-list/view.py) | W16 field observations remain uncollected. A hosted team pilot must demonstrate authenticated multiuser conflicts, withdrawal, interrupted transfer and recovery before entering the supported matrix. |
 
### Engineering thresholds and remaining limits

| Measured condition | Threshold | Receipt |
|---|---:|---|
| Acknowledged edit through authenticated HTTP, M3 high-degree fixture | p95 ≤250 ms | 33.51 ms from 100 real write requests. [HTTP results](verification/release-http.json) |
| Exact title search with permitted records | p95 ≤300 ms | Author 159.98 ms, player 44.27 ms. The two-hop fixture contains 1,200 incident relationships including 240 author-only ones. A separate exact author-alias test measured 10.43 ms. [Hub results](verification/release-http.json) · [Alias test](verification/http-M3-limited.json) |
| Two-hop view with a maximum of 100 nodes and links | p95 ≤400 ms | Author 23.77 ms, player 13.96 ms. The earlier player result was 1,398.54 ms. The current reader builds its index only from the authorized material. [Before](verification/release-http-baseline.json) · [After](verification/release-http.json) · [Policy and eviction tests](tests/test_audience_navigation.py) |
| 30-item context / historical 100-record inspection / 500-edit comparison | p95 ≤1 s / ≤1 s / ≤2 s | Owner and player contexts measured 260.56 and 360.26 ms respectively. Historical inspection measured 67.27 ms and comparison 616.06 ms. [Player context](verification/release-http.json) · [Owner context and history](verification/http-M3-limited.json) · [Semantic comparison](verification/edit-M3-limited.json) |
| Five fresh launches on warm OS cache | Each usable author notebook ≤3 s | At most 1.63 s with fresh Chromium, 1.67 s with an existing browser. First materialization and search of a player view on the large fixture took 12.95 s. Repeated reads reuse that scope's index. [Starts](verification/recovery-M3-limited.json) · [Cold player view](verification/release-http.json) |
| Owner archive, restore and recovery | Complete reachable history; zero missing bytes, dangling accepted references or duplicate acknowledged writes in the drills | The 2 GiB asset set exported in 10.44 s and imported in 79.57 s. The independent verifier matched the logical digest and all 256 blob hashes. Portable restore of the separately retained previous release preserves every nonmanifest member byte-for-byte. Kill tests bracketed asset and database publication. [Archive verification](verification/restore-M3-limited.json) · [Previous-release and safety cases](tests/test_storage_integrity.py) · [Commit/restore drill](verification/service-recovery-M3.json) |
| Observable local start/cancel feedback | ≤1 s per observed sample | Five archive trials reached running in ≤8.99 ms and cancelled in ≤52.48 ms. Two actual Ollama text starts returned within 22.37 ms. In one real streamed cancellation, the local state change was observable in 117.734 ms. The remote runtime's final accounting remained unknown. [Archive samples](verification/release-http.json) · [Model starts](verification/offline-text-current.json) · [Model cancellation](verification/offline-cancel-current.json) |
| Retrieval relevance | ≥27/30 questions include **every** required record in the first ten; every exact lookup and cited quoted span must resolve; zero forbidden output | The repository-labelled set scored 30/30, with 29 distinct scoped ID lookups and two distinct pinned quotation spans. Independent prelabels remain outstanding. [Engineering scorer result](verification/creator-scorer-engineering.json) |

Resource-limited measurements used Windows 11, Ryzen 7 7840U, local NVMe, four physical cores/eight hardware threads and an aggregate application commit cap of 16,000,000,000 bytes. Windows could still use the host's available 28.7 GiB for its filesystem cache. The M3 fixture starts with 20,000 entities, 100,000 claims, 50,000 blocks, 10,000 initial revisions, 20 total branches and 2 GiB of reproducible asset bytes. The hub run adds one settlement and 1,200 relationships to a disposable copy. History depth and density vary by branch. Cold performance for arbitrary user-generated schemas and long-lived production projects remains unmeasured. Repeat the workload on a physical four-core, 16 GB laptop with a local SSD. Windows x64 is the packaged platform. Arbitrary power loss, other filesystems and assistive-technology combinations remain outside the observed sample. [Limits and reproduction commands](verification/STORAGE.md) · [Hub environment](verification/release-http-environment.json)

To reproduce the additional HTTP gate, first build a disposable M3 fixture using the storage instructions, then invoke its harness from the source directory. The harness makes a verified copy, adds the 1,200 relationships, times real loopback requests and discards the copy at the end.

```powershell
python tests/bench_windows_limits.py environment.json tests/bench_release_http.py ./disposable-m3-project results.json
```

## Independent creator study

**Facilitator preparation.** Recruit five intended creators using anonymous codes. Include at least one worldbuilder who starts without a story and at least one GM who handles hidden information. Record their relevant experience and normal workflow. Use the same candidate, browser, device setup and task cards for all five. Keep creator data local. Log candidate version, portable ZIP hash, OS/browser, cohort date and task order alongside the observation CSV. Store participant names and contact details outside the evidence bundle.

Prepare three disposable projects per participant. Start the writing task in a blank world. Have a separate Tern Reach copy ready for the map-to-source task, with the original options and venue visible. Use a fresh copy of the bundled Tern Reach example for the experiment task. Its main branch starts at r5 and its Open Kiln branch at x1. Restore the supplied archive with the CLI documented in the README. Verify the cleaned starting state before every session. Keep expected outcomes, alias lists, scoring thresholds and prior participants' observations out of the participant's materials. Use the same proposed interpretations for the writing task if they are staged in advance; record that setup. The product's separately recorded live Codex run supplies the integration evidence. [Example project](examples/tern-reach.owner.zip) · [Restore instructions](README.md)

### Participant cards

Read the cards verbatim. Keep the clock running through navigation and participant questions. Exclude a facilitator-controlled switch between prepared projects and log the excluded time. The participant can think aloud or stay silent. Answer help requests with “What would you try next?” Record any substantive hint as assistance even if it solves the task. Record technical interruption, elapsed time, ordinary confusion and any intervention in the session notes.

**Card 1 · A world without a story.** “Your collaborator asked what is settled. The options were ‘Ships are a rumour’ and ‘Spaceships exist.’ You answered ‘2.’ You later added, ‘more like the start of steam power.’ Keep the original exchange and decide what you want to establish about spaceships. Leave room to work out what the comparison means. Show me what another session would know for sure and what it would still have to ask.”

**Card 2 · Trace a decision.** “In the supplied world, begin at a map label. Find the original wording behind a world detail connected to that place. Show me the wording and how you know it was the source.” Accept any working map → linked detail → immutable passage route. On the fixture the Tern Reach label can lead to the spaceship assertion and its second option. Time cards 1 and 2 together.

**Card 3 · Keep part of an alternative.** “The Night School should be allowed to renew liftglass and operate a renewal circle. Keep the current venue of the school and the Guild as it is. Someone has explored several related changes. Bring only your intended changes into the main world. Tell me what you left in the alternative and what you expected to happen when you chose the circle.”

**Card 4 · Prepare the player handout.** “Two groups remember the Long Silence differently. Tell me what each group says, and whether the author has decided the cause. Give me the player handout for the first reveal. Show me what a player can actually read in the exported file.”

### Facilitator scoring

After each task, ask “What became established?”, “What stayed uncertain?” or “What can the player learn?” Record the participant's own answer before explaining the oracle. Note the time for each task. Do not repair a partial merge or edit the exported file. Confirm observed outcomes against the saved main head, alternative and downloaded player file. The facilitator can inspect those artifacts after stopping the clock.

| Template field | Enter yes when |
|---|---|
| world_first / gm | The participant reports the corresponding actual workflow. Validate both columns for every participant. |
| m1_unaided / m3_unaided | The participant completed the corresponding tasks without a substantive facilitator hint or intervention. |
| analogy_preserved | Original wording survives, spaceships exist, the analogy stays ambiguous and no world-wide technology cap became accepted. |
| acceptance_understood | The participant can distinguish saving prose from adopting a formal claim and identifies their own acceptance decision. |
| map_to_source | Starting from a map label, the participant reaches a linked claim and identifies its original passage or exact option. |
| adopted_A_B / kept_venue | The main world includes the added school license **and** circle; Open Kiln still offers the sign and dissolution hypothesis. Main still places the school at East Loft and keeps the Guild operating. |
| both_holders | The participant attributes deliberate shutdown to the Orrery Guild, failed coil to the Ferry Choir, and states that the actual cause remains undecided. |
| player_packet | The participant opens their exported reveal-1 player handout. The Guild testimony appears; the player cannot read the later Choir testimony, the reserve coil, hidden markers or private notes. Verify the actual audience and reveal used. |
| misunderstanding | Enter “none observed” or a specific critical belief about acceptance or leakage, with a pointer to the session note. Log routine navigation friction in the session notes. |
| collaboration_observation | Summarize an actual recent example with task, shift/overlap, exchange attempt, outcome and impact, or “none observed.” Keep hypothetical feature requests labelled as such. |

Use the [blank CSV](examples/creator-results-template.csv). Enter observed seconds as a number. M1 passes per participant with unaided completion, all three M1 outcomes and at most 600 seconds. M3 passes with unaided completion and all four M3 outcomes. M3 has no elapsed-time cutoff under this plan. Both milestones require at least four of five individual passes, counted separately, plus the required cohort representation. Investigate any critical misunderstanding before clearing the combined gate. Keep the original observations and decision on record. A correction calls for another candidate-labelled evaluation.

```powershell
python tools/creator_gates.py study creator-results.csv
```

The scorer returns status 0 for a pass, 1 for an evaluated threshold miss and 2 for invalid input. The supplied template is intentionally blank. The regression suite checks exact time and cohort boundaries, partial failures, invalid role fields and qualitative review holds using synthetic rows. Those tests contribute zero human observations. [Scorer tests](tests/test_creator_gates.py)

## Independent evidence labels

Use a consenting creator/librarian familiar with the hypothetical world. Give them the branch-scoped catalog in author space for labelling. Ask for 30 distinct natural tasks and the smallest complete set of necessary evidence records for each. Include scoped beliefs, direct evidence, known secrets, open questions, a selected option, a historical source with a quoted span, an alternative, partial adoption and a player reveal. Write and timestamp the labels before showing any search results. Record rejected labels and revisions with reasons. Hold back the developer query suite and example sentences while gathering independent questions.

Each row in the JSON file is a task. `expected` contains fixture aliases in the named branch/revision. Optional `forbidden` identifies records whose appearance would violate that task or disclosure policy. Available scope fields are `branch`, `revision` (fixture label such as r4 or a revision ID), `view`, `reveal`, `revealTrack` and `history`. Rank the normal packet without a forced focus ID, verify direct IDs and immutable source quotes separately, and inspect forbidden IDs. Label at least one expected assertion with an anchored quotation so the citation gate can be exercised. Keep changes to questions separate from changes to the candidate.

The following examples illustrate the file format for facilitators. Keep them out of the independent question set.

```json
[
  {"task":"Which exact source backs the claim about spaceships?","branch":"main","view":"author","expected":["F1","O2"]},
  {"task":"Whose account of the Silence may a player hear at the first reveal?","view":"player","reveal":1,"expected":["BG"],"forbidden":["BC","S-coil"]},
  {"task":"What did the school venue record say before the move?","revision":"r4","expected":["Venue","N4"]}
]
```

```powershell
python tools/creator_gates.py catalog > fixture-catalog.json
python tools/creator_gates.py retrieval independent-labels.json > retrieval-result.json
```

Require at least 27 complete hits from 30, correct exact-ID and cited-span lookups, and zero forbidden or out-of-scope returned records. Record which expected item was missing from each failed task, the applied scope and a minimal reproduce case. Any disclosure failure blocks this gate regardless of mean rank. Two controlled tests check the 27/30 boundary and intentional leakage; a separate run exercised actual retrieval against the repository-labelled fixture. [Scorer regressions](tests/test_creator_gates.py) · [Actual engineering result](verification/creator-scorer-engineering.json)

## Collaboration decision W16

**Current decision.** Support one local owner with concurrent tabs and scoped agents, plus reviewed change bundles between copies of the same world. Keep hosted teams, multiwriter file synchronization and concurrent document keystrokes deferred. Engineering has tested duplicate imports, divergent heads, contested updates, archived alternatives and new withdrawals in repeat exchanges. These receipts describe technical behavior. They contain no measurements of how often real creators are blocked. [Exchange tests](tests/test_storage_integrity.py) · [Concurrent and divergent histories](tests/test_storage.py)

After Card 4, ask “Tell me about the last time you and another person needed to edit the same world. Who needed which change, at what time, and what did you do?” Follow with “What happened when you exchanged your revisions?” and “What did the delay or conflict cost you?” Capture actual events per participant, distinguish simultaneous paragraph editing from reviewing alternatives, and record a concrete counterexample when sequential exchange solved the problem. Keep observations and demand estimates separate. The five-person sample is exploratory. Reopen the architecture decision when observed recurring conflicts materially block a target workflow after reviewable exchange has been tried. Any pilot must pass identity, concurrent conflict recovery, revocation and interrupted-transfer/backup tests before broader release. Review its evidence alongside the measured local performance and creator outcomes.

## Evidence package

Keep candidate hash/version, runtime and platform manifest, fixture revision, sanitized grants, scorer inputs with cohort codes, raw result JSON, failure cases and a signed-off decision for each gate. Keep raw interviews and consent records under the study owner's access policy. Credentials stay in the OS vault or the provider's own client. Paid runs require separate authorization for the request units and account. Use the exact opt-in commands, aggregate unit ceilings, expected outputs and current statuses in the [integration verification matrix](verification/INTEGRATIONS.md).
