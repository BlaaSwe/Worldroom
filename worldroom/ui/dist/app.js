import * as artwork from "./artwork.js";
import * as scenes from "./diagrams.js";
import * as ontology from "./ontology.js";
import { inspectPassage, repinPassage, showPremises } from "./evidence.js";
import * as runs from "./runs.js";
import * as editions from "./editions.js";
import { saveFeature, undoVertex } from "./geography.js";
import * as editing from "./editors.js";
import * as extra from "./advanced.js";
import { api, cacheRecords, clearRecords, enhancePickers, HttpError, button, close, ctx, dataOf, dialog, esc, failure, field, heading, jsonBlock, notify, options, putRecords, qs, readOnly, row, uuid, } from "./core.js";
import { onRefresh } from "./core.js";
import * as n from "./notebook.js";
import * as v from "./visual.js";
import * as w from "./workflows.js";
import * as a from "./agents.js";
const paths = {
    notebook: "M4 4h13a2 2 0 0 1 2 2v14H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Zm3 0v16m4-11h5m-5 4h4",
    index: "M4 4h6v6H4zm10 0h6v6h-6zM4 14h6v6H4zm10 0h6v6h-6z",
    atlas: "m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3zm6-3v15m6-12v15",
    sketch: "m5 17 10-12 4 4L9 21H3zm9-11 4 4M3 21h17",
    timeline: "M4 12h16M7 5v14m5-12v10m5-13v16",
    research: "M4 3h10l4 4v7m-14-11v18h9m-6-13h6m-6 4h4m9 2a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0zm-1 3 3 4",
    systems: "M3 3h7v6H3zm11 12h7v6h-7zM6 9v9h8m3-3V6h-7",
    experiments: "M7 3v15m0-7c7 0 10-4 10-8M4 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0z",
    review: "M4 4h16v16H4zm3 8 3 3 6-7",
    connections: "M3 9h6V3h5v6h6v5h-6v7H9v-7H3z",
    publish: "M4 13v7h16v-7m-8 3V3m-5 5 5-5 5 5",
};
const pages = {
    notebook: { title: "Notebook", group: "World", render: n.notebook },
    index: { title: "World index", group: "World", render: n.indexView },
    atlas: { title: "Atlas", group: "World", render: v.atlas },
    sketch: { title: "Sketchbook", group: "World", render: v.sketchbook },
    timeline: { title: "Timeline", group: "World", render: n.timeline },
    research: {
        title: "Research desk",
        group: "Development",
        render: v.research,
    },
    systems: { title: "World systems", group: "Development", render: w.systems },
    experiments: {
        title: "Experiments",
        group: "Development",
        render: w.experiments,
    },
    review: { title: "Review", group: "Development", render: w.review },
    connections: { title: "AI connections", group: "Project", render: a.agents },
    publish: { title: "Publish & recover", group: "Project", render: w.publish },
};
let ready = false;
let investigateNext = false;
function nav() {
    let group = "";
    document.querySelector("#navigation").innerHTML = Object.entries(pages)
        .filter(([id]) => !readOnly() ||
        !["experiments", "review", "connections", "systems"].includes(id))
        .map(([id, p]) => {
        const sep = p.group === group ? "" : `<span class="nav-group">${p.group}</span>`;
        group = p.group;
        return (sep +
            `<a href="#${id}" class="nav-button${id === ctx.page ? " active" : ""}"${id === ctx.page ? ' aria-current="page"' : ""}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[id]}"/></svg>${esc(p.title)}</a>`);
    })
        .join("");
}
function scopes() {
    const d = ctx.data, project = typeof d.project === "string"
        ? d.project
        : d.project?.title || d.project?.name || "Worldroom";
    const world = d.records.find((r) => r.kind === "Continuity") ||
        d.records.find((r) => r.fixtureAlias === "Reach");
    const projectTitle = d.projectTitle ||
        world?.title ||
        (/^[a-f0-9-]{32,36}$/i.test(project) ? "Untitled world" : project);
    document.querySelector("#project").innerHTML = readOnly()
        ? esc(projectTitle)
        : `<button class="world-name" title="Rename world" data-action="rename"><span>${esc(projectTitle)}</span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M5 19l4-1 10-10-3-3L6 15zM14 7l3 3"/></svg></button>`;
    document.querySelector("#project + [data-action=switch-worlds]")?.remove();
    if (!readOnly())
        document.querySelector("#project").insertAdjacentHTML("afterend", button("switch-worlds", "Switch world", "small"));
    document.querySelector(".quick-search").hidden = false;
    const views = {
        author: "Author",
        collaborator: "Collaborator",
        reader: "Reader",
        player: "Player",
        gm: "GM",
        developer: "Developer",
    };
    document.querySelector("#scope").innerHTML =
        `${readOnly() ? "" : `<label class="scope-control"><span>Branch</span><select id="branch" aria-label="Branch">${options(Object.keys(d.branches || {}), ctx.branch)}</select></label>`}<label class="scope-control view-control"><span>View</span><select id="view" aria-label="View">${Object.entries(views)
            .map(([v, label]) => `<option value="${v}"${v === ctx.view ? " selected" : ""}>${label}</option>`)
            .join("")}</select></label>${readOnly() ? `<label class="scope-control">Reveal <input type="number" id="reveal" aria-label="Reveal" min="0" value="${ctx.reveal}"></label><label class="scope-control">Track <input id="scope-track" aria-label="Reveal track" value="${esc(ctx.revealTrack)}" placeholder="Default" maxlength="160" class="track-input"></label>` : ""}<button type="button" class="refresh-button" data-action="reload" aria-label="Refresh" title="Refresh"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M18 8a7 7 0 1 0 1 7M18 4v5h-5"/></svg></button>`;
}
async function paint() {
    if (readOnly() &&
        ["experiments", "review", "connections", "systems"].includes(ctx.page))
        ctx.page = "notebook";
    nav();
    scopes();
    document.title = pages[ctx.page].title + " · Worldroom";
    const main = document.querySelector("#main");
    main.dataset.surface = ctx.page;
    main.setAttribute("aria-busy", "false");
    main.innerHTML = pages[ctx.page].render();
    const d = ctx.data;
    if (d.paged) {
        const count = d.matchedRecords ?? d.totalRecords ?? 0, size = d.pageSize || 120, page = d.page || 0;
        const controls = `<div class="page-controls"><span class="muted">Showing ${count ? Math.min(page * size + 1, count) : 0}–${Math.min((page + 1) * size, count)} of ${count} matching records</span>${page > 0 ? button("page-prev", "Previous page", "small") : ""}${(page + 1) * size < count ? button("page-next", "Next page", "small") : ""}</div>`;
        document
            .querySelector("#main .page-head")
            ?.insertAdjacentHTML("afterend", controls);
    }
    enhancePickers(document.querySelector("#main"));
    if (ctx.page === "publish")
        await editions.fillEditions();
    if (ctx.page === "atlas")
        v.bindDrag();
    if (ctx.page === "experiments")
        await Promise.all([ontology.archives(), w.bookmarkInfo()]);
    if (ctx.page === "timeline")
        await n.fillTimeline();
    if (ctx.page === "systems")
        await runs.fillRuns();
    if (ctx.page === "connections") {
        await a.fillAgents();
        if (investigateNext) {
            investigateNext = false;
            const form = document.querySelector("#ai-form");
            form.elements.namedItem("operation").value =
                "investigate";
            form.elements.namedItem("task").focus();
        }
    }
    if (ctx.page === "notebook" && !readOnly())
        await n.recoverDraft();
}
async function load() {
    if (readOnly() &&
        ["experiments", "review", "connections", "systems"].includes(ctx.page))
        ctx.page = "notebook";
    const epoch = ++ctx.epoch;
    const data = await api("state?" +
        qs({
            branch: ctx.branch,
            view: ctx.view,
            reveal: ctx.reveal,
            surface: ctx.page === "sketch" ? "sketchbook" : ctx.page,
            compact: true,
            page: ctx.offsetPage,
        }));
    if (ctx.epoch !== epoch)
        return;
    clearRecords();
    ctx.data = data;
    ready = true;
    await paint();
}
onRefresh(load);
function errorScreen(e) {
    ready = false;
    document.querySelector(".quick-search").hidden = true;
    document.querySelector("#scope").replaceChildren();
    document.querySelector("#navigation").replaceChildren();
    const main = document.querySelector("#main");
    main.setAttribute("aria-busy", "false");
    delete main.dataset.surface;
    main.innerHTML =
        heading("Open your workroom", "Run the Worldroom launcher again to reopen this world. You do not need to stop the server.") +
            `<p class="guard-text">${esc(e instanceof Error ? e.message : e)}</p><div class="actions">${button("retry", "Try again", "secondary")}</div>`;
}
async function boot() {
    const hash = decodeURIComponent(location.hash.slice(1));
    let token = null;
    if (hash.startsWith("token="))
        token = new URLSearchParams(hash).get("token");
    else if (hash && !pages[hash] && hash.length > 24)
        token = hash;
    if (token)
        history.replaceState(null, "", location.pathname + location.search);
    if (token) {
        ctx.csrf = (await api("session", { token })).csrf;
    }
    else {
        ctx.csrf = (await api("session")).csrf;
    }
    const workspace = await api("workspace");
    const destination = location.hash.slice(1) || workspace.lastSurface;
    ctx.page = Object.hasOwn(pages, destination) ? destination : "notebook";
    history.replaceState(null, "", location.pathname + location.search + "#" + ctx.page);
    ctx.branch = workspace.lastBranch || "main";
    try {
        await load();
    }
    catch (e) {
        if (ctx.branch === "main" || !(e instanceof HttpError) || e.status !== 404)
            throw e;
        ctx.branch = "main";
        await api("workspace", { lastBranch: "main" });
        await load();
    }
}
window.addEventListener("hashchange", () => {
    if (!ready)
        return;
    const page = location.hash.slice(1);
    if (!pages[page])
        return;
    n.flushDraft()
        .then(async () => {
        ctx.page = page;
        ctx.offsetPage = 0;
        ++ctx.epoch;
        document.querySelector("#rail").classList.remove("open");
        document
            .querySelector("#nav-toggle")
            .setAttribute("aria-expanded", "false");
        close();
        await api("workspace", { lastSurface: page });
        await load();
        document
            .querySelector("#main")
            .focus({ preventScroll: true });
        window.scrollTo(0, 0);
    })
        .catch(failure);
});
document.querySelector("#nav-toggle").addEventListener("click", () => {
    const open = document.querySelector("#rail").classList.toggle("open");
    document
        .querySelector("#nav-toggle")
        .setAttribute("aria-expanded", String(open));
});
async function changeScope(part, value) {
    await n.flushDraft();
    close();
    if (part === "reveal")
        ctx.reveal = Number(value);
    else
        ctx[part] = String(value);
    // Clear the previous audience before making a filtered request, including on failure.
    ctx.data = null;
    ctx.offsetPage = 0;
    clearRecords();
    const main = document.querySelector("#main");
    main.textContent = "Opening view…";
    main.setAttribute("aria-busy", "true");
    document.querySelector("#project").textContent = "Worldroom";
    document.querySelector(".quick-search").hidden = true;
    document.querySelector("#scope").replaceChildren();
    document.querySelector("#notice").replaceChildren();
    document.querySelector("#navigation").replaceChildren();
    try {
        if (part === "branch")
            await api("workspace", { lastBranch: ctx.branch });
        await load();
    }
    catch (e) {
        errorScreen(e);
    }
}
document.addEventListener("input", (e) => {
    const t = e.target;
    if (t.closest("#capture"))
        n.draftInput(t.closest("form"));
    if (t.id === "quick-find-input")
        n.queueQuickSearch(t);
    if (t.closest("#fetch-source") && t.name === "url")
        extra.fetchDestination(t.closest("form"));
    if (t.id === "record-search")
        n.filterIndex().catch(failure);
});
document.addEventListener("change", (e) => {
    const t = e.target;
    const action = async () => {
        if (t.id === "branch")
            await changeScope("branch", t.value);
        if (t.id === "scope-track")
            await changeScope("revealTrack", t.value.trim());
        if (t.id === "view")
            await changeScope("view", t.value);
        if (t.id === "reveal")
            await changeScope("reveal", Math.max(0, Number(t.value) || 0));
        if (t.id === "kind-filter")
            n.filterIndex().catch(failure);
        if (t.closest("#ai-form") &&
            ["operation", "view", "revealTrack"].includes(t.name))
            await a.focusFields(t.closest("form"));
        if (t.id === "event-kind") {
            document.querySelector("#time-controls").innerHTML = n.timeControls(t.value);
            enhancePickers(t.closest("form"));
        }
        if (t.id === "record-kind") {
            document.querySelector("#semantic-fields").innerHTML =
                editing.semanticFields(t.value);
            enhancePickers(t.closest("form"));
        }
        if (t.id === "extension-contract")
            document.querySelector("#image-pin").innerHTML =
                t.value === "worldroom.view/1"
                    ? ""
                    : field("Installed image ID", '<input required name="imageId" pattern="sha256:[a-f0-9]{64}" placeholder="sha256:…">');
        if (t.closest("#export-form"))
            document.querySelector("#export-preview")?.replaceChildren();
        if (t.name === "profile" && t.closest("#export-form"))
            editions.clearEdition();
        if (t.id === "scenario-model")
            document.querySelector("#scenario-parameters").innerHTML =
                extra.modelParameters(t.value);
        if (t.id === "scenario-register")
            document.querySelector("#bench-inputs").innerHTML = extra.benchInputs(t.value);
        if (t.id === "atlas-frame") {
            v.chooseFrame(t.value);
            await paint();
        }
        if (t.matches(".compare-select"))
            v.changeArt(t);
    };
    void action().catch(failure);
});
async function click(action, id) {
    switch (action) {
        case "retry":
            return boot();
        case "close":
            return close();
        case "reload":
            await n.flushDraft();
            return load();
        case "go":
            location.hash = id;
            return;
        case "quick-find":
            return n.openQuickSearch();
        case "demo":
            await n.flushDraft();
            await api("demo", {
                branch: ctx.branch,
                expectedHead: ctx.data.revision,
            });
            await load();
            return notify("Tern Reach loaded.");
        case "new":
            return n.editDialog(undefined, id);
        case "inspect":
            if (ctx.data?.paged) {
                const epoch = ctx.epoch;
                const query = qs({
                    branch: ctx.branch,
                    view: ctx.view,
                    reveal: ctx.reveal,
                    depth: 2,
                    limit: 100,
                    revision: ctx.view === "author" ? ctx.data?.revision : undefined,
                });
                const [record, near] = await Promise.all([
                    api("objects/" + encodeURIComponent(id) + "?" + query),
                    api("neighborhood/" + encodeURIComponent(id) + "?" + query),
                ]);
                if (ctx.epoch !== epoch)
                    return;
                cacheRecords([record.record, ...near.records]);
                return n.inspect(id, near.records, near.truncated);
            }
            return n.inspect(id);
        case "page-prev":
        case "page-next":
            await n.flushDraft();
            ctx.offsetPage = Math.max(0, ctx.offsetPage + (action === "page-prev" ? -1 : 1));
            return load();
        case "edit":
            return n.editDialog(row(id));
        case "schema-field-add":
            return ontology.addField();
        case "schema-apply":
            return ontology.applyMigration();
        case "identity":
            return ontology.identityDialog(id);
        case "merge-identity":
            return ontology.mergeIdentity();
        case "query-page":
            return ontology.assertions(document.querySelector("#assertions-form"), Number(id));
        case "archive-branch":
            return ontology.archivePreview(id);
        case "archive-branch-confirm":
            return ontology.archiveBranch(id, false);
        case "unarchive-branch":
            return ontology.archiveBranch(id, true);
        case "asset-pins":
            return artwork.inspectPins(id);
        case "asset-rebind":
            return artwork.rebind(id);
        case "spatial-change":
            return artwork.spatialDialog();
        case "scene-new":
            return scenes.create();
        case "scene-open":
            return scenes.open(id);
        case "scene-undo":
            return scenes.undo();
        case "scene-newmark":
            return scenes.newMark();
        case "scene-delete":
            return scenes.remove();
        case "scene-export":
            return scenes.exportScene();
        case "scene-import":
            return scenes.importDialog();
        case "bookmark":
            return w.setBookmark();
        case "related":
            return n.editDialog(undefined, "Entity", id);
        case "interpret":
            return n.interpretation(id);
        case "new-event":
            return n.eventDialog();
        case "rendition":
            return v.renditionDialog(id);
        case "recover-draft":
            return editing.recoverList();
        case "recover-selected":
            return editing.recoverSelected(id);
        case "conversation":
            return editing.exchangeCapture();
        case "provenance": {
            const report = await api("provenance/" +
                encodeURIComponent(id) +
                "?" +
                qs({ branch: ctx.branch, revision: ctx.data.revision }));
            dialog("Decision and origin", (report.choiceEvidence?.length
                ? "<h3>Original question and options</h3>" +
                    report.choiceEvidence
                        .map((x) => button("evidence", "Read original " + (row(x.id)?.title || "choice"), "small", JSON.stringify([x.id, x.version, id])))
                        .join("")
                : "") + jsonBlock(report));
            return;
        }
        case "fetch-source":
            return extra.fetchSourceDialog();
        case "archive-start":
            return extra.archiveJob();
        case "archive-status":
            return extra.archiveJob(id);
        case "archive-cancel":
            return extra.cancelArchive(id);
        case "switch-worlds": {
            const result = await api("worlds");
            dialog("Switch world", '<p>The current world keeps running in the background.</p>' +
                (result.worlds.length
                    ? '<div class="stack">' + result.worlds.map((world) => '<div class="actions">' + button("open-world", world.name, "secondary", world.id) +
                        '<span class="hint">' + (world.running ? "Running" : "Closed") + "</span></div>").join("") + "</div>"
                    : '<p>No other worlds have been opened with this launcher yet.</p>'));
            return;
        }
        case "open-world": {
            await n.flushDraft();
            const result = await api("worlds/open", { id });
            const url = new URL(result.url);
            if (url.protocol !== "http:" || url.hostname !== "127.0.0.1" || !url.hash.startsWith("#token="))
                throw Error("The launcher returned an invalid local address.");
            location.assign(url.href);
            return;
        }
        case "rename":
            return dialog("Name this world", `<form id="rename-world">${field("World title", `<input name="title" required maxlength="200" value="${esc(document.querySelector(".world-name")?.textContent)}">`)}<button class="primary">Save world title</button></form>`);
        case "oci-run":
            return extra.runOci(id);
        case "oci-revoke":
            return extra.revokeOci(id);
        case "new-edition":
            return editions.editionDialog();
        case "edit-edition":
            return editions.editionDialog(id);
        case "edition-export":
            return editions.selectEdition(id);
        case "clear-edition":
            return editions.clearEdition();
        case "review-edition":
            return editions.reviewEdition(id);
        case "repin-edition":
            return editions.repinEdition(id);
        case "impacts":
            return extra.showImpacts(id);
        case "exchange":
            return extra.exchangeDialog();
        case "define-extension":
            return extra.extensionDialog();
        case "run-extension":
            return extra.runExtension(id);
        case "model":
            return extra.modelDialog();
        case "file-import":
            return extra.fileDialog();
        case "source":
            return v.sourceDialog();
        case "derive":
            return v.deriveDialog();
        case "draw-feature":
            return v.newFeature();
        case "undo-vertex":
            return undoVertex();
        case "map-zoom":
            return v.zoomMap(id);
        case "pin":
            return v.pinDialog();
        case "art-import":
            return v.artDialog();
        case "draw":
            return v.draw();
        case "clear-drawing":
            return v.clearDrawing();
        case "observe":
            return v.observationDialog();
        case "compare-art":
            return v.compareArt();
        case "investigate":
            investigateNext = true;
            location.hash = "connections";
            return;
        case "scenario-details":
            return runs.details(id);
        case "scenario-choice":
            return runs.choice(id);
        case "restore-one":
            return w.restoreOne(id);
        case "checks":
            return w.checks();
        case "rule":
            return w.ruleDialog();
        case "fork":
            return w.forkDialog();
        case "compare-branch":
            return w.comparison(id);
        case "adopt":
            return w.adopt();
        case "switch-branch":
            return changeScope("branch", id);
        case "review-details":
            return w.reviewDetails(id);
        case "rebase":
            return w.rebase(id);
        case "history-view":
            return w.historical(id);
        case "restore-preview":
            return w.historical(id, true);
        case "restore":
            return w.restore(id);
        case "grant":
            return a.grantDialog();
        case "copy-grant":
            return a.copyGrant();
        case "revoke":
            return a.revoke(id);
        case "grant-calls":
            return a.grantCalls(id);
        case "probe":
            return a.probe();
        case "remove-provider-key":
            return a.removeCredential(id);
        case "retry-job":
            return a.retry(id);
        case "provider-key":
            return a.keyDialog(id);
        case "start-job":
            return a.startJob();
        case "job":
            return a.showJob(id);
        case "cancel-job":
            return a.cancelJob(id);
        case "propose-job":
            return a.proposeJob(id);
        case "inspect-passage":
            return inspectPassage(id);
        case "find-passage":
            return inspectPassage(id, true);
        case "repin-passage":
            return repinPassage(id);
        case "changed-premises":
            return showPremises(id);
        case "evidence": {
            const [source, version, forRecord] = JSON.parse(id);
            const r = await api("evidence/" +
                encodeURIComponent(source) +
                "/" +
                encodeURIComponent(version) +
                "?" +
                qs({
                    branch: ctx.branch,
                    ...(forRecord ? { evidenceFor: forRecord } : {}),
                }));
            n.sourceVersion(r, forRecord);
            return;
        }
        case "withdraw":
            return dialog("Withdraw disclosure", `<p>Withdraw <b>${esc(row(id)?.title)}</b> from future audience retrieval and publication, including historical views. Existing copies already shared cannot be recalled.</p><div class="actions">${button("confirm-withdraw", "Withdraw record", "danger", id)}${button("close", "Cancel")}</div>`);
        case "confirm-withdraw":
            await api("withdraw", { id });
            close();
            await load();
            return notify("Disclosure withdrawn.");
    }
}
document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-action]");
    if (!t || t.getAttribute("aria-busy") === "true")
        return;
    const action = t.dataset.action;
    if (action === "schema-field-remove") {
        t.closest(".type-field")?.remove();
        return;
    }
    e.preventDefault();
    t.setAttribute("aria-busy", "true");
    void click(action, t.dataset.id || "")
        .catch(failure)
        .finally(() => t.removeAttribute("aria-busy"));
});
document.addEventListener("keydown", (e) => {
    const el = e.target;
    const modal = document.querySelector("#modal");
    if ((e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "k" &&
        ready &&
        ctx.data) {
        if (!modal.open) {
            e.preventDefault();
            n.openQuickSearch();
        }
        else if (modal.dataset.presentation === "search") {
            e.preventDefault();
            modal.querySelector("#quick-find-input")?.focus();
        }
        return;
    }
    if (el.id === "quick-find-input" && ["ArrowDown", "Enter"].includes(e.key)) {
        const first = modal.querySelector(".record-link");
        if (first) {
            e.preventDefault();
            if (e.key === "Enter")
                first.click();
            else
                first.focus();
        }
        return;
    }
    if (el.matches?.(".node,.spatial-mark") && ["Enter", " "].includes(e.key)) {
        e.preventDefault();
        click("inspect", el.dataset.id).catch(failure);
    }
});
const forms = {
    "feature-form": saveFeature,
    "conversation-form": editing.saveConversation,
    "rendition-form": v.saveRendition,
    "rename-world": async (f) => {
        await api("project/title", {
            branch: ctx.branch,
            expectedHead: ctx.data.revision,
            key: uuid(),
            title: dataOf(f).title,
        });
        close();
        await load();
    },
    "external-approval": extra.approveExtension,
    "edition-form": editions.saveEdition,
    "fetch-source": extra.fetchSource,
    "file-preview": extra.filePreview,
    "file-apply": extra.applyImport,
    "model-form": extra.saveModel,
    "extension-form": extra.saveExtension,
    "exchange-import": extra.importBundle,
    "exchange-export": extra.exportBundle,
    capture: n.savePassage,
    "edit-record": n.saveRecord,
    "interpret-form": n.submitInterpretation,
    "event-form": n.saveEvent,
    "source-form": v.saveSource,
    "derive-form": v.saveDerivation,
    "pin-form": v.savePin,
    "import-art": v.importArt,
    "drawing-form": v.saveDrawing,
    "trait-form": v.saveTrait,
    "fork-form": w.fork,
    "review-form": w.reviewForm,
    "choose-baseline": (f) => w.comparison(f.dataset.source, [], dataOf(f).baseline),
    "compare-form": (f) => w.comparison(f.dataset.source, new FormData(f).getAll("selected").map(String), f.dataset.baseline),
    "spatial-change": artwork.proposeSpatial,
    "scene-save": scenes.save,
    "scene-layer": scenes.layer,
    "scene-mark": scenes.mark,
    "scene-file": scenes.loadFile,
    "schema-fork": ontology.forkMigration,
    "schema-migrate": ontology.reviseMigration,
    "identity-preview": ontology.identityPreview,
    "assertions-form": ontology.assertions,
    "scenario-form": w.scenario,
    "compare-runs": runs.compare,
    "scenario-choice": runs.propose,
    "past-record": w.pastRecord,
    "export-form": w.previewExport,
    "grant-form": a.saveGrant,
    "key-form": a.saveKey,
    "ai-form": a.aiPreview,
    "rule-form": async (form) => {
        const f = dataOf(form), check = {
            kind: f.kind,
            field: f.field,
            op: f.op,
            ...(f.value ? { value: JSON.parse(f.value) } : {}),
            ...(f.unit ? { unit: f.unit } : {}),
            complete: f.complete === "on",
        };
        await putRecords([
            {
                id: uuid(),
                kind: "Rule",
                title: f.title,
                check,
                visibility: "author",
            },
        ], "Declare rule");
        close();
        await load();
    },
};
document.addEventListener("submit", (e) => {
    const form = e.target, handler = forms[form.getAttribute("id") || ""];
    if (!handler)
        return;
    e.preventDefault();
    if (form.dataset.busy)
        return;
    form.dataset.busy = "1";
    const submit = form.querySelector('button:not([type="button"])');
    if (submit)
        submit.disabled = true;
    void handler(form)
        .catch(failure)
        .finally(() => {
        delete form.dataset.busy;
        if (submit)
            submit.disabled = false;
    });
});
document.querySelector("#modal").addEventListener("close", () => {
    if (!document.querySelector("#modal").open)
        document.querySelector("#modal").replaceChildren();
});
void boot().catch(errorScreen);
