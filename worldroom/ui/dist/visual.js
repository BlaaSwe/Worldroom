import { assetStatus } from "./artwork.js";
import { panels } from "./diagrams.js";
import { spatialGeometry, featureDialog } from "./geography.js";
import { api, button, close, ctx, dataOf, dialog, empty, esc, field, guardsFor, heading, notify, opt, options, putRecords, qs, readOnly, recordList, recordOptions, refresh, row, rows, section, uuid, } from "./core.js";
import { visibility } from "./notebook.js";
let frameId = "";
let explicitFrame = false;
function artURL(r) {
    const ref = r.assetHandle || r.blob;
    if (!ref)
        return "";
    return ("/v1/assets/" +
        encodeURIComponent(ref) +
        "?" +
        qs({ branch: ctx.branch, view: ctx.view, reveal: ctx.reveal }));
}
const imageTag = (r, cls = "asset-preview") => artURL(r)
    ? `<img class="${cls}" loading="lazy" src="${esc(artURL(r))}" alt="${esc(r.title)}">`
    : "";
function anchorRows() {
    const bindings = rows().filter((r) => r.kind === "SceneElement" && (!frameId || r.frame === frameId));
    const frame = row(frameId), bound = new Set(bindings.map((r) => r.binds));
    const localized = rows()
        .filter((r) => r.subject &&
        r.value?.ref &&
        (bound.has(r.value.ref) || bound.has(r.subject)))
        .flatMap((r) => [row(r.subject), row(r.value.ref)])
        .filter((r) => !!r);
    const localServices = rows().filter((r) => r.operatorId && (!frameId || (r.refs || []).includes(frame?.represents)));
    const pool = frameId
        ? [...localized, ...localServices]
        : rows().filter((r) => [
            "Entity",
            "Institution",
            "Place",
            "Settlement",
            "Location",
            "Process",
        ].includes(r.kind) || !!r.operatorId);
    const all = [
        ...new Map([
            ...bindings.map((b) => row(b.binds)).filter((r) => !!r),
            ...pool,
        ].map((r) => [r.id, r])).values(),
    ];
    const occupied = bindings
        .map((b) => b.layout)
        .filter((p) => p && Number.isFinite(p.x) && Number.isFinite(p.y));
    let slot = 0;
    return all.map((r) => {
        const binding = bindings.find((b) => b.binds === r.id);
        let point = binding?.layout;
        if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) {
            do {
                point = {
                    x: 112 + (slot % 3) * 206,
                    y: 58 + Math.floor(slot / 3) * 73,
                };
                slot++;
            } while (occupied.some((p) => Math.abs(p.x - point.x) < 185 && Math.abs(p.y - point.y) < 45));
            occupied.push(point);
        }
        return { r, binding, x: point.x, y: point.y };
    });
}
function board() {
    const nodes = anchorRows();
    if (!nodes.length && !spatialGeometry(frameId))
        return empty("Add a place, institution or map pin to start this schematic.");
    let minX = Math.min(...nodes.map((n) => n.x - 110)), minY = Math.min(...nodes.map((n) => n.y - 40)), maxX = Math.max(...nodes.map((n) => n.x + 110)), maxY = Math.max(...nodes.map((n) => n.y + 40));
    for (const record of rows()) {
        if (!["Route", "SpatialFeature", "Feature"].includes(record.kind) ||
            (frameId && record.frame !== frameId) ||
            !Array.isArray(record.points))
            continue;
        for (const point of record.points) {
            if (!Array.isArray(point) ||
                !Number.isFinite(point[0]) ||
                !Number.isFinite(point[1]))
                continue;
            minX = Math.min(minX, point[0] - 15);
            minY = Math.min(minY, point[1] - 15);
            maxX = Math.max(maxX, point[0] + 15);
            maxY = Math.max(maxY, point[1] + 15);
        }
    }
    const centerX = Number.isFinite(minX + maxX) ? (minX + maxX) / 2 : 312, centerY = Number.isFinite(minY + maxY) ? (minY + maxY) / 2 : 120, width = Math.max(420, maxX - minX), height = Math.max(248, maxY - minY);
    const positions = new Map(nodes.map((n) => [n.r.id, n]));
    const lines = rows().flatMap((r) => {
        const start = positions.get(r.subject || r.id);
        const targets = r.value?.ref
            ? [r.value.ref]
            : Array.isArray(r.refs)
                ? r.refs
                : [];
        if (!start)
            return [];
        return targets.flatMap((id) => {
            const end = positions.get(id);
            if (!end || start === end)
                return [];
            return [
                `<line class="atlas-line" x1="${start.x}" y1="${start.y}" x2="${end.x}" y2="${end.y}"><title>${esc(r.title)}</title></line>`,
            ];
        });
    });
    return `<div class="atlas-board"><svg id="map-svg" role="group" aria-label="World schematic. Select a record to inspect it." viewBox="${centerX - width / 2} ${centerY - height / 2} ${width} ${height}">${spatialGeometry(frameId)}${lines.join("")}${nodes.map((n) => `<g class="node" tabindex="0" role="button" aria-label="${esc(n.r.title)}" data-action="inspect" data-id="${esc(n.r.id)}" transform="translate(${n.x} ${n.y})"><rect x="-89" y="-17" width="178" height="34" rx="7"/><circle class="node-point" cx="-74" cy="0" r="3.25" aria-hidden="true"/><text x="4" text-anchor="middle" dominant-baseline="middle">${esc(n.r.title.length > 24 ? n.r.title.slice(0, 23) + "…" : n.r.title)}</text></g>`).join("")}</svg></div>`;
}
export function atlas() {
    const frames = rows().filter((r) => r.kind === "Frame");
    if (!frames.some((r) => r.id === frameId))
        frameId = explicitFrame ? "" : frames[0]?.id || "";
    const controls = readOnly()
        ? ""
        : button("pin", "Place or move a pin", "primary") +
            button("new", "Create map frame", "secondary", "Frame") +
            button("draw-feature", "Map a feature", "secondary") +
            button("spatial-change", "Change a location", "small");
    const graph = board();
    const linked = anchorRows().map((n) => n.r);
    const statementKinds = [
        "Claim",
        "Relationship",
        "SpatialFeature",
        "Feature",
        "Route",
    ];
    const statements = rows().filter((r) => statementKinds.includes(r.kind) && (r.value?.ref || r.binds || r.frame));
    return (heading("Atlas", "Follow a place to the records, routes and institutions connected to it.") +
        `<div class="atlas-layout">
      <section class="map-workspace" aria-label="Map workspace">
        <div class="map-toolbar">
          ${field("Frame", `<select id="atlas-frame">${opt("", "All visible connections")}${frames.map((r) => opt(r.id, r.title, r.id === frameId)).join("")}</select>`)}
          <div class="map-actions">${controls}</div>
        </div>
        <div id="map-content">${graph}</div>
        <div class="map-footer">
          <span>Schematic positions</span>
          ${linked.length || spatialGeometry(frameId) ? `<div class="flex">${button("map-zoom", "Zoom in", "small", "in")}${button("map-zoom", "Zoom out", "small", "out")}${button("map-zoom", "Fit diagram", "small", "fit")}</div>` : ""}
        </div>
        ${readOnly() || !linked.length ? "" : '<p class="map-hint hint">Drag a bound label to change its drawing position. Use Place or move a pin for keyboard positioning.</p>'}
      </section>
      <aside class="atlas-context" aria-label="Map records">
        <section><h2>Places and records</h2>${recordList(linked, "Create a frame or place a pin to connect a record.")}</section>
        <section><div class="section-head"><h2>Spatial statements</h2>${readOnly() ? "" : button("new", "Add spatial statement", "link-button", "Claim")}</div>${recordList(statements, "No spatial statements yet.")}</section>
      </aside>
    </div>`);
}
export function newFeature() {
    featureDialog(frameId);
}
export function chooseFrame(value) {
    frameId = value;
    explicitFrame = true;
}
export function pinDialog() {
    const frames = rows().filter((r) => r.kind === "Frame");
    dialog("Place a schematic pin", `<form id="pin-form">${field("World record", `<select name="binds" required>${recordOptions()}</select>`)}${field("Frame", `<select name="frame">${opt("", "New schematic frame")}${frames.map((r) => opt(r.id, r.title, r.id === frameId)).join("")}</select>`)}<div class="input-row">${field("Horizontal position", '<input type="number" name="x" required min="-5000" max="5000" value="180">')}${field("Vertical position", '<input type="number" name="y" required min="-5000" max="5000" value="100">')}</div><p class="hint">Positions use drawing units. Change containment or routes with a spatial statement.</p><button class="primary">Save position</button></form>`);
}
export async function savePin(form) {
    const f = dataOf(form), target = row(f.binds);
    let frame = row(f.frame);
    const records = [];
    if (!frame) {
        frame = {
            id: uuid(),
            kind: "Frame",
            title: "Schematic map",
            space: "schematic",
            visibility: "author",
        };
        records.push(frame);
    }
    const prior = rows().find((r) => r.kind === "SceneElement" &&
        r.binds === target.id &&
        r.frame === frame.id);
    records.push({
        ...prior,
        id: prior?.id || uuid(),
        kind: "SceneElement",
        title: target.title + " pin",
        frame: frame.id,
        binds: target.id,
        refs: [target.id, frame.id],
        role: "label",
        layout: { x: Number(f.x), y: Number(f.y), units: "scene" },
        visibility: prior?.visibility || "author",
    });
    await putRecords(records, "Set schematic position", guardsFor(prior, target, row(f.frame)));
    frameId = frame.id;
    close();
    await refresh();
}
export function research() {
    const sources = rows().filter((r) => ["Source", "Translation", "Research", "Derivation", "Extract"].includes(r.kind));
    return (heading("Research desk", "Collect passages and follow their transformation into fictional material.", readOnly()
        ? ""
        : '<div class="flex">' +
            button("file-import", "Import file", "secondary") +
            button("fetch-source", "Fetch public source", "secondary") +
            button("source", "Capture source", "primary") +
            "</div>") +
        section("Sources and transformations", recordList(sources) +
            (readOnly()
                ? ""
                : button("derive", "Link a transformation", "secondary"))));
}
export function sourceDialog() {
    dialog("Capture a source", `<form id="source-form">${field("Title", '<input name="title" required>')}${field("Original passage", '<textarea name="text" required></textarea>')}<div class="input-row">${field("Creator or collector", '<input name="creator">')}${field("Language", '<input name="language">')}</div>${field("Source locator or citation", '<input name="locator" placeholder="Page, edition, URL or archive reference">')}${field("Rights or reuse notes", '<input name="rights">')}${field("Original file (optional)", '<input type="file" name="file">')}${visibility()}<button class="primary">Keep source</button></form>`);
}
async function upload(file) {
    if (file.size > 32 * 1024 * 1024)
        throw Error("Choose a file smaller than 32 MB.");
    return (await api("assets", file)).digest;
}
export async function saveSource(form) {
    const f = dataOf(form), file = new FormData(form).get("file");
    const blob = file?.size ? await upload(file) : undefined;
    await putRecords([
        {
            id: uuid(),
            kind: "Source",
            title: f.title,
            text: f.text,
            creator: f.creator,
            language: f.language,
            locator: f.locator,
            rights: f.rights,
            visibility: f.visibility,
            ...(blob ? { blob, media: file.type, filename: file.name } : {}),
        },
    ], "Capture source");
    close();
    await refresh();
}
export function deriveDialog() {
    dialog("Record a transformation", `<form id="derive-form">${field("Source material", `<select name="src" required>${recordOptions()}</select>`)}${field("Transformation", `<select name="basis">${options(["translated", "extracted", "borrowed", "changed", "combined", "invented"])}</select>`)}${field("Second source (for combination)", `<select name="second">${recordOptions("", "None")}</select>`)}${field("Title", '<input name="title" required>')}${field("Working interpretation or new design", '<textarea name="text" required></textarea>')}${field("Exact source quotation (optional)", '<textarea name="quote"></textarea>')}<button class="primary">Save transformation</button></form>`);
}
export async function saveDerivation(form) {
    const f = dataOf(form), src = row(f.src), second = row(f.second), text = src.text || "";
    if (f.basis === "combined" && (!second || second.id === src.id))
        throw Error("Select a distinct second source for a combination.");
    const start = text.indexOf(f.quote);
    if (f.quote &&
        (start < 0 || text.indexOf(f.quote, start + f.quote.length) >= 0))
        throw Error("Select a unique exact quotation.");
    const anchors = f.quote
        ? [
            {
                sourceId: src.id,
                version: src.version,
                start: [...text.slice(0, start)].length,
                end: [...text.slice(0, start + f.quote.length)].length,
                quote: f.quote,
            },
        ]
        : [];
    await putRecords([
        {
            id: uuid(),
            kind: f.basis === "translated" ? "Translation" : "Derivation",
            title: f.title,
            text: f.text,
            basis: f.basis,
            refs: [src.id, ...(second ? [second.id] : [])],
            anchors,
            visibility: "author",
        },
    ], "Record " + f.basis + " material", guardsFor(src, second));
    close();
    await refresh();
}
export function sketchbook() {
    const art = rows().filter((r) => r.kind === "Asset");
    return (heading("Sketchbook", "Keep original artwork, compare concepts and decide which traits belong to the world.", readOnly()
        ? ""
        : `<div class="flex">${button("art-import", "Import artwork", "secondary")}${button("draw", "Draw a sketch", "primary")}</div>`) +
        section("Concepts", art.length
            ? `<div class="art-grid">${art.map((r) => `<div><button data-action="inspect" data-id="${esc(r.id)}">${imageTag(r, "concept-image")}<b>${esc(r.title)}</b></button>${assetStatus(r)}</div>`).join("")}</div>`
            : empty("Sketch on a blank sheet or import an image to begin.")) +
        (readOnly()
            ? ""
            : art.length
                ? `<div class="art-actions">${art.length >= 2 ? button("compare-art", "Compare concepts", "secondary") : ""}${button("observe", "Observe a trait", "secondary")}</div>`
                : "") +
        panels() +
        section("Observed traits", recordList(rows().filter((r) => r.kind === "TraitObservation"))));
}
export function artDialog() {
    dialog("Import artwork", `<form id="import-art">${field("Image file", '<input type="file" name="file" accept="image/png,image/jpeg,image/webp,image/gif" required>')}${field("Title", '<input name="title" required>')}${field("Design specification", `<select name="spec">${recordOptions("", "No specification yet")}</select>`)}${field("Caption or origin", '<textarea name="text"></textarea>')}<button class="primary">Keep artwork</button></form>`);
}
export async function addArt(file, title, text, spec) {
    if (!["image/png", "image/jpeg", "image/webp", "image/gif"].includes(file.type))
        throw Error("Choose a PNG, JPEG, GIF or WebP image.");
    const digest = await upload(file);
    await putRecords([
        {
            id: uuid(),
            kind: "Asset",
            title,
            text,
            blob: digest,
            media: file.type,
            filename: file.name,
            visibility: "author",
            basis: ctx.data.revision,
            refs: spec ? [spec.id] : [],
            ...(spec
                ? {
                    specId: spec.id,
                    inputs: [{ id: spec.id, version: spec.version }],
                }
                : {}),
        },
    ], "Save visual concept", guardsFor(spec));
}
export async function importArt(form) {
    const f = dataOf(form), file = new FormData(form).get("file");
    await addArt(file, f.title, f.text, row(f.spec));
    close();
    await refresh();
}
export function observationDialog() {
    const art = rows().filter((r) => r.kind === "Asset");
    dialog("Observe a visual trait", `<form id="trait-form">${field("Artwork", `<select name="asset" required>${art.map((r) => opt(r.id, r.title)).join("")}</select>`)}<details><summary>Identify an image region</summary><p class="hint">Use fractions from 0 to 1, measured from the top left. Leave blank for a whole-image observation.</p><div class="scene-coordinates">${["left", "top", "width", "height"].map((n) => field("Region " + n, `<input type="number" step="any" min="0" max="1" name="${n}">`)).join("")}</div></details>${field("What do you see?", '<textarea name="text" required></textarea>')}${field("World record this might describe", `<select name="subject">${recordOptions("", "Undecided")}</select>`)}<p class="hint">The sketch remains unchanged. A proposed trait can be reviewed independently.</p><button class="primary">Save observation</button></form>`);
}
export async function saveTrait(form) {
    const f = dataOf(form), art = row(f.asset);
    const coords = [f.left, f.top, f.width, f.height], region = coords.every((v) => v === "") ? null : coords.map(Number);
    if (region &&
        (coords.some((v) => !v) ||
            region[2] <= 0 ||
            region[3] <= 0 ||
            region[0] + region[2] > 1 ||
            region[1] + region[3] > 1))
        throw Error("Choose a nonempty region within the image.");
    await putRecords([
        {
            id: uuid(),
            kind: "TraitObservation",
            title: f.text.slice(0, 72),
            text: f.text,
            assetId: art.id,
            assetVersion: art.version,
            ...(region
                ? {
                    region: {
                        unit: "normalized",
                        left: region[0],
                        top: region[1],
                        width: region[2],
                        height: region[3],
                    },
                }
                : {}),
            ...(f.subject ? { subject: f.subject } : {}),
            refs: [art.id, ...(f.subject ? [f.subject] : [])],
            editorial: "proposed",
            visibility: "author",
        },
    ], "Observe visual trait", guardsFor(art));
    close();
    await refresh();
    notify("Observation saved. Open it to propose a world trait.");
}
export function compareArt() {
    const art = rows().filter((r) => r.kind === "Asset");
    const side = (i) => `<div>${field(i ? "Second concept" : "First concept", `<select class="compare-select">${art.map((r, j) => opt(r.id, r.title, j === i)).join("")}</select>`)}<div class="compare-preview">${imageTag(art[i])}</div></div>`;
    dialog("Compare concepts", `<div class="input-row">${side(0)}${side(1)}</div><div class="actions">${button("observe", "Observe a selected trait", "secondary")}</div>`);
}
export function changeArt(sel) {
    const r = row(sel.value);
    if (r)
        sel.closest(".field").nextElementSibling.innerHTML = imageTag(r);
}
export function draw() {
    dialog("Sketch sheet", `<form id="drawing-form">${field("Sketch title", '<input name="title" required>')}<canvas class="drawing" width="900" height="520" aria-label="Freehand sketch pad">Drawing requires a canvas-enabled browser.</canvas>${field("Description", '<textarea name="text" placeholder="What are you exploring?"></textarea>')}<div class="actions"><button class="primary">Keep sketch</button>${button("clear-drawing", "Clear sheet", "small")}</div></form>`);
    const c = document.querySelector(".drawing"), g = c.getContext("2d");
    g.fillStyle = "#fffaf0";
    g.fillRect(0, 0, c.width, c.height);
    g.strokeStyle = "#2b4838";
    g.lineWidth = 3;
    g.lineCap = "round";
    const xy = (e) => {
        const b = c.getBoundingClientRect();
        return [
            ((e.clientX - b.left) * c.width) / b.width,
            ((e.clientY - b.top) * c.height) / b.height,
        ];
    };
    c.onpointerdown = (e) => {
        c.setPointerCapture(e.pointerId);
        g.beginPath();
        g.moveTo(...xy(e));
        g.lineTo(xy(e)[0] + 0.01, xy(e)[1]);
        g.stroke();
    };
    c.onpointermove = (e) => {
        if (c.hasPointerCapture(e.pointerId)) {
            g.lineTo(...xy(e));
            g.stroke();
        }
    };
    c.onpointerup = (e) => {
        if (c.hasPointerCapture(e.pointerId))
            c.releasePointerCapture(e.pointerId);
    };
}
export function clearDrawing() {
    const c = document.querySelector(".drawing");
    if (c)
        c.getContext("2d").fillRect(0, 0, c.width, c.height);
}
export async function saveDrawing(form) {
    const f = dataOf(form), c = form.querySelector("canvas"), blob = await new Promise((ok, no) => c.toBlob((b) => (b ? ok(b) : no(Error("Could not save this image."))), "image/png"));
    await addArt(new File([blob], "sketch.png", { type: "image/png" }), f.title, f.text);
    close();
    await refresh();
}
export function renditionDialog(id) {
    const r = row(id);
    if (!r?.blob)
        throw Error("Choose a stored image first.");
    dialog("Approve an image rendition", `<form id="rendition-form" data-id="${esc(id)}">${imageTag(r)}<p class="hint">Inspect every visible detail for this audience. A shared rendition can disclose content in the pixels.</p>${field("Public image title", `<input name="publicTitle" required value="${esc(r.publicTitle || r.title)}">`)}${field("Public caption", `<textarea required name="publicText">${esc(r.publicText || "")}</textarea>`)}${field("Reveal from", `<input name="reveal" type="number" value="${Number(typeof r.reveal === "object" ? (r.reveal.from ?? 1) : (r.reveal ?? 1))}" min="0" required>`)}<label class="chip-check"><input name="redistributable" type="checkbox" ${r.redistributable === true ? "checked" : ""}> Permit redistribution in game developer deliveries</label><button class="primary">Approve visible rendition</button></form>`);
}
export async function saveRendition(form) {
    const r = row(form.dataset.id), f = dataOf(form);
    await putRecords([
        {
            ...r,
            visibility: "public",
            approvedRendition: true,
            approvedBlob: r.blob,
            redistributable: f.redistributable === "on",
            approvedExtract: true,
            publicTitle: f.publicTitle,
            publicText: f.publicText,
            reveal: Number(f.reveal),
        },
    ], "Approve publication rendition", guardsFor(r));
    close();
    await refresh();
}
export function bindDrag() {
    const svg = document.querySelector("#map-svg");
    if (!svg)
        return;
    let active;
    let skipClick = false;
    let pan;
    svg.dataset.fit = svg.getAttribute("viewBox") || "";
    function point(e) {
        return new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
    }
    svg.addEventListener("pointerdown", (e) => {
        const g = e.target.closest(".node");
        if (e.button !== 0)
            return;
        if (!g) {
            const box = svg.viewBox.baseVal;
            pan = { x: box.x, y: box.y, clientX: e.clientX, clientY: e.clientY };
            svg.setPointerCapture(e.pointerId);
            return;
        }
        if (readOnly())
            return;
        const node = anchorRows().find((n) => n.r.id === g.dataset.id);
        if (!node?.binding)
            return;
        active = {
            g,
            bind: node.binding,
            x: node.x,
            y: node.y,
            start: point(e),
            moved: false,
        };
        g.setPointerCapture(e.pointerId);
    });
    svg.addEventListener("pointermove", (e) => {
        if (pan) {
            const b = svg.viewBox.baseVal, scale = svg.getScreenCTM()?.a || 1;
            b.x = pan.x - (e.clientX - pan.clientX) / scale;
            b.y = pan.y - (e.clientY - pan.clientY) / scale;
            return;
        }
        if (!active)
            return;
        const p = point(e), dx = p.x - active.start.x, dy = p.y - active.start.y;
        if (Math.hypot(dx, dy) > 3)
            active.moved = true;
        if (active.moved)
            active.g.setAttribute("transform", `translate(${active.x + dx} ${active.y + dy})`);
    });
    svg.addEventListener("pointercancel", () => {
        pan = undefined;
        if (active)
            active.g.setAttribute("transform", `translate(${active.x} ${active.y})`);
        active = undefined;
    });
    svg.addEventListener("pointerup", (e) => {
        if (pan) {
            pan = undefined;
            if (svg.hasPointerCapture(e.pointerId))
                svg.releasePointerCapture(e.pointerId);
            return;
        }
        if (!active)
            return;
        const a = active;
        active = undefined;
        if (a.g.hasPointerCapture(e.pointerId))
            a.g.releasePointerCapture(e.pointerId);
        if (!a.moved)
            return;
        skipClick = true;
        const p = point(e), x = Math.round(a.x + p.x - a.start.x), y = Math.round(a.y + p.y - a.start.y);
        putRecords([{ ...a.bind, layout: { ...a.bind.layout, x, y } }], "Move schematic label", guardsFor(a.bind))
            .then(refresh)
            .catch((err) => {
            a.g.setAttribute("transform", `translate(${a.x} ${a.y})`);
            notify(err.message, true);
        });
    });
    svg.addEventListener("click", (e) => {
        if (skipClick) {
            e.preventDefault();
            e.stopPropagation();
            skipClick = false;
        }
    }, { capture: true });
}
export function zoomMap(action) {
    const svg = document.querySelector("#map-svg");
    if (!svg)
        return;
    if (action === "fit") {
        svg.setAttribute("viewBox", svg.dataset.fit);
        return;
    }
    const box = svg.viewBox.baseVal, factor = action === "in" ? 0.8 : 1.25, limit = Number(svg.dataset.fit?.split(" ")[2]) || 625;
    if (box.width * factor < limit * 0.15 || box.width * factor > limit * 4)
        return;
    const x = box.x + (box.width * (1 - factor)) / 2, y = box.y + (box.height * (1 - factor)) / 2;
    svg.setAttribute("viewBox", `${x} ${y} ${box.width * factor} ${box.height * factor}`);
}
