import {
  api,
  button,
  close,
  ctx,
  dialog,
  esc,
  field,
  notify,
  qs,
  refresh,
  uuid,
} from "./core.js";

type Match = { start: number; end: number; context: string };

export async function inspectPassage(value: string, search = false) {
  const [record, number] = JSON.parse(value);
  const quote = search
    ? (document.querySelector("#new-evidence") as HTMLTextAreaElement).value
    : undefined;
  const result = await api(
    "anchors/" +
      encodeURIComponent(record) +
      "/" +
      number +
      "?" +
      qs({ branch: ctx.branch, quote }),
  );
  const status: Record<string, string> = {
    current: "The original passage is still current.",
    moved: "One matching passage was found in the selected version.",
    ambiguous:
      "The wording appears in several places. Choose the intended passage.",
    missing:
      "No matching passage was found. You can search for the revised wording.",
  };
  dialog(
    "Review source passage",
    "<p>" +
      esc(status[result.status]) +
      "</p><h3>Original wording</h3><blockquote>" +
      esc(result.original.quote) +
      "</blockquote>" +
      field(
        "Wording in the current source",
        '<textarea id="new-evidence">' + esc(result.quote) + "</textarea>",
      ) +
      button("find-passage", "Find matching passages", "secondary", value) +
      result.matches
        .map(
          (m: Match) =>
            '<article class="item"><p>' +
            esc(m.context) +
            "</p><small>Characters " +
            m.start +
            "–" +
            m.end +
            "</small> " +
            button(
              "repin-passage",
              "Use this passage",
              "small",
              JSON.stringify([
                record,
                number,
                result.currentVersion,
                result.quote,
                m.start,
                m.end,
              ]),
            ) +
            "</article>",
        )
        .join("") +
      (result.truncated
        ? '<p class="hint">Showing the first 25 matches. Select more surrounding words to narrow the results.</p>'
        : ""),
  );
}

export async function repinPassage(value: string) {
  const [record, number, sourceVersion, quote, start, end] = JSON.parse(value);
  await api("anchors/" + encodeURIComponent(record) + "/" + number, {
    branch: ctx.branch,
    expectedHead: ctx.data!.revision,
    key: uuid(),
    sourceVersion,
    quote,
    start,
    end,
  });
  close();
  await refresh();
  notify("Passage link updated. The previous citation remains in history.");
}

export async function showPremises(id: string) {
  const r = await api("proposals/" + encodeURIComponent(id) + "/premises");
  const excerpt = (record: any) =>
    record
      ? "<strong>" +
        esc(record.title) +
        "</strong><p>" +
        esc(record.text) +
        "</p>"
      : "<p>Absent at this revision.</p>";
  dialog(
    "Changed premises",
    r.changes.length
      ? r.changes
          .map(
            (c: any) =>
              '<article class="item"><h3>At submission</h3>' +
              excerpt(c.previous) +
              "<h3>Now</h3>" +
              excerpt(c.current) +
              "</article>",
          )
          .join("")
      : "<p>The recorded premises still match.</p>",
  );
}
