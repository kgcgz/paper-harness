// draw.io's engine, run on figo's exports (figo/vector/drawio/engine.py).
//
// Loaded after draw.io's viewer (vendor/drawio/viewer-static.min.js), whose
// Graph, mxCodec, and mxGraphView are draw.io's own: geometry computed here is
// geometry draw.io will draw, with no guess at its routing.

// Attach each label marked figoEdge=<edge id> to that edge, where the label
// now sits (its geometry is absolute, on the layer). draw.io turns the label's
// center into a position along the edge (getRelativePoint, what dragging a
// label does); the label is drawn there, and the offset makes up the rest, so
// it lands on its old box and from now on travels with the edge.
// Returns {labelId: {edge, x, dx, dy}}: draw.io's relative geometry.
function figoAttachLabels(xml) {
  const doc = mxUtils.parseXml(xml);
  const container = document.createElement("div");
  document.body.appendChild(container);
  const graph = new Graph(container);
  const model = graph.getModel();
  new mxCodec(doc).decode(doc.getElementsByTagName("mxGraphModel")[0], model);
  const view = graph.view;
  const placed = {};
  for (const id in model.cells) {
    const label = model.cells[id];
    const edge = model.getCell(graph.getCellStyle(label).figoEdge || "");
    const state = edge && view.getState(edge);
    if (!state || !label.geometry) continue;
    const want = label.geometry;
    const along = view.getRelativePoint(
      state, want.x + want.width / 2, want.y + want.height / 2).x;
    const geometry = new mxGeometry(along, 0, want.width, want.height);
    geometry.relative = true;
    geometry.offset = new mxPoint(0, 0);
    model.beginUpdate();
    try {
      model.add(edge, label);
      model.setGeometry(label, geometry);
    } finally {
      model.endUpdate();
    }
    // Where draw.io drew it, in diagram units, against where it belongs.
    const drawn = view.getState(label);
    const dx = want.x - (drawn.x / view.scale - view.translate.x);
    const dy = want.y - (drawn.y / view.scale - view.translate.y);
    placed[id] = {edge: edge.id, x: along, dx: dx, dy: dy};
  }
  return placed;
}
