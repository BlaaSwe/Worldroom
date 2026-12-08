import {
  api,
  button,
  close,
  ctx,
  dataOf,
  dialog,
  empty,
  esc,
  field,
  opt,
  options,
  qs,
  readOnly,
  recordList,
  recordOptions,
  retainedOptions,
  knownRows,
  refresh,
  row,
  short,
  tag,
  uuid,
  type Row,
} from "./core.js";

let pending: {
  branch: string;
  expectedHead: string;
  definition: Row;
  migrations: { id: string; patch: Record<string, unknown> }[];
} | null = null;
const valueTypes = [
  "any",
  "text",
  "number",
  "boolean",
  "quantity",
  "reference",
  "list",
  "object",
  "localizedText",
  "term",
  "date",
  "interval",
];
function typeField(name = "", spec: any = {}) {
  return `<div class="type-field" data-original="${esc(name)}"><label>Property <input name="fieldName" value="${esc(name)}"></label><label>Value type <select name="fieldType" aria-label="Value type">${options(valueTypes, spec.type || "any")}</select></label><label>Unit (quantity)<input name="fieldUnit" value="${esc(spec.unit || "")}"></label><label class="chip-check"><input name="required" type="checkbox" ${spec.required ? "checked" : ""}> Required</label>${button("schema-field-remove", "Remove field", "small")}</div>`;
}
export function definitionFields(kind: string, r?: Row) {
  const base = field(
    "Namespace",
    `<input name="namespace" required value="${esc(r?.namespace || "world")}">`,
  );
  if (kind === "PredicateDef") {
    const matchingTypes = knownRows().filter((x) => x.kind === "TypeDef");
    const typePicker = (name: string, label: string) =>
      field(
        label,
        `<select name="${name}" multiple>${retainedOptions(typeof r?.[name] === "string" ? [r[name]] : r?.[name] || [], matchingTypes)}</select>`,
      );
    return (
      base +
      typePicker("domain", "Subject types (optional)") +
      typePicker("range", "Related object types (optional)") +
      field(
        "Required quantity unit (optional)",
        `<input name="unit" value="${esc(r?.unit || "")}">`,
      ) +
      field(
        "Value type",
        `<select name="valueType">${options(valueTypes, r?.valueType || "any")}</select>`,
      ) +
      field(
        "Allowed values per subject and scope",
        `<select name="cardinality">${options(["many", "one"], r?.cardinality)}</select>`,
      )
    );
  }
  return (
    base +
    '<h3>Custom fields</h3><div id="type-fields">' +
    Object.entries(r?.fields || {})
      .map(([k, v]) => typeField(k, v))
      .join("") +
    "</div>" +
    button("schema-field-add", "Add property", "small")
  );
}
export function addField() {
  document
    .querySelector("#type-fields")
    ?.insertAdjacentHTML("beforeend", typeField());
}
export function definitionValues(
  form: HTMLFormElement,
  kind: string,
  original?: Row,
) {
  const f = dataOf(form),
    fields: Record<string, Record<string, unknown>> = Object.create(null);
  if (kind === "PredicateDef")
    return {
      namespace: f.namespace.trim(),
      valueType: f.valueType,
      cardinality: f.cardinality,
      domain: new FormData(form).getAll("domain"),
      range: new FormData(form).getAll("range"),
      ...(f.unit.trim() ? { unit: f.unit.trim() } : {}),
    };
  for (const slot of form.querySelectorAll<HTMLElement>(".type-field")) {
    const name = slot
      .querySelector<HTMLInputElement>("[name=fieldName]")!
      .value.trim();
    if (!name || name in fields)
      throw Error("Give each property a distinct name.");
    const type =
        slot.querySelector<HTMLSelectElement>("[name=fieldType]")!.value,
      required =
        slot.querySelector<HTMLInputElement>("[name=required]")!.checked;
    const spec = {
      ...original?.fields?.[slot.dataset.original || ""],
      type,
      required,
    };
    const unit = slot
      .querySelector<HTMLInputElement>("[name=fieldUnit]")!
      .value.trim();
    if (unit) spec.unit = unit;
    else delete spec.unit;
    fields[name] = spec;
  }
  return { namespace: f.namespace.trim(), fields };
}
export async function beginSchema(definition: Row) {
  pending = {
    branch: ctx.branch,
    expectedHead: ctx.data!.revision,
    definition,
    migrations: [],
  };
  await preview();
}
async function preview() {
  if (!pending) return;
  const payload = pending,
    result = await api("schema/preview", payload);
  const uses = (result.uses || []) as Row[],
    issues = (result.issues || []) as {
      id: string;
      field: string;
      reason: string;
    }[];
  const globalIssues = issues
    .filter((x) => !uses.some((u) => u.id === x.id))
    .map((x) => esc(x.reason))
    .join(" · ");
  dialog(
    "Review schema change",
    `<h3>${esc(payload.definition.namespace)} · ${esc(payload.definition.title)}</h3><p class="hint">Review existing uses before changing this definition. Leaving a value unknown is valid when the property is optional.</p>${tag(uses.length + " uses")}${tag(result.ready ? "Ready to apply" : "Needs migration")}<p>${globalIssues}</p><form id="schema-migrate">${
      uses
        .map(
          (u) =>
            `<article class="item"><h3>${esc(u.title)}</h3><p>${issues
              .filter((x) => x.id === u.id)
              .map((x) => esc(x.field) + " · " + esc(x.reason))
              .join(
                "<br>",
              )}</p>${field("Changes to " + u.title, `<textarea data-migrate="${esc(u.id)}" spellcheck="false" placeholder='{"property":"author-chosen value"}'>${esc(JSON.stringify(payload.migrations.find((p) => p.id === u.id)?.patch || {}, null, 2))}</textarea>`)}</article>`,
        )
        .join("") || empty("No existing records use this definition.")
    }<div class="actions"><button class="secondary">Preview migration</button>${result.ready ? button("schema-apply", "Apply reviewed migration", "primary") : ""}</div></form><details><summary>Try changes on a separate branch</summary><form id="schema-fork">${field("Experiment name", '<input required name="branch">')}<button class="secondary">Continue in experiment</button></form></details>`,
  );
}
function readPatches(form: HTMLFormElement) {
  return Array.from(
    form.querySelectorAll<HTMLTextAreaElement>("[data-migrate]"),
  ).flatMap((el) => {
    const patch = JSON.parse(el.value.trim() || "{}");
    if (!patch || Array.isArray(patch) || typeof patch !== "object")
      throw Error("Migration edits must be a JSON object.");
    return Object.keys(patch).length
      ? [{ id: el.dataset.migrate!, patch }]
      : [];
  });
}
export async function reviseMigration(form: HTMLFormElement) {
  if (pending) {
    pending.migrations = readPatches(form);
    await preview();
  }
}
export async function applyMigration() {
  if (!pending) return;
  const patches = readPatches(
    document.querySelector<HTMLFormElement>("#schema-migrate")!,
  );
  if (JSON.stringify(patches) !== JSON.stringify(pending.migrations))
    throw Error("Preview the changed migration values first.");
  await api("schema/apply", { ...pending, key: uuid() });
  pending = null;
  close();
  await refresh();
}
export async function forkMigration(form: HTMLFormElement) {
  if (!pending) return;
  const name = dataOf(form).branch.trim();
  const migrations = readPatches(
    document.querySelector<HTMLFormElement>("#schema-migrate")!,
  );
  await api("branches", { name, baseRev: pending.expectedHead });
  pending = { ...pending, branch: name, migrations };
  ctx.branch = name;
  await api("workspace", { lastBranch: name });
  close();
  await refresh();
  await preview();
}
export function identityDialog(id: string) {
  const r = row(id);
  if (!r) return;
  dialog(
    "Merge duplicate identities",
    `<p>Preview records that refer to <b>${esc(r.title)}</b>. Historical versions retain their original identities.</p><form id="identity-preview" data-source="${esc(id)}">${field("Retain this identity", `<select name="targetId" required>${recordOptions()}</select>`)}<button class="secondary">Preview affected references</button></form>`,
  );
}
let pair: {
  branch: string;
  expectedHead: string;
  source: string;
  target: string;
} | null = null;
export async function identityPreview(form: HTMLFormElement) {
  pair = {
    branch: ctx.branch,
    expectedHead: ctx.data!.revision,
    source: form.dataset.source!,
    target: dataOf(form).targetId,
  };
  const r = await api("identities/preview", pair);
  dialog(
    "Review identity merge",
    `<h3>${esc(row(pair.source)?.title)} → ${esc(row(pair.target)?.title)}</h3><p>${(r.affected || []).length} affected records</p><ul>${(r.affected || []).map((a: any) => "<li>" + esc(a.title) + "</li>").join("")}</ul><p class="hint">The source becomes a redirect. Review the surviving record before publishing.</p>${button("merge-identity", "Merge reviewed identities", "primary")}`,
  );
}
export async function mergeIdentity() {
  if (pair) {
    await api("identities/merge", { ...pair, key: uuid() });
    pair = null;
    close();
    await refresh();
  }
}
export function assertionFilters() {
  return `<details class="pane"><summary>Query assertions</summary><form id="assertions-form"><div class="input-row">${field("Meaning", `<select name="mode">${opt("", "All meanings")}${options(["world", "belief", "testimony", "rumour", "propaganda", "knowledge", "analogy", "preference", "possibility", "hypothesis", "constraint"])}</select>`)}${field("Editorial status", `<select name="editorial">${opt("", "All statuses")}${options(["accepted", "proposed", "rejected", "superseded"])}</select>`)}</div>${["subject", "holder", "continuity", "predicate"].map((k) => field("Filter " + k, `<select name="${k}">${recordOptions("", "Any")}</select>`)).join("")}<button class="secondary">Find assertions</button></form><div id="assertions-results"></div></details>`;
}
export async function assertions(form: HTMLFormElement, offset = 0) {
  const f = Object.fromEntries(
    Object.entries(dataOf(form)).filter(([, v]) => v),
  );
  const result = await api(
    "assertions?" +
      qs({
        ...f,
        branch: ctx.branch,
        view: ctx.view,
        reveal: ctx.reveal,
        revealTrack: ctx.revealTrack || undefined,
        offset,
        limit: 50,
      }),
  );
  const node = document.querySelector("#assertions-results");
  if (!node) return;
  node.innerHTML =
    recordList(result.records, "No assertions match this query.") +
    `<div class="actions">${tag(result.total + " matching assertions")}${offset ? button("query-page", "Previous matches", "small", String(Math.max(offset - 50, 0))) : ""}${offset + 50 < result.total ? button("query-page", "More matches", "small", String(offset + 50)) : ""}</div>`;
}
export async function archives() {
  const node = document.querySelector("#archived-branches");
  if (!node || readOnly()) return;
  const result = await api("branches/archived");
  if (!node.isConnected) return;
  node.innerHTML =
    Object.entries(result.branches)
      .map(
        ([name, rev]) =>
          `<article class="item"><h3>${esc(name)}</h3><span class="subline">Archived at ${esc(short(rev))}</span>${button("unarchive-branch", "Restore branch name", "small", name)}</article>`,
      )
      .join("") || empty("No archived branches.");
}
export function archivePreview(branch: string) {
  dialog(
    "Archive named experiment",
    `<p>${esc(branch)} will leave the branch list. Its revision history remains available for restoration.</p>${button("archive-branch-confirm", "Archive this branch", "primary", branch)}`,
  );
}
export async function archiveBranch(branch: string, restore: boolean) {
  await api("branches/" + (restore ? "unarchive" : "archive"), {
    branch,
    ...(restore ? {} : { expectedHead: ctx.data!.branches[branch] }),
  });
  close();
  await refresh();
}
