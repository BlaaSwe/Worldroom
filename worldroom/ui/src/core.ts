export type Row = {
  id: string;
  kind: string;
  title: string;
  text?: string;
  version?: string;
  visibility?: string;
  [field: string]: any;
};
export type Data = {
  project: any;
  projectTitle?: string;
  branch: string;
  revision: string;
  branches: Record<string, string>;
  records: Row[];
  proposals: any[];
  history: any[];
  totalRecords?: number;
  matchedRecords?: number;
  paged?: boolean;
  page?: number;
  pageSize?: number;
};
export const ctx = {
  data: null as Data | null,
  branch: "main",
  view: "author",
  reveal: 1,
  revealTrack: "",
  page: "notebook",
  csrf: "",
  epoch: 0,
  offsetPage: 0,
};
export const esc = (v: unknown) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (s) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        s
      ]!,
  );
export const uuid = () => crypto.randomUUID();
export const qs = (v: Record<string, unknown>) =>
  new URLSearchParams(
    Object.entries(
      "reveal" in v && ctx.revealTrack && !("revealTrack" in v)
        ? { ...v, revealTrack: ctx.revealTrack }
        : v,
    )
      .filter(([, x]) => x !== undefined && x !== null)
      .map(([k, x]) => [k, String(x)]),
  ).toString();
export const rows = () => ctx.data?.records || [];
const extras = new Map<string, Row>();
export function cacheRecords(records: Row[]) {
  for (const r of records) extras.set(r.id, r);
}
export function clearRecords() {
  extras.clear();
}
export const row = (id: string) =>
  extras.get(id) || rows().find((r) => r.id === id);
export const knownRows = () => [
  ...new Map([...rows(), ...extras.values()].map((r) => [r.id, r])).values(),
];
export const readOnly = () => ctx.view !== "author";
export const opt = (value: string, label: string, selected = false) =>
  `<option value="${esc(value)}"${selected ? " selected" : ""}>${esc(label)}</option>`;
export const options = (values: string[], selected?: string) =>
  values.map((v) => opt(v, v, v === selected)).join("");
export const retainedOptions = (ids: string[], candidates: Row[]) =>
  [
    ...ids
      .filter((id) => !candidates.some((r) => r.id === id))
      .map((id) =>
        opt(id, row(id)?.title || "Linked record " + short(id), true),
      ),
    ...candidates.map((r) => opt(r.id, r.title, ids.includes(r.id))),
  ].join("");
export const recordOptions = (selection = "", empty = "Choose a record") =>
  opt("", empty, !selection) +
  (selection && !row(selection)
    ? opt(selection, "Linked record " + short(selection), true)
    : "") +
  knownRows()
    .map((r) => opt(r.id, r.title || r.id, r.id === selection))
    .join("");
export const field = (label: string, control: string) =>
  `<label class="field"><span>${esc(label)}</span>${control.replace(/^<(select|textarea|input)\b/, '<$1 aria-label="' + esc(label) + '"')}</label>`;
export const tag = (s: unknown) =>
  `<span class="tag" data-label="${esc(s)}">${esc(s)}</span>`;
export const kindLabel = (kind: string) =>
  kind === "SceneElement"
    ? "Map label"
    : kind.replace(/([a-z])([A-Z])/g, "$1 $2");
export const button = (
  action: string,
  label: string,
  variant = "small",
  id = "",
) =>
  `<button type="button" class="${variant}" data-action="${esc(action)}" data-id="${esc(id)}">${esc(label)}</button>`;
export const empty = (s: string) => `<p class="empty">${esc(s)}</p>`;
export const dataOf = (form: HTMLFormElement) =>
  Object.fromEntries(new FormData(form).entries()) as Record<string, string>;
export const heading = (title: string, description: string, action = "") =>
  `<header class="page-head"><div><h1>${esc(title)}</h1>${description ? `<p>${esc(description)}</p>` : ""}</div>${action}</header>`;
export const section = (title: string, content: string) =>
  `<section class="pane"><h2>${esc(title)}</h2>${content}</section>`;
export const recordList = (
  items: Row[],
  message = "There are no records here yet.",
) =>
  items.length
    ? `<ul class="record-list">${items.map((r) => `<li><button type="button" class="record-link" data-action="inspect" data-id="${esc(r.id)}"><span><strong>${esc(r.title || r.id)}</strong>${r.text ? `<small>${esc(r.text.slice(0, 150))}</small>` : ""}</span>${tag(kindLabel(r.kind))}<span class="record-arrow" aria-hidden="true">↗</span></button></li>`).join("")}</ul>`
    : empty(message);
export class HttpError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
    readonly details?: any,
  ) {
    super(message);
  }
}
export async function api(
  path: string,
  body?: unknown,
  method?: string,
): Promise<any> {
  const epoch = ctx.epoch;
  const raw = body instanceof Blob || body instanceof ArrayBuffer;
  const request: RequestInit = {
    method: method || (body === undefined ? "GET" : "POST"),
    credentials: "same-origin",
    headers: {
      ...(body !== undefined && !raw
        ? { "Content-Type": "application/json" }
        : {}),
      ...(ctx.csrf ? { "X-CSRF-Token": ctx.csrf } : {}),
    },
    body:
      body === undefined
        ? undefined
        : raw
          ? (body as BodyInit)
          : JSON.stringify(body),
  };
  let res: Response;
  try {
    res = await fetch("/v1/" + path, request);
  } catch (error) {
    // The local service may have committed before the response was lost.
    // Only replay mutations that carry the domain's idempotency key.
    if (
      !body ||
      typeof body !== "object" ||
      !("key" in body) ||
      !("expectedHead" in body || "baseRev" in body) ||
      raw
    )
      throw error;
    res = await fetch("/v1/" + path, request);
  }
  const value = res.headers.get("Content-Type")?.includes("json")
    ? await res.json()
    : await res.text();
  if (epoch !== ctx.epoch)
    throw new DOMException("The selected view changed.", "AbortError");
  if (!res.ok) {
    const detail = value?.detail || value?.error || value;
    throw new HttpError(
      typeof detail === "string" ? detail : JSON.stringify(detail),
      res.status,
      value?.code,
      value?.details,
    );
  }
  return value;
}
export function notify(message: string, error = false) {
  const n = document.querySelector<HTMLElement>("#notice")!;
  n.textContent = message;
  n.classList.toggle("error", error);
  n.classList.add("shown");
  clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(
    () => n.classList.remove("shown"),
    error ? 15000 : 5500,
  );
}
let noticeTimer = 0;
export function dialog(
  title: string,
  html: string,
  presentation: "inspector" | "search" | "wide" = "wide",
) {
  const d = document.querySelector<HTMLDialogElement>("#modal")!;
  d.dataset.render = uuid();
  d.dataset.presentation = presentation;
  d.innerHTML = `<div class="modal-head"><h2 id="modal-title">${esc(title)}</h2>${button("close", "Close")}</div><div class="modal-body">${html}</div><p id="modal-error" role="alert"></p>`;
  if (!d.open) d.showModal();
  d.querySelector(".modal-body")!.scrollTop = 0;
  d.querySelector<HTMLElement>("[autofocus]")?.focus();
  enhancePickers(d);
}
export function pollDialog(next: (valid: () => boolean) => Promise<void>) {
  const modal = document.querySelector<HTMLDialogElement>("#modal")!;
  const render = modal.dataset.render,
    epoch = ctx.epoch;
  const valid = () =>
    modal.open && modal.dataset.render === render && ctx.epoch === epoch;
  window.setTimeout(() => {
    if (valid()) next(valid).catch(failure);
  }, 1200);
}
export function enhancePickers(root: ParentNode = document) {
  if (!ctx.data?.paged) return;
  const allowed: Record<string, string[]> = {
    subject: [],
    continuity: ["Continuity"],
    predicate: ["PredicateDef"],
    holder: [],
    object: [],
    targetId: [],
    calendar: ["Calendar"],
    event: ["Event"],
    parentFrame: ["Frame"],
    frame: ["Frame"],
    refs: [],
    types: ["TypeDef"],
    domain: ["TypeDef"],
    range: ["TypeDef"],
    ref: [],
    src: [],
    second: [],
    spec: ["DesignSpec"],
    asset: ["Asset"],
    assetId: ["Asset"],
    allowedIds: [],
    focus: [],
    existing: ["Claim", "Relationship"],
    inputs: [],
    outputs: [],
    participants: [],
    ruleId: ["Rule"],
    binds: [],
    from: [],
    to: [],
  };
  for (const select of root.querySelectorAll<HTMLSelectElement>(
    "select[name]",
  )) {
    if (
      !(select.name in allowed) ||
      select.dataset.enhanced ||
      select.closest("#compare-runs")
    )
      continue;
    select.dataset.enhanced = "true";
    const holder = document.createElement("div");
    holder.className = "picker-search";
    const input = document.createElement("input");
    input.type = "search";
    input.placeholder = "Find across the world";
    input.setAttribute(
      "aria-label",
      "Find options for " + (select.getAttribute("aria-label") || select.name),
    );
    const status = document.createElement("small");
    status.className = "muted";
    status.setAttribute("role", "status");
    select.closest("label")?.after(holder);
    holder.append(input, status);
    let timer = 0,
      token = 0;
    input.addEventListener("input", () => {
      const seq = ++token,
        epoch = ctx.epoch;
      clearTimeout(timer);
      const q = input.value.trim();
      if (!q) {
        status.textContent = "";
        return;
      }
      timer = window.setTimeout(async () => {
        try {
          const ai = select.closest<HTMLFormElement>("#ai-form");
          const view = ai
            ? (ai.elements.namedItem("view") as HTMLSelectElement).value
            : ctx.view;
          const trackInput = ai?.elements.namedItem(
            "revealTrack",
          ) as HTMLInputElement | null;
          const revealTrack = trackInput?.value.trim() ?? ctx.revealTrack;
          const r = await api(
            "search?" +
              qs({
                q,
                branch: ctx.branch,
                view,
                reveal: ctx.reveal,
                revealTrack,
                limit: 50,
                revision: view === "author" ? ctx.data?.revision : undefined,
              }),
          );
          if (
            seq !== token ||
            ctx.epoch !== epoch ||
            !select.isConnected ||
            (trackInput && trackInput.value.trim() !== revealTrack) ||
            (ai &&
              (ai.elements.namedItem("view") as HTMLSelectElement).value !==
                view)
          )
            return;
          const found = (r.records as Row[]).filter(
            (r) =>
              (!allowed[select.name].length ||
                allowed[select.name].includes(r.kind)) &&
              (select.name !== "assetId" ||
                r.approvedRendition ||
                r.assetHandle),
          );
          if (view === ctx.view) cacheRecords(found);
          const old = [...select.options].filter((o) => o.selected || !o.value);
          select.replaceChildren(...old);
          for (const object of found)
            if (!old.some((o) => o.value === object.id))
              select.add(new Option(object.title, object.id));
          status.textContent =
            found.length === 50
              ? "Showing up to 50 matches. Narrow the search."
              : found.length + " matching options";
        } catch (e) {
          if (epoch === ctx.epoch)
            status.textContent =
              e instanceof Error ? e.message : "Search failed.";
        }
      }, 220);
    });
  }
}
export function close() {
  document.querySelector<HTMLDialogElement>("#modal")!.close();
}
export function failure(e: unknown) {
  if (e instanceof DOMException && e.name === "AbortError") return;
  const s = e instanceof Error ? e.message : String(e);
  const el = document.querySelector<HTMLElement>("#modal[open] #modal-error");
  if (el) el.textContent = s;
  else notify(s, true);
}
export async function refresh() {
  await refreshFn();
}
export let refreshFn: () => Promise<void> = async () => {};
export function onRefresh(f: () => Promise<void>) {
  refreshFn = f;
}
export function changeItem(
  ops: any[],
  reads: Record<string, string> = {},
  requires: string[] = [],
) {
  return { id: uuid(), ops, reads, requires };
}
export function cleaned(r: Row) {
  const copy = { ...r };
  delete copy.version;
  return copy;
}
export async function putRecords(
  records: Row[],
  message: string,
  guards: Record<string, string> = {},
  proposal = false,
) {
  if (readOnly()) throw new Error("Switch to the author view to make changes.");
  if (!ctx.data) throw new Error("Open a project first.");
  const items = [
    changeItem(
      records.map((r) => ({ op: "put", record: cleaned(r) })),
      guards,
    ),
  ];
  const b = { branch: ctx.branch, key: uuid(), items };
  return proposal
    ? api("proposals", { ...b, baseRev: ctx.data.revision, title: message })
    : api("commits", { ...b, expectedHead: ctx.data.revision, message });
}
export function guardsFor(...items: (Row | undefined)[]) {
  return Object.fromEntries(
    items.filter((r): r is Row => !!r?.version).map((r) => [r.id, r.version!]),
  );
}
export const jsonBlock = (v: unknown) =>
  `<pre>${esc(JSON.stringify(v, null, 2))}</pre>`;
export function short(s: unknown) {
  return String(s || "").slice(0, 8);
}
export function date(s: unknown) {
  if (!s) return "";
  const d = new Date(String(s));
  return Number.isNaN(d.getTime())
    ? String(s)
    : d.toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
      });
}
