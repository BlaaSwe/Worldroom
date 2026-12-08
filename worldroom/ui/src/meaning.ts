import {
  dataOf,
  esc,
  field,
  knownRows,
  opt,
  options,
  recordOptions,
  retainedOptions,
  type Row,
} from "./core.js";
export function scopeFields(r?: Row) {
  const v = r?.valid || {};
  return `<details><summary>Validity and authority</summary>${field("Continuity", `<select name="continuity">${recordOptions(r?.continuity, "Unspecified")}</select>`)}<div class="input-row">${field("Polarity", `<select name="polarity">${opt("", "Unspecified", !r?.polarity)}${options(["positive", "negative"], r?.polarity)}</select>`)}${field("Validity representation", `<select name="validKind">${opt("", "Unspecified", !v.kind)}${options([...new Set(["all", "point", "interval", "relative", "unknown", ...(v.kind ? [v.kind] : [])])], v.kind)}</select>`)}</div>${field("Original time description", `<input name="timeText" value="${esc(v.sourceText)}">`)}${field(
    "Validity calendar",
    `<select name="calendar">${opt("", "Unspecified")}${retainedOptions(
      v.calendar ? [v.calendar] : [],
      knownRows().filter((x) => x.kind === "Calendar"),
    )}</select>`,
  )}<div class="input-row">${field("Calendar start or point", `<input name="timeStart" type="number" step="any" value="${esc(v.start ?? v.ordinal ?? "")}">`)}${field("Calendar end (exclusive)", `<input name="timeEnd" type="number" step="any" value="${esc(v.end ?? "")}">`)}</div>${field("Dating precision", `<select name="timePrecision">${options(["exact", "approximate", "unknown"], v.precision || "unknown")}</select>`)}</details>`;
}
export function scopeValues(f: Record<string, string>, r?: Row) {
  const values: Record<string, unknown> = {};
  if (f.continuity) values.continuity = f.continuity;
  if (f.polarity) values.polarity = f.polarity;
  if (f.validKind) {
    const v = {
      ...(r?.valid?.kind === f.validKind ? r.valid : {}),
      kind: f.validKind,
      precision: f.timePrecision,
    };
    for (const k of ["start", "end", "ordinal", "calendar", "sourceText"])
      delete v[k];
    if (f.timeText) v.sourceText = f.timeText;
    if (f.calendar) v.calendar = f.calendar;
    if (f.timeStart !== "") {
      if (f.validKind === "point") v.ordinal = Number(f.timeStart);
      else if (f.validKind === "interval") v.start = Number(f.timeStart);
    }
    if (f.timeEnd !== "" && f.validKind === "interval")
      v.end = Number(f.timeEnd);
    if (v.start !== undefined && v.end !== undefined && v.end <= v.start)
      throw Error("The end must follow the start in this calendar.");
    values.valid = v;
  }
  return values;
}
const groups = [
  ["inputs", "Process inputs"],
  ["outputs", "Process outputs"],
  ["participants", "Participants"],
];
function ids(items: any) {
  return Array.isArray(items)
    ? items.flatMap((p: any) => (p && typeof p.ref === "string" ? [p.ref] : []))
    : [];
}
export function processFields(r?: Row) {
  return (
    groups
      .map(([key, label]) =>
        field(
          label,
          `<select name="${key}" multiple>${retainedOptions(ids(r?.[key]), knownRows())}</select>`,
        ),
      )
      .join("") +
    field(
      "Maintenance or renewal",
      `<textarea name="maintenance">${esc(typeof r?.maintenance === "string" ? r.maintenance : "")}</textarea>`,
    )
  );
}
export function processValues(form: HTMLFormElement, r?: Row) {
  const out: Record<string, unknown> = {},
    d = new FormData(form);
  for (const [k] of groups) {
    const prior = r?.[k];
    if (prior !== undefined && !Array.isArray(prior)) {
      if (d.getAll(k).length)
        throw Error(
          "Use the structured properties editor to revise this existing process representation.",
        );
      continue;
    }
    const old = prior || [],
      selected = new Set(d.getAll(k).map(String));
    if (!old.length && !selected.size) continue;
    out[k] = [
      ...old.filter(
        (v: any) => !v || typeof v.ref !== "string" || selected.has(v.ref),
      ),
      ...[...selected]
        .filter((id) => !old.some((v: any) => v?.ref === id))
        .map((ref) => ({ ref })),
    ];
  }
  const f = dataOf(form);
  if (f.maintenance || typeof r?.maintenance === "string")
    out.maintenance = f.maintenance;
  return out;
}
export function exceptionFields(r?: Row) {
  return (
    field(
      "Applicable rule",
      `<select name="ruleId" required>${opt("", "Choose a rule")}${retainedOptions(
        r?.ruleId ? [r.ruleId] : [],
        knownRows().filter((x) => x.kind === "Rule"),
      )}</select>`,
    ) +
    field(
      "Record with an exception",
      `<select name="targetId" required>${recordOptions(r?.targetId)}</select>`,
    ) +
    scopeFields(r)
  );
}
