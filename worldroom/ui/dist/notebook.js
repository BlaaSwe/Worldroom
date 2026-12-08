import { assetStatus } from "./artwork.js";
import { beginSchema, assertionFilters } from "./ontology.js";
import { semanticFields, semanticValues } from "./editors.js";
import { customViews } from "./advanced.js";
import { api, cacheRecords, qs, button, close, ctx, dataOf, dialog, empty, esc, failure, field, guardsFor, heading, jsonBlock, kindLabel, notify, opt, options, putRecords, readOnly, recordList, recordOptions, retainedOptions, knownRows, refresh, row, rows, section, short, tag, uuid, } from "./core.js";
export const kinds = [
    "Document",
    "Source",
    "Entity",
    "Claim",
    "Relationship",
    "Intent",
    "Question",
    "Event",
    "Process",
    "Rule",
    "Frame",
    "SceneElement",
    "DesignSpec",
    "Asset",
    "TraitObservation",
    "TypeDef",
    "PredicateDef",
    "Calendar",
    "Continuity",
    "Adaptation",
    "Decision",
    "Exception",
    "View",
    "Extension",
    "ScenarioModel",
    "ScenarioRun",
];
const noteKinds = [
    "Document",
    "Block",
    "ConversationTurn",
    "Turn",
    "Option",
    "Note",
];
const sampleArtwork = '<img src="/art/cairn-quay.webp" width="1200" height="800" alt="Concept illustration of Cairn Quay and its cliffside harbour">';
export function notebook() {
    const author = !readOnly();
    const notes = rows().filter((r) => noteKinds.includes(r.kind));
    const openQs = rows().filter((r) => r.kind === "Question" &&
        !["resolved", "answered"].includes(r.answerState));
    const isEmpty = author &&
        ctx.branch === "main" &&
        !ctx.data.paged &&
        rows().every((r) => r.kind === "ProjectInfo");
    const example = rows().some((r) => r.fixtureAlias === "Reach");
    const capture = author
        ? `<section class="writing-sheet" aria-labelledby="composer-title">
        <div class="writing-head"><h2 id="composer-title">New passage</h2>${button("conversation", "Keep an exchange", "secondary")}</div>
        <form id="capture">
          <div class="writing-fields">
            ${field("Title", '<input class="capture-title" name="title" placeholder="Untitled passage" maxlength="240">')}
            ${field("Passage", '<textarea class="paper-input" name="text" required placeholder="Start with a detail, a question or a few lines…"></textarea>')}
          </div>
          <div class="writing-footer">
            <div class="draft-tools"><small class="draft-status" id="draft-status" role="status">Private draft</small>${button("recover-draft", "Recover drafts", "link-button")}</div>
            <button class="primary">Save to notebook</button>
          </div>
        </form>
      </section>`
        : "";
    const sample = isEmpty
        ? `<section class="sample-card" aria-labelledby="sample-title">
        ${sampleArtwork}
        <div class="sample-body"><h2 id="sample-title">Explore Tern Reach</h2>
        <p>Try a sample world with a cliffside town, rival accounts and a branch to experiment in.</p>
        ${button("demo", "Load example world", "secondary")}</div>
      </section>`
        : example
            ? `<figure class="world-plate">${sampleArtwork}<figcaption><span>Cairn Quay</span>${button("go", "Open atlas", "link-button", "atlas")}</figcaption></figure>`
            : "";
    const questions = `<section class="notebook-questions">
      <div class="section-head"><h2>Open questions</h2>${author ? button("new", "Add a question", "link-button", "Question") : ""}</div>
      ${recordList(openQs, "Questions you leave open will appear here.")}
    </section>`;
    return (heading("Notebook", author
        ? "Keep the original wording, then decide what it means for your world."
        : "Passages available in this view.") +
        `<div class="notebook-layout">
        <div class="notebook-main">
          ${capture}
          <section class="saved-passages">
            <div class="section-head"><h2>Saved passages</h2>${author ? button("file-import", "Import material", "link-button") : ""}</div>
            ${recordList(notes.slice().reverse(), author ? "Save your first passage or import existing material." : "No passages have been shared in this view.")}
          </section>
        </div>
        ${sample || author || openQs.length ? `<aside class="notebook-context" aria-label="Notebook context">${sample}${author || openQs.length ? questions : ""}</aside>` : ""}
      </div>`);
}
let quickTimer = 0;
export function openQuickSearch() {
    clearTimeout(quickTimer);
    dialog("Search world", `${field("Find records", '<input type="search" id="quick-find-input" placeholder="Name, alias or passage" autocomplete="off" maxlength="500" autofocus>')}
     <p class="search-status muted" id="quick-find-status" role="status">Search the current branch and audience view.</p>
     <div id="quick-find-results"></div>`, "search");
}
export function queueQuickSearch(input) {
    clearTimeout(quickTimer);
    const results = document.querySelector("#quick-find-results");
    const status = document.querySelector("#quick-find-status");
    const value = input.value.trim(), epoch = ctx.epoch;
    results.replaceChildren();
    status.textContent = value
        ? "Searching…"
        : "Search the current branch and audience view.";
    if (!value)
        return;
    quickTimer = window.setTimeout(async () => {
        try {
            const { records } = await api("search?" +
                qs({
                    q: value,
                    branch: ctx.branch,
                    view: ctx.view,
                    reveal: ctx.reveal,
                    limit: 16,
                    revision: readOnly() ? undefined : ctx.data?.revision,
                }));
            if (!input.isConnected ||
                !input.closest("dialog[open]") ||
                ctx.epoch !== epoch ||
                input.value.trim() !== value)
                return;
            cacheRecords(records);
            status.textContent = records.length
                ? records.length === 16
                    ? "First 16 matches"
                    : `${records.length} ${records.length === 1 ? "match" : "matches"}`
                : "No matches in this view.";
            if (records.length) {
                const exact = (r) => r.title?.toLocaleLowerCase() === value.toLocaleLowerCase();
                const direct = records.findIndex((r) => exact(r) && r.kind !== "SceneElement");
                const label = records.findIndex((r) => exact(r) && r.kind === "SceneElement");
                if (label >= 0 && direct > label)
                    records.splice(label, 0, ...records.splice(direct, 1));
                results.innerHTML = recordList(records);
            }
        }
        catch (error) {
            if (input.isConnected &&
                input.closest("dialog[open]") &&
                input.value.trim() === value) {
                status.textContent = "Search is unavailable.";
                failure(error);
            }
        }
    }, 160);
}
let sessionId = sessionStorage.getItem("worldroom:editor");
if (!sessionId) {
    sessionId = uuid();
    sessionStorage.setItem("worldroom:editor", sessionId);
}
let draftTimer = 0, writeQueue = Promise.resolve(), activeDraft;
function draftPayload(form) {
    return {
        branch: ctx.branch,
        document: "notebook-capture",
        session: sessionId,
        text: JSON.stringify(dataOf(form)),
        baseVersion: ctx.data?.revision,
    };
}
function queueDraft(payload) {
    writeQueue = writeQueue
        .catch(() => { })
        .then(async () => {
        await api("drafts", payload);
        if (activeDraft === payload)
            document
                .querySelector("#draft-status")
                ?.replaceChildren("Draft saved on this device");
    });
    return writeQueue;
}
export async function flushDraft() {
    clearTimeout(draftTimer);
    if (activeDraft) {
        const p = activeDraft;
        await queueDraft(p);
        if (activeDraft === p)
            activeDraft = undefined;
    }
    else
        await writeQueue;
}
export function draftInput(form) {
    activeDraft = draftPayload(form);
    clearTimeout(draftTimer);
    document.querySelector("#draft-status")?.replaceChildren("Saving draft…");
    draftTimer = window.setTimeout(() => {
        if (activeDraft)
            queueDraft(activeDraft).catch(() => document
                .querySelector("#draft-status")
                ?.replaceChildren("Draft save failed. Keep this tab open."));
    }, 350);
}
export async function recoverDraft() {
    const f = document.querySelector("#capture");
    if (!f)
        return;
    const result = await api("drafts?" +
        new URLSearchParams({ branch: ctx.branch, session: sessionId }));
    const list = Array.isArray(result) ? result : result.drafts || [];
    const saved = list.find((d) => d.document === "notebook-capture" && d.text);
    if (!saved || !f.isConnected || activeDraft)
        return;
    try {
        const values = JSON.parse(saved.text);
        for (const n of ["title", "text"]) {
            const input = f.elements.namedItem(n);
            if (!input.value)
                input.value = values[n] || "";
        }
        if (values.text)
            document.querySelector("#draft-status").textContent = "Recovered draft";
    }
    catch { }
}
export async function savePassage(form) {
    await flushDraft();
    const { title, text } = dataOf(form);
    await putRecords([
        {
            id: uuid(),
            kind: "Document",
            title: title.trim() || text.trim().slice(0, 55) || "Untitled passage",
            text,
            visibility: "author",
            editorial: "accepted",
        },
    ], "Save notebook passage");
    await queueDraft({ ...draftPayload(form), text: "" });
    form.reset();
    await refresh();
    notify("Passage saved. Its wording is preserved.");
}
export function indexView() {
    const filters = `<div class="toolbar index-search">${field("Search", '<input type="search" id="record-search" class="search" placeholder="Name, alias, wording or identifier">')}${field("Record kind", `<select id="kind-filter">${opt("", "All kinds")}${[
        ...new Set(rows().map((r) => r.kind)),
    ]
        .sort()
        .map((kind) => opt(kind, kindLabel(kind)))
        .join("")}</select>`)}</div>`;
    return (heading("World index", "Browse the people, places, ideas and sources that make up this world.", readOnly() ? "" : button("new", "Create record", "primary", "Entity")) +
        `<div class="index-layout"><section class="index-catalog" aria-label="World records">${filters}<div id="index-results">${recordList(rows())}</div></section>
      <aside class="stack" aria-label="Index tools">
        ${section("Assertions", assertionFilters())}
        ${readOnly() ? "" : section("Custom views", customViews())}
      </aside></div>`);
}
let searchGeneration = 0;
export async function filterIndex() {
    const generation = ++searchGeneration, epoch = ctx.epoch;
    const q = (document.querySelector("#record-search")?.value || "").toLocaleLowerCase(), k = document.querySelector("#kind-filter")?.value;
    const n = document.querySelector("#index-results");
    if (q && ctx.data?.paged && n) {
        const hits = await api("search?" +
            qs({
                q,
                branch: ctx.branch,
                view: ctx.view,
                reveal: ctx.reveal,
                limit: 100,
                revision: ctx.view === "author" ? ctx.data?.revision : undefined,
            }));
        if (generation !== searchGeneration ||
            epoch !== ctx.epoch ||
            !n.isConnected)
            return;
        cacheRecords(hits.records);
        n.innerHTML =
            recordList(hits.records.filter((r) => !k || r.kind === k), "No matching records.") +
                (hits.records.length === 100
                    ? '<p class="hint">Showing the first 100 matches. Narrow your search for more specific results.</p>'
                    : "");
        return;
    }
    if (n)
        n.innerHTML = recordList(rows().filter((r) => (!k || r.kind === k) &&
            [
                r.title,
                r.id,
                r.text,
                ...(Array.isArray(r.aliases)
                    ? r.aliases.map((a) => typeof a === "string" ? a : a.text || a.name)
                    : []),
            ].some((s) => s?.toLocaleLowerCase().includes(q))), "No matching records in this view.");
}
export function visibility(v = "author") {
    return field("Visibility", `<select name="visibility">${opt("author", "Author only", v !== "public")}${opt("public", "Eligible for publication", v === "public")}</select>`);
}
export function editDialog(r, kind = "Entity", related) {
    const defaults = r || {
        id: uuid(),
        kind,
        title: "",
        text: "",
        visibility: "author",
        refs: related ? [related] : [],
    };
    const reserved = [
        "id",
        "kind",
        "title",
        "text",
        "version",
        "visibility",
        "audiences",
        "refs",
    ];
    const extras = Object.fromEntries(Object.entries(defaults).filter(([k]) => !reserved.includes(k)));
    dialog(r ? "Edit record" : "Create record", `<form id="edit-record" data-id="${esc(defaults.id)}" data-version="${esc(r?.version || "")}"><div class="input-row">${field("Record kind", `<select name="kind" id="record-kind" ${r ? "disabled" : ""}>${options([...new Set([...kinds, defaults.kind])], defaults.kind)}</select>`)}${visibility(defaults.visibility)}</div><details><summary>Audience and reveal settings</summary><label class="chip-check"><input name="restrictAudience" type="checkbox" ${Array.isArray(defaults.audiences) ? "checked" : ""}> Restrict public visibility to the selected audiences</label>${field("Permitted audiences", `<select name="audiences" multiple size="5">${["reader", "player", "gm", "developer", "collaborator"].map((v) => opt(v, v, (defaults.audiences || []).includes(v))).join("")}</select>`)}${field("Alternative track positions (optional JSON)", `<textarea name="tracks" placeholder='{"book":2,"campaign":5}'>${esc(defaults.reveal?.tracks ? JSON.stringify(defaults.reveal.tracks) : "")}</textarea>`)}${field("Reveal track", `<input name="revealTrack" maxlength="160" value="${esc(typeof defaults.reveal === "object" ? defaults.reveal?.track : "")}" placeholder="Default">`)}${field("Reveal from", `<input type="number" min="0" name="revealFrom" value="${Number(typeof defaults.reveal === "object" ? defaults.reveal?.from || 0 : defaults.reveal || 0)}">`)}</details>${field("Title", `<input name="title" required maxlength="240" value="${esc(defaults.title)}">`)}${field("Wording or description", `<textarea name="text">${esc(defaults.text || "")}</textarea>`)}${field("Related records", `<select name="refs" multiple size="4">${retainedOptions(defaults.refs || [], knownRows().filter((x) => x.id !== defaults.id))}</select>`)}<div id="semantic-fields">${semanticFields(defaults.kind, r)}</div><details ${["TypeDef", "PredicateDef", "Rule"].includes(defaults.kind) ? "open" : ""}><summary>Structured fields</summary>${field("Additional properties (JSON object)", `<textarea name="extras" spellcheck="false">${esc(JSON.stringify(extras, null, 2))}</textarea>`)}</details><div class="actions"><button class="primary">Save record</button>${button("close", "Cancel")}</div></form>`);
}
export async function saveRecord(form) {
    const f = dataOf(form), d = new FormData(form), id = form.dataset.id, original = row(id);
    f.kind = f.kind || original?.kind || "Entity";
    const extra = JSON.parse(f.extras || "{}");
    if (!extra || typeof extra !== "object" || Array.isArray(extra))
        throw Error("Additional properties must be a JSON object.");
    for (const key of [
        "id",
        "kind",
        "title",
        "text",
        "version",
        "visibility",
        "audiences",
        "refs",
    ])
        if (key in extra)
            throw Error("Use the form to edit " + key + ".");
    // The ordinary controls own these fields. Clearing a selector removes the previous value.
    const semantic = semanticValues(form, original);
    for (const name of [
        "subject",
        "continuity",
        "polarity",
        "holder",
        "predicate",
        "parentFrame",
        "profile",
        "targetId",
        "outputTitle",
        "mechanics",
        "answerState",
        "cardinality",
        "valueType",
        "unit",
    ]) {
        if (form.elements.namedItem(name) && !f[name])
            delete extra[name];
    }
    if (form.elements.namedItem("literal") &&
        !f.literal &&
        !f.object &&
        (typeof original?.value !== "object" || original?.value?.ref))
        delete extra.value;
    if (form.elements.namedItem("validKind") && !f.validKind)
        delete extra.valid;
    const record = {
        ...extra,
        ...semantic,
        id,
        kind: f.kind,
        title: f.title,
        text: f.text,
        visibility: f.visibility,
        refs: d.getAll("refs"),
        ...(f.restrictAudience === "on"
            ? { audiences: d.getAll("audiences") }
            : {}),
        ...(f.tracks?.trim()
            ? { reveal: { tracks: JSON.parse(f.tracks) } }
            : f.revealFrom
                ? {
                    reveal: f.revealTrack?.trim()
                        ? { track: f.revealTrack.trim(), from: Number(f.revealFrom) }
                        : Number(f.revealFrom),
                }
                : {}),
    };
    if (["TypeDef", "PredicateDef"].includes(record.kind))
        return beginSchema(record);
    await putRecords([record], "Save " + f.title, form.dataset.version ? { [id]: form.dataset.version } : {});
    close();
    await refresh();
    notify("Record saved.");
}
export function inspect(id, neighborhood, truncated = false) {
    const r = row(id);
    if (!r)
        throw Error("This record is unavailable in the current view.");
    const related = (neighborhood || rows()).filter((t) => t.id !== id &&
        ((r.refs || []).includes(t.id) ||
            (t.refs || []).includes(id) ||
            [r.subject, r.holder, r.binds, r.value?.ref].includes(t.id) ||
            [t.subject, t.holder, t.binds, t.value?.ref].includes(id)));
    const image = r.assetHandle ||
        (r.blob && String(r.media || r.mime || "").startsWith("image/"))
        ? `<img class="asset-preview" alt="${esc(r.title)}" src="/v1/assets/${encodeURIComponent(r.assetHandle || r.blob)}?${qs({ branch: ctx.branch, view: ctx.view, reveal: ctx.reveal })}">`
        : "";
    const dimensions = [
        ["Subject", row(r.subject)?.title],
        ["Holder", row(r.holder)?.title],
        ["Predicate", row(r.predicate)?.title || r.predicate],
        [
            "Value",
            r.value?.ref
                ? row(r.value.ref)?.title
                : typeof r.value === "object"
                    ? JSON.stringify(r.value)
                    : r.value,
        ],
        ["Selected option", row(r.selectedOption)?.text],
        ["Continuity", row(r.continuity)?.title || r.continuity],
        ["Valid time", r.valid?.sourceText || r.when?.sourceText || r.valid?.kind],
        ["Answer", r.answerState],
        ["Source rights", r.rights],
        [
            "Derived from",
            r.derivation || (r.kind === "Derivation" ? r.basis : undefined),
        ],
    ];
    const facts = dimensions.filter(([, value]) => value !== undefined && value !== null && value !== "");
    const details = facts.length
        ? `<dl class="details">${facts.map(([name, value]) => `<dt>${esc(name)}</dt><dd>${esc(value)}</dd>`).join("")}</dl>`
        : "";
    const sourcePassages = r.anchors?.length
        ? `<section class="inspector-section"><h3>Source passages</h3>${r.anchors.map((a, index) => `<div class="source-passage"><blockquote>${esc(a.quote || "Source version")}</blockquote><div class="flex">${button("evidence", "Read original version", "small", JSON.stringify([a.sourceId, a.version, r.id]))}${readOnly() ? "" : button("inspect-passage", "Compare current passage", "small", JSON.stringify([r.id, index]))}</div></div>`).join("")}</section>`
        : "";
    const authorActions = readOnly()
        ? ""
        : `<div class="inspector-actions">
      ${button("edit", "Edit", "primary", id)}
      ${button("interpret", "Suggest interpretation", "secondary", id)}
      ${button("related", "Link new record", "small", id)}
      ${r.kind === "Asset" ? button("rendition", "Review image for sharing", "small", id) : ""}
      ${r.kind === "Extension" ? button("run-extension", "Run custom view", "small", id) : ""}
     </div>`;
    dialog(r.title, `<div class="inspector-meta">${tag(kindLabel(r.kind))}${r.mode ? tag(r.mode) : ""}${r.editorial ? tag(r.editorial) : ""}${tag(r.visibility === "public" ? "Public" : "Author only")}</div>
     ${image}${r.text ? `<p class="prose">${esc(r.text)}</p>` : ""}${details}
     ${authorActions}${!readOnly() && r.kind === "Asset" ? assetStatus(r) : ""}
     ${sourcePassages}
     <section class="inspector-section"><h3>Connections</h3>${recordList(related, "No visible links yet.")}${truncated ? '<p class="hint">Follow a connection to explore beyond this set.</p>' : ""}
       ${readOnly() ? "" : `<div class="inspector-tools">${button("impacts", "Inspect dependencies", "link-button", id)}${button("provenance", "Decision and origin", "link-button", id)}${r.kind === "Entity" ? button("identity", "Merge duplicate identity", "link-button", id) : ""}</div>`}
     </section>
     <details><summary>Record, provenance and version</summary>${jsonBlock(r)}</details>${readOnly() ? "" : `<details><summary>Disclosure and history</summary><p class="hint">Withdrawing restricts this record across all revisions and exports.</p>${button("withdraw", "Withdraw disclosure", "danger", id)}</details>`}`, "inspector");
}
export function sourceVersion(record, forRecord) {
    const wording = record.text
        ? `<blockquote class="prose original-wording">${esc(record.text)}</blockquote>`
        : empty("There is no written passage in this source version.");
    dialog("Original source", `<div class="inspector-meta">${tag(kindLabel(record.kind))}<span class="subline">Version ${esc(short(record.version))}</span></div>
     <h3 class="original-title">${esc(record.title)}</h3>
     ${wording}
     ${forRecord ? button("inspect", "Back to record", "secondary", forRecord) : ""}
     <details><summary>Source metadata</summary>${jsonBlock(record)}</details>`, "inspector");
}
export function interpretation(id) {
    const r = row(id);
    dialog("Suggest an interpretation", `<p class="prose">${esc(r.text || r.title)}</p><form id="interpret-form" data-id="${esc(id)}" data-version="${esc(r.version || "")}">${field("Suggested statement", '<textarea name="text" required></textarea>')}${field("Meaning", `<select name="mode">${options(["world", "analogy", "testimony", "hypothesis"])}</select>`)}${field("Holder for testimony", `<select name="holder">${recordOptions("", "Select the speaker or group")}</select>`)}${field("Exact supporting words", `<textarea name="quote">${esc(r.text || "")}</textarea>`)}<button class="primary">Send to review</button></form>`);
}
export async function submitInterpretation(form) {
    const f = dataOf(form), r = row(form.dataset.id), text = r.text || "", start = text.indexOf(f.quote);
    if (f.mode === "testimony" && !f.holder)
        throw Error("Choose a holder for this testimony.");
    if (f.quote &&
        (start < 0 || text.indexOf(f.quote, start + f.quote.length) >= 0))
        throw Error("Choose a unique exact passage from the source.");
    const evidence = f.quote
        ? [
            {
                sourceId: r.id,
                version: form.dataset.version,
                blockId: r.id,
                start: [...text.slice(0, start)].length,
                end: [...text.slice(0, start + f.quote.length)].length,
                quote: f.quote,
            },
        ]
        : [];
    await putRecords([
        {
            id: uuid(),
            kind: f.mode === "analogy" ? "Intent" : "Claim",
            title: f.text.slice(0, 85),
            text: f.text,
            mode: f.mode,
            subject: r.kind === "TraitObservation" && r.subject ? r.subject : r.id,
            predicate: r.kind === "TraitObservation" ? "observed-trait" : "interpretation",
            value: f.text,
            ...(f.holder ? { holder: f.holder } : {}),
            refs: [r.id, ...(f.holder ? [f.holder] : [])],
            anchors: evidence,
            visibility: r.visibility || "author",
            editorial: "accepted",
        },
    ], "Interpret " + r.title, guardsFor(r), true);
    close();
    await refresh();
    notify("Interpretation sent to review.");
}
export function timeline() {
    const actions = readOnly()
        ? ""
        : button("new", "Create calendar", "secondary", "Calendar") +
            button("new-event", "Add event", "primary");
    return (heading("Timeline", "Events, calendar-local dates and known ordering in the current world.", `<div class="flex">${actions}</div>`) + `<div id="timeline-tracks">Loading chronology…</div>`);
}
export async function fillTimeline() {
    const target = document.querySelector("#timeline-tracks");
    const t = await api("timeline?" +
        qs({ branch: ctx.branch, view: ctx.view, reveal: ctx.reveal }));
    if (!target.isConnected)
        return;
    const events = [
        ...t.tracks.flatMap((x) => x.events),
        ...t.uncertain,
    ];
    cacheRecords(events);
    const inPage = ctx.data.paged ? new Set(rows().map((r) => r.id)) : null;
    const list = (records) => records
        .filter((r) => !inPage || inPage.has(r.id))
        .map((r) => {
        const w = r.when || {}, time = w.sourceText ||
            w.expression ||
            (w.kind === "interval"
                ? w.start + " – " + w.end
                : w.kind === "point"
                    ? String(w.ordinal)
                    : "Time unknown");
        return `<article class="item"><span class="label">${esc(time)}${w.precision ? " · " + esc(w.precision) : ""}</span><h3>${esc(r.title)}</h3><p>${esc(r.text || "")}</p>${button("inspect", "Open event", "link-button", r.id)}</article>`;
    })
        .join("");
    const displayed = t.tracks
        .map((track) => {
        const items = list(track.events);
        return items
            ? section(row(track.calendar)?.title || track.calendar, `<div class="timeline">${items}</div>`)
            : "";
    })
        .join("");
    const relative = t.relations
        .filter((r) => !inPage || inPage.has(r.before) || inPage.has(r.after))
        .map((r) => `<p>${esc(row(r.before)?.title || r.before)} → ${esc(row(r.after)?.title || r.after)}</p>`)
        .join("");
    target.innerHTML =
        displayed +
            section("Relative or undated", list(t.uncertain) || empty("No undated events on this page.")) +
            (relative ? section("Known order", relative) : "") +
            (t.cycles.length
                ? section("Ordering needs review", recordList(t.cycles.map((id) => row(id)).filter(Boolean)))
                : "") +
            `<p class="hint">${esc(t.coverage)}</p>`;
}
export function eventDialog() {
    dialog("Add an event", `<form id="event-form">${field("Event title", '<input name="title" required>')}${field("Original date expression", '<input name="when" placeholder="Around the third dimming">')}${field("Time representation", `<select name="timeKind" id="event-kind">${options(["unknown", "relative", "point", "interval"])}</select>`)}<div id="time-controls"></div>${field("Description", '<textarea name="text"></textarea>')}${visibility()}<button class="primary">Save event</button></form>`);
}
export function timeControls(kind) {
    if (kind === "relative")
        return (field("Relation", `<select name="relation">${options(["after", "before"])}</select>`) +
            field("Reference event", `<select name="event">${opt("", "Undecided")}${rows()
                .filter((r) => r.kind === "Event")
                .map((r) => opt(r.id, r.title))
                .join("")}</select>`));
    if (kind === "unknown")
        return "";
    return (field("Calendar", `<select name="calendar" required>${opt("", "Choose a calendar")}${rows()
        .filter((r) => r.kind === "Calendar")
        .map((r) => opt(r.id, r.title))
        .join("")}</select>`) +
        field("Precision", `<select name="precision">${options(["exact", "approximate"])}</select>`) +
        field(kind === "point" ? "Calendar ordinal" : "First ordinal", '<input type="number" step="any" name="start" required>') +
        (kind === "interval"
            ? field("End ordinal (exclusive)", '<input type="number" step="any" name="end" required>')
            : ""));
}
export async function saveEvent(form) {
    const f = dataOf(form), when = { kind: f.timeKind, sourceText: f.when };
    if (f.timeKind === "relative") {
        when.relation = f.relation;
        if (f.event)
            when.event = f.event;
    }
    if (f.timeKind === "point" || f.timeKind === "interval") {
        when.calendar = f.calendar;
        when.precision = f.precision;
        if (f.timeKind === "point")
            when.ordinal = Number(f.start);
        else {
            when.start = Number(f.start);
            when.end = Number(f.end);
            if (Number(f.end) <= Number(f.start))
                throw Error("The end ordinal must be after the start.");
        }
    }
    await putRecords([
        {
            id: uuid(),
            kind: "Event",
            title: f.title,
            text: f.text,
            when,
            refs: [f.calendar, f.event].filter(Boolean),
            visibility: f.visibility,
        },
    ], "Add event");
    close();
    await refresh();
}
