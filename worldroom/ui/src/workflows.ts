import { fillRuns } from "./runs.js";
import { productionPanel } from "./editions.js";
import { readScenario, scenarioControls } from "./advanced.js";
import {
  api,
  HttpError,
  button,
  close,
  ctx,
  dataOf,
  date,
  dialog,
  empty,
  esc,
  field,
  heading,
  jsonBlock,
  notify,
  opt,
  options,
  qs,
  readOnly,
  recordList,
  refresh,
  row,
  rows,
  section,
  short,
  tag,
  uuid,
} from "./core.js";

const itemTitle = (i: any) =>
  i.title ||
  i.ops?.map((o: any) => o.record?.title || o.id).join(" + ") ||
  i.id;
export function review() {
  const props = ctx.data!.proposals || [];
  const inbox = props
    .slice()
    .reverse()
    .map((p) => {
      const count = p.items?.length || 0;
      const pending = p.items?.some((i: any) => i.status === "proposed");
      const status = pending
        ? p.freshness === "stale"
          ? "Needs recheck"
          : "Awaiting review"
        : "Reviewed";
      return `<article class="item proposal-row">
      <div><h3>${esc(p.title)}</h3>
      <p class="subline">${esc(p.actor)} · ${count} ${count === 1 ? "change" : "changes"} · Revision ${esc(short(p.baseRev))}</p></div>
      <div class="proposal-actions">${tag(status)}${button("review-details", "Review items", "secondary", p.id)}</div>
    </article>`;
    })
    .join("");
  return (
    heading(
      "Review",
      "Follow a proposal back to its sources and decide on each change.",
    ) +
    '<div class="review-layout">' +
    section(
      "Proposals",
      inbox ||
        empty(
          "Select a passage to suggest an interpretation or connect an agent.",
        ),
    ) +
    section(
      "Recorded decisions",
      recordList(rows().filter((r) => r.kind === "Decision")),
    ) +
    "</div>"
  );
}
export function reviewDetails(id: string) {
  const p = ctx.data!.proposals.find((x) => x.id === id);
  if (!p) throw Error("Proposal unavailable.");
  dialog(
    p.title,
    `<form id="review-form" data-id="${esc(id)}"><p class="hint">Submitted by ${esc(p.actor)} at ${esc(short(p.baseRev))} · ${esc(p.freshness)}</p>${p.freshness === "stale" ? button("changed-premises", "Compare changed premises", "secondary", p.id) : ""}${p.items.map((i: any) => `<article class="item"><h3>${esc(itemTitle(i))}</h3>${tag(i.status)}${i.validation?.ready === false ? `<p class="guard-text">Acceptance blocked: ${esc((i.validation.issues || []).map((x: any) => x.reason || x.code).join(" · "))}</p>` : ""}${(i.changed || []).length ? `<p class="guard-text">Changed since submission: ${esc(i.changed.map((x: string) => row(x)?.title || x).join(", "))}</p>` : ""}<p>${esc(i.reason || i.ops?.[0]?.record?.text || "")}</p><details><summary>Evidence, prerequisites and operations</summary>${jsonBlock({ reads: i.reads, requires: i.requires, operations: i.ops })}</details>${["proposed", "duplicate-rejection", "rejected"].includes(i.status) ? field("Decision", `<select name="${esc(i.id)}">${opt("", "Leave pending")}${i.validation?.ready === false ? "" : opt("accept", i.status !== "proposed" ? "Reopen and accept" : "Accept")}${opt("reject", "Reject")}</select>`) : ""}</article>`).join("")}${field("Decision note", '<textarea name="reason"></textarea>')}<div class="actions"><button class="primary">Record selections</button>${p.freshness === "stale" ? button("rebase", "Check against current revision", "secondary", id) : ""}</div></form>`,
  );
}
export async function reviewForm(form: HTMLFormElement) {
  const p = ctx.data!.proposals.find((x) => x.id === form.dataset.id),
    f = dataOf(form),
    accept: string[] = [],
    reject: string[] = [];
  let reopen = false;
  for (const i of p.items) {
    if (f[i.id] === "accept") accept.push(i.id);
    if (f[i.id] === "reject") reject.push(i.id);
    if (
      f[i.id] === "accept" &&
      ["rejected", "duplicate-rejection"].includes(i.status)
    )
      reopen = true;
  }
  if (!(accept.length + reject.length))
    throw Error("Choose at least one decision.");
  await api("review", {
    branch: ctx.branch,
    expectedHead: ctx.data!.revision,
    key: uuid(),
    proposal: p.id,
    accept,
    reject,
    reopen,
    reason: f.reason,
  });
  close();
  await refresh();
  notify("Review recorded.");
}
export async function rebase(id: string) {
  await api("proposals/" + encodeURIComponent(id) + "/rebase", {
    branch: ctx.branch,
    expectedHead: ctx.data!.revision,
    key: uuid(),
  });
  close();
  await refresh();
  notify("Rebased proposal ready for review.");
}
export function experiments() {
  const branches = Object.keys(ctx.data!.branches || {}).sort(
    (a, b) =>
      Number(b === ctx.branch) - Number(a === ctx.branch) || a.localeCompare(b),
  );
  return (
    heading(
      "Experiments",
      "Explore a different world and carry selected changes back.",
      readOnly()
        ? ""
        : '<div class="flex">' +
            button("exchange", "Exchange changes", "secondary") +
            button("fork", "New experiment", "primary") +
            "</div>",
    ) +
    '<div class="experiment-layout"><div class="stack">' +
    section(
      "Named branches",
      branches
        .map(
          (name) =>
            `<article class="item"><div class="flex space"><h3>${esc(name)}</h3>${tag(name === ctx.branch ? "Open" : "Experiment")}</div><span class="subline">Revision ${esc(short(ctx.data!.branches[name]))}</span>${name === ctx.branch ? "" : `<div class="actions">${button("switch-branch", "Open branch", "small", name)}${button("compare-branch", "Compare with " + ctx.branch, "secondary", name)}${name !== "main" ? button("archive-branch", "Archive experiment", "small", name) : ""}</div>`}</article>`,
        )
        .join("") || empty("No branch information in this view."),
    ) +
    section("Archived experiments", '<div id="archived-branches"></div>') +
    section("Revision bookmark", '<div id="bookmark"></div>') +
    "</div>" +
    section(
      "Revision history",
      (ctx.data!.history || [])
        .map(
          (h) =>
            `<article class="item"><h3>${esc(h.message || "World created")}</h3><span class="subline">${esc(date(h.created_at))} · ${esc(h.actor)} · ${esc(short(h.revision))}</span>${h.revision !== ctx.data!.revision ? `<div class="actions">${button("history-view", "Inspect revision", "small", h.revision)}${button("restore-preview", "Restore this state", "small", h.revision)}</div>` : ""}</article>`,
        )
        .join("") || empty("No history available."),
    ) +
    "</div>"
  );
}
export function forkDialog() {
  dialog(
    "New experiment",
    `<form id="fork-form">${field("Branch name", '<input required name="name" maxlength="70" placeholder="Open Kiln">')}${field("Starting revision", `<select name="baseRev">${ctx.data!.history.map((h) => opt(h.revision, (h.message || "World created") + " · " + short(h.revision), h.revision === ctx.data!.revision)).join("")}</select>`)}<button class="primary">Create branch</button></form>`,
  );
}
export async function fork(form: HTMLFormElement) {
  const f = dataOf(form);
  await api("branches", { name: f.name.trim(), baseRev: f.baseRev });
  ctx.branch = f.name.trim();
  await api("workspace", { lastBranch: ctx.branch });
  close();
  await refresh();
  notify("Opened the new experiment.");
}
let lastPreview: any;
export async function comparison(
  source: string,
  selected?: string[],
  baseline?: string,
) {
  let p;
  try {
    p = await api("adoptions/preview", {
      source,
      ...(baseline ? { baseline } : {}),
      target: ctx.branch,
      selected: selected || [],
    });
  } catch (error) {
    if (!(error instanceof HttpError) || error.code !== "MERGE_BASE_REVIEW")
      throw error;
    const bases = error.details?.bases || [];
    dialog(
      "Review common ancestors",
      `<p>These branches share several equally recent ancestors. Select the historical baseline for this comparison.</p><form id="choose-baseline" data-source="${esc(source)}">${field("Comparison baseline", `<select name="baseline" required>${opt("", "Choose a revision")}${bases.map((r: string) => opt(r, (ctx.data!.history.find((h) => h.revision === r)?.message || "Historical revision") + " · " + r)).join("")}</select>`)}<button class="secondary">Compare against selected baseline</button></form>`,
    );
    return;
  }
  lastPreview = { ...p, chosenBaseline: baseline };
  dialog(
    "Adopt changes from " + source,
    `<form id="compare-form" data-source="${esc(source)}" data-baseline="${esc(baseline || "")}"><p class="hint">Common ancestor ${esc(short(p.base))} · target ${esc(short(p.targetHead))} · source ${esc(short(p.sourceHead))}</p>${p.items.length ? p.items.map((i: any) => `<label class="chip-check"><input type="checkbox" name="selected" value="${esc(i.id)}" ${p.selected.includes(i.id) ? "checked" : ""}><b>${esc(itemTitle(i))}</b>${i.requires?.length ? ` · requires ${esc(i.requires.join(", "))}` : ""}</label>`).join("") : empty("No outstanding changes.")}${p.required.length ? `<p class="guard-text">Also select ${esc(p.required.map((id: string) => itemTitle(p.items.find((i: any) => i.id === id) || { id })).join(", "))} to satisfy the prerequisites.</p>` : ""}${p.conflicts.length ? `<h3>Conflicts to resolve</h3>${jsonBlock(p.conflicts)}` : ""}<details><summary>Change details</summary>${jsonBlock(p.items)}</details><div class="actions"><button class="secondary">Preview selection</button>${p.ready ? button("adopt", "Adopt reviewed selection", "primary") : ""}</div></form>`,
  );
}
export async function adopt() {
  const p = lastPreview,
    form = document.querySelector<HTMLFormElement>("#compare-form")!;
  const current = new FormData(form).getAll("selected").map(String).sort();
  if (
    !p?.ready ||
    JSON.stringify(current) !== JSON.stringify([...p.selected].sort())
  )
    throw Error("Preview your current selection first.");
  await api("adoptions", {
    target: p.target,
    source: p.source,
    expectedHead: p.targetHead,
    sourceHead: p.sourceHead,
    selected: p.selected,
    preview: p.preview,
    ...(p.chosenBaseline ? { baseline: p.chosenBaseline } : {}),
    digest: p.digest,
    key: uuid(),
  });
  close();
  await refresh();
  notify("Selected changes adopted.");
}
export async function historical(rev: string, restore = false) {
  const past = await api(
    "state?" +
      qs({
        branch: ctx.branch,
        revision: rev,
        view: ctx.view,
        reveal: ctx.reveal,
      }),
  );
  if (past.revision !== rev) throw Error("Historical revision unavailable.");
  const incoming = new Map<string, any>(
    past.records.map((r: any) => [r.id, r]),
  );
  const current =
    restore && ctx.data!.paged
      ? (
          await api(
            "state?" + qs({ branch: ctx.branch, revision: ctx.data!.revision }),
          )
        ).records
      : rows();
  const removed = current.filter((r: any) => !incoming.has(r.id)),
    versions = new Map(current.map((r: any) => [r.id, r.version])),
    changed = past.records.filter((r: any) => versions.get(r.id) !== r.version);
  dialog(
    restore ? "Restore a previous state" : "Historical revision",
    `<p class="hint">Revision ${esc(short(rev))}. ${restore ? "Restoring writes a new revision and keeps this history." : "Read-only snapshot."}</p>${restore ? `<h3>Added or changed</h3>${jsonBlock(changed.map((r: any) => ({ title: r.title, kind: r.kind })))}<h3>Removed from current state</h3>${jsonBlock(removed.map((r: any) => r.title))}<div class="actions">${button("restore", "Restore reviewed state", "primary", rev)}</div>` : `<form id="past-record" data-rev="${esc(rev)}">${field("Historical record", `<select name="id" required>${opt("", "Choose a record")}${past.records.map((r: any) => opt(r.id, r.title + " · " + r.kind)).join("")}</select>`)}<button class="secondary">Inspect historical record</button></form>`}`,
  );
}
export async function pastRecord(form: HTMLFormElement) {
  const revision = form.dataset.rev!,
    id = dataOf(form).id;
  const past = (
    await api(
      "objects/" +
        encodeURIComponent(id) +
        "?" +
        qs({ branch: ctx.branch, revision }),
    )
  ).record;
  const current = await api(
    "objects/" +
      encodeURIComponent(id) +
      "?" +
      qs({ branch: ctx.branch, revision: ctx.data!.revision }),
  )
    .then((x) => x.record)
    .catch((error) => {
      if (error instanceof HttpError && error.status === 404) return null;
      throw error;
    });
  const changed = past.version !== current?.version;
  dialog(
    "Historical record · " + past.title,
    `<h3>Selected version</h3><p class="subline">Revision ${esc(short(revision))}</p><p class="prose">${esc(past.text || "")}</p><details><summary>All selected fields</summary>${jsonBlock(past)}</details><h3>Current version</h3><p class="prose">${esc(current?.text || (current ? "No wording" : "Absent from the current revision"))}</p><details><summary>All current fields</summary>${jsonBlock(current || null)}</details>${changed && !readOnly() ? button("restore-one", "Restore only this record", "primary", JSON.stringify([revision, id])) : tag("Versions match")}`,
  );
}
export async function restoreOne(encoded: string) {
  const [revision, id] = JSON.parse(encoded);
  await api("restore/record", {
    branch: ctx.branch,
    expectedHead: ctx.data!.revision,
    key: uuid(),
    revision,
    id,
  });
  close();
  await refresh();
  notify("Historical record restored in a new revision.");
}
export async function restore(revision: string) {
  await api("restore", {
    branch: ctx.branch,
    expectedHead: ctx.data!.revision,
    revision,
    key: uuid(),
  });
  close();
  await refresh();
  notify("Restored as a new revision.");
}
export function systems() {
  const sys = rows().filter((r) =>
    [
      "Rule",
      "Process",
      "Exception",
      "ScenarioRun",
      "Finding",
      "PredicateDef",
    ].includes(r.kind),
  );
  return (
    heading(
      "World systems",
      "Describe a process, check a declared rule or explore a conditional result.",
    ) +
    `<div class="workspace-grid"><div class="stack">${section("Processes and rules", recordList(sys) + (readOnly() ? "" : `<div class="actions">${button("new", "Add process", "secondary", "Process")}${button("rule", "Declare rule", "small")}${button("model", "Define scenario model", "small")}${button("new", "Declare exception", "small", "Exception")}</div>`))}${section("Declared checks", `<p class="hint">Only explicit rules and single-valued predicates are evaluated.</p><div class="actions">${button("checks", "Run checks", "primary")}${button("investigate", "Investigate with AI", "secondary")}</div><div id="check-results"></div>`)}</div>${section("Capacity scenario", `<form id="scenario-form">${scenarioControls()}<button class="primary">Run scenario</button></form><div id="scenario-result"></div>`)}</div>${section("Saved scenarios", '<div id="saved-runs"></div>')}`
  );
}
export function ruleDialog() {
  dialog(
    "Declare a constraint",
    `<form id="rule-form">${field("Rule name", '<input name="title" required>')}<div class="input-row">${field("Target kind", '<input name="kind" required value="Entity">')}${field("Field", '<input name="field" required>')}</div>${field("Check", `<select name="op">${options(["exists", "equals", "atMost", "atLeast"])}</select>`)}${field("Comparison value (JSON)", '<input name="value" placeholder="10">')}${field("Unit (optional)", '<input name="unit">')}<label><input type="checkbox" name="complete"> The field is required and omissions violate this rule.</label><div class="actions"><button class="primary">Save rule</button></div></form>`,
  );
}
export async function checks() {
  const b = await api("checks", {
    branch: ctx.branch,
    revision: ctx.data!.revision,
    view: ctx.view,
    reveal: ctx.reveal,
    ...(ctx.revealTrack ? { revealTrack: ctx.revealTrack } : {}),
  });
  const el = document.querySelector("#check-results");
  if (el)
    el.innerHTML = `<p class="hint">${esc(b.coverage)} · ${esc(b.checked)} checks</p>${(b.results || []).map((r: any) => `<article class="item">${tag(r.status)} <b>${esc(r.title || row(r.rule)?.title || r.rule)}</b><p>${esc(r.reason)}</p><span class="subline">${esc((r.witnesses || []).map((id: string) => row(id)?.title || id).join(", "))}</span></article>`).join("")}`;
}
export async function scenario(form: HTMLFormElement) {
  const parameters = readScenario(form);
  const r = await api("scenarios", {
    branch: ctx.branch,
    revision: ctx.data!.revision,
    view: ctx.view,
    reveal: ctx.reveal,
    ...(ctx.revealTrack ? { revealTrack: ctx.revealTrack } : {}),
    parameters,
  });
  document.querySelector("#scenario-result")!.innerHTML =
    `<h3>Scenario result</h3>${tag(r.status || "Recorded")}${jsonBlock(r)}`;
  await fillRuns();
}
export function publish() {
  return (
    heading(
      "Publish and recover",
      "Prepare a publication for a particular audience or preserve your complete project.",
    ) +
    `<div class="workspace-grid">${section("Publish a view", `<form id="export-form"><div id="edition-selection"></div><div class="input-row">${field("Presentation", `<select name="profile">${options(["book", "campaign", "game"])}</select>`)}${field("Audience", `<select name="view">${options(readOnly() ? [ctx.view] : ["reader", "player", "gm", "developer", "collaborator", "author"], readOnly() ? ctx.view : "reader")}</select>`)}</div><div class="input-row">${field("Reveal through", `<input type="number" name="reveal" min="0" required value="${ctx.reveal}">`)}${field("Reveal track", `<input name="revealTrack" maxlength="160" value="${esc(ctx.revealTrack)}" placeholder="Default" ${readOnly() ? "readonly" : ""}>`)}${field("Format", `<select name="format">${opt("markdown", "Markdown") + opt("html", "HTML") + opt("json", "JSON") + opt("manifest", "Publication manifest (JSON)") + opt("bundle", "Portable publication (ZIP)")}</select>`)}</div><div class="actions"><button class="primary">Preview publication</button></div></form><div id="export-preview"></div>`)}${readOnly() ? "" : section("Owner archive", `<p>A complete archive includes every branch, private sources, artwork and rejected ideas.</p><div class="actions"><a href="/v1/archive" class="secondary" download>Download owner archive</a>${button("archive-start", "Prepare with progress", "secondary")}</div><p class="hint">Restore an archive into a fresh project directory using the local launcher.</p>`)}</div>${productionPanel()}`
  );
}
export async function previewExport(form: HTMLFormElement) {
  const f = dataOf(form),
    bundle = f.format === "bundle";
  const values = {
    ...f,
    ...(form.dataset.adaptation ? { adaptation: form.dataset.adaptation } : {}),
    branch: ctx.branch,
    ...(readOnly() ? { view: ctx.view } : { revision: ctx.data!.revision }),
  };
  const link = "export?" + qs(values),
    preview = bundle ? "export?" + qs({ ...values, format: "manifest" }) : link;
  const node = document.querySelector<HTMLElement>("#export-preview")!,
    epoch = ctx.epoch;
  const res = await fetch("/v1/" + preview);
  if (!res.ok) throw Error("Export failed: " + res.status);
  const txt = await res.text();
  if (epoch !== ctx.epoch || !form.isConnected || !node.isConnected) return;
  node.innerHTML = `<div class="actions"><a class="secondary" href="/v1/${esc(link)}" download>${bundle ? "Download publication ZIP" : "Download this publication"}</a></div>${bundle ? "<h3>Included records and assets</h3>" : ""}<pre>${esc(txt)}</pre>`;
}

export async function bookmarkInfo() {
  const n = document.querySelector("#bookmark");
  if (!n || readOnly()) return;
  const status = await api("workspace"),
    rev = status.bookmarks?.[ctx.branch];
  if (!n.isConnected) return;
  const list = ctx.data!.history || [],
    found = list.findIndex((h) => h.revision === rev);
  n.innerHTML =
    (rev
      ? `<p>Bookmarked revision ${esc(short(rev))}.</p>${
          found === 0
            ? empty("You are at this bookmark.")
            : found < 0
              ? empty(
                  "The bookmark is outside this page of history. Inspect the saved revision to compare.",
                )
              : "<ul>" +
                list
                  .slice(0, found)
                  .map((h) => "<li>" + esc(h.message) + "</li>")
                  .join("") +
                "</ul>"
        }${button("history-view", "Inspect bookmark", "small", rev)}`
      : empty("Mark a revision to see what changed on your next visit.")) +
    button("bookmark", "Bookmark current revision", "secondary");
}
export async function setBookmark() {
  await api("workspace", {
    bookmark: { branch: ctx.branch, revision: ctx.data!.revision },
  });
  await bookmarkInfo();
}
