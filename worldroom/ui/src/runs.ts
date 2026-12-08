import {
  api,
  button,
  close,
  ctx,
  dataOf,
  date,
  dialog,
  empty,
  esc,
  field,
  jsonBlock,
  notify,
  opt,
  qs,
  readOnly,
  row,
  short,
  tag,
  uuid,
} from "./core.js";

interface Run {
  id: string;
  mechanism: string;
  revision: string;
  status: string;
  parameters: Record<string, any>;
  assumptions: string[];
  unchecked: string[];
  missing: string[];
  output: Record<string, any> | null;
  at?: string;
  view?: string;
}
let runs: Run[] = [];
function name(r: Run) {
  return (
    row(r.parameters?.model)?.title ||
    (r.mechanism === "licensed-bench-capacity/1"
      ? "Licensed bench capacity"
      : r.mechanism)
  );
}
function label(r: Run) {
  return (
    name(r) +
    " · " +
    r.status +
    " · " +
    (r.at ? date(r.at) + " · " : "") +
    short(r.id)
  );
}
function summary(r: Run) {
  const values = r.output
    ? Object.entries(r.output)
        .map(
          ([k, v]) =>
            '<div class="item"><b>' +
            esc(k) +
            "</b> " +
            (typeof v === "object" ? jsonBlock(v) : esc(v)) +
            "</div>",
        )
        .join("")
    : empty("Unresolved inputs: " + (r.missing || []).join(", "));
  return (
    "<h3>" +
    esc(name(r)) +
    "</h3>" +
    tag(r.status) +
    '<span class="subline">Source revision ' +
    esc(short(r.revision)) +
    "</span><h4>Result</h4>" +
    values +
    "<h4>Parameters</h4>" +
    jsonBlock(r.parameters) +
    "<h4>Assumptions</h4><p>" +
    esc(r.assumptions.join(" · ") || "None declared") +
    "</p><h4>Outside this model</h4><p>" +
    esc(r.unchecked.join(" · ") || "None declared") +
    "</p>"
  );
}
export async function fillRuns() {
  if (readOnly()) return;
  const node = document.querySelector("#saved-runs");
  if (!node) return;
  const result = await api("reports?" + qs({ branch: ctx.branch }));
  if (!node.isConnected) return;
  runs = result.scenarios.slice().reverse();
  if (!runs.length) {
    node.innerHTML = empty("No saved scenario runs on this branch.");
    return;
  }
  const choices = (selected: number) =>
    runs.map((r, i) => opt(r.id, label(r), i === selected)).join("");
  node.innerHTML =
    (runs.length > 1
      ? '<form id="compare-runs"><div class="input-row">' +
        field("First run", '<select name="first">' + choices(1) + "</select>") +
        field(
          "Second run",
          '<select name="second">' + choices(0) + "</select>",
        ) +
        '</div><button class="secondary">Compare saved runs</button></form>'
      : "") +
    runs
      .map(
        (r) =>
          '<article class="item"><h3>' +
          esc(name(r)) +
          '</h3><span class="subline">' +
          esc(label(r)) +
          '</span><div class="actions">' +
          button("scenario-details", "Inspect saved run", "small", r.id) +
          (r.output && r.view === "author"
            ? button("scenario-choice", "Propose a result", "small", r.id)
            : "") +
          "</div></article>",
      )
      .join("");
}
function run(id: string) {
  const r = runs.find((x) => x.id === id);
  if (!r) throw Error("This run is unavailable on the current branch.");
  return r;
}
export function details(id: string) {
  dialog("Saved scenario", summary(run(id)));
}
export async function compare(form: HTMLFormElement) {
  const f = dataOf(form);
  if (f.first === f.second) throw Error("Choose two different runs.");
  dialog(
    "Compare scenario runs",
    '<div class="run-comparison"><section><h2>First run</h2>' +
      summary(run(f.first)) +
      "</section><section><h2>Second run</h2>" +
      summary(run(f.second)) +
      "</section></div>",
  );
}
export function choice(id: string) {
  const r = run(id);
  if (!r.output) throw Error("This run has no calculated output.");
  const names =
    r.mechanism === "licensed-bench-capacity/1"
      ? ["amount"]
      : Object.keys(r.output);
  dialog(
    "Propose a scenario result",
    '<p class="hint">The review item retains its starting revision, assumptions and selected output.</p><form id="scenario-choice" data-id="' +
      esc(id) +
      '">' +
      field(
        "Calculated output",
        '<select name="selection">' +
          names
            .map((k) => opt(k, k + " · " + JSON.stringify(r.output![k])))
            .join("") +
          "</select>",
      ) +
      field(
        "Proposed interpretation",
        '<textarea required name="text" placeholder="Under the recorded assumptions…"></textarea>',
      ) +
      '<button class="primary">Send result to review</button></form>',
  );
}
export async function propose(form: HTMLFormElement) {
  const f = dataOf(form);
  await api("scenarios/" + encodeURIComponent(form.dataset.id!) + "/propose", {
    branch: ctx.branch,
    expectedHead: ctx.data!.revision,
    key: uuid(),
    selection: f.selection,
    text: f.text,
  });
  close();
  notify("Scenario result sent to review.");
}
