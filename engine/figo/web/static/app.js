// Figo web: the page side. It draws pi's records as a run transcript, a
// question as a form, and the selected figure pack in the sidebar. Every
// change of state comes from the server's event stream; a (re)connect starts
// with the whole state, so the page always redraws from it.
"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const TOOL_ARGS_MAX = 140;
const TEXT_FILES = /\.(md|txt|json|jsonl|toml|yaml|yml|tex|py|svg|csv|log|html|css|js)$/i;
const IMAGE_FILES = /\.(png|jpe?g|webp|gif)$/i;
// The extension adds these to a select (pi/figo/ui.ts); they are never a picture.
const EXTRA_OPTIONS = ["Type an answer…", "Done: take the recommendations for the rest"];
const RECOMMENDED = /\s+\(recommended\)$/;

const page = {
  status: {},
  dialog: null,
  busy: false,
  figure: null, // the figure id the sidebar shows, "project/fig-name"
  figures: new Map(), // id -> figure summary from /api/projects
  tab: "candidates",
  assistant: null, // the element the streaming reply is written into
  tools: new Map(), // toolCallId -> <details>
};

// -- helpers ---------------------------------------------------------------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === undefined || child === null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

/** Replace ``node``'s children, skipping the empty ones (replaceChildren
 * would print null as text). */
function put(node, ...children) {
  node.replaceChildren(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

// Markdown from figo and the model: raw HTML is shown as text, and links go
// only to the web or to anchors.
marked.use({
  renderer: {
    html(token) {
      return escapeHtml(typeof token === "string" ? token : token.text);
    },
    link(href, title, text) {
      const safe = /^(https?:|mailto:|#)/i.test(href || "") ? href : "#";
      const titled = title ? ` title="${escapeHtml(title)}"` : "";
      return `<a href="${escapeHtml(safe)}"${titled} target="_blank" rel="noopener">${text}</a>`;
    },
    image(href, _title, text) {
      return escapeHtml(text || href || "");
    },
  },
});

function markdown(text) {
  const div = el("div", { class: "md" });
  div.innerHTML = marked.parse(String(text || ""));
  return div;
}

/** A picture a note names by its absolute path. */
function fileUrl(path) {
  return `/api/file?path=${encodeURIComponent(path)}`;
}

/** A file inside the selected figure's pack, by its pack-relative path. */
function packUrl(figure, rel) {
  return `/api/figures/${figure.split("/").map(encodeURIComponent).join("/")}/file?path=${encodeURIComponent(rel)}`;
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  };
  const reply = await fetch(path, options);
  const data = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(data.error || data.detail?.[0]?.msg || `${reply.status} ${reply.statusText}`);
  return data;
}

// -- toasts ---------------------------------------------------------------------
// A stack, newest in front: two older ones peek out behind it, the rest wait
// hidden. Hovering the stack fans it out and stops every toast's clock, so a
// message is never taken away while it is being read.

const TOAST_SHOWN = 3;
const TOAST_STEP_MS = 250;
const toasts = { list: [], hover: false }; // list: {node, left}, oldest first

function toast(message, level = "info") {
  const node = el("div", { class: `toast ${level} enter`, role: level === "error" ? "alert" : "status" }, message);
  const item = { node, left: level === "error" ? 9000 : 5000 };
  toasts.list.push(item);
  $("#toasts").append(node);
  stackToasts();
  requestAnimationFrame(() => requestAnimationFrame(() => node.classList.remove("enter")));
  const tick = () => {
    if (!toasts.list.includes(item)) return;
    // Only a toast in view counts down: one waiting hidden behind the stack
    // gets its whole time once it comes forward.
    if (!toasts.hover && Number(node.dataset.depth) < TOAST_SHOWN) item.left -= TOAST_STEP_MS;
    if (item.left <= 0) dropToast(item);
    else setTimeout(tick, TOAST_STEP_MS);
  };
  setTimeout(tick, TOAST_STEP_MS);
}

function dropToast(item) {
  toasts.list.splice(toasts.list.indexOf(item), 1);
  item.node.classList.add("leave");
  item.node.removeAttribute("data-depth");
  setTimeout(() => item.node.remove(), parseFloat(motion("--slow")) || 300);
  stackToasts();
}

/** Place each toast by its depth (0 = newest): tucked behind the newest, or,
 * fanned out, stacked upward by the real heights of the newer ones. */
function stackToasts() {
  const tray = $("#toasts");
  tray.classList.toggle("fanned", toasts.hover);
  let rise = 0;
  [...toasts.list].reverse().forEach((item, depth) => {
    const { node } = item;
    node.dataset.depth = String(depth);
    node.style.zIndex = String(TOAST_SHOWN + 10 - depth);
    const hidden = depth >= TOAST_SHOWN;
    if (hidden) node.setAttribute("aria-hidden", "true");
    else node.removeAttribute("aria-hidden");
    const y = toasts.hover ? rise : depth * 10;
    node.style.setProperty("--y", `${y}px`);
    node.style.setProperty("--s", toasts.hover ? "1" : String(1 - Math.min(depth, TOAST_SHOWN) * 0.05));
    if (!hidden) rise += node.offsetHeight + 8;
  });
  // The toasts are placed absolutely, so the tray has no height of its own.
  // Give it the stack's, gaps included: the pointer then never leaves the
  // tray on its way from one fanned toast to the next.
  const front = toasts.list.at(-1)?.node;
  const peeks = Math.min(toasts.list.length, TOAST_SHOWN) - 1;
  tray.style.height = !front ? "0" : toasts.hover ? `${rise - 8}px` : `${front.offsetHeight + peeks * 10}px`;
}

/** Open a picture full size; given the element it was clicked on, the
 * picture grows out of it. */
function showPicture(src, caption, from = null) {
  const box = $("#lightbox");
  const img = $("img", box);
  const rect = from?.getBoundingClientRect() || null;
  img.src = src;
  img.alt = caption || "";
  $(".caption", box).textContent = caption || "";
  box.showModal();
  // The dialog grows, not the picture in it: a modal dialog clips what moves
  // inside it. The dialog takes its size from the picture, so wait until the
  // picture is decoded; one that fails to load simply opens without motion.
  img.decode().then(() => grow(box, rect), () => {});
}

// -- motion -------------------------------------------------------------------
// Scripted motion reads its duration and curve from the CSS tokens, so CSS
// and script move alike; reduced motion skips it, as the CSS does.

const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");

function motion(token) {
  return getComputedStyle(document.documentElement).getPropertyValue(token).trim();
}

/** FLIP: play ``node`` from the box ``from`` (a DOMRect) to where it is now.
 * One scale on both axes, centers aligned, so a picture is never squashed;
 * transform and opacity only, so it stays on the compositor. */
function grow(node, from) {
  if (!node || !from || reducedMotion.matches || !node.animate) return;
  const to = node.getBoundingClientRect();
  if (!to.width || !to.height || !from.width) return;
  const scale = from.width / to.width;
  const dx = from.left + from.width / 2 - (to.left + to.width / 2);
  const dy = from.top + from.height / 2 - (to.top + to.height / 2);
  node.animate([
    { transform: `translate(${dx}px, ${dy}px) scale(${scale})`, opacity: 0.6 },
    { transform: "none", opacity: 1 },
  ], { duration: parseFloat(motion("--slow")) || 300, easing: motion("--ease") || "ease-out" });
}

function oneLine(value, max = TOOL_ARGS_MAX) {
  const text = typeof value === "string" ? value : JSON.stringify(value ?? "");
  const line = text.replace(/\s+/g, " ").trim();
  return line.length > max ? `${line.slice(0, max - 1)}…` : line;
}

function resultText(result) {
  if (result === undefined || result === null) return "";
  const content = Array.isArray(result) ? result : result.content;
  if (Array.isArray(content)) {
    return content.map((part) => (part.type === "text" ? part.text : `[${part.type}]`)).join("\n");
  }
  return typeof result === "string" ? result : JSON.stringify(result, null, 2);
}

function seconds(ms) {
  return ms === undefined ? "" : `${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)} s`;
}

// -- the transcript ----------------------------------------------------------

const transcript = $("#transcript");

/** Make a change at the transcript's end, keeping it scrolled to the
 * bottom when it was there. */
function keepBottom(change) {
  const stick = transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight < 80;
  change();
  if (stick) transcript.scrollTop = transcript.scrollHeight;
}

function append(node) {
  $("#empty")?.remove();
  // Whatever follows a group of tool calls (the agent's reply, a note) folds
  // it, unless the user opened or closed it by hand.
  const last = transcript.lastElementChild;
  if (last?.matches("details.tools") && !last.dataset.held) last.open = false;
  keepBottom(() => transcript.append(node));
}

function addNote(note) {
  const tone = note.tone || "info";
  const node = el("div", { class: `note ${tone}` }, el("div", { class: "title" }, note.title || ""));
  if (note.facts?.length) {
    node.append(el("dl", { class: "facts" }, note.facts.map(([label, value]) => [el("dt", {}, label), el("dd", {}, value)])));
  }
  if (note.lines?.length) node.append(el("div", { class: "lines" }, note.lines.join("\n")));
  if (note.markdown) node.append(markdown(note.markdown));
  if (note.images?.length) {
    node.append(el("div", { class: "thumbs" }, note.images.map((path) => {
      const name = path.split("/").pop();
      return el("button", { type: "button", title: name, onclick: (event) => showPicture(fileUrl(path), name, event.currentTarget) },
        el("img", { src: fileUrl(path), alt: name, loading: "lazy" }));
    })));
  }
  append(node);
}

function messageText(message) {
  const content = message?.content;
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content.filter((part) => part.type === "text").map((part) => part.text).join("\n\n");
}

function onEvent(record) {
  switch (record.type) {
    case "agent_start":
      page.busy = true;
      break;
    case "agent_settled":
      page.busy = false;
      page.assistant = null;
      loadProjects();
      break;
    case "message_update": {
      const update = record.assistantMessageEvent || {};
      if (update.type !== "text_delta") break;
      if (!page.assistant) {
        page.assistant = el("div", { class: "msg assistant" }, el("div", { class: "md" }));
        page.assistant.dataset.raw = "";
        append(page.assistant);
      }
      page.assistant.dataset.raw += update.delta || "";
      page.assistant.replaceChildren(markdown(page.assistant.dataset.raw));
      break;
    }
    case "message_end": {
      const message = record.message || {};
      const text = messageText(message).trim();
      if (message.role === "assistant") {
        if (text) {
          const node = page.assistant || el("div", { class: "msg assistant" });
          node.replaceChildren(markdown(text));
          if (!node.isConnected) append(node);
        } else {
          page.assistant?.remove();
        }
        page.assistant = null;
      } else if (message.role === "user" && text) {
        append(el("div", { class: "msg user" }, text));
      }
      break;
    }
    case "tool_execution_start": {
      const row = toolRow(record);
      row.classList.add("running");
      drawGroupOf(row);
      break;
    }
    case "tool_execution_update":
      break;
    case "tool_execution_end": {
      const row = toolRow(record);
      row.classList.remove("running");
      row.classList.toggle("failed", Boolean(record.isError));
      row.dataset.ms = String(record.durationMs ?? 0);
      $(".ok", row).textContent = `${record.isError ? "error" : "ok"} ${seconds(record.durationMs)}`.trim();
      $(".result", row).textContent = resultText(record.result);
      drawGroupOf(row);
      break;
    }
    default:
      break;
  }
}

/** The collapsed row of one tool call, made on its first record. */
function toolRow(record) {
  let row = page.tools.get(record.toolCallId);
  if (row) return row;
  const args = record.args ?? {};
  row = el("details", { class: "tool" },
    el("summary", {},
      el("span", { class: "tname" }, record.toolName || "tool"),
      el("span", { class: "targs" }, oneLine(args)),
      el("span", { class: "ok" }, "…")),
    el("pre", { class: "args" }, JSON.stringify(args, null, 2)),
    el("pre", { class: "result" }, ""));
  page.tools.set(record.toolCallId, row);
  groupTools(row);
  return row;
}

/** Place a new tool row. A second call in a row folds both into one group;
 * later calls join it; a call after anything else stands alone, so a lone
 * call still reads as one line. */
function groupTools(row) {
  const last = transcript.lastElementChild;
  if (last?.matches("details.tools")) {
    keepBottom(() => last.append(row));
  } else if (last?.matches("details.tool")) {
    const group = el("details", { class: "tools" },
      el("summary", { onclick: () => { group.dataset.held = "1"; } }));
    keepBottom(() => { last.replaceWith(group); group.append(last, row); });
  } else {
    append(row);
  }
}

function drawGroupOf(row) {
  const group = row.parentElement;
  if (group?.matches("details.tools")) drawGroup(group);
}

/** One line for a group: how many calls, their time, and how they went. It
 * opens while a call runs, so the work in progress is in view. */
function drawGroup(group) {
  const rows = [...group.querySelectorAll(":scope > .tool")];
  const running = rows.some((row) => row.classList.contains("running"));
  const failed = rows.some((row) => row.classList.contains("failed"));
  const ms = rows.reduce((sum, row) => sum + Number(row.dataset.ms || 0), 0);
  group.classList.toggle("running", running);
  group.classList.toggle("failed", failed);
  put($(":scope > summary", group),
    el("span", { class: "count" }, `${rows.length} tool calls`),
    ms ? el("span", { class: "took" }, seconds(ms)) : null,
    el("span", { class: "ok" }, running ? "…" : failed ? "error" : "ok"));
  if (running && !group.dataset.held) group.open = true;
}

// -- the drafting table: the run's progress ----------------------------------
// The extension sends a figure task's progress as one JSON snapshot, the
// only line of the widget figo-progress (pi/figo/progress.ts), and clears it
// when the task ends. The board draws it: the stages on the left, on the
// right the newest picture as a sheet and the stage's pictures under it. The
// pictures come from the snapshot (candidates, references) or from the pack
// (/api/progress/assets); what stage the run is in comes only from figo.

const PROGRESS = "figo-progress";
const STAGE_NAMES = {
  prepare: "Read paper", spec: "Brief & spec", style: "Style sets", blueprint: "Candidates", deliver: "Deliver",
  edit: "Edit", reconstruct: "Reconstruct", brief: "Brief", template: "Template", fill: "Fill",
};
// Stages whose pictures appear while they run: the page asks for them again.
const POLLED_STAGES = new Set(["prepare", "spec", "style", "edit", "reconstruct", "brief", "template", "fill"]);
const POLL_MS = 3000;

const board = {
  snap: null, // the last snapshot, or null with no task running
  at: 0, // when it came: the clocks tick on from it
  assets: null, // {figure, images, text} of the stage in assetsFor
  assetsFor: "", // "<pack>\n<stage>" the assets were asked for
  drawn: [], // candidate names in the order they were drawn: the newest is the hero
  pick: null, // the strip item the hero shows instead of its default, by key
  view: null, // what drawBoard last drew, for a preview without a redraw
  sigs: {}, // what each part was drawn from, so an unchanged part is left alone
};

function stageName(name) {
  return STAGE_NAMES[name] || String(name).replace(/[_-]+/g, " ").replace(/^./, (c) => c.toUpperCase());
}

/** 372000 → "6:12"; an hour or more → "1:02:03". */
function clock(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const [h, m, s] = [Math.floor(total / 3600), Math.floor(total / 60) % 60, total % 60];
  const pad = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** The snapshot in a widget's lines, or null for one this page cannot read
 * (not JSON, another version): the board then stays collapsed. */
function readSnapshot(lines) {
  if (!lines?.length) return null;
  let snap;
  try {
    snap = JSON.parse(lines[0]);
  } catch {
    return null;
  }
  if (!snap || snap.v !== 1 || !Array.isArray(snap.stages)) return null;
  snap.references = Array.isArray(snap.references) ? snap.references : [];
  if (snap.drawing && !Array.isArray(snap.drawing.candidates)) snap.drawing = null;
  return snap;
}

function setSnapshot(snap) {
  board.snap = snap;
  board.at = Date.now();
  if (!snap?.drawing) board.drawn = [];
  for (const c of snap?.drawing?.candidates || []) {
    if (c.state === "drawn" && !board.drawn.includes(c.name)) board.drawn.push(c.name);
  }
  const wanted = snap?.pack ? `${snap.pack}\n${assetStage(snap)}` : "";
  if (wanted !== board.assetsFor) {
    board.assetsFor = wanted;
    board.assets = null;
    board.pick = null;
    loadAssets();
  }
  drawBoard();
}

/** The stage whose pictures the hero shows: the current one; between style
 * and blueprint (no stage current) the picked references; after the
 * blueprint, the chosen one. */
function assetStage(snap) {
  const current = snap.stages.find((stage) => stage.state === "current");
  if (current) return current.name;
  const done = snap.stages.filter((stage) => stage.state === "done").map((stage) => stage.name);
  if (done.includes("blueprint")) return "deliver";
  if (snap.references.length) return "references";
  return done.at(-1) || "";
}

async function loadAssets() {
  const key = board.assetsFor;
  if (!key) return;
  const [pack, stage] = key.split("\n");
  try {
    const data = await api(`/api/progress/assets?pack=${encodeURIComponent(pack)}&stage=${encodeURIComponent(stage)}`);
    if (board.assetsFor !== key) return;
    board.assets = data;
    drawBoard();
  } catch {
    // The board keeps what it has; the next poll asks again.
  }
}

/** A file of the running pack, by its pack-relative path. */
function runFile(rel) {
  return fileUrl(`${board.snap.pack.replace(/\/$/, "")}/${rel}`);
}

function drawBoard() {
  const snap = board.snap;
  const ask = picturesOf(page.dialog).length ? page.dialog : null;
  const node = $("#board");
  node.classList.toggle("collapsed", !snap && !ask);
  node.classList.toggle("bare", !snap);
  $("#board-side").hidden = !snap;
  if (!snap && !ask) {
    board.sigs = {};
    board.view = null;
    drawLine();
    return;
  }
  if (snap) drawTimeline(snap);
  let view;
  if (ask) view = questionView(ask);
  else if (snap.drawing?.candidates.length) view = drawingView(snap);
  else if (assetStage(snap) === "references" && snap.references.some((r) => r.image)) view = referencesView(snap);
  else view = assetsView(snap);
  board.view = view;
  drawAsk(ask);
  drawStrip(view.items);
  drawHero();
  tick();
}

/** One line for a board with no run: the figure most recently worked on. */
function drawLine() {
  const line = $("#board-line");
  let last = null;
  for (const figure of page.figures.values()) if (!last || figure.updated > last.updated) last = figure;
  line.disabled = !last;
  line.onclick = last ? () => selectFigure(last.id) : null;
  if (!last) {
    put(line, el("span", {}, "No figure is running. Start one on the left."));
    return;
  }
  const [project, name] = last.id.split("/");
  const [css, label] = stateLabel(last.state);
  put(line,
    el("span", { class: "line-name" }, name.replace(/^fig-/, "")),
    el("span", { class: "line-project", title: project }, project),
    el("span", { class: `state ${css}` }, label));
}

/** Rebuild a part only when what it is drawn from changed: a snapshot comes
 * every quarter second, and a rebuilt picture would fade in again. */
function changed(part, sig) {
  if (board.sigs[part] === sig) return false;
  board.sigs[part] = sig;
  return true;
}

function drawTimeline(snap) {
  const now = $("#board-now");
  const line = snap.stopping ? "Stopping…" : snap.waiting ? "Waiting for your answer" : snap.step || "Working";
  if (now.textContent !== line) now.textContent = line;
  now.classList.toggle("waiting", Boolean(snap.waiting && !snap.stopping));
  now.classList.toggle("stopping", Boolean(snap.stopping));
  const timeline = $("#board-timeline");
  // The current stage also says whose move it is: the user's (waiting on an
  // answer) or nobody's (stopping). A stop outranks a pending question.
  const mood = snap.stopping ? "stopping" : snap.waiting ? "ask" : "";
  const sig = JSON.stringify([mood, snap.stages.map((s) => [s.name, s.state, s.state === "done" ? s.elapsed_ms : 0])]);
  if (changed("timeline", sig)) {
    put(timeline, snap.stages.map((stage) => {
      const state = { done: "done", current: "now" }[stage.state] || "pending";
      let time = null;
      if (state === "done") time = el("span", { class: "time" }, stage.elapsed_ms === null ? "–" : clock(stage.elapsed_ms));
      if (state === "now") time = el("span", { class: "time", "data-tick": "" });
      const now = state === "now";
      return el("li", { class: now && mood ? `now ${mood}` : state, "data-stage": stage.name, "aria-current": now ? "step" : undefined },
        el("div", { class: "row" }, el("span", { class: "label", title: stage.name }, stageName(stage.name)), time),
        now && mood === "ask" ? el("span", { class: "pill" }, "Your turn") : null);
    }));
  }
  // The live line sits under the current stage; between stages, under the timeline.
  const current = $("li.now", timeline);
  const home = current || $("#board-side");
  if (now.parentElement !== home) (current ? current.append(now) : timeline.after(now));
  const ticking = current ? $(".time", current) : null;
  if (ticking) ticking.dataset.base = String(snap.stages.find((s) => s.state === "current")?.elapsed_ms ?? 0);
  put($("#board-clock"),
    el("span", { class: "total", "data-tick": "", "data-base": String(snap.elapsed_ms || 0) }),
    el("span", { class: "cost", title: "What the run's models cost so far" }, `$${Number(snap.cost_usd || 0).toFixed(2)}`));
}

/** The clocks run on between snapshots, from the time each one came. */
function tick() {
  if (!board.snap) return;
  const since = Date.now() - board.at;
  for (const span of document.querySelectorAll("#board [data-tick]")) {
    const text = clock(Number(span.dataset.base || 0) + since);
    if (span.textContent !== text) span.textContent = text;
  }
}

// A view is what the board shows: strip items ({key, sig, hero, make}) and
// the hero by default ({src | text, caption} or {empty, hint}).

function questionView(dialog) {
  const pictures = picturesOf(dialog);
  const items = pictures.map(({ path, option }) => {
    const label = option.replace(RECOMMENDED, "");
    const recommended = RECOMMENDED.test(option);
    const key = `q:${option}`;
    return {
      key,
      sig: `${dialog.id}|${path}`,
      hero: { src: fileUrl(path), caption: recommended ? `${label}, recommended` : label },
      make: () => el("button", {
        type: "button",
        class: `thumb ask${recommended ? " recommended" : ""}`,
        "data-name": label,
        title: `Choose ${label}`,
        "aria-label": `Choose ${label}`,
        onclick: () => answer({ value: option }),
        onmouseenter: () => preview(key),
        onfocus: () => preview(key),
      },
      el("span", { class: "pic" }, el("img", { src: fileUrl(path), alt: "" })),
      el("span", { class: "name" }, label),
      recommended ? el("span", { class: "rec" }, "Recommended") : null),
    };
  });
  const first = items[pictures.findIndex(({ option }) => RECOMMENDED.test(option))] || items[0];
  return { items, hero: first.hero };
}

function drawingView(snap) {
  const drawing = snap.drawing;
  const items = drawing.candidates.map((c) => {
    const key = `c:${c.name}`;
    const meta = [c.model, c.direction ? `direction ${c.direction}` : ""].filter(Boolean).join(", ");
    const hero = c.state === "drawn" && c.image ? { src: runFile(c.image), caption: [c.name, meta].filter(Boolean).join(", ") } : null;
    const status = { drawing: "drawing", retrying: "retrying", failed: "failed" }[c.state];
    const note = { retrying: `attempt ${c.attempt ?? 1}: ${c.error || "failed"}`, failed: c.error || "failed" }[c.state];
    const pic = hero ? el("img", { src: hero.src, alt: "", class: "appear" }) : status;
    return {
      key,
      sig: JSON.stringify([c.state, c.image, c.attempt, c.error, meta]),
      hero,
      make: () => el(hero ? "button" : "div", {
        class: `thumb ${c.state}`,
        "data-name": c.name,
        type: hero ? "button" : undefined,
        title: c.error || (hero ? `Show ${c.name}` : `${c.name} is being drawn`),
        "aria-label": hero ? `Show ${c.name}` : undefined,
        onclick: hero ? (event) => preview(key, $(".pic", event.currentTarget)) : undefined,
        onmouseenter: hero ? () => preview(key) : undefined,
      },
      el("span", { class: "pic" }, pic),
      el("span", { class: "name" }, c.name),
      el("span", { class: "meta" }, note || meta)),
    };
  });
  const byName = (name) => items.find((item) => item.key === `c:${name}` && item.hero);
  const shown = byName(snap.chosen) || byName(board.drawn.at(-1));
  const models = drawing.models?.length ? ` with ${drawing.models.join(", ")}` : "";
  return {
    items,
    hero: shown?.hero || { empty: true, hint: `Drawing ${drawing.total || items.length} candidates${models}. Each one shows here as it finishes.` },
  };
}

function referencesView(snap) {
  const folder = snap.command === "figo-poster" ? "style" : "exemplars";
  const items = snap.references.filter((r) => r.image).map((r) => {
    const key = `r:${r.direction}`;
    const hero = { src: runFile(`${folder}/${r.image}`), caption: `Reference for direction ${r.direction}` };
    return { key, sig: r.image, hero, make: () => previewThumb(key, hero, `Direction ${r.direction}`) };
  });
  return { items, hero: items.at(-1).hero };
}

const ASSET_HINTS = {
  prepare: "The paper's pages show here once they are read.",
  spec: "Figures the agent opens while it researches show here, then the brief.",
  style: "Each direction's exemplar figures show here.",
  edit: "The plan's regions and each attempt show here as they are drawn.",
  reconstruct: "The image to redraw and each revision's render show here.",
  brief: "The brief shows here as it is written.",
  template: "The template candidates show here once they are drawn.",
  fill: "The poster shows here as it is revised.",
};

function assetsView(snap) {
  const stage = assetStage(snap);
  const data = board.assets || {};
  const images = data.images || [];
  const caption = (path, index) => {
    const file = path.split("/").pop();
    if (stage === "prepare") return path.includes("/pages/") ? `Page ${index + 1} of ${images.length}` : `From the paper: ${file}`;
    if (stage === "spec") return `Opened while researching: ${file}`;
    if (stage === "style") {
      if (snap.command === "figo-poster") return `Posters looked at: ${file}`;
      return `Exemplars, direction ${file.match(/^set-(\d+)/)?.[1] ?? "?"}`;
    }
    if (stage === "deliver") return snap.chosen ? `The chosen blueprint, ${snap.chosen}` : "The chosen blueprint";
    if (stage === "edit") {
      const version = path.match(/\/versions\/v(\d+)\.png$/)?.[1];
      if (version !== undefined) return `Version ${version}`;
      const round = path.match(/\/rounds\/(\d+)\//)?.[1];
      if (file === "regions.png") return `The plan's regions, round ${round}`;
      return `Round ${round}, attempt ${file.replace(/\.png$/, "")}`;
    }
    if (stage === "reconstruct") {
      if (file === "blueprint.png") return "The image to redraw";
      const revision = path.match(/\/revisions\/r(\d+)\//)?.[1];
      if (revision !== undefined) return `Revision ${Number(revision)}`;
      return "The reconstructed figure";
    }
    if (stage === "brief") return "The brief, as it is written";
    if (stage === "template") return `Template candidate ${file.replace(/\.png$/, "")}`;
    if (stage === "fill") {
      const revision = path.match(/\/revisions\/(\d+)\//)?.[1];
      return `The poster, revision ${revision}`;
    }
    return file;
  };
  const items = images.map((path, index) => {
    const key = `a:${path}`;
    const hero = { src: fileUrl(path), caption: caption(path, index) };
    return { key, sig: path, hero, make: () => previewThumb(key, hero, path.split("/").pop()) };
  });
  let hero;
  if (data.text) hero = { text: data.text, caption: stage === "spec" || stage === "brief" ? "The brief, as it is written" : "The idea" };
  else if (items.length) hero = (stage === "prepare" ? items[0] : items.at(-1)).hero;
  else hero = { empty: true, hint: data.figure ? ASSET_HINTS[stage] || "" : "" };
  return { items: items.length > 1 || data.text ? items : [], hero };
}

function previewThumb(key, hero, name) {
  return el("button", {
    type: "button",
    class: "thumb",
    "data-name": name,
    title: name,
    "aria-label": `Show ${name}`,
    onclick: (event) => preview(key, $(".pic", event.currentTarget)),
    onmouseenter: () => preview(key),
  }, el("span", { class: "pic" }, el("img", { src: hero.src, alt: "", loading: "lazy" })), el("span", { class: "name" }, name));
}

/** Show a strip item in the hero, until the strip changes. A click passes
 * the thumbnail's picture, and the hero grows out of it; a hover only
 * swaps (fading in), so sweeping the strip never sets the board moving. */
function preview(key, from = null) {
  board.pick = key;
  drawHero(from?.getBoundingClientRect() || null);
}

function drawAsk(ask) {
  const head = $("#board-ask");
  const options = $("#board-options");
  head.hidden = options.hidden = !ask;
  if (!changed("ask", ask ? ask.id : "")) return;
  if (!ask) {
    head.replaceChildren();
    options.replaceChildren();
    return;
  }
  put(head, questionText(ask));
  const rest = (ask.options || []).filter((option) => !picturesOf(ask).some((p) => p.option === option));
  put(options, el("div", { class: "options" },
    rest.length ? [...optionButtons(rest).children] : null,
    el("button", { type: "button", onclick: () => answer({ cancelled: true }) }, "Skip")));
}

function drawStrip(items) {
  const strip = $("#board-strip");
  strip.hidden = !items.length;
  if (!changed("strip", JSON.stringify(items.map((item) => [item.key, item.sig])))) return;
  const kept = new Map([...strip.children].map((node) => [node.dataset.key, node]));
  const nodes = items.map((item) => {
    const old = kept.get(item.key);
    if (old && old.dataset.sig === item.sig) return old;
    const made = item.make();
    made.dataset.key = item.key;
    made.dataset.sig = item.sig;
    return made;
  });
  // Same slots in the same order: swap only what changed, so the others'
  // pictures are not inserted (and faded in) again.
  const slots = [...strip.children];
  if (nodes.length === slots.length && nodes.every((node, i) => slots[i].dataset.key === node.dataset.key)) {
    nodes.forEach((node, i) => { if (slots[i] !== node) slots[i].replaceWith(node); });
  } else {
    put(strip, nodes);
  }
  // A new picture (or slot) takes the hero back from a preview.
  board.pick = null;
}

/** Draw the hero; ``from`` (a DOMRect) is where a click came from. A click
 * grows the sheet even when the hover already showed that picture: the
 * click is the choice, and it should feel like one. */
function drawHero(from = null) {
  const view = board.view;
  if (!view) return;
  const picked = board.pick && view.items.find((item) => item.key === board.pick && item.hero);
  const hero = picked?.hero || view.hero;
  const shownKey = picked?.key || view.items.find((item) => item.hero === view.hero)?.key;
  for (const node of $("#board-strip").children) node.classList.toggle("shown", node.dataset.key === shownKey);
  if (!changed("hero", JSON.stringify(hero))) {
    grow($("#board-hero .sheet"), from);
    return;
  }
  let sheet;
  if (hero.src) {
    sheet = el("div", { class: "sheet" }, el("img", {
      src: hero.src, alt: hero.caption || "", class: "appear", title: "Open larger",
      onclick: (event) => showPicture(hero.src, hero.caption, event.currentTarget),
    }));
  } else if (hero.text) {
    sheet = el("div", { class: "sheet text" }, markdown(hero.text));
  } else {
    sheet = el("div", { class: "sheet empty" }, el("div", {}, el("strong", {}, "No pictures yet"), hero.hint || null));
  }
  put($("#board-hero"), sheet, hero.caption ? el("figcaption", {}, hero.caption) : null);
  grow(sheet, from);
}

// -- the question --------------------------------------------------------------

const dialogForm = $("#dialog");

function closeDialog(id) {
  if (!page.dialog || (id && page.dialog.id !== id)) return;
  page.dialog = null;
  dialogForm.hidden = true;
  dialogForm.replaceChildren();
  drawBoard();
}

/** A question's pictures, each with the option it answers: ``images[i]``
 * pairs with ``options[i]``, the extension's extra options excluded. */
function picturesOf(dialog) {
  const options = dialog?.options || [];
  return (dialog?.question?.images || []).map((path, index) => ({ path, option: options[index] }))
    .filter(({ option }) => option !== undefined && !EXTRA_OPTIONS.includes(option));
}

async function answer(reply) {
  const id = page.dialog?.id;
  if (!id) return;
  // Only the open question's own controls: the board's other thumbnails stay usable.
  for (const button of document.querySelectorAll("#dialog button, #board-ask button, #board-strip button.ask, #board-options button")) {
    button.disabled = true;
  }
  try {
    await api("/api/answer", { id, ...reply });
    closeDialog(id);
  } catch (error) {
    toast(error.message, "warning");
    closeDialog(id);
  }
}

/** A select's options as buttons; each answers with its own text. */
function optionButtons(options) {
  return el("div", { class: "options" }, options.map((option) => el("button", {
    type: "button",
    class: RECOMMENDED.test(option) ? "recommended" : undefined,
    onclick: () => answer({ value: option }),
  }, option.replace(RECOMMENDED, "  · recommended"))));
}

/** A question's head, its why, and the notes that asked it. */
function questionText(dialog) {
  const [head, ...why] = String(dialog.title || "").split("\n");
  const parts = [el("p", { class: "head" }, head)];
  if (why.length) parts.push(el("p", { class: "why" }, why.join("\n")));
  if (dialog.question?.markdown) parts.push(el("div", { class: "question" }, markdown(dialog.question.markdown)));
  // A confirmation's message says what will run: it is always shown.
  if (dialog.message) parts.push(el("div", { class: "question" }, markdown(dialog.message)));
  return parts;
}

function showDialog(dialog) {
  page.dialog = dialog;
  board.pick = null;
  if (picturesOf(dialog).length) {
    // A picture question is asked on the board, where its pictures are.
    dialogForm.hidden = true;
    dialogForm.replaceChildren();
    drawBoard();
    return;
  }
  const options = dialog.options || [];
  const parts = questionText(dialog);

  if (dialog.method === "select" && options.length) parts.push(optionButtons(options));
  if (dialog.method === "confirm") {
    parts.push(el("div", { class: "options" },
      el("button", { type: "button", class: "primary", onclick: () => answer({ confirmed: true }) }, "Yes"),
      el("button", { type: "button", onclick: () => answer({ confirmed: false }) }, "No")));
  }
  let text = null;
  if (dialog.method === "input" || dialog.method === "editor") {
    text = el("textarea", { rows: dialog.method === "editor" ? 8 : 2, placeholder: dialog.placeholder || "" });
    text.value = dialog.prefill || "";
    parts.push(text);
  }
  parts.push(el("div", { class: "row" },
    text ? el("button", { type: "submit", class: "primary" }, "Send answer") : null,
    el("button", { type: "button", onclick: () => answer({ cancelled: true }) }, "Skip")));
  put(dialogForm, parts);
  drawBoard();
  dialogForm.onsubmit = (event) => {
    event.preventDefault();
    if (text) answer({ value: text.value });
  };
  dialogForm.hidden = false;
  if (text) text.focus();
}

// -- status, mode, pi -------------------------------------------------------------

function onStatus(key, text) {
  if (text === null || text === undefined) delete page.status[key];
  else page.status[key] = text;
  $("#run-status").textContent = page.status["figo-run"] || "";
  const mode = page.status["figo-mode"] || "";
  $("#auto").checked = /auto/i.test(mode);
}

function onWidget(key, lines) {
  if (key === PROGRESS) setSnapshot(readSnapshot(lines));
}

function onPi(state) {
  const running = state === "running";
  const label = $("#pi-state");
  label.textContent = running ? "pi running" : "pi stopped";
  label.classList.toggle("down", !running);
  const banner = $("#banner");
  banner.hidden = running;
  banner.textContent = running ? "" : "pi stopped. Figo web restarts it once; if this stays, restart figo web.";
  if (!running) {
    closeDialog();
    setSnapshot(null); // the run died with pi; the relay dropped its widgets
  }
}

function take(item) {
  switch (item.kind) {
    case "event": onEvent(item.record); break;
    case "note": addNote(item); break;
    case "dialog": showDialog(item); break;
    case "dialog_closed": closeDialog(item.id); break;
    case "status": onStatus(item.key, item.text); break;
    case "notify": toast(item.message, item.level); break;
    case "widget": onWidget(item.key, item.lines); break;
    case "pi": onPi(item.state); if (item.state === "running") loadModels(); break;
    case "session": clearTranscript(); closeDialog(); toast("New session started."); break;
    default: break;
  }
}

const EMPTY = "Start a figure on the left, or continue one. Questions, notes, and every tool call show up here. Type / for commands.";

function clearTranscript() {
  transcript.replaceChildren(el("p", { id: "empty", class: "empty" }, EMPTY));
  page.tools.clear();
  page.assistant = null;
}

function redraw(state) {
  clearTranscript();
  page.status = {};
  closeDialog();
  for (const item of state.history || []) {
    // The history's own dialogs are replayed by state.dialog, the open one.
    if (item.kind !== "dialog" && item.kind !== "dialog_closed") take(item);
  }
  page.assistant = null;
  page.status = { ...(state.status || {}) };
  onStatus("", null);
  onWidget(PROGRESS, (state.widgets || {})[PROGRESS]);
  page.busy = state.busy;
  onPi(state.pi);
  if (state.pi === "running") loadModels();
  if (state.dialog) showDialog(state.dialog);
}

function connect() {
  const source = new EventSource("/api/events");
  source.addEventListener("state", (event) => redraw(JSON.parse(event.data)));
  source.onmessage = (event) => take(JSON.parse(event.data));
  source.onerror = () => {
    $("#pi-state").textContent = "reconnecting…";
  };
}

// -- pi's model ------------------------------------------------------------

// In RPC mode pi has no model picker of its own, and a default it cannot
// resolve falls back to a model the user may have no access to.
async function loadModels() {
  const menu = $("#model");
  let data;
  try {
    data = await api("/api/models");
  } catch (error) {
    put(menu, el("option", { value: "" }, "Unavailable"));
    menu.title = error.message;
    return;
  }
  const groups = new Map();
  for (const model of data.models) {
    if (!groups.has(model.provider)) groups.set(model.provider, el("optgroup", { label: model.provider }));
    groups.get(model.provider).append(el("option", { value: model.ref }, model.name));
  }
  put(menu, data.current ? null : el("option", { value: "" }, "Choose a model"), [...groups.values()]);
  if (!data.models.length) put(menu, el("option", { value: "" }, "No models in pi"));
  menu.value = data.current || "";
  menu.title = data.current || "";
}

// -- projects -------------------------------------------------------------------

const STATE_LABELS = {
  new: "new", started: "in progress", blueprint_ready: "blueprint ready",
  passed: "passed", failed: "failed", delivered: "delivered",
  edited: "edited", filling: "filling", spec_ready: "spec ready", styled: "styled",
  needs_decision: "needs decision",
};
const PROJECT_NAMES = { edit: "Edit packs", poster: "Poster packs" };

/** A figure's state as its CSS class and its words. */
function stateLabel(state = "new") {
  return [state === "blueprint_ready" ? "ready" : state, STATE_LABELS[state] || state.replace(/_/g, " ")];
}

async function loadProjects() {
  let projects;
  try {
    projects = await api("/api/projects");
  } catch (error) {
    toast(`Could not list the figures: ${error.message}`, "error");
    return;
  }
  page.figures.clear();
  const list = $("#project-list");
  if (!projects.length) {
    list.replaceChildren(el("p", { class: "hint empty-list" }, "No figures yet."));
    return;
  }
  list.replaceChildren(...projects.map((project) => el("div", { class: "project" },
    el("div", { class: "project-name", title: project.id }, PROJECT_NAMES[project.kind] || project.id),
    project.figures.map((figure) => {
      page.figures.set(figure.id, figure);
      const [css, label] = stateLabel(figure.state);
      return el("button", {
        type: "button",
        class: "figure-row",
        "data-id": figure.id,
        "aria-current": figure.id === page.figure ? "true" : undefined,
        onclick: () => selectFigure(figure.id),
      },
      el("span", { class: "name", title: figure.title || figure.id }, figure.id.split("/")[1].replace(/^fig-/, "")),
      el("span", { class: `state ${css}` }, label));
    }))));
  drawBoard();
  if (!page.figure && projects[0]?.figures[0]) selectFigure(projects[0].figures[0].id);
  else if (page.figure) markSelected();
}

function markSelected() {
  for (const row of document.querySelectorAll(".figure-row")) {
    row.toggleAttribute("aria-current", row.dataset.id === page.figure);
    if (row.dataset.id === page.figure) row.setAttribute("aria-current", "true");
  }
  const figure = page.figures.get(page.figure);
  $("#figure-title").textContent = figure ? (figure.title || figure.id) : "No figure selected";
  $("#resume").hidden = !figure;
  $("#resume").textContent = figure?.kind === "edit" ? "Continue this edit"
    : figure?.kind === "poster" ? "Continue this poster" : "Continue this figure";
}

function selectFigure(id) {
  page.figure = id;
  markSelected();
  showTab(page.tab);
}

// -- the sidebar --------------------------------------------------------------------

const panel = $("#panel");

function showTab(name) {
  page.tab = name;
  for (const tab of document.querySelectorAll(".tabs button")) {
    tab.setAttribute("aria-selected", String(tab.dataset.tab === name));
  }
  if (!page.figure) {
    put(panel, el("p", { class: "hint" }, "Pick a figure on the left to see its candidates, sessions, files, and report."));
    return;
  }
  const figure = page.figure;
  const draw = { candidates: drawCandidates, trajectory: drawRuns, files: drawTree, report: drawReport }[name];
  put(panel, el("p", { class: "hint" }, "Loading…"));
  draw(figure).catch((error) => {
    if (page.figure === figure) put(panel, el("p", { class: "error-text" }, error.message));
  });
}

function figurePath(figure) {
  return `/api/figures/${figure.split("/").map(encodeURIComponent).join("/")}`;
}

async function drawCandidates(figure) {
  const data = await api(`${figurePath(figure)}/candidates`);
  if (page.figure !== figure) return;
  const parts = [];
  const headings = { edit: ["Versions", "No versions yet."], poster: ["Template candidates", "No template candidates yet. They appear once the templates are drawn."] };
  const [heading, empty] = headings[data.kind] || ["Blueprint candidates", "No blueprint candidates yet. They appear once the image models have drawn them."];
  if (!data.candidates.length && !data.references.length) {
    parts.push(el("p", { class: "hint" }, empty));
  }
  if (data.candidates.length) {
    parts.push(el("h3", {}, heading));
    parts.push(el("div", { class: "grid" }, data.candidates.map((c) => {
      const meta = [c.model, c.parent ? `revised from ${c.parent}` : ""].filter(Boolean).join(", ");
      return el("button", {
        type: "button",
        class: `card${c.chosen ? " chosen" : ""}`,
        onclick: (event) => c.image && showPicture(packUrl(figure, c.image), `${c.name}${meta ? ` (${meta})` : ""}`, $(".sheet", event.currentTarget)),
      },
      el("div", { class: "sheet" }, c.image ? el("img", { src: packUrl(figure, c.image), alt: c.name, loading: "lazy" }) : null),
      el("strong", {}, c.chosen ? `${c.name}, chosen` : c.name),
      meta ? el("span", { class: "meta" }, meta) : null,
      c.error ? el("span", { class: "error-text" }, c.error) : null,
      c.screening?.findings?.length ? el("span", { class: "meta" }, `${c.screening.findings.length} OCR findings`) : null);
    })));
  }
  for (const ref of data.references) {
    parts.push(el("h3", {}, `References${ref.direction ? ` for ${ref.direction}` : ""}${ref.structure ? `: ${ref.structure}` : ""}`));
    parts.push(el("div", { class: "grid" }, ref.images.map((image, index) => el("button", {
      type: "button",
      class: `card${image === ref.reference ? " chosen" : ""}`,
      onclick: (event) => showPicture(packUrl(figure, image), ref.ids[index] || image, $(".sheet", event.currentTarget)),
    },
    el("div", { class: "sheet" }, el("img", { src: packUrl(figure, image), alt: ref.ids[index] || image, loading: "lazy" })),
    el("span", { class: "meta" }, ref.ids[index] || image.split("/").pop())))));
  }
  put(panel, ...parts);
}

async function drawRuns(figure) {
  const runs = await api(`${figurePath(figure)}/runs`);
  if (page.figure !== figure) return;
  if (!runs.length) {
    put(panel, el("p", { class: "hint" }, "No agent sessions in this pack yet."));
    return;
  }
  put(panel, el("div", { class: "runs-list" }, runs.map((run) => el("button", {
    type: "button",
    onclick: () => drawRun(figure, run.id).catch((error) => toast(error.message, "error")),
  },
  el("strong", {}, run.phase || run.id), " ",
  el("span", { class: `state ${run.passed ? "passed" : run.error ? "failed" : ""}` },
    [run.passed === true ? "passed" : run.passed === false ? "not passed" : "", run.error ? "error" : "",
      run.tool_calls !== undefined ? `${run.tool_calls} calls` : "", run.elapsed_s ? `${Math.round(run.elapsed_s)} s` : ""]
      .filter(Boolean).join(", "))))));
}

async function drawRun(figure, runId) {
  const run = await api(`${figurePath(figure)}/runs/${encodeURIComponent(runId)}`);
  if (page.figure !== figure) return;
  const tools = [...new Set(run.calls.map((call) => call.tool))].sort();
  const which = el("select", {}, el("option", { value: "" }, "All tools"), tools.map((t) => el("option", { value: t }, t)));
  const errorsOnly = el("input", { type: "checkbox" });
  const body = el("tbody");
  const fill = () => {
    body.replaceChildren(...run.calls
      .filter((call) => (!which.value || call.tool === which.value) && (!errorsOnly.checked || call.error))
      .map((call) => el("tr", { class: call.error ? "failed" : undefined },
        el("td", {}, call.tool),
        el("td", { class: "args" }, oneLine(call.arguments, 400), call.error ? el("div", { class: "error-text" }, call.error) : null),
        el("td", {}, call.elapsed_s !== undefined && call.elapsed_s !== null ? `${Number(call.elapsed_s).toFixed(1)} s` : ""))));
  };
  which.onchange = fill;
  errorsOnly.onchange = fill;
  fill();
  put(panel,
    el("button", { type: "button", class: "back", onclick: () => drawRuns(figure) }, "All sessions"),
    el("h3", {}, run.id),
    run.error ? el("p", { class: "error-text" }, run.error) : null,
    el("details", {}, el("summary", {}, "System prompt"), el("pre", { class: "file" }, run.system_prompt || "")),
    el("details", {}, el("summary", {}, "User prompt"), el("pre", { class: "file" }, run.user_prompt || "")),
    el("details", {}, el("summary", {}, `Tools (${(run.tools || []).length})`), el("pre", { class: "file" }, (run.tools || []).join("\n"))),
    el("h3", {}, `Calls (${run.calls.length})`),
    el("div", { class: "filters" }, which, el("label", {}, errorsOnly, " Errors only")),
    el("table", { class: "calls" }, body));
}

async function drawTree(figure) {
  const files = await api(`${figurePath(figure)}/tree`);
  if (page.figure !== figure) return;
  put(panel, el("div", { class: "tree" }, files.map((rel) => el("button", {
    type: "button",
    onclick: () => drawFile(figure, rel).catch((error) => toast(error.message, "error")),
  }, rel))));
}

async function drawFile(figure, rel) {
  const url = packUrl(figure, rel);
  const back = el("button", { type: "button", class: "back", onclick: () => drawTree(figure) }, "All files");
  let view;
  if (IMAGE_FILES.test(rel)) {
    view = el("img", { class: "file", src: url, alt: rel });
  } else if (TEXT_FILES.test(rel)) {
    const reply = await fetch(url);
    if (!reply.ok) throw new Error(`${rel}: ${reply.status}`);
    view = rel.endsWith(".md") ? markdown(await reply.text()) : el("pre", { class: "file" }, await reply.text());
  } else {
    view = el("a", { href: url, download: rel.split("/").pop() }, `Download ${rel}`);
  }
  if (page.figure === figure) put(panel, back, el("h3", {}, rel), view);
}

async function drawReport(figure) {
  const report = await api(`${figurePath(figure)}/report`);
  if (page.figure !== figure) return;
  put(panel, report.markdown ? markdown(report.markdown) : el("p", { class: "hint" }, "No report yet. figo writes it when the run ends."));
}

// -- the command palette -------------------------------------------------------
// "/" in the input box lists what pi can run: /api/commands, pi's own list
// (extension commands, prompt templates, skills) plus /new and /compact, which
// the server routes to pi's RPC commands. The page only filters and ranks;
// arguments are asked for by the command itself, through dialogs.

const prompter = $("#input");
const menu = $("#command-menu");
const GROUP_NAMES = { recent: "Recent", extension: "Commands", pi: "pi", prompt: "Prompts", skill: "Skills" };
const GROUP_ORDER = Object.keys(GROUP_NAMES);
// The last commands sent, newest first, kept in this browser only.
const RECENT_KEY = "figo-recent-commands";
const RECENT_MAX = 3;

/** The remembered command names; none when storage is blocked or holds
 * something else. */
function recentNames() {
  try {
    const names = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    return Array.isArray(names) ? names.filter((name) => typeof name === "string").slice(0, RECENT_MAX) : [];
  } catch {
    return [];
  }
}

function remember(name) {
  if (!name) return; // a bare "/" names no command
  const names = [name, ...recentNames().filter((other) => other !== name)].slice(0, RECENT_MAX);
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(names));
  } catch {
    // Storage blocked: the menu simply has no recent group.
  }
}

const palette = {
  commands: null, // [{name, description, source}], once loaded
  loading: null, // the request in flight
  open: false,
  query: "", // the text after "/"
  rows: [], // what is shown: {command, group, score, marks}, in order
  index: 0, // the selected row
};

/** Ask for the list each time the menu opens: an extension reload or a pi
 * restart may change it. The last list shows meanwhile. */
function loadCommands() {
  palette.loading ??= api("/api/commands")
    .then((data) => { palette.commands = data.commands; })
    .catch(() => { palette.commands ??= []; })
    .finally(() => {
      palette.loading = null;
      if (palette.open) drawPalette();
    });
}

/** How well ``query`` matches a command's name, and which letters to mark;
 * null when it does not. A name prefix (4) beats a word start after - or :
 * (3), which beats any substring (2), which beats the letters in order
 * (below 1). */
function match(name, query) {
  const lower = name.toLowerCase();
  const q = query.toLowerCase();
  const span = (at) => Array.from({ length: q.length }, (_, i) => at + i);
  if (!q) return { score: 1, marks: [] };
  if (lower.startsWith(q)) return { score: 4, marks: span(0) };
  for (let at = lower.indexOf(q, 1); at > 0; at = lower.indexOf(q, at + 1)) {
    if (/[-:_ ]/.test(lower[at - 1])) return { score: 3, marks: span(at) };
  }
  const at = lower.indexOf(q);
  if (at >= 0) return { score: 2, marks: span(at) };
  // The letters in order, each at the next word start when there is one:
  // "fp" is figo-paper before figo-export. More word starts rank higher.
  const marks = [];
  let from = 0;
  let starts = 0;
  for (const ch of q) {
    let found = -1;
    for (let i = lower.indexOf(ch, from); i >= 0; i = lower.indexOf(ch, i + 1)) {
      if (i === 0 || /[-:_ ]/.test(lower[i - 1])) { found = i; break; }
    }
    if (found >= 0) starts += 1;
    else found = lower.indexOf(ch, from);
    if (found < 0) return null;
    marks.push(found);
    from = found + 1;
  }
  return { score: starts / (q.length + 1), marks };
}

function rankRows(commands, query) {
  const rows = [];
  // With nothing typed, the commands sent last come first, newest on top;
  // a name pi no longer lists is skipped. Typing ranks by the match alone.
  const recent = query ? [] : recentNames();
  commands.forEach((command, order) => {
    const found = match(command.name, query);
    if (!found) return;
    const at = recent.indexOf(command.name);
    const own = GROUP_NAMES[command.source] && command.source !== "recent" ? command.source : "extension";
    if (at >= 0) rows.push({ command, group: "recent", order, ...found, score: RECENT_MAX - at + 1 });
    else rows.push({ command, group: own, order, ...found });
  });
  // Groups by their best match (in pi's order when nothing is typed), rows
  // by theirs; ties keep pi's order.
  const best = {};
  for (const row of rows) best[row.group] = Math.max(best[row.group] ?? 0, row.score);
  const rank = (group) => [-(query ? best[group] : 0), GROUP_ORDER.indexOf(group)];
  return rows.sort((a, b) => {
    const [ga, gb] = [rank(a.group), rank(b.group)];
    return ga[0] - gb[0] || ga[1] - gb[1] || b.score - a.score || a.order - b.order;
  });
}

/** "/name" with the matched letters in bold, consecutive ones together. */
function markedName(row) {
  const name = `/${row.command.name}`;
  const marked = new Set(row.marks.map((i) => i + 1));
  const parts = [];
  let run = "";
  let bold = false;
  for (let i = 0; i <= name.length; i++) {
    const isBold = marked.has(i);
    if (i === name.length || isBold !== bold) {
      if (run) parts.push(bold ? el("b", {}, run) : run);
      run = "";
      bold = isBold;
    }
    if (i < name.length) run += name[i];
  }
  return parts;
}

function drawPalette() {
  const list = $(".palette-list", menu);
  const commands = palette.commands;
  if (!commands) {
    put(list, el("p", { class: "none" }, "Loading commands…"));
    return;
  }
  palette.rows = rankRows(commands, palette.query);
  palette.index = Math.min(palette.index, Math.max(0, palette.rows.length - 1));
  if (!palette.rows.length) {
    prompter.removeAttribute("aria-activedescendant");
    put(list, el("p", { class: "none" }, "No command matches ", el("b", {}, `/${palette.query}`), ". Enter sends it as typed."));
    return;
  }
  const nodes = [el("div", { class: "glide", "aria-hidden": "true" })];
  let group = null;
  palette.rows.forEach((row, i) => {
    if (row.group !== group) {
      group = row.group;
      nodes.push(el("div", { class: "group", role: "presentation" }, GROUP_NAMES[group]));
    }
    nodes.push(el("div", {
      id: `command-${i}`,
      class: "opt",
      role: "option",
      "aria-selected": "false",
      // pointermove, not enter: a list scrolling under a still mouse must
      // not steal the selection from the keys.
      onpointermove: () => { if (palette.index !== i) select(i); },
      // mousedown keeps the focus in the input box.
      onmousedown: (event) => { event.preventDefault(); select(i); complete(); },
    },
    el("span", { class: "cmd" }, markedName(row)),
    el("span", { class: "desc" }, row.command.description)));
  });
  put(list, nodes);
  select(palette.index, { glide: false });
}

/** Select row ``index``: the accent bar slides to it (or jumps, on a redraw). */
function select(index, { glide = true } = {}) {
  palette.index = index;
  const rows = menu.querySelectorAll("[role=option]");
  rows.forEach((row, i) => row.setAttribute("aria-selected", String(i === index)));
  const row = rows[index];
  const bar = $(".glide", menu);
  if (!row || !bar) return;
  if (!glide) bar.style.transition = "none";
  bar.style.transform = `translateY(${row.offsetTop}px)`;
  bar.style.height = `${row.offsetHeight}px`;
  if (!glide) {
    void bar.offsetHeight; // apply the jump before the transition returns
    bar.style.transition = "";
  }
  row.scrollIntoView({ block: "nearest" });
  prompter.setAttribute("aria-activedescendant", row.id);
}

/** Open, filter, or close the menu from what is in the input box: open
 * while it holds a slash and one word, nothing after. */
function syncPalette() {
  const text = prompter.value;
  if (!text.startsWith("/") || /\s/.test(text) || document.activeElement !== prompter) {
    closePalette();
    return;
  }
  const query = text.slice(1);
  if (query !== palette.query) palette.index = 0;
  palette.query = query;
  if (!palette.open) {
    palette.open = true;
    menu.hidden = false;
    prompter.setAttribute("aria-expanded", "true");
    loadCommands();
  }
  drawPalette();
}

function closePalette() {
  if (!palette.open) return;
  palette.open = false;
  menu.hidden = true;
  prompter.setAttribute("aria-expanded", "false");
  prompter.removeAttribute("aria-activedescendant");
}

/** Put the selected command in the input box, ready for its arguments. */
function complete() {
  const row = palette.rows[palette.index];
  if (!row) return;
  prompter.value = `/${row.command.name} `;
  closePalette();
  prompter.focus();
  prompter.setSelectionRange(prompter.value.length, prompter.value.length);
}

/** The menu's keys; true when the key was the menu's. Enter on a command
 * already typed in full runs it (the input box sends it). */
function paletteKey(event) {
  if (!palette.open || event.isComposing) return false;
  const count = palette.rows.length;
  const move = (step) => { if (count) select((palette.index + step + count) % count); };
  switch (event.key) {
    case "ArrowDown": move(1); break;
    case "ArrowUp": move(-1); break;
    case "n": case "p":
      if (!event.ctrlKey || event.metaKey || event.altKey) return false;
      move(event.key === "n" ? 1 : -1);
      break;
    case "Tab":
      if (!count || event.shiftKey) return false;
      complete();
      break;
    case "Enter": {
      if (event.shiftKey) return false;
      const row = palette.rows[palette.index];
      if (!row || prompter.value.trim() === `/${row.command.name}`) {
        closePalette();
        return false;
      }
      complete();
      break;
    }
    case "Escape": closePalette(); break;
    default: return false;
  }
  event.preventDefault();
  return true;
}

/** "/" anywhere outside a text field, or Ctrl+K / Cmd+K, opens the menu. */
function summonPalette(event) {
  const typing = event.target.closest?.("input, textarea, select, [contenteditable]");
  const chord = (event.key === "k" || event.key === "K") && (event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey;
  const slash = event.key === "/" && !typing && !event.metaKey && !event.ctrlKey && !event.altKey;
  if ((!chord && !slash) || $("#lightbox").open) return;
  event.preventDefault();
  prompter.focus();
  // A draft the user is writing is kept: the menu opens only on an empty box.
  if (!prompter.value) prompter.value = "/";
  prompter.setSelectionRange(prompter.value.length, prompter.value.length);
  syncPalette();
}

/** Send what is in the input box. pi's built-ins come back with their own
 * results: /compact's token counts, /new cancelled by an extension. */
async function sendPrompt(text) {
  const builtin = /^\/(new|compact)(\s|$)/.exec(text)?.[1];
  if (builtin === "new" && page.status["figo-run"]
      && !confirm("Start a new session? The running figure task stops; figo keeps its pack.")) return;
  // Recent as soon as it is sent, with the box cleared: a slash typed while
  // pi is still answering (a busy pi, /compact's model call) finds it.
  if (text.startsWith("/")) remember(text.slice(1).split(/\s/)[0]);
  prompter.value = "";
  if (builtin === "compact") toast("Compacting the conversation…");
  try {
    const reply = await api("/api/prompt", { text });
    if (reply.compact) {
      const k = (n) => `${Math.round((n || 0) / 1000)}k`;
      toast(`Compacted: ${k(reply.compact.tokensBefore)} tokens down to about ${k(reply.compact.estimatedTokensAfter)}.`);
    }
    if (reply.new === false) toast("An extension kept this session.", "warning");
    if (text.startsWith("/") && !builtin) append(el("div", { class: "msg user" }, text));
  } catch (error) {
    if (!prompter.value) prompter.value = text;
    toast(error.message, "error");
  }
}

// -- forms ------------------------------------------------------------------------

// What the New figure form asks for under each task. The server refuses an
// idea or figure options for /figo-edit and /figo-poster, so those fields hide.
const NEW_TASKS = {
  figure: {
    drop: "Drop a paper PDF or LaTeX archive, or choose one",
    accept: ".pdf,.md,.txt,.tex,.zip,.tar,.gz,.tgz",
    label: "Paper",
    placeholder: "arXiv ID, URL, or a path on this machine",
    submit: "Start the figure",
  },
  edit: {
    drop: "Drop a PNG or JPEG image, or choose one",
    accept: ".png,.jpg,.jpeg",
    label: "Image",
    placeholder: "A PNG or JPEG path on this machine",
    submit: "Start the edit",
  },
  poster: {
    drop: "Drop a paper PDF or LaTeX archive, or choose one",
    accept: ".pdf,.tex,.zip,.tar,.gz,.tgz",
    label: "Paper",
    placeholder: "arXiv ID or a path on this machine",
    submit: "Start the poster",
  },
};

function setNewTask(task) {
  const form = $("#new-form");
  const words = NEW_TASKS[task];
  form.dataset.task = task;
  for (const button of form.querySelectorAll(".task-switch button")) {
    button.setAttribute("aria-checked", String(button.dataset.task === task));
  }
  $("#new-file").accept = words.accept;
  $("#drop-text").textContent = words.drop;
  $("#new-input-label").textContent = words.label;
  $("#new-input").placeholder = words.placeholder;
  $("#new-submit").textContent = words.submit;
}

function wire() {
  const tray = $("#toasts");
  tray.addEventListener("mouseenter", () => { toasts.hover = true; stackToasts(); });
  tray.addEventListener("mouseleave", () => { toasts.hover = false; stackToasts(); });
  for (const tab of document.querySelectorAll(".tabs button")) {
    tab.addEventListener("click", () => showTab(tab.dataset.tab));
  }

  const toggle = $("#new-toggle");
  const form = $("#new-form");
  toggle.addEventListener("click", () => {
    form.hidden = !form.hidden;
    toggle.setAttribute("aria-expanded", String(!form.hidden));
    if (!form.hidden) $("#new-input").focus();
  });
  for (const button of form.querySelectorAll(".task-switch button")) {
    button.addEventListener("click", () => setNewTask(button.dataset.task));
  }

  const drop = $("#drop");
  const upload = async (file) => {
    $("#drop-text").textContent = `Uploading ${file.name}…`;
    try {
      const reply = await fetch(`/api/upload?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
      const data = await reply.json();
      if (!reply.ok) throw new Error(data.error);
      $("#new-input").value = data.path;
      $("#drop-text").textContent = `${file.name} is ready`;
    } catch (error) {
      $("#drop-text").textContent = NEW_TASKS[form.dataset.task].drop;
      toast(error.message, "error");
    }
  };
  $("#new-file").addEventListener("change", (event) => event.target.files[0] && upload(event.target.files[0]));
  drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (event) => {
    event.preventDefault();
    drop.classList.remove("over");
    if (event.dataTransfer.files[0]) upload(event.dataTransfer.files[0]);
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const error = $("#new-error");
    error.hidden = true;
    try {
      const task = form.dataset.task;
      const body = { task, input: $("#new-input").value.trim() };
      if (task === "figure") {
        // Only a figure takes these; a hidden field left filled is not sent.
        body.idea = $("#new-idea").value.trim();
        body.aspect = $("#new-aspect").value.trim();
        body.style = $("#new-style").value.trim();
      }
      await api("/api/new", body);
      form.reset();
      setNewTask("figure");
      form.hidden = true;
      toggle.setAttribute("aria-expanded", "false");
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    }
  });

  $("#resume").addEventListener("click", async () => {
    try {
      await api("/api/resume", { figure: page.figure });
    } catch (error) {
      toast(error.message, "warning");
    }
  });

  $("#model").addEventListener("change", async (event) => {
    const chosen = event.target.value;
    if (!chosen) return;
    try {
      await api("/api/model", { model: chosen });
      toast(`pi now uses ${chosen}.`);
    } catch (error) {
      toast(error.message, "error");
    }
    loadModels();
  });

  $("#auto").addEventListener("change", async (event) => {
    try {
      await api("/api/mode", { mode: event.target.checked ? "auto" : "manual" });
    } catch (error) {
      toast(error.message, "error");
    }
  });

  const input = $("#input");
  const composer = $("#composer");
  composer.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = input.value.trim();
    closePalette();
    if (text) sendPrompt(text);
  });
  input.addEventListener("input", syncPalette);
  input.addEventListener("focus", syncPalette);
  input.addEventListener("blur", closePalette);
  document.addEventListener("keydown", summonPalette);
  input.addEventListener("keydown", (event) => {
    if (paletteKey(event)) return;
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      composer.requestSubmit();
    }
  });

  $("#stop").addEventListener("click", async () => {
    if (!confirm("Stop the run? figo keeps the pack, and you can continue it later.")) return;
    try {
      await api("/api/stop", {});
    } catch (error) {
      toast(error.message, "error");
    }
  });

  $("#lightbox").addEventListener("click", (event) => {
    if (event.target === event.currentTarget) event.currentTarget.close();
  });
}

wire();
connect();
loadProjects();
showTab("candidates");
setInterval(() => { if (page.busy || page.status["figo-run"]) loadProjects(); }, 15000);
setInterval(tick, 1000);
setInterval(() => {
  if (board.snap?.pack && POLLED_STAGES.has(assetStage(board.snap))) loadAssets();
}, POLL_MS);
