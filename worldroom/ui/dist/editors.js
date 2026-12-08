import { scopeFields, scopeValues, processFields, processValues, exceptionFields, } from "./meaning.js";
import { definitionFields, definitionValues } from "./ontology.js";
import { api, button, close, ctx, dataOf, dialog, empty, esc, field, notify, opt, options, putRecords, retainedOptions, knownRows, qs, recordOptions, refresh, row, rows, short, uuid, } from "./core.js";
export function semanticFields(kind, r) {
    if (["TypeDef", "PredicateDef"].includes(kind))
        return definitionFields(kind, r);
    if (kind === "Process")
        return processFields(r);
    if (kind === "Exception")
        return exceptionFields(r);
    if (kind === "Entity") {
        const assigned = Array.isArray(r?.types) ? r.types : [];
        return (field("Aliases (one per line)", `<textarea name="aliases">${esc((r?.aliases || []).join("\n"))}</textarea>`) +
            field("Aliases approved for publication (one per line)", `<textarea name="publicAliases">${esc((r?.publicAliases || []).join("\n"))}</textarea>`) +
            field("Project types", `<select name="types" multiple>${retainedOptions(assigned, knownRows().filter((x) => x.kind === "TypeDef"))}</select>`));
    }
    if (["Claim", "Relationship", "Intent"].includes(kind))
        return (`<div class="input-row">${field("Meaning", `<select name="mode">${options(["world", "belief", "testimony", "rumour", "propaganda", "knowledge", "analogy", "preference", "possibility", "hypothesis", "constraint"], r?.mode || (kind === "Intent" ? "analogy" : "world"))}</select>`)}${field("Holder or speaker", `<select name="holder">${recordOptions(r?.holder, "Unattributed")}</select>`)}</div>${field("Subject", `<select name="subject">${recordOptions(r?.subject, "Unspecified")}</select>`)}<div class="input-row">${field("Predicate", `<input name="predicate" list="predicate-terms" value="${esc(row(r?.predicate)?.title || r?.predicate || "")}"><datalist id="predicate-terms">${rows()
            .filter((x) => x.kind === "PredicateDef")
            .map((x) => `<option value="${esc(x.title)}">`)
            .join("")}</datalist>`)}${field("Related object", `<select name="object">${recordOptions(r?.value?.ref, "Use literal value")}</select>`)}</div>${field("Literal value", `<input name="literal" value="${esc(typeof r?.value === "object" ? "" : (r?.value ?? ""))}">`)}` +
            scopeFields(r));
    if (kind === "Adaptation")
        return `<div class="input-row">${field("Production", `<select name="profile">${options(["book", "campaign", "game"], r?.profile)}</select>`)}${field("World record", `<select required name="targetId">${recordOptions(r?.targetId)}</select>`)}</div>${field("Display title in production", `<input name="outputTitle" value="${esc(r?.outputTitle || "")}">`)}${field("Game mechanics", `<textarea name="mechanics">${esc(r?.mechanics ? JSON.stringify(r.mechanics, null, 2) : "")}</textarea>`)}`;
    if (kind === "Frame")
        return (field("Space", `<select name="space">${options(["schematic", "qualitative", "underground", "planar", "network", "orbital"], r?.space)}</select>`) +
            field("Parent map", `<select name="parentFrame">${opt("", "Top level")}${rows()
                .filter((x) => x.kind === "Frame" && x.id !== r?.id)
                .map((x) => opt(x.id, x.title, x.id === r?.parentFrame))
                .join("")}</select>`));
    if (kind === "Question")
        return field("Answer state", `<select name="answerState">${options(["undecided", "deliberately open", "answered"], r?.answerState)}</select>`);
    return "";
}
export function semanticValues(form, r) {
    const f = dataOf(form), d = new FormData(form), value = {};
    f.kind = f.kind || r?.kind || "Entity";
    if (["TypeDef", "PredicateDef"].includes(f.kind))
        return definitionValues(form, f.kind, r);
    if (f.kind === "Process")
        return processValues(form, r);
    if (f.kind === "Exception")
        return { ...scopeValues(f, r), ruleId: f.ruleId, targetId: f.targetId };
    if (f.kind === "Entity") {
        for (const name of ["aliases", "publicAliases"]) {
            value[name] = f[name]
                .split("\n")
                .map((x) => x.trim())
                .filter(Boolean);
        }
        value.types = d.getAll("types");
    }
    if (["Claim", "Relationship", "Intent"].includes(f.kind)) {
        Object.assign(value, scopeValues(f, r));
        value.mode = f.mode;
        if (f.subject)
            value.subject = f.subject;
        if (f.holder)
            value.holder = f.holder;
        if (f.predicate)
            value.predicate =
                knownRows().find((x) => x.kind === "PredicateDef" && x.title === f.predicate)?.id || f.predicate;
        if (f.object)
            value.value = { ref: f.object };
        else if (f.literal !== "") {
            const p = row(value.predicate || "");
            if (p?.valueType === "number") {
                value.value = Number(f.literal);
                if (!Number.isFinite(value.value))
                    throw Error("Enter a numeric value.");
            }
            else if (p?.valueType === "boolean") {
                if (!["true", "false"].includes(f.literal))
                    throw Error("Enter true or false.");
                value.value = f.literal === "true";
            }
            else if (r?.value !== undefined &&
                typeof r.value !== "object" &&
                String(r.value) === f.literal)
                value.value = r.value;
            else
                value.value = f.literal;
        }
    }
    for (const name of [
        "space",
        "parentFrame",
        "profile",
        "targetId",
        "outputTitle",
        "mechanics",
        "answerState",
        "cardinality",
        "valueType",
    ])
        if (f[name])
            value[name] = f[name];
    if (f.kind === "Adaptation") {
        value.basis = r?.basis || ctx.data.revision;
        if (f.mechanics) {
            const parsed = JSON.parse(f.mechanics);
            if (!parsed || Array.isArray(parsed) || typeof parsed !== "object")
                throw Error("Use a JSON object for game mechanics.");
            value.mechanics = parsed;
        }
    }
    return value;
}
let recovered = [];
export async function recoverList() {
    const result = await api("drafts?" + qs({ branch: ctx.branch }));
    recovered = result.drafts.filter((d) => {
        try {
            return !!JSON.parse(d.text)?.text;
        }
        catch {
            return !!d.text;
        }
    });
    dialog("Recover a draft", recovered.length
        ? recovered
            .map((d, i) => {
            let v;
            try {
                v = JSON.parse(d.text);
            }
            catch {
                v = { text: d.text };
            }
            return `<article class="item"><h3>${esc(v.title || "Untitled passage")}</h3><p class="prose">${esc(v.text?.slice(0, 200))}</p><p class="subline">${esc(new Date(d.updated).toLocaleString())} · Based on ${esc(short(d.baseVersion))}</p>${button("recover-selected", "Copy into notebook", "secondary", String(i))}</article>`;
        })
            .join("")
        : empty("No saved drafts for this branch."));
}
export function recoverSelected(index) {
    const form = document.querySelector("#capture"), d = recovered[Number(index)];
    if (!form || !d)
        throw Error("Open the notebook and select a saved draft.");
    let v;
    try {
        v = JSON.parse(d.text);
    }
    catch {
        v = { text: d.text };
    }
    const title = form.elements.namedItem("title"), text = form.elements.namedItem("text");
    if (!title.value)
        title.value = v.title || "";
    text.value = text.value ? text.value + "\n\n" + v.text : v.text;
    text.dispatchEvent(new Event("input", { bubbles: true }));
    recovered = [];
    close();
    text.focus();
    notify("Draft copied to the notebook. The saved source buffer is preserved.");
}
export function exchangeCapture() {
    dialog("Keep a conversation exchange", `<form id="conversation-form">${field("Question", '<textarea name="question" required></textarea>')}${field("Options in the original order (one per line)", '<textarea name="options"></textarea>')}${field("Exact reply", '<textarea name="reply" required></textarea>')}${field("Selected option number, if known", '<input type="number" min="1" name="choice">')}${field("Further author wording", '<textarea name="followup"></textarea>')}<p class="hint">A saved exchange preserves its wording and context. You can interpret individual passages afterwards.</p><button class="primary">Keep exchange</button></form>`);
}
export async function saveConversation(form) {
    const f = dataOf(form), question = uuid(), turn = uuid();
    const opts = f.options
        .split("\n")
        .filter((x) => x.trim())
        .map((text, index) => ({
        id: uuid(),
        kind: "Option",
        title: "Option " + (index + 1),
        text,
        ordinal: index + 1,
        refs: [question],
        visibility: "author",
    }));
    const chosen = f.choice ? opts[Number(f.choice) - 1] : undefined;
    if (f.choice && !chosen)
        throw Error("Choose an option number from this exchange.");
    const entries = [
        {
            id: question,
            kind: "Turn",
            title: f.question.slice(0, 90),
            text: f.question,
            role: "question",
            visibility: "author",
        },
        ...opts,
        {
            id: turn,
            kind: "Turn",
            title: "Author’s reply",
            text: f.reply,
            refs: [question, ...(chosen ? [chosen.id] : [])],
            ...(chosen ? { selectedOption: chosen.id } : {}),
            visibility: "author",
        },
    ];
    if (f.followup)
        entries.push({
            id: uuid(),
            kind: "Turn",
            title: "Further author wording",
            text: f.followup,
            refs: [turn],
            visibility: "author",
        });
    await putRecords(entries, "Keep conversation exchange");
    close();
    await refresh();
}
