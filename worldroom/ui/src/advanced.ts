import {
  api,
  cacheRecords,
  pollDialog,
  jsonBlock,
  button,
  close,
  ctx,
  dataOf,
  dialog,
  empty,
  esc,
  field,
  notify,
  opt,
  options,
  putRecords,
  qs,
  recordList,
  refresh,
  row,
  rows,
  short,
  tag,
  uuid,
} from "./core.js";

export async function showImpacts(id: string) {
  const report = await api(
    "impacts/" + encodeURIComponent(id) + "?" + qs({ branch: ctx.branch }),
  );
  if (report.dependentsInfo)
    cacheRecords(report.dependentsInfo.filter((r: any) => !row(r.id)));
  const inputs = report.inputs
    .map(
      (i: any) =>
        `<article class="item"><div class="flex space"><b>${esc(i.title || row(i.id)?.title || i.id)}</b>${tag(i.changed ? "Changed since this record" : "Same input version")}</div><span class="subline">${esc(short(i.then))} → ${esc(short(i.now))}</span></article>`,
    )
    .join("");
  dialog(
    "Dependencies · " + row(id)?.title,
    `<h3>Inputs at revision ${esc(short(report.inputRevision))}</h3>${inputs || empty("No declared inputs.")}<h3>Records that depend on this</h3>${recordList(report.dependents.map((key: string) => row(key)).filter(Boolean))}`,
  );
}
export function extensionDialog() {
  dialog(
    "Define a custom view",
    `<form id="extension-form">${field("View title", '<input name="title" required>')}${field("Record kind", `<select name="kind">${opt("", "All kinds")}${options([...new Set(rows().map((r) => r.kind))].sort())}</select>`)}${field("Extension type", `<select name="contract" id="extension-contract">${opt("worldroom.view/1", "Declarative table")}${opt("worldroom.oci-view/1", "Isolated view")}${opt("worldroom.oci-check/1", "Isolated check")}</select>`)}<div id="image-pin"></div>${field("Fields to display", '<input name="fields" value="title, text" required>')}<p class="hint">Use comma-separated property names. The view reads the currently permitted projection.</p><button class="primary">Save custom view</button></form>`,
  );
}
export async function saveExtension(form: HTMLFormElement) {
  const f = dataOf(form),
    fields = f.fields
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  if (!fields.length || fields.length > 20)
    throw Error("Select between one and twenty fields.");
  await putRecords(
    [
      {
        id: uuid(),
        kind: "Extension",
        title: f.title,
        contract: f.contract,
        ...(f.contract !== "worldroom.view/1" ? { imageId: f.imageId } : {}),
        select: { kind: f.kind, fields },
        visibility: "author",
      },
    ],
    "Define custom view",
  );
  close();
  await refresh();
}
export async function runExtension(id: string) {
  const descriptor = row(id);
  if (descriptor?.contract?.startsWith("worldroom.oci-")) {
    dialog(
      "Isolated extension · " + descriptor.title,
      `<form id="external-approval" data-id="${esc(id)}"><p class="hint">Only approve an image you trust. This grant pins the executable and the projected records it may receive.</p>${field("Pinned image ID", `<input name="imageId" required readonly value="${esc(descriptor.imageId)}">`)}<div class="input-row">${field("Permitted viewpoint", `<select name="view">${options(["player", "reader", "developer", "author"])}</select>`)}${field("Reveal through", '<input type="number" name="reveal" min="0" value="1" required>')}</div>${field("Permitted fields", '<input name="fields" value="id,title,text" required>')}${field("Maximum records", '<input type="number" name="limit" min="1" max="100" value="40" required>')}<label class="chip-check"><input type="checkbox" required> I approve this image and payload scope.</label><div class="actions"><button class="primary">Authorize scope</button>${button("oci-run", "Run approved image", "secondary", id)}${button("oci-revoke", "Revoke approval", "small", id)}</div><p id="approval-status" role="status"></p></form>`,
    );
    return;
  }
  const result = await api(
    "extensions/" +
      encodeURIComponent(id) +
      "/view?" +
      qs({ branch: ctx.branch, view: ctx.view, reveal: ctx.reveal }),
  );
  const cols = Array.from(
    new Set<string>(result.rows.flatMap((r: any) => Object.keys(r))),
  );
  const table = result.rows.length
    ? `<div class="table-wrap"><table><thead><tr>${cols.map((k) => `<th>${esc(k)}</th>`).join("")}</tr></thead><tbody>${result.rows.map((r: any) => `<tr>${cols.map((k) => `<td>${esc(typeof r[k] === "object" ? JSON.stringify(r[k]) : r[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
    : empty("No matching records in this view.");
  dialog(row(id)?.title || "Custom view", table);
}
export function customViews() {
  const views = rows().filter(
    (r) =>
      r.kind === "Extension" &&
      [
        "worldroom.view/1",
        "worldroom.oci-view/1",
        "worldroom.oci-check/1",
      ].includes(r.contract),
  );
  return `<div class="actions">${button("define-extension", "Define custom view", "small")}${views.map((r) => button("run-extension", r.title, "secondary", r.id)).join("")}</div>`;
}
export function exchangeDialog() {
  const history = ctx.data!.history || [];
  dialog(
    "Exchange branch changes",
    `<h3>Export changes after a shared revision</h3><form id="exchange-export">${field("Common starting revision", `<select name="baseRev" required>${history.map((h) => opt(h.revision, (h.message || "World created") + " · " + short(h.revision))).join("")}</select>`)}<button class="secondary">Prepare owner change bundle</button><div id="exchange-link"></div></form><hr><h3>Import a collaborator's change bundle</h3><form id="exchange-import">${field("Bundle", '<input type="file" name="file" accept=".zip,application/zip" required>')}${field("New branch name", '<input name="name" required>')}<p class="hint">Exchange bundles contain private owner changes. Review the imported branch before adoption.</p><button class="primary">Import as a branch</button></form>`,
  );
}
export async function exportBundle(form: HTMLFormElement) {
  const f = dataOf(form);
  document.querySelector("#exchange-link")!.innerHTML =
    `<div class="actions"><a class="secondary" download href="/v1/exchange?${esc(qs({ branch: ctx.branch, baseRev: f.baseRev }))}">Download change bundle</a></div>`;
}
export async function importBundle(form: HTMLFormElement) {
  const f = dataOf(form),
    file = new FormData(form).get("file") as File;
  if (file.size > 64 * 1024 * 1024) throw Error("The bundle exceeds 64 MB.");
  await api("exchange/import?" + qs({ name: f.name.trim() }), file);
  close();
  await refresh();
  notify("Change bundle imported into its own branch.");
}
export function scenarioControls() {
  const models = rows().filter((r) => r.kind === "ScenarioModel");
  return (
    field(
      "Scenario model",
      `<select id="scenario-model" name="model">${opt("", "Licensed bench capacity")}${models.map((r) => opt(r.id, r.title)).join("")}</select>`,
    ) + `<div id="scenario-parameters">${modelParameters("")}</div>`
  );
}
export function modelParameters(id: string) {
  const model = row(id);
  if (model)
    return `<p class="hint">${esc(model.text || "Enter the values this model declares. Missing values stay unknown.")}</p>${Object.entries(
      model.parameters || {},
    )
      .map(([name, spec]: [string, any]) =>
        field(
          name + (spec?.unit ? " · " + spec.unit : ""),
          `<input name="parameter:${esc(name)}" type="number" step="any">`,
        ),
      )
      .join("")}`;
  const registers = rows().filter((r) => Array.isArray(r.members));
  return (
    field(
      "Licensing register",
      `<select name="register" id="scenario-register">${opt("", "Unknown")}${registers.map((r) => opt(r.id, r.title)).join("")}</select>`,
    ) +
    field(
      "Batches per staffed bench per shift",
      '<input type="number" step="any" min="0" name="rate">',
    ) +
    `<div id="bench-inputs"></div><p class="hint">Assumes listed benches are supplied for a full shift. Results remain exploratory.</p>`
  );
}
export function benchInputs(id: string) {
  const register = row(id);
  if (!register) return "";
  const members = new Set(register.members);
  const entities = rows().filter(
    (r) => members.has(r.id) || r.kind === "Institution" || r.kind === "Entity",
  );
  return `<fieldset><legend>Staffed benches</legend>${entities.map((r) => field(r.title, `<input type="number" name="bench:${esc(r.id)}" min="0" step="1" placeholder="Unknown">`)).join("")}</fieldset>`;
}
export function readScenario(form: HTMLFormElement) {
  const f = dataOf(form);
  const named = (prefix: string) =>
    Object.fromEntries(
      Object.entries(f)
        .filter(([k, v]) => k.startsWith(prefix) && v.trim() !== "")
        .map(([k, v]) => [k.slice(prefix.length), Number(v)]),
    );
  if (f.model) return { model: f.model, values: named("parameter:") };
  const benches = named("bench:");
  return {
    register: f.register,
    benches: Object.keys(benches).length ? benches : null,
    rate: f.rate || null,
  };
}
export function modelDialog() {
  dialog(
    "Declare a scenario model",
    `<form id="model-form">${field("Model name", '<input name="title" required>')}${field("Assumptions (one per line)", '<textarea name="assumptions" required></textarea>')}${field("Outside the model (one per line)", '<textarea name="exclusions"></textarea>')}${field("Parameters (JSON object)", '<textarea name="parameters" required>{"workers":{"unit":"person"},"hours":{"unit":"hour"}}</textarea>')}${field("Output expressions (JSON object)", '<textarea name="outputs" required>{"effort":{"op":"multiply","args":[{"param":"workers"},{"param":"hours"}]}}</textarea>')}<button class="primary">Save scenario model</button></form>`,
  );
}
export async function saveModel(form: HTMLFormElement) {
  const f = dataOf(form);
  await putRecords(
    [
      {
        id: uuid(),
        kind: "ScenarioModel",
        title: f.title,
        parameters: JSON.parse(f.parameters),
        outputs: JSON.parse(f.outputs),
        assumptions: f.assumptions.split("\n").filter(Boolean),
        exclusions: f.exclusions.split("\n").filter(Boolean),
        visibility: "author",
      },
    ],
    "Declare scenario model",
  );
  close();
  await refresh();
}

let staged: { payload: any; branch: string; revision: string } | undefined;
export function fileDialog() {
  dialog(
    "Import source material",
    `<form id="file-preview">${field("Source title", '<input name="title" required>')}${field("Format", `<select name="format">${opt("text", "Plain text")}${opt("markdown", "Markdown")}${opt("json", "JSON source")}${opt("azgaar", "Azgaar map JSON")}</select>`)}${field("File", '<input type="file" name="file" required>')}<p class="hint">Preview the source and choose which interpretations to send to review.</p><button class="primary">Preview import</button></form>`,
  );
}
export async function filePreview(form: HTMLFormElement) {
  const f = dataOf(form),
    file = new FormData(form).get("file") as File;
  const p = await api(
    "import/preview?" + qs({ format: f.format, title: f.title }),
    file,
  );
  importReview(p);
}
function importReview(p: any) {
  staged = { payload: p, branch: ctx.branch, revision: ctx.data!.revision };
  dialog(
    "Review import · " + p.source.title,
    `<form id="file-apply"><h3>Original source</h3><p class="prose">${esc((p.source.text || "").slice(0, 1200))}</p>${(p.warnings || []).map((w: any) => `<p class="guard-text">${esc(w)}</p>`).join("")}<h3>Optional proposals</h3>${(p.candidates || []).map((i: any) => `<label class="chip-check"><input type="checkbox" name="item" value="${esc(i.id)}"><strong>${esc(i.title || i.id)}</strong> ${esc(i.reason || "")}${i.requires?.length ? " · requires " + esc(i.requires.join(", ")) : ""}</label>`).join("") || empty("The file can be kept as source material.")}<div class="actions"><button class="primary">Keep source and propose selected items</button></div></form>`,
  );
}
export async function applyImport(form: HTMLFormElement) {
  if (!staged || ctx.branch !== staged.branch)
    throw Error("Preview this file again in the current branch.");
  const { payload: p, branch } = staged,
    selected = new Set(new FormData(form).getAll("item").map(String));
  const items = p.candidates.filter((i: any) => selected.has(i.id));
  const missing = items.flatMap((i: any) =>
    (i.requires || []).filter((r: string) => !selected.has(r)),
  );
  if (missing.length)
    throw Error(
      "Also select the required items: " + [...new Set(missing)].join(", "),
    );
  const sourceExists = row(p.source.id);
  if (!sourceExists) {
    if (ctx.data!.revision !== staged.revision)
      throw Error("The branch changed. Preview the import again.");
    await putRecords([p.source], "Keep imported source");
    await refresh();
  }
  const source =
    row(p.source.id) ||
    (
      await api(
        "objects/" +
          encodeURIComponent(p.source.id) +
          "?" +
          qs({ branch: ctx.branch }),
      )
    ).record;
  if (items.length)
    await api("proposals", {
      branch,
      baseRev: ctx.data!.revision,
      key: "import-" + p.source.id,
      title: "Interpret " + source.title,
      items: items.map((i: any) => ({
        ...i,
        reads: { ...i.reads, [source.id]: source.version },
        ops: i.ops.map((op: any) => {
          const rec = op.record,
            loc = rec?.sourceLocator,
            points = [...(source.text || "")];
          if (
            !rec ||
            !Number.isInteger(loc?.start) ||
            !Number.isInteger(loc?.end) ||
            loc.start < 0 ||
            loc.end > points.length
          )
            return op;
          return {
            ...op,
            record: {
              ...rec,
              anchors: [
                {
                  sourceId: source.id,
                  version: source.version,
                  start: loc.start,
                  end: loc.end,
                  quote: points.slice(loc.start, loc.end).join(""),
                },
              ],
            },
          };
        }),
      })),
    });
  staged = undefined;
  close();
  await refresh();
  notify(
    items.length
      ? "Source saved and selected items sent to review."
      : "Source saved.",
  );
}

export function fetchSourceDialog() {
  dialog(
    "Fetch a public source",
    `<form id="fetch-source">${field("Source title", '<input name="title" required>')}${field("Public HTTPS address", '<input type="url" required name="url" placeholder="https://example.org/collection">')}<div id="fetch-destination" class="hint">Enter an address to see the outbound destination.</div><label class="chip-check"><input type="checkbox" required> Allow the workroom to request this page from the displayed host.</label><button class="primary">Fetch and preview</button></form>`,
  );
}
export function fetchDestination(form: HTMLFormElement) {
  const el = document.querySelector("#fetch-destination")!;
  try {
    const u = new URL(dataOf(form).url);
    el.textContent =
      u.protocol === "https:"
        ? "Destination: " + u.hostname
        : "Choose an HTTPS address.";
  } catch {
    el.textContent = "Enter a complete HTTPS address.";
  }
  (form.querySelector('input[type="checkbox"]') as HTMLInputElement).checked =
    false;
}
export async function fetchSource(form: HTMLFormElement) {
  const f = dataOf(form),
    url = new URL(f.url);
  if (url.protocol !== "https:") throw Error("Choose an HTTPS address.");
  const p = await api("research/fetch", {
    url: url.href,
    allowedHosts: [url.hostname],
    title: f.title,
    allowEgress: true,
  });
  importReview(p);
}
export async function archiveJob(id?: string, valid?: () => boolean) {
  const j = id
    ? await api("archives/" + encodeURIComponent(id))
    : await api("archives", {});
  if (valid && !valid()) return;
  const progress = j.progress || {},
    complete = ["complete", "completed", "succeeded", "ready"].includes(
      j.status,
    );
  const route = "/v1/archives/" + encodeURIComponent(j.id) + "/download";
  dialog(
    "Owner archive",
    `<div class="flex">${tag(j.status)}${progress.phase ? tag(progress.phase) : ""}</div><p class="hint">${esc(progress.completed ?? 0)}${progress.total != null ? " of " + esc(progress.total) : ""} ${esc(progress.unit || "")}</p>${j.error ? `<p class="guard-text">${esc(j.error)}</p>` : ""}<div class="actions">${complete ? `<a class="primary" href="${esc(route)}" download>Download completed archive</a>` : button("archive-status", "Refresh progress", "secondary", j.id)}${!complete && !["failed", "cancelled"].includes(j.status) ? button("archive-cancel", "Cancel archive", "small", j.id) : ""}</div>`,
  );
  if (!complete && !["failed", "cancelled"].includes(j.status))
    pollDialog((check) => archiveJob(j.id, check));
}
export async function cancelArchive(id: string) {
  await api("archives/" + encodeURIComponent(id) + "/cancel", {});
  await archiveJob(id);
}

export async function approveExtension(form: HTMLFormElement) {
  const f = dataOf(form),
    fields = f.fields
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean),
    id = form.dataset.id!;
  await api("extensions/" + encodeURIComponent(id) + "/authorize", {
    branch: ctx.branch,
    imageId: f.imageId,
    confirm: true,
    view: f.view,
    reveal: Number(f.reveal),
    fields,
    limit: Number(f.limit),
  });
  form.querySelector("#approval-status")!.textContent =
    "Scope approved for this image.";
}
export async function runOci(id: string) {
  const result = await api("extensions/" + encodeURIComponent(id) + "/run", {
    branch: ctx.branch,
  });
  dialog("Extension result", jsonBlock(result));
}

export async function revokeOci(id: string) {
  await api(
    "extensions/" + encodeURIComponent(id) + "/authorize",
    undefined,
    "DELETE",
  );
  close();
  notify("Image approval revoked.");
}
