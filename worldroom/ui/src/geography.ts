import {
  button,
  close,
  ctx,
  dataOf,
  dialog,
  esc,
  field,
  guardsFor,
  notify,
  opt,
  options,
  putRecords,
  recordOptions,
  refresh,
  row,
  rows,
  uuid,
  type Row,
} from "./core.js";

type Point = [number, number];
let vertices: Point[] = [];
export function spatialGeometry(frame: string) {
  return rows()
    .filter(
      (r) =>
        ["Route", "SpatialFeature", "Feature"].includes(r.kind) &&
        (!frame || r.frame === frame),
    )
    .flatMap((r) => {
      const points = Array.isArray(r.points)
        ? r.points.filter(
            (p: any) =>
              Array.isArray(p) &&
              Number.isFinite(p[0]) &&
              Number.isFinite(p[1]),
          )
        : [];
      if (points.length < 2) return [];
      const element = r.shape === "boundary" ? "polygon" : "polyline";
      return [
        `<${element} class="spatial-mark" data-action="inspect" data-id="${esc(r.id)}" tabindex="0" role="button" aria-label="${esc(r.title)}" stroke="#996440" stroke-width="2.5" fill="${element === "polygon" ? "#c3c58f66" : "none"}" points="${points.map((p: Point) => p.join(",")).join(" ")}"><title>${esc(r.title)}</title></${element}>`,
      ];
    })
    .join("");
}
export function featureDialog(frame: string) {
  const frames = rows().filter((r) => r.kind === "Frame");
  vertices = [];
  dialog(
    "Map a route or boundary",
    `<form id="feature-form">${field("Feature name", '<input name="title" required>')}<div class="input-row">${field("Feature", `<select name="shape">${options(["route", "boundary", "connection"])}</select>`)}${field("Map frame", `<select name="frame">${opt("", "Create schematic frame")}${frames.map((r) => opt(r.id, r.title, r.id === frame)).join("")}</select>`)}</div><div class="input-row">${field("From or contained place", `<select name="from">${recordOptions("", "Unknown")}</select>`)}${field("To or containing region", `<select name="to">${recordOptions("", "Unknown")}</select>`)}</div>${field("Qualitative description", '<textarea name="text" placeholder="Across the channel, when the gates are open"></textarea>')}<details><summary>Sketch approximate geometry</summary><p class="hint">Click to add vertices. Arrow keys move the cursor and Space adds a point. Empty geometry preserves qualitative geography.</p><svg class="draw-feature" viewBox="0 0 625 300" tabindex="0" role="group" aria-label="Add approximate vertices"><path class="feature-path" fill="none" stroke="#996440" stroke-width="2"/><circle class="feature-cursor" cx="312" cy="150" r="4" fill="#204039"/></svg><div class="flex">${button("undo-vertex", "Remove last point", "small")}<small id="vertex-count">0 points</small></div></details><button class="primary">Save spatial feature</button></form>`,
  );
  const svg = document.querySelector<SVGSVGElement>(".draw-feature")!,
    cursor = svg.querySelector("circle")!;
  let x = 312,
    y = 150;
  const setCursor = (a: number, b: number) => {
    x = Math.max(0, Math.min(625, Math.round(a)));
    y = Math.max(0, Math.min(300, Math.round(b)));
    cursor.setAttribute("cx", String(x));
    cursor.setAttribute("cy", String(y));
  };
  const add = () => {
    vertices.push([x, y]);
    updateVertices();
  };
  svg.addEventListener("click", (e) => {
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(
      svg.getScreenCTM()!.inverse(),
    );
    setCursor(p.x, p.y);
    add();
  });
  svg.addEventListener("keydown", (e) => {
    if (e.key === " ") {
      e.preventDefault();
      add();
    }
    const move: Record<string, Point> = {
      ArrowUp: [0, -5],
      ArrowDown: [0, 5],
      ArrowLeft: [-5, 0],
      ArrowRight: [5, 0],
    };
    if (move[e.key]) {
      e.preventDefault();
      setCursor(x + move[e.key][0], y + move[e.key][1]);
    }
  });
}
function updateVertices() {
  document
    .querySelector(".feature-path")
    ?.setAttribute(
      "d",
      vertices.length ? "M" + vertices.map((p) => p.join(" ")).join(" L") : "",
    );
  document
    .querySelector("#vertex-count")
    ?.replaceChildren(vertices.length + " points");
}
export function undoVertex() {
  vertices.pop();
  updateVertices();
}
export async function saveFeature(form: HTMLFormElement) {
  const f = dataOf(form),
    from = row(f.from),
    to = row(f.to);
  if (vertices.length && vertices.length < (f.shape === "boundary" ? 3 : 2))
    throw Error(
      "Add more vertices or remove the sketch and keep only a qualitative description.",
    );
  if (!vertices.length && !f.text.trim() && !from && !to)
    throw Error("Describe the feature, link a place or sketch its shape.");
  const records: Row[] = [],
    frame = row(f.frame) || {
      id: uuid(),
      kind: "Frame",
      title: "Schematic map",
      space: "schematic",
      visibility: "author",
    };
  if (!f.frame) records.push(frame);
  const links = [
    frame.id,
    ...[from, to].filter((r): r is Row => !!r).map((r) => r.id),
  ];
  records.push({
    id: uuid(),
    kind: f.shape === "boundary" ? "SpatialFeature" : "Route",
    title: f.title,
    text: f.text,
    shape: f.shape,
    frame: frame.id,
    ...(vertices.length
      ? { points: vertices, precision: "approximate", units: "scene" }
      : {}),
    refs: links,
    ...(from ? { subject: from.id } : {}),
    ...(to ? { value: { ref: to.id } } : {}),
    basis: ctx.data!.revision,
    visibility: "author",
  });
  await putRecords(
    records,
    "Record spatial feature",
    guardsFor(row(f.frame), from, to),
  );
  close();
  await refresh();
  notify("Spatial feature saved.");
}
