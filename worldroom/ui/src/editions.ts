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
  notify,
  opt,
  options,
  qs,
  readOnly,
  recordOptions,
  refresh,
  row,
  section,
  short,
  tag,
  uuid,
  type Row,
} from "./core.js";

let editions: Row[] = [];
export function productionPanel() {
  if (readOnly()) return "";
  return section(
    "Production adaptations",
    `<p>Pin an adaptation to the version of a world record it describes.</p><div class="actions">${button("new-edition", "Create adaptation", "secondary")}</div><div id="editions-list"></div>`,
  );
}
export async function fillEditions() {
  if (readOnly()) return;
  const node = document.querySelector("#editions-list");
  if (!node) return;
  const r = await api("adaptations?" + qs({ branch: ctx.branch }));
  if (!node.isConnected) return;
  editions = r.records;
  node.innerHTML =
    editions
      .map(
        (e) =>
          `<article class="item"><div class="flex space"><h3>${esc(e.title)}</h3>${tag(e.needsReview ? "Source changed" : "Pinned")}</div><span class="subline">${esc(e.profile)} · ${esc(e.sourceTitle || "World record")}</span><div class="actions">${button("edition-export", "Use for publication", "small", e.id)}${button("review-edition", "Review source pin", "small", e.id)}${button("edit-edition", "Edit adaptation", "small", e.id)}</div></article>`,
      )
      .join("") || empty("No production adaptations yet.");
}
export function editionDialog(id?: string) {
  const e = editions.find((r) => r.id === id);
  dialog(
    e ? "Edit adaptation" : "Create a production adaptation",
    `<form id="edition-form" data-id="${esc(e?.id || "")}">${field("Adaptation title", `<input name="title" required value="${esc(e?.title || "")}">`)}${field("Source world record", `<select name="targetId" required>${recordOptions(e?.targetId)}</select>`)}<div class="input-row">${field("Production profile", `<select name="profile">${options(["book", "campaign", "game"], e?.profile)}</select>`)}${field("Visibility", `<select name="visibility">${opt("author", "Author only", e?.visibility !== "public")}${opt("public", "Eligible for publication", e?.visibility === "public")}</select>`)}</div>${field("Adapted wording", `<textarea required name="text">${esc(e?.text || "")}</textarea>`)}${field("Game mechanics (optional JSON object)", `<textarea name="mechanics">${esc(e?.mechanics ? JSON.stringify(e.mechanics, null, 2) : "")}</textarea>`)}<p class="hint">Saving pins the target record at this branch's reviewed revision, ${esc(short(ctx.data!.revision))}.</p><button class="primary">Save pinned adaptation</button></form>`,
  );
}
export async function saveEdition(form: HTMLFormElement) {
  const f = dataOf(form),
    id = form.dataset.id!;
  const mechanics = f.mechanics ? JSON.parse(f.mechanics) : undefined;
  if (
    mechanics !== undefined &&
    (typeof mechanics !== "object" ||
      !mechanics ||
      Array.isArray(mechanics) ||
      f.profile !== "game")
  )
    throw Error(
      "Supply a JSON object for game mechanics and choose the game profile.",
    );
  await api("adaptations", {
    branch: ctx.branch,
    expectedHead: ctx.data!.revision,
    key: uuid(),
    ...(id ? { id } : {}),
    targetId: f.targetId,
    title: f.title,
    text: f.text,
    profile: f.profile,
    visibility: f.visibility,
    ...(mechanics ? { mechanics } : {}),
  });
  close();
  await refresh();
  notify("Adaptation saved with its source pin.");
}
export function selectEdition(id: string) {
  const edition = editions.find((e) => e.id === id);
  if (!edition) throw Error("Adaptation is unavailable.");
  const form = document.querySelector<HTMLFormElement>("#export-form")!;
  form.dataset.adaptation = id;
  document.querySelector("#export-preview")?.replaceChildren();
  (form.elements.namedItem("profile") as HTMLSelectElement).value =
    edition.profile;
  const node = document.querySelector("#edition-selection")!;
  node.innerHTML = `<span class="tag">${esc(edition.title)} · pinned edition</span> ${button("clear-edition", "Use current world", "small")}`;
  form.scrollIntoView({ block: "start" });
}
export function clearEdition() {
  const form = document.querySelector<HTMLFormElement>("#export-form");
  if (form) delete form.dataset.adaptation;
  document.querySelector("#export-preview")?.replaceChildren();
  document.querySelector("#edition-selection")?.replaceChildren();
}
export async function reviewEdition(id: string) {
  const e = editions.find((r) => r.id === id);
  if (!e) throw Error("Adaptation unavailable.");
  const target =
    row(e.targetId) ||
    (
      await api(
        "objects/" +
          encodeURIComponent(e.targetId) +
          "?" +
          qs({ branch: ctx.branch }),
      )
    ).record;
  const basis = e.sourceRevision || e.basis || e.worldRevision;
  const prior = basis
    ? (
        await api(
          "objects/" +
            encodeURIComponent(e.targetId) +
            "?" +
            qs({ branch: ctx.branch, revision: basis }),
        )
      ).record
    : null;
  dialog(
    "Review source pin",
    `<h3>${esc(e.title)}</h3><p class="prose">${esc(e.text)}</p><h3>Pinned source</h3><p class="hint">${esc(short(basis || e.targetVersion))}</p><p class="prose">${esc(prior?.text || "See the pinned source version in the adaptation record.")}</p><h3>Current source · ${esc(target.title)}</h3><p class="prose">${esc(target.text || "")}</p>${e.needsReview ? button("repin-edition", "Approve current source version", "primary", id) : tag("Pin is current")}`,
  );
}
export async function repinEdition(id: string) {
  await api("adaptations/" + encodeURIComponent(id) + "/repin", {
    branch: ctx.branch,
    expectedHead: ctx.data!.revision,
    key: uuid(),
  });
  close();
  await refresh();
  notify("Adaptation pinned to the reviewed source version.");
}
