import {
  api,
  button,
  cacheRecords,
  close,
  ctx,
  dataOf,
  dialog,
  empty,
  esc,
  field,
  opt,
  options,
  putRecords,
  qs,
  readOnly,
  recordOptions,
  refresh,
  row,
  rows,
  section,
  uuid,
  type Row,
} from "./core.js";

interface Layer {
  id: string;
  title: string;
  visible: boolean;
}
interface Mark {
  id: string;
  type: string;
  x: number;
  y: number;
  width: number;
  height: number;
  angle: number;
  label: string;
  layer: string;
  bind?: string;
  asset?: string;
  points?: number[][];
}
interface Sheet extends Row {
  layers: Layer[];
  marks: Mark[];
}
const shapes = [
  "rectangle",
  "ellipse",
  "diamond",
  "text",
  "line",
  "arrow",
  "freedraw",
  "image",
];
let active: Sheet | undefined,
  history: Sheet[] = [],
  selection = "",
  staged: Row[] = [],
  observedHead = "";
const numeric = (v: any, fallback = 0) =>
  Number.isFinite(v) && Math.abs(v) <= 1000000 ? v : fallback;
function fresh(title = "Untitled diagram"): Sheet {
  const layer = { id: uuid(), title: "Drawing", visible: true };
  return {
    id: uuid(),
    kind: "Scene",
    title,
    layers: [layer],
    marks: [],
    refs: [],
    visibility: "author",
  };
}
function getSheet() {
  if (!active) throw Error("Open a diagram first.");
  return active;
}
function remember() {
  history.push(structuredClone(getSheet()));
  if (history.length > 60) history.shift();
}
function activate(s: Sheet) {
  active = structuredClone(s);
  observedHead = ctx.data!.revision;
  history = [];
  selection = active.marks[0]?.id || "";
  staged = [];
}
function displayLabel(m: Mark) {
  return m.label || m.type;
}
export function panels() {
  if (readOnly()) return "";
  const scenes = rows().filter((r) => r.kind === "Scene");
  return section(
    "Diagrams",
    `<div class="actions">${button("scene-new", "Create diagram", "secondary")}${button("scene-import", "Import Excalidraw scene", "small")}</div>${scenes.map((r) => `<article class="item"><h3>${esc(r.title)}</h3>${button("scene-open", "Open diagram", "small", r.id)}</article>`).join("") || empty("No diagrams on this branch.")}`,
  );
}
export function create() {
  activate(fresh());
  editor();
}
export async function open(id: string) {
  const s = row(id);
  if (
    !s ||
    s.kind !== "Scene" ||
    !Array.isArray(s.marks) ||
    !Array.isArray(s.layers)
  )
    throw Error("This scene format is unavailable.");
  activate(s as Sheet);
  const ids = [
    ...new Set((s.refs || []).filter((i: string) => !row(i))),
  ] as string[];
  for (let i = 0; i < ids.length; i += 8) {
    const data = await Promise.all(
      ids
        .slice(i, i + 8)
        .map((id) =>
          api(
            "objects/" +
              encodeURIComponent(id) +
              "?" +
              qs({ branch: ctx.branch, revision: ctx.data!.revision }),
          ),
        ),
    );
    cacheRecords(data.map((e) => e.record));
  }
  editor();
}
function markView(m: Mark) {
  const w = Math.max(2, m.width),
    h = Math.max(2, m.height),
    asset = m.asset
      ? row(m.asset) || staged.find((r) => r.id === m.asset)
      : null;
  let shape;
  if (m.type === "ellipse")
    shape = `<ellipse cx="${w / 2}" cy="${h / 2}" rx="${w / 2}" ry="${h / 2}"/>`;
  else if (m.type === "diamond")
    shape = `<polygon points="${w / 2},0 ${w},${h / 2} ${w / 2},${h} 0,${h / 2}"/>`;
  else if (["line", "arrow", "freedraw"].includes(m.type))
    shape = `<polyline fill="none" points="${(
      m.points || [
        [0, 0],
        [w, h],
      ]
    )
      .map((p) => p.join(","))
      .join(
        " ",
      )}" ${m.type === "arrow" ? 'marker-end="url(#scene-arrow)"' : ""}/>`;
  else if (m.type === "text")
    shape = `<text x="0" y="16" stroke="none" fill="#284736">${esc(m.label)}</text>`;
  else if (m.type === "image" && asset?.blob)
    shape = `<image href="/v1/assets/${encodeURIComponent(asset.blob)}?${qs({ branch: ctx.branch })}" width="${w}" height="${h}"/>`;
  else shape = `<rect width="${w}" height="${h}" rx="2"/>`;
  return `<g class="diagram-mark" tabindex="0" role="button" aria-label="${esc(displayLabel(m))}" data-mark="${esc(m.id)}" transform="translate(${m.x} ${m.y}) rotate(${(m.angle * 180) / Math.PI} ${w / 2} ${h / 2})" stroke="${selection === m.id ? "#a56b26" : "#305545"}" fill="#eaf0df" stroke-width="${selection === m.id ? 3 : 2}"><title>${esc(displayLabel(m))}</title>${shape}</g>`;
}
function draw() {
  const s = getSheet(),
    visible = s.layers
      .filter((l) => l.visible)
      .flatMap((l) => s.marks.filter((m) => m.layer === l.id)),
    minX = Math.min(0, ...visible.map((m) => m.x)) - 20,
    minY = Math.min(0, ...visible.map((m) => m.y)) - 20,
    maxX =
      Math.max(625, ...visible.map((m) => m.x + Math.max(1, m.width))) + 20,
    maxY =
      Math.max(300, ...visible.map((m) => m.y + Math.max(1, m.height))) + 20;
  return `<svg class="diagram-board" viewBox="${minX} ${minY} ${maxX - minX} ${maxY - minY}" role="group" aria-label="Layered diagram"><defs><marker id="scene-arrow" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6" fill="none" stroke="#305545"/></marker></defs>${visible.map(markView).join("")}</svg>`;
}
function editor() {
  const s = getSheet(),
    mark = s.marks.find((m) => m.id === selection);
  dialog(
    "Diagram editor",
    `<form id="scene-save">${field("Diagram title", `<input name="title" required value="${esc(s.title)}">`)}${draw()}<div class="actions"><button class="primary">Save diagram revision</button>${history.length ? button("scene-undo", "Undo diagram edit", "small") : ""}${button("scene-export", "Export Excalidraw scene", "small")}${row(s.source)?.blob ? `<a class="small" download="${esc(row(s.source)?.title)}" href="/v1/assets/${encodeURIComponent(row(s.source)!.blob)}?${qs({ branch: ctx.branch })}">Download original scene file</a>` : ""}</div></form><hr><h3>Layers</h3>${s.layers.map((l) => `<label class="chip-check"><input type="checkbox" data-layer="${esc(l.id)}" ${l.visible ? "checked" : ""}> ${esc(l.title)}</label>`).join("")}<form id="scene-layer" class="input-row">${field("New layer", '<input required name="title">')}<button class="secondary">Add layer</button></form><h3>Shapes and bindings</h3>${field("Select shape", `<select id="scene-select">${opt("", "New shape")}${s.marks.map((m) => opt(m.id, displayLabel(m), m.id === selection)).join("")}</select>`)}<form id="scene-mark"><div class="input-row">${field("Shape", `<select name="type">${options(shapes, mark?.type)}</select>`)}${field("Layer", `<select name="layer">${s.layers.map((l) => opt(l.id, l.title, l.id === mark?.layer)).join("")}</select>`)}</div>${field("Shape label", `<input name="label" value="${esc(mark?.label || "")}">`)}<div class="scene-coordinates">${(["x", "y", "width", "height"] as const).map((k, i) => field(k, `<input required type="number" step="any" name="${k}" value="${mark?.[k] ?? [50, 50, 100, 55][i]}">`)).join("")}</div>${field("Bound world record", `<select name="binds">${recordOptions(mark?.bind, "Unbound artwork")}</select>`)}${field(
      "Attached image",
      `<select name="asset">${opt("", "None")}${[...rows(), ...staged]
        .filter((r) => r.kind === "Asset" && r.blob)
        .map((r) => opt(r.id, r.title, r.id === mark?.asset))
        .join("")}</select>`,
    )}<div class="actions"><button class="secondary">${mark ? "Update shape" : "Add shape"}</button>${mark ? button("scene-newmark", "Add another shape", "small") : ""}${mark ? button("scene-delete", "Remove selected shape", "small") : ""}</div></form><p class="hint">A shape's position is in drawing units. Binding it to a record creates a reference. A change to a location or route is recorded in the atlas.</p>${s.importWarnings?.length ? `<details><summary>Import notes</summary>${s.importWarnings.map((m: string) => "<p>" + esc(m) + "</p>").join("")}</details>` : ""}`,
  );
  const modal = document.querySelector<HTMLDialogElement>("#modal")!;
  modal.querySelector<HTMLInputElement>("#scene-save input")!.oninput = (e) => {
    s.title = (e.target as HTMLInputElement).value;
  };
  modal.querySelector<HTMLSelectElement>("#scene-select")!.onchange = (e) => {
    selection = (e.target as HTMLSelectElement).value;
    editor();
  };
  for (const c of modal.querySelectorAll<HTMLInputElement>("[data-layer]"))
    c.onchange = () => {
      remember();
      s.layers.find((l) => l.id === c.dataset.layer)!.visible = c.checked;
      editor();
    };
  const board = modal.querySelector<SVGSVGElement>(".diagram-board")!;
  let drag: {
    m: Mark;
    x: number;
    y: number;
    px: number;
    py: number;
    group: SVGGElement;
  } | null = null;
  const point = (e: PointerEvent) =>
    new DOMPoint(e.clientX, e.clientY).matrixTransform(
      board.getScreenCTM()!.inverse(),
    );
  board.onpointerdown = (e) => {
    const g = (e.target as Element).closest<SVGGElement>("[data-mark]");
    if (!g) return;
    const m = s.marks.find((x) => x.id === g.dataset.mark)!;
    const p = point(e);
    drag = { m, x: m.x, y: m.y, px: p.x, py: p.y, group: g };
    board.setPointerCapture(e.pointerId);
  };
  board.onpointermove = (e) => {
    if (!drag) return;
    const p = point(e);
    drag.group.setAttribute(
      "transform",
      `translate(${drag.x + p.x - drag.px} ${drag.y + p.y - drag.py})`,
    );
  };
  board.onpointerup = (e) => {
    if (!drag) return;
    const p = point(e);
    selection = drag.m.id;
    if (Math.abs(p.x - drag.px) + Math.abs(p.y - drag.py) > 1) {
      remember();
      drag.m.x = Math.round(drag.x + p.x - drag.px);
      drag.m.y = Math.round(drag.y + p.y - drag.py);
    }
    drag = null;
    editor();
  };
  board.onpointercancel = () => {
    drag = null;
    editor();
  };
  board.onkeydown = (e) => {
    const g = (e.target as Element).closest<SVGGElement>("[data-mark]");
    if (g && ["Enter", " "].includes(e.key)) {
      e.preventDefault();
      selection = g.dataset.mark!;
      editor();
      modal.querySelector<HTMLInputElement>('[name="label"]')?.focus();
    }
  };
}
export function undo() {
  const prior = history.pop();
  if (prior) {
    active = prior;
    editor();
  }
}
export function newMark() {
  selection = "";
  editor();
}
export function remove() {
  const s = getSheet();
  remember();
  s.marks = s.marks.filter((m) => m.id !== selection);
  selection = "";
  editor();
}
export async function layer(form: HTMLFormElement) {
  const s = getSheet(),
    t = dataOf(form).title.trim();
  if (s.layers.some((l) => l.title === t) || !t)
    throw Error("Give each layer a distinct name.");
  remember();
  s.layers.push({ id: uuid(), title: t, visible: true });
  editor();
}
export async function mark(form: HTMLFormElement) {
  const s = getSheet(),
    f = dataOf(form),
    old = s.marks.find((m) => m.id === selection);
  if (f.type === "image" && !f.asset)
    throw Error("Select an image for this shape.");
  if (+f.width < 1 || +f.height < 1)
    throw Error("Shape dimensions must be positive.");
  const m: Mark = {
    id: old?.id || uuid(),
    type: f.type,
    label: f.label,
    layer: f.layer,
    x: numeric(+f.x),
    y: numeric(+f.y),
    width: numeric(+f.width, 100),
    height: numeric(+f.height, 50),
    angle: old?.angle || 0,
    ...(old?.type === f.type && old.points ? { points: old.points } : {}),
    ...(f.binds ? { bind: f.binds } : {}),
    ...(f.type === "image" ? { asset: f.asset } : {}),
  };
  remember();
  if (old) s.marks[s.marks.indexOf(old)] = m;
  else s.marks.push(m);
  selection = m.id;
  editor();
}
export async function save(form: HTMLFormElement) {
  const s = getSheet();
  if (ctx.data!.revision !== observedHead)
    throw Error(
      "The view changed while editing this diagram. Reopen it to review the latest version.",
    );
  s.title = dataOf(form).title.trim();
  s.refs = [
    ...new Set(
      [s.source, ...s.marks.flatMap((m) => [m.bind, m.asset])].filter(Boolean),
    ),
  ];
  // The commit records the edit revision. The initial reference revision belongs to the scene.
  s.basis ??= observedHead;
  await putRecords([...staged, s], "Save diagram " + s.title);
  close();
  active = undefined;
  staged = [];
  await refresh();
}
export function importDialog() {
  dialog(
    "Import Excalidraw scene",
    `<form id="scene-file">${field("Scene file", '<input name="file" type="file" accept=".excalidraw,.json" required>')}<p class="hint">Original bytes stay in a private source. Linked websites and embedded code remain inactive. Inspect the conversion before saving.</p><button class="secondary">Inspect scene file</button></form>`,
  );
}
export async function loadFile(form: HTMLFormElement) {
  const file = new FormData(form).get("file") as File;
  if (file.size > 12 * 1024 * 1024)
    throw Error("Choose a scene smaller than 12 MiB.");
  const data = JSON.parse(await file.text());
  if (
    data.type !== "excalidraw" ||
    data.version !== 2 ||
    !Array.isArray(data.elements) ||
    data.elements.length > 2500
  )
    throw Error(
      "Choose an Excalidraw version 2 scene with at most 2,500 elements.",
    );
  const s = fresh(file.name.replace(/\.(excalidraw|json)$/i, ""));
  activate(s);
  active = s;
  const source: Row = {
    id: uuid(),
    kind: "Source",
    title: file.name,
    visibility: "author",
    blob: (await api("assets", file)).digest,
    media: "application/json",
    sourceFormat: "excalidraw/2",
  };
  s.source = source.id;
  staged.push(source);
  const assetIds: Record<string, string> = Object.create(null),
    warnings = new Set<string>(),
    ids = new Set<string>();
  for (const [key, f] of Object.entries(data.files || {}) as [string, any][]) {
    if (
      !f ||
      typeof f.dataURL !== "string" ||
      !/^data:image\/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=\s]+$/.test(
        f.dataURL,
      )
    ) {
      warnings.add(
        "An unsupported embedded file remains in the original source.",
      );
      continue;
    }
    const mime = f.dataURL.slice(5, f.dataURL.indexOf(";")),
      binary = Uint8Array.from(atob(f.dataURL.split(",")[1]), (c) =>
        c.charCodeAt(0),
      ),
      asset: Row = {
        id: uuid(),
        kind: "Asset",
        title: s.title + " image " + (Object.keys(assetIds).length + 1),
        blob: (await api("assets", new Blob([binary], { type: mime }))).digest,
        media: mime,
        visibility: "author",
        refs: [source.id],
      };
    assetIds[key] = asset.id;
    staged.push(asset);
  }
  for (const raw of data.elements) {
    if (!raw || raw.isDeleted) continue;
    if (
      !shapes.includes(raw.type) ||
      typeof raw.id !== "string" ||
      ids.has(raw.id)
    ) {
      warnings.add(
        "Unsupported elements and external embeds are preserved in the original source and omitted from the drawing.",
      );
      continue;
    }
    ids.add(raw.id);
    const externalLayer = raw.customData?.worldroomLayer;
    let layer = s.layers[0];
    if (
      typeof externalLayer === "string" &&
      externalLayer.trim() &&
      externalLayer.length < 160
    ) {
      layer = s.layers.find((l) => l.title === externalLayer) || {
        id: uuid(),
        title: externalLayer,
        visible: true,
      };
      if (!s.layers.includes(layer)) s.layers.push(layer);
    }
    const m: Mark = {
      id: raw.id,
      type: raw.type,
      label: typeof raw.text === "string" ? raw.text : String(raw.type),
      x: numeric(raw.x),
      y: numeric(raw.y),
      width: Math.max(1, numeric(raw.width, 10)),
      height: Math.max(1, numeric(raw.height, 10)),
      angle: numeric(raw.angle),
      layer: layer.id,
    };
    if (Array.isArray(raw.points))
      m.points = raw.points
        .slice(0, 2000)
        .filter((p: any) => Array.isArray(p) && p.length >= 2)
        .map((p: any) => [numeric(p[0]), numeric(p[1])]);
    if (raw.type === "image") {
      if (!assetIds[raw.fileId]) {
        warnings.add("An unavailable image was omitted from the drawing.");
        continue;
      }
      m.asset = assetIds[raw.fileId];
    }
    s.marks.push(m);
  }
  s.importWarnings = [...warnings];
  selection = s.marks[0]?.id || "";
  editor();
}
function toDataURL(blob: Blob): Promise<string> {
  return new Promise((ok, no) => {
    const reader = new FileReader();
    reader.onload = () => ok(String(reader.result));
    reader.onerror = () => no(Error("Image export failed."));
    reader.readAsDataURL(blob);
  });
}
export async function exportScene() {
  const s = getSheet();
  if (staged.length)
    throw Error(
      "Save the imported diagram before downloading an interchange file.",
    );
  const files: Record<string, unknown> = {},
    elements: any[] = [],
    original = s.source
      ? row(s.source) ||
        (
          await api(
            "objects/" +
              encodeURIComponent(s.source) +
              "?" +
              qs({ branch: ctx.branch }),
          )
        ).record
      : null;
  const source = original
    ? await (
        await fetch(
          "/v1/assets/" +
            encodeURIComponent(original.blob) +
            "?" +
            qs({ branch: ctx.branch }),
        )
      ).json()
    : null;
  const old = new Map<string, any>(
    (source?.elements || []).map((e: any) => [e.id, e]),
  );
  for (const m of s.marks) {
    const base = old.get(m.id) || {};
    const obj = {
      ...base,
      id: m.id,
      type: m.type,
      x: m.x,
      y: m.y,
      width: m.width,
      height: m.height,
      angle: m.angle,
      strokeColor: base.strokeColor || "#305545",
      backgroundColor: base.backgroundColor || "transparent",
      fillStyle: "solid",
      strokeWidth: 2,
      strokeStyle: "solid",
      roughness: 1,
      opacity: 100,
      groupIds: [],
      frameId: null,
      roundness: null,
      seed: 1,
      version: (base.version || 0) + 1,
      versionNonce: 1,
      isDeleted: false,
      boundElements: null,
      updated: Date.now(),
      link: null,
      locked: false,
      customData: {
        worldroomLayer: s.layers.find((l) => l.id === m.layer)?.title,
      },
    };
    if (m.type === "text")
      Object.assign(obj, {
        text: m.label,
        originalText: m.label,
        fontSize: 16,
        fontFamily: 1,
        textAlign: "left",
        verticalAlign: "top",
        containerId: null,
        lineHeight: 1.25,
        autoResize: true,
      });
    if (["line", "freedraw", "arrow"].includes(m.type))
      Object.assign(obj, {
        points: m.points || [
          [0, 0],
          [m.width, m.height],
        ],
        lastCommittedPoint: null,
      });
    if (m.asset) {
      const r =
        row(m.asset) ||
        (
          await api(
            "objects/" +
              encodeURIComponent(m.asset) +
              "?" +
              qs({ branch: ctx.branch }),
          )
        ).record;
      const response = await fetch(
        "/v1/assets/" +
          encodeURIComponent(r.blob) +
          "?" +
          qs({ branch: ctx.branch }),
      );
      if (!response.ok) throw Error("An attached image is unavailable.");
      files[m.asset] = {
        id: m.asset,
        mimeType: r.media,
        created: Date.now(),
        dataURL: await toDataURL(await response.blob()),
      };
      Object.assign(obj, { fileId: m.asset, status: "saved", scale: [1, 1] });
    }
    elements.push(obj);
  }
  const blob = new Blob(
    [
      JSON.stringify({
        type: "excalidraw",
        version: 2,
        source: "Worldroom",
        elements,
        appState: { viewBackgroundColor: "#ffffff" },
        files,
      }),
    ],
    { type: "application/json" },
  );
  const url = URL.createObjectURL(blob),
    a = document.createElement("a");
  a.href = url;
  a.download = s.title + ".excalidraw";
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 2000);
}
