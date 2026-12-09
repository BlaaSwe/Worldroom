import {
  api,
  enhancePickers,
  pollDialog,
  button,
  close,
  ctx,
  dataOf,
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
  recordOptions,
  refresh,
  rows,
  section,
  short,
  tag,
} from "./core.js";

let pending: any = null;

export function agents() {
  if (readOnly())
    return heading(
      "Connections",
      "Provider configuration and agent grants are available to the project owner.",
    );
  return (
    heading(
      "AI connections",
      "Explore with a configured model or pair an external agent with this world.",
    ) +
    `<div class="workspace-grid"><div class="stack">${section("Explore with a model", `<form id="ai-form"><div class="input-row">${field("Provider", `<select name="provider" id="provider">${opt("ollama", "Local or self-hosted Ollama")}${opt("openai", "OpenAI Responses")}${opt("anthropic", "Claude Messages")}</select>`)}${field("Model", '<input name="model" placeholder="Installed model or API model ID" required>')}</div>${field("Endpoint override (optional)", '<input name="endpoint" type="url" placeholder="Use the configured default endpoint">')}${field("Operation", `<select name="operation" id="ai-operation">${opt("text", "Develop or research ideas")}${opt("investigate", "Investigate with evidence")}${opt("vision", "Inspect an image")}${opt("image", "Generate a visual concept")}${opt("embeddings", "Rank relevant records")}${opt("tools", "Use a scoped world lookup")}</select>`)}<div id="vision-asset"></div>${field("Task", '<textarea name="task" required placeholder="Explore the possible meaning of this analogy…"></textarea>')}${field("Focus record", `<select name="focus">${recordOptions("", "Use the relevant world context")}</select>`)}<div class="input-row">${field("Context viewpoint", `<select name="view">${options(["author", "reader", "player", "gm", "developer", "collaborator"])}</select>`)}${field("Context reveal track", `<input name="revealTrack" maxlength="160" value="${esc(ctx.revealTrack)}" placeholder="Default">`)}${field("Maximum output tokens", '<input type="number" name="maxOutputTokens" min="16" max="8192" value="512" required>')}</div><div class="actions"><button class="primary">Preview outgoing context</button>${button("probe", "Check capabilities", "small")}</div></form><div id="probe-result"></div>`)}${section("Runs", '<div id="jobs-list">Loading runs…</div>')}</div><div class="stack">${section("External agents", `<p>Connect Codex or Claude Code through a local stdio bridge. Grants control the branch, viewpoint and actions.</p><div class="actions">${button("grant", "Create grant", "secondary")}</div><div id="grants-list"></div>`)}${section("Provider credentials", `<p class="hint">API credentials are stored in the OS vault. An external agent keeps its own sign-in.</p><div id="provider-list"></div>`)}</div></div>`
  );
}
export async function fillAgents() {
  const callback = ctx.epoch;
  const [g, j, p] = await Promise.all([
    api("agent/grants"),
    api("ai/jobs"),
    api("ai/providers"),
  ]);
  if (ctx.epoch !== callback || ctx.page !== "connections" || readOnly())
    return;
  document.querySelector("#provider-list")!.innerHTML = p.providers
    .map(
      (x: any) =>
        `<article class="item"><h3>${esc(x.label)}</h3><span class="subline">${esc(x.endpoint)}${x.id !== "ollama" ? " · " + (x.configured ? "Key configured" : "Needs API key") : ""}</span>${`<div class="actions">${button("provider-key", x.id === "ollama" ? "Set endpoint credential" : "Manage API key", "small", x.id)}</div>`}</article>`,
    )
    .join("");
  document.querySelector("#grants-list")!.innerHTML = g.grants.length
    ? g.grants
        .map(
          (x: any) =>
            `<article class="item"><h3>${esc(x.branch)} · ${esc(x.view)}</h3><p class="subline">${esc(x.actions.join(", "))} · ${esc(x.remaining)} calls left</p><p class="subline">Expires ${esc(new Date(x.expiresAt * 1000).toLocaleString())}</p><div class="actions">${button("grant-calls", "Inspect tool calls", "small", x.id)}${x.revoked ? tag("Revoked") : button("revoke", "Revoke", "small", x.id)}</div></article>`,
        )
        .join("")
    : empty("No grants issued.");
  document.querySelector("#jobs-list")!.innerHTML = j.jobs.length
    ? j.jobs
        .slice()
        .reverse()
        .map(
          (x: any) =>
            `<article class="item"><div class="flex space"><h3>${esc(x.model)}</h3>${tag(x.state)}</div><p>${esc(x.task)}</p><div class="actions">${button("job", "Inspect run", "small", x.id)}</div></article>`,
        )
        .join("")
    : empty("No runs yet.");
}
export function grantDialog() {
  const otherBranches = Object.keys(ctx.data?.branches || {})
    .filter((name) => name !== ctx.branch)
    .sort();
  dialog(
    "Create scoped agent grant",
    `<form id="grant-form"><p class="hint">Applies to branch ${esc(ctx.branch)}. A cloud-backed client can send the material it reads to its provider. Restricted viewpoints can submit private draft suggestions for review.</p>${field("Viewpoint", `<select name="view">${options(["author", "reader", "player", "gm", "developer", "collaborator"])}</select>`)}${field("Grant reveal track", `<input name="revealTrack" maxlength="160" value="${esc(ctx.revealTrack)}" placeholder="Default">`)}${field("Permitted actions", `<select name="policy">${opt("discuss", "Read and discuss")}${opt("propose", "Propose changes for review", true)}${opt("apply", ctx.branch === "main" ? "Automatically edit selected links" : "Explore freely on this experiment")}</select>`)}${field(
      "Allowed records for bounded edits",
      `<select name="allowedIds" multiple size="4">${rows()
        .map((r) => opt(r.id, r.title))
        .join("")}</select>`,
    )}<div class="input-row">${field("Expires in minutes", '<input type="number" name="ttlMinutes" min="1" max="10080" value="60" required>')}${field("Maximum tool calls", '<input type="number" name="maxCalls" min="1" max="10000" value="100" required>')}</div><details><summary>Agent workflows (author only)</summary>
    <p class="hint">These are optional. Compare exposes the chosen branches. Audience preview uses the same visibility rules as publication.</p>
    <label class="chip-check"><input name="importSource" type="checkbox"> Import supplied source text for review</label>
    <label class="chip-check"><input name="reviewProposals" type="checkbox"> Inspect own proposals, read original sources and run checks</label>
    <label class="chip-check"><input name="previewAudience" type="checkbox"> Preview audience views</label>
    ${field("Branches allowed for comparison", `<select name="compareBranches" multiple size="4">${otherBranches.map((name) => opt(name, name)).join("")}</select>`)}
    </details><details><summary>Research and edit budgets</summary><label class="chip-check"><input name="allowHistory" type="checkbox"> Include rejected or superseded material when explicitly requested by an author</label><label class="chip-check"><input name="research" type="checkbox"> Permit public-source research on specific hosts</label>${field("Research hostnames (comma separated)", '<input name="allowHosts" placeholder="archive.example.org">')}${field("Maximum bytes per research request", '<input type="number" name="maxResearchBytes" value="200000" min="1" max="2000000">')}${field("Maximum automatic edit operations", '<input type="number" name="maxOperations" value="10" min="1" max="100">')}</details><button class="primary">Issue grant</button></form>`,
  );
}
export async function saveGrant(form: HTMLFormElement) {
  const f = dataOf(form),
    actions = [
      "read",
      "context",
      ...(f.policy === "propose" || f.policy === "apply" ? ["propose"] : []),
      ...(f.policy === "apply" ? ["apply"] : []),
    ];
  if (
    f.policy === "apply" &&
    (f.view !== "author" ||
      (ctx.branch === "main" &&
        !new FormData(form).getAll("allowedIds").length))
  )
    throw Error(
      "Automatic edits need the author viewpoint and an explicit record list on main.",
    );
  if (f.allowHistory === "on" && f.view !== "author")
    throw Error("History context requires the author viewpoint.");
  if (f.research === "on" && (f.policy === "discuss" || f.view !== "author"))
    throw Error(
      "Research proposes sources, so select an author proposal or edit grant.",
    );
  const compareBranches = new FormData(form).getAll("compareBranches").map(String);
  const workflows = [
    ...(f.importSource === "on" ? ["import"] : []),
    ...(f.reviewProposals === "on" ? ["review"] : []),
    ...(f.previewAudience === "on" ? ["audience"] : []),
    ...(compareBranches.length ? ["compare"] : []),
  ];
  if (workflows.length && f.view !== "author")
    throw Error("These agent workflows require the author viewpoint.");
  if (f.importSource === "on" && !actions.includes("propose"))
    throw Error("Source import requires permission to propose changes.");
  actions.push(...workflows);
  const hosts = f.allowHosts
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);
  if (f.research === "on" && !hosts.length)
    throw Error("Specify a permitted destination hostname.");
  if (f.research === "on") actions.push("research");
  const g = await api("agent/grants", {
    maxOperations: Number(f.maxOperations),
    ...(f.allowHistory === "on" ? { allowHistory: true } : {}),
    ...(f.research === "on"
      ? { allowHosts: hosts, maxResearchBytes: Number(f.maxResearchBytes) }
      : {}),
    branch: ctx.branch,
    view: f.view,
    ...(f.revealTrack?.trim() ? { revealTrack: f.revealTrack.trim() } : {}),
    reveal: ctx.reveal,
    actions,
    allowedIds: new FormData(form).getAll("allowedIds"),
    ...(compareBranches.length ? { compareBranches } : {}),
    ttlMinutes: Number(f.ttlMinutes),
    maxCalls: Number(f.maxCalls),
  });
  await fillAgents();
  const profile =
    "worldroom-" +
    String(g.id)
      .slice(0, 8)
      .replace(/[^a-zA-Z0-9]/g, "");
  dialog(
    "Pair your external agent",
    `<p>Configure a local stdio MCP server in your AI client. Use the Python environment that runs Worldroom.</p><p class="hint">Pair once with the following command and enter the grant when prompted.</p><pre>python -m world.integrations.bridge --url ${esc(location.origin)} --profile ${esc(profile)} --pair</pre><p class="hint">Point your client's MCP configuration at the paired profile.</p>${jsonBlock({ command: "python", args: ["-m", "world.integrations.bridge", "--profile", profile] })}${field("One-time grant credential", `<input type="password" readonly id="grant-token" value="${esc(g.token)}" autocomplete="off">`)}<div class="actions">${button("copy-grant", "Copy credential", "secondary")}</div><p class="hint">The pairing prompt stores the credential in your OS vault. Keep the master project outside the client's working directory.</p>`,
  );
}
export async function copyGrant() {
  await navigator.clipboard.writeText(
    document.querySelector<HTMLInputElement>("#grant-token")!.value,
  );
  notify("Grant credential copied.");
}
export async function grantCalls(id: string) {
  const result = await api("agent/grants/" + encodeURIComponent(id) + "/calls");
  dialog(
    "External tool calls",
    result.calls.length
      ? result.calls
          .map(
            (c: any) =>
              '<article class="item"><h3>' +
              esc(c.action) +
              "</h3>" +
              jsonBlock(c) +
              "</article>",
          )
          .join("")
      : empty("No tool calls recorded for this grant."),
  );
}
export async function revoke(id: string) {
  await api("agent/grants/" + encodeURIComponent(id), undefined, "DELETE");
  await fillAgents();
  notify("Grant revoked.");
}
export function keyDialog(provider: string) {
  dialog(
    "Set " + provider + " API key",
    `<form id="key-form" data-id="${esc(provider)}">${provider === "ollama" ? field("HTTPS endpoint", '<input type="url" required name="endpoint" placeholder="https://models.example.org">') : ""}${field("Provider API key", '<input type="password" name="key" autocomplete="off" required>')}<button class="primary">Save in OS vault</button>${button("remove-provider-key", "Remove stored credential", "small", provider)}</form>`,
  );
}
export async function saveKey(form: HTMLFormElement) {
  await api("ai/providers/" + encodeURIComponent(form.dataset.id!) + "/key", {
    key: dataOf(form).key,
    ...(dataOf(form).endpoint ? { endpoint: dataOf(form).endpoint } : {}),
  });
  form.reset();
  close();
  await fillAgents();
  notify("Credential stored.");
}
export async function removeCredential(id: string) {
  const form = document.querySelector<HTMLFormElement>("#key-form")!,
    endpoint = dataOf(form).endpoint;
  if (id === "ollama" && !endpoint)
    throw Error(
      "Enter the HTTPS endpoint whose credential you want to remove.",
    );
  const state = await api(
    "ai/providers/" + encodeURIComponent(id) + "/key?" + qs({ endpoint }),
    undefined,
    "DELETE",
  );
  close();
  await fillAgents();
  notify(
    state.configured
      ? "Stored credential removed. Another credential remains configured."
      : "Stored credential removed.",
  );
}
export async function retry(id: string) {
  const j = await api("ai/jobs/" + encodeURIComponent(id));
  close();
  const form = document.querySelector<HTMLFormElement>("#ai-form")!;
  for (const k of [
    "provider",
    "model",
    "operation",
    "view",
    "revealTrack",
    "task",
    "endpoint",
  ]) {
    const el = form.elements.namedItem(k) as HTMLInputElement;
    if (el && j[k]) el.value = j[k];
  }
  await focusFields(form);
  form.dataset.resumeFrom = id;
  form.scrollIntoView({ block: "start" });
  notify(
    "Review the current context and destination before resubmitting this job.",
  );
}
export async function probe() {
  const form = document.querySelector<HTMLFormElement>("#ai-form")!,
    f = dataOf(form);
  if (!f.model.trim()) throw Error("Enter a model to check.");
  const result = await api("ai/probe", {
    provider: f.provider,
    model: f.model,
    ...(f.endpoint ? { endpoint: f.endpoint } : {}),
  });
  document.querySelector("#probe-result")!.innerHTML =
    "<h3>Observed capabilities</h3>" + jsonBlock(result);
}
export async function aiPreview(form: HTMLFormElement) {
  const f = dataOf(form),
    scope = {
      branch: ctx.branch,
      rev: ctx.data!.revision,
      ...(f.revealTrack?.trim() ? { revealTrack: f.revealTrack.trim() } : {}),
      view: f.view,
      reveal: ctx.reveal,
      task: f.task,
      provider: f.provider,
      model: f.model,
      ...(f.endpoint ? { endpoint: f.endpoint } : {}),
      operation: f.operation,
      ...(f.operation === "vision"
        ? {
            assetId: f.assetId,
            ...(f.region?.trim() ? { region: JSON.parse(f.region) } : {}),
          }
        : {}),
      focus: [
        ...new Set([
          ...(f.operation === "vision" ? [f.assetId] : []),
          ...(f.focus ? [f.focus] : []),
        ]),
      ],
    };
  const p = await api("ai/preview", scope);
  const resumed = form.dataset.resumeFrom;
  pending = {
    ...scope,
    provider: f.provider,
    model: f.model,
    maxOutputTokens: Number(f.maxOutputTokens),
    expectedDigest: p.digest,
    ...(resumed ? { resumeFrom: resumed } : {}),
    ...(f.endpoint ? { endpoint: f.endpoint } : {}),
  };
  dialog(
    "Review outgoing context",
    `<p><b>${esc(f.provider)} · ${esc(f.model)}</b></p><p>${esc(f.endpoint || "Configured provider endpoint")} · ${esc(p.bytes)} bytes</p><p class="hint">${f.provider === "ollama" ? "A local endpoint may forward requests to a cloud model. Verify the runtime if this material must stay offline." : "This context will leave the device and may incur provider charges."}</p>${(p.attachments || []).map((x: any) => `<p class="hint">Image · ${esc(x.bytes)} bytes</p>${String(x.preview || "").startsWith("data:image/png;base64,") ? `<img class="asset-preview" src="${esc(x.preview)}" alt="Approved rendition to send">` : ""}`).join("")}${jsonBlock(p.packet)}${resumed ? '<label class="chip-check"><input id="confirm-resume" type="checkbox"> I reviewed this new request and accept any duplicate provider charge.</label>' : ""}<div class="actions">${button("start-job", "Approve and run", "primary")}${button("close", "Cancel")}</div>`,
  );
}
export async function startJob() {
  if (!pending) throw Error("Preview outgoing context first.");
  if (
    pending.resumeFrom &&
    !document.querySelector<HTMLInputElement>("#confirm-resume")?.checked
  )
    throw Error(
      "Confirm the duplicate charge risk before reissuing this request.",
    );
  const j = await api("ai/jobs", {
    ...pending,
    allowEgress: true,
    ...(pending.resumeFrom ? { acceptPossibleDuplicateCharge: true } : {}),
  });
  const form = document.querySelector<HTMLFormElement>("#ai-form");
  if (form) delete form.dataset.resumeFrom;
  pending = null;
  await showJob(j.id);
  await fillAgents();
}
export async function showJob(id: string, valid?: () => boolean) {
  const j = await api("ai/jobs/" + encodeURIComponent(id));
  if (valid && !valid()) return;
  dialog(
    "Model run · " + j.model,
    `<div class="flex">${tag(j.state)} ${tag(short(j.rev))}</div><p class="prose">${esc(j.result?.text || j.error || j.task || "")}</p>${j.result?.blob ? `<img class="asset-preview" alt="Generated concept" src="/v1/ai/jobs/${encodeURIComponent(id)}/image">` : ""}${j.result?.matches ? jsonBlock(j.result.matches) : ""}${j.result?.finding ? `<h3>Investigation finding</h3>${tag(j.result.finding.support || "Finding")}${jsonBlock(j.result.finding)}` : ""}<details><summary>Inputs, evidence and progress</summary>${jsonBlock({ provider: j.provider, endpoint: j.endpoint, steps: j.steps, evidence: j.evidence, usage: j.result?.usage, usageUnknown: j.usageUnknown, resourceLimits: j.resourceLimits, providerCallsStarted: j.providerCallsStarted, remoteCancellation: j.remoteCancellation, modelRevision: j.modelRevision, approvedDestination: j.approvedDestination })}</details><div class="actions">${button("job", "Refresh status", "small", id)}${["paused", "failed", "cancelled"].includes(j.state) ? button("retry-job", "Review a new attempt", "secondary", id) : ""}${["running", "queued", "paused"].includes(j.state) ? button("cancel-job", "Cancel run", "danger", id) : ""}${j.state === "awaiting_review" && j.view === "author" ? button("propose-job", "Propose this draft", "primary", id) : ""}</div>`,
  );
  if (["running", "queued"].includes(j.state))
    pollDialog((check) => showJob(id, check));
}
export async function cancelJob(id: string) {
  await api("ai/jobs/" + encodeURIComponent(id) + "/cancel", {});
  await showJob(id);
  await fillAgents();
}
export async function proposeJob(id: string) {
  await api("ai/jobs/" + encodeURIComponent(id) + "/propose", {});
  close();
  await refresh();
  notify("Draft proposed. Open Review to consider it.");
}

export async function focusFields(form: HTMLFormElement) {
  const view = (form.elements.namedItem("view") as HTMLSelectElement).value;
  const track = (
    form.elements.namedItem("revealTrack") as HTMLInputElement
  ).value.trim();
  const response =
    view === "author"
      ? ctx.data
      : await api(
          "state?" +
            qs({
              branch: ctx.branch,
              view,
              reveal: ctx.reveal,
              revealTrack: track,
              compact: true,
              surface: "index",
              page: 0,
            }),
        );
  if (
    !form.isConnected ||
    (
      form.elements.namedItem("revealTrack") as HTMLInputElement
    ).value.trim() !== track ||
    (form.elements.namedItem("view") as HTMLSelectElement).value !== view
  )
    return;
  const objects = response?.records || [],
    target = form.elements.namedItem("focus") as HTMLSelectElement;
  const selected = target.value;
  target.innerHTML =
    opt("", "Use the relevant world context") +
    objects.map((r: any) => opt(r.id, r.title, r.id === selected)).join("");
  const operation = (form.elements.namedItem("operation") as HTMLSelectElement)
    .value;
  const node = document.querySelector("#vision-asset")!;
  node.innerHTML =
    operation === "vision"
      ? field(
          "Approved rendition",
          `<select name="assetId" required>${opt("", "Select an approved image")}${objects
            .filter(
              (r: any) =>
                r.kind === "Asset" && (r.approvedRendition || r.assetHandle),
            )
            .map((r: any) => opt(r.id, r.title))
            .join("")}</select>`,
        )
      : "";
  if (operation === "vision")
    node.insertAdjacentHTML(
      "beforeend",
      field(
        "Image region (optional [x,y,width,height], 0–1)",
        '<input name="region" placeholder="[0.1,0.2,0.3,0.4]">',
      ),
    );
  enhancePickers(form);
}
