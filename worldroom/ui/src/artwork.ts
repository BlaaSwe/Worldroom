import {
  api,
  HttpError,
  button,
  cacheRecords,
  close,
  ctx,
  dataOf,
  dialog,
  esc,
  field,
  guardsFor,
  notify,
  putRecords,
  qs,
  readOnly,
  row,
  rows,
  opt,
  recordOptions,
  refresh,
  short,
  tag,
  type Row,
} from "./core.js";
export function assetStatus(r: Row) {
  if (readOnly() || !r.inputs?.length) return "";
  const changed = r.inputs.some(
    (p: any) => row(p.id)?.version && row(p.id)?.version !== p.version,
  );
  return button(
    "asset-pins",
    changed ? "Source changed · review design" : "Review design inputs",
    "small",
    r.id,
  );
}
export async function inspectPins(id: string) {
  const asset = row(id);
  if (!asset) return;
  const pins = Array.isArray(asset.inputs) ? asset.inputs : [],
    current: Row[] = [];
  for (const p of pins) {
    try {
      current.push(
        (
          await api(
            "objects/" +
              encodeURIComponent(p.id) +
              "?" +
              qs({ branch: ctx.branch, revision: ctx.data!.revision }),
          )
        ).record,
      );
    } catch (e) {
      if (!(e instanceof HttpError && e.status === 404)) throw e;
    }
  }
  cacheRecords(current);
  const changes = pins.map((p: any) => ({ p, current: row(p.id) })),
    changed = changes.some((x: any) => x.current?.version !== x.p.version);
  dialog(
    "Review design inputs",
    `<h3>${esc(asset.title)}</h3>${changes.map((x: any) => `<article class="item"><h3>${esc(x.current?.title || "Missing design input")}</h3>${tag(x.current?.version === x.p.version ? "Current" : "Source changed")}<p class="subline">Pinned ${esc(short(x.p.version))} · Current ${esc(short(x.current?.version))}</p><p>${esc(x.current?.text || "")}</p></article>`).join("")}<div class="actions">${button("close", "Keep historical design", "secondary")}${changed && current.length === pins.length ? button("asset-rebind", "Use current design versions", "primary", id) : ""}</div>`,
  );
}
export async function rebind(id: string) {
  const asset = row(id)!;
  const inputs = asset.inputs.map((p: any) => ({
    id: p.id,
    version: row(p.id)!.version,
  }));
  await putRecords(
    [{ ...asset, basis: ctx.data!.revision, inputs }],
    "Review asset design versions",
    guardsFor(asset, ...inputs.map((p: any) => row(p.id))),
  );
  close();
  await refresh();
  notify("Asset design pins updated.");
}

export function spatialDialog() {
  const id = ctx.branch;
  dialog(
    "Record a spatial change",
    `<form id="spatial-change" data-branch="${esc(id)}">${field(
      "Current location statement",
      `<select required name="existing">${opt("", "Choose a claim")}${rows()
        .filter(
          (r) =>
            ["Claim", "Relationship"].includes(r.kind) &&
            r.subject &&
            r.value?.ref,
        )
        .map((r) => opt(r.id, r.title))
        .join("")}</select>`,
    )}${field("New location", `<select required name="targetId">${recordOptions()}</select>`)}${field("Statement in your words", '<textarea required name="text"></textarea>')}${field("Reason for the change", '<select name="reason"><option value="correction">Editorial correction</option><option value="history">Change in the world</option></select>')}${field("Fictional date or interval (for a historical change)", '<input name="when" placeholder="After the last dimming">')}<button class="primary">Propose spatial change</button></form>`,
  );
}

export async function proposeSpatial(form: HTMLFormElement) {
  const f = dataOf(form),
    old = row(f.existing),
    place = row(f.targetId);
  if (!old || !place || !old.subject || old.id === place.id)
    throw Error("Select a location statement and a destination.");
  if (f.reason === "history" && !f.when.trim())
    throw Error("Describe when the location changes, even approximately.");
  const hypothesis = {
    ...old,
    id: f.reason === "history" ? crypto.randomUUID() : old.id,
    text: f.text,
    value: { ref: place.id },
    refs: [
      ...new Set([
        ...(old.refs || []).filter((rid: string) => rid !== old.value?.ref),
        place.id,
      ]),
    ],
    anchors: [],
    editorial: "proposed",
    origin: "author spatial revision",
    ...(f.reason === "history"
      ? { valid: { kind: "relative", sourceText: f.when }, supersedes: old.id }
      : {}),
  };
  await putRecords(
    [hypothesis],
    "Review location of " + (row(old.subject)?.title || old.title),
    guardsFor(old, place),
    true,
  );
  close();
  await refresh();
  notify("Spatial change proposed. The drawing remains at its saved position.");
}
