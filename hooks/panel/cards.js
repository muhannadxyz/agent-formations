// The agents panel's cards: a header with three summary boxes, a card (or, for a big crowd, a line)
// per agent, and the checks. Each part is one SVG that follows light and dark mode.
import { characterSvg, SIZES } from "./sprites.js";
import { escapeXml } from "./stage.js";

const FONT = "-apple-system,BlinkMacSystemFont,'SF Pro Text','Segoe UI',sans-serif";
const STYLE = "<style>" +
  ".t{fill:#1f1f1f}.s{fill:#6b6b68}.m{fill:#9a9a96}.k{fill:#ecebe8}.ln{stroke:#e4e4e1}.tile{fill:#f4f3f0}" +
  ".ok{fill:#3B6D11}.bad{fill:#A32D2D}.warn{fill:#854F0B}.live{fill:#185FA5}" +
  ".okS{stroke:#3B6D11}.badS{stroke:#A32D2D}.warnS{stroke:#854F0B}.liveS{stroke:#185FA5}.mS{stroke:#9a9a96}" +
  ".pw{fill:#E6F1FB}.pd{fill:#EAF3DE}.pq{fill:#F1EFE8}.pf{fill:#FCEBEB}" +
  ".tw{fill:#0C447C}.td{fill:#27500A}.tq{fill:#5F5E5A}.tf{fill:#791F1F}" +
  "@media (prefers-color-scheme: dark){.t{fill:#ececec}.s{fill:#a8a8a4}.m{fill:#7d7d79}.k{fill:#2c2c2b}" +
  ".ln{stroke:#333331}.tile{fill:#262625}.ok{fill:#97C459}.bad{fill:#F09595}.warn{fill:#EF9F27}.live{fill:#85B7EB}" +
  ".okS{stroke:#97C459}.badS{stroke:#F09595}.warnS{stroke:#EF9F27}.liveS{stroke:#85B7EB}.mS{stroke:#7d7d79}" +
  ".pw{fill:#0C447C}.pd{fill:#27500A}.pq{fill:#444441}.pf{fill:#791F1F}" +
  ".tw{fill:#B5D4F4}.td{fill:#C0DD97}.tq{fill:#D3D1C7}.tf{fill:#F7C1C1}}" +
  ".spin{transform-box:fill-box;transform-origin:center;animation:r 1s linear infinite}@keyframes r{to{transform:rotate(360deg)}}" +
  ".pulse{animation:o 1.2s ease-in-out infinite}@keyframes o{50%{opacity:.35}}" +
  ".w{animation:b .6s steps(2,end) infinite}@keyframes b{50%{transform:translateY(-1px)}}.i{opacity:.55}" +
  "@media (prefers-reduced-motion: reduce){*{animation:none!important}}</style>";

const n1 = v => Math.round(v * 10) / 10;
const clampW = w => Math.max(240, Math.min(900, Math.round(w) || 380));

// Cut text to about `px` wide, on whole characters.
export function fit(s, px, size) {
  const max = Math.max(1, Math.floor(px / (size * 0.56)));
  const chars = Array.from(String(s === undefined || s === null ? "" : s));
  return chars.length <= max ? chars.join("") : chars.slice(0, Math.max(1, max - 1)).join("") + "…";
}

// The same, keeping the end: an ID's last part is what tells two agents apart.
function fitEnd(s, px, size) {
  const max = Math.max(2, Math.floor(px / (size * 0.56)));
  const chars = Array.from(String(s || ""));
  return chars.length <= max ? chars.join("") : "…" + chars.slice(1 - max).join("");
}

function svg(W, H, body) {
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${STYLE}${body}</svg>`;
}

function text(x, y, s, px, cls, size, extra) {
  return `<text class="${cls}" x="${n1(x)}" y="${n1(y)}" font-family="${FONT}" font-size="${size}"${extra || ""}>` +
    `${escapeXml(fit(s, px, size))}</text>`;
}

const STATE = {
  working: { word: "Working", tone: "live", pill: ["pw", "tw"] },
  waiting: { word: "Waiting", tone: "m", pill: ["pq", "tq"] },
  done: { word: "Done", tone: "ok", pill: ["pd", "td"] },
  failed: { word: "Failed", tone: "bad", pill: ["pf", "tf"] },
  stopped: { word: "Stopped", tone: "m", pill: ["pq", "tq"] },
};
const stateOf = a => STATE[a.state] || STATE.waiting;

const UNCONFIRMED = "name not confirmed yet";

// What an agent is doing, without repeating its state: a working agent's job, else its state in words.
export function agentLine(a) {
  const st = stateOf(a);
  const doing = String(a.doing || "");
  const job = a.state === "working" && doing && doing.toLowerCase() !== a.state ? doing : "";
  const detail = [a.isGuess ? UNCONFIRMED : "", job].filter(Boolean).join(" · ");
  const model = [a.model, a.effort].filter(x => x && x !== "inherit").join(" ");
  return { word: st.word, tone: st.tone, detail, model, role: a.role && a.role !== String(a.name).toLowerCase() ? a.role : "" };
}

// A small round mark for a state: a tick, a spinner, a dashed ring or a cross.
function mark(cx, cy, a) {
  const r = 6.5;
  if (a.state === "done") {
    return `<circle class="ok" cx="${n1(cx)}" cy="${n1(cy)}" r="${r}"/>` +
      `<path d="M${n1(cx - 3)} ${n1(cy)}l2 2 4-4" fill="none" stroke="#fff" stroke-width="1.6"/>`;
  }
  if (a.state === "failed") {
    return `<circle class="bad" cx="${n1(cx)}" cy="${n1(cy)}" r="${r}"/>` +
      `<path d="M${n1(cx - 2.5)} ${n1(cy - 2.5)}l5 5m0-5l-5 5" stroke="#fff" stroke-width="1.6"/>`;
  }
  if (a.state === "working") {
    return `<g class="spin"><circle class="ln" cx="${n1(cx)}" cy="${n1(cy)}" r="${r - 1}" fill="none" stroke-width="2"/>` +
      `<path class="liveS" d="M${n1(cx)} ${n1(cy - r + 1)}a${r - 1} ${r - 1} 0 0 1 ${r - 1} ${r - 1}" fill="none" stroke-width="2" stroke-linecap="round"/></g>`;
  }
  return `<circle class="mS" cx="${n1(cx)}" cy="${n1(cy)}" r="${r - 1}" fill="none" stroke-width="1.5" stroke-dasharray="2 2"/>`;
}

function icon(x, y, box, a) {
  const [uw, uh] = a.character === "bee" ? SIZES.bee : SIZES.character;
  const sc = Math.min(box / uw, box / uh);
  const cls = a.state === "working" ? "w" : a.state === "waiting" ? "i" : "";
  return `<g transform="translate(${n1(x + (box - uw * sc) / 2)},${n1(y + (box - uh * sc) / 2)})"><g class="${cls}">` +
    `<g transform="scale(${n1(sc)})" shape-rendering="crispEdges">${characterSvg(a.character, a.letter)}</g></g></g>`;
}

function headerBoxes(v) {
  const n = v.agents.length;
  const working = v.agents.filter(a => a.state === "working").length;
  const status = !v.isLive ? v.pill : v.layout === "contest" ? v.pill : "Running";
  const boxes = [];
  if (v.isSwarm && v.queue && v.queue.total) boxes.push(["Jobs done", `${v.queue.done} of ${v.queue.total}`]);
  else if (v.round && v.round.cap > 1) boxes.push(["Round", `${v.round.now} of ${v.round.cap}`]);
  else boxes.push(["Agents", String(n)]);
  boxes.push(["Working", `${working} of ${n}`]);
  boxes.push(["Status", status]);
  return boxes;
}

function headerSvg(v, W, time) {
  const H = 92, gap = 6, tw = (W - gap * 2) / 3, top = 48;
  let body = text(0, 15, v.formation, W - 80, "t", 14, ' font-weight="600"');
  if (time) body += text(W, 15, time, 80, "m", 12, ' text-anchor="end" font-variant-numeric="tabular-nums"');
  body += text(0, 34, v.now, W, "s", 12);
  headerBoxes(v).forEach(([k, val], i) => {
    const x = i * (tw + gap);
    body += `<rect class="tile" x="${n1(x)}" y="${top}" width="${n1(tw)}" height="42" rx="8"/>` +
      text(x + 9, top + 16, k, tw - 14, "s", 11) +
      text(x + 9, top + 34, val, tw - 14, "t", 14, ' font-weight="600" font-variant-numeric="tabular-nums"');
  });
  return { source: svg(W, H, body), height: H, alt: `${v.formation}: ${v.now}` };
}

const CARD_H = 70, LINE_H = 28, ARROW_W = 16;
// Past this many agents each gets one line, and its ID moves into its details.
export const BIG = 5;

// A small arrow at the right edge: pointing right while closed, down while open.
function arrowMark(cx, cy, isOpen) {
  const d = isOpen ? `M${cx - 4} ${cy - 2}l4 4 4-4` : `M${cx - 2} ${cy - 4}l4 4-4 4`;
  return `<path data-arrow="${isOpen ? "open" : "closed"}" class="mS" d="${d}" fill="none" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>`;
}

// Words wrapped to lines about `px` wide, at most `max` lines, the last cut with an ellipsis.
function wrap(s, px, size, max) {
  const room = Math.max(4, Math.floor(px / (size * 0.56)));
  const lines = [];
  let line = "";
  for (const word of String(s || "").split(/\s+/).filter(Boolean)) {
    const next = line ? line + " " + word : word;
    if (Array.from(next).length <= room) { line = next; continue; }
    if (line) lines.push(line);
    let w = Array.from(word);  // a word longer than a line (a branch name) breaks across lines
    while (w.length > room) { lines.push(w.slice(0, room).join("")); w = w.slice(room); }
    line = w.join("");
  }
  if (line) lines.push(line);
  if (lines.length > max) {
    lines.length = max;
    lines[max - 1] = fit(lines[max - 1] + " …", px, size).replace(/ ?…?$/, "…");
  }
  return lines;
}

function ago(ts, now) {
  if (!ts || !now) return "";
  const s = Math.max(0, Math.round(now - ts));
  return s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)}m ago` : `${Math.floor(s / 3600)}h ago`;
}

// What opens under an agent, drawn from `top` with every line starting at `x0`, the name's left edge:
// its IDs, its task, its latest steps (newest first, with how long ago) and the files it changed.
function detailsSvg(a, d, x0, top, W, now) {
  const px = W - x0 - 12, label = (y, s) => text(x0, y, s, px, "m", 10.5, ' font-weight="600" letter-spacing=".3"');
  let y = top + 14, out = `<g data-details="1">`;
  out += label(y, "ID");
  for (const line of idLines(a).flatMap(s => wrap(s, px, 12, Infinity))) { y += 17; out += text(x0, y, line, px, "s", 12); }
  y += 26;
  out += label(y, "Task");
  const task = wrap(d && d.task ? d.task : "No task recorded", px, 12, 4);
  for (const line of task) { y += 17; out += text(x0, y, line, px, d && d.task ? "t" : "m", 12); }
  y += 26; out += label(y, "Recent steps");
  const steps = d ? [...d.steps].reverse() : [];
  if (!steps.length) { y += 17; out += text(x0, y, "No steps yet", px, "m", 12); }
  for (const st of steps) {
    y += 17;
    const when = ago(st.ts, now);
    out += text(x0, y, (st.failed ? "✗ " : "") + st.text + (st.failed ? " (failed)" : ""), px - (when ? 64 : 0), st.failed ? "bad" : "s", 12);
    if (when) out += text(W - 12, y, when, 60, "m", 11, ' text-anchor="end"');
  }
  y += 26; out += label(y, "Files changed");
  const files = d ? d.files : [];
  if (!files.length) { y += 17; out += text(x0, y, "No files changed yet", px, "m", 12); }
  for (const f of files) { y += 17; out += text(x0, y, f, px, "s", 12); }
  return { svg: out + "</g>", height: y + 14 - top };
}

// An agent's own ID, then the one the AI tool gave it.
export function idLines(a) {
  return [a.fullId || "No ID recorded",
    a.toolId ? `From the AI tool: ${a.toolId}${a.isGuess ? " (a guess)" : ""}` : "From the AI tool: none recorded"];
}

function cardSvg(a, W, isOpen) {
  const L = agentLine(a);
  const x0 = 40, right = W - ARROW_W - 18;
  const modelW = Math.min(110, (right - x0) * 0.4);
  let out = `<g data-card="${escapeXml(a.id)}" data-open="${isOpen ? 1 : 0}">` + icon(0, 8, 30, a);
  out += `<text class="t" x="${x0}" y="17" font-family="${FONT}" font-size="13" font-weight="600">` +
    escapeXml(fit(a.name, right - x0 - modelW - 50, 13)) +
    (L.role ? `<tspan class="m" font-weight="400" font-size="11">  ${escapeXml(fit(L.role, 60, 11))}</tspan>` : "") + "</text>";
  if (L.model) out += text(right - 4, 17, L.model, modelW, "m", 11, ' text-anchor="end"');
  out += mark(right + 9, 13, a) + arrowMark(W - 6, 13, isOpen);
  out += `<text x="${x0}" y="34" font-family="${FONT}" font-size="11"><tspan class="${L.tone}">${escapeXml(L.word)}</tspan>` +
    (L.detail ? `<tspan class="s"> · ${escapeXml(fit(L.detail, W - x0 - 60, 11))}</tspan>` : "") + "</text>";
  if (a.fullId) out += text(x0, 49, "ID " + fitEnd(a.fullId, W - x0 - 20, 10.5), W - x0, "m", 10.5);
  const barW = W - x0;
  const fill = a.state === "done" || a.state === "failed" ? barW : a.state === "working" ? barW * 0.4 : 0;
  out += `<rect class="k" x="${x0}" y="55" width="${n1(barW)}" height="4" rx="2"/>`;
  if (fill) out += `<rect class="${L.tone}${a.state === "working" ? " pulse" : ""}" x="${x0}" y="55" width="${n1(fill)}" height="4" rx="2"/>`;
  return out + "</g>";
}

function lineSvg(a, W, nameW, isOpen) {
  const L = agentLine(a);
  const st = stateOf(a);
  const pillW = 52, pillX = W - 12 - pillW;
  let out = `<g data-line="${escapeXml(a.id)}" data-open="${isOpen ? 1 : 0}">` + icon(0, 5, 18, a);
  out += text(24, 18, a.name, nameW - 4, "t", 12, ' font-weight="600"');
  if (L.detail) out += text(24 + nameW, 18, L.detail, pillX - 24 - nameW - 6, "s", 11);
  out += `<rect class="${st.pill[0]}" x="${pillX}" y="6" width="${pillW}" height="17" rx="8.5"/>` +
    text(pillX + pillW / 2, 18, st.word, pillW - 6, st.pill[1], 11, ' text-anchor="middle"');
  out += arrowMark(W - 4, 14.5, isOpen);
  return out + "</g>";
}

// A swarm has more worker slots than it may need: list only the workers that have started. The rest
// start only while tasks are left, and `waitingLine` counts them.
export function listedOf(v) {
  return v.isSwarm ? v.agents.filter(a => a.state !== "waiting") : v.agents;
}

export function waitingLine(v) {
  const n = v.agents.length - listedOf(v).length;
  return n > 0 ? `+${n} more worker slot${n === 1 ? "" : "s"}, started only while tasks are left` : "";
}

// One drawing per agent, so each can sit in its own button: a card, or for a big crowd a line.
function agentDrawings(v, W, openIds, now) {
  const open = new Set(Array.isArray(openIds) ? openIds : []);
  const rows = listedOf(v);
  const big = rows.length > BIG;
  // The name column is as wide as the longest name needs, so the job gets the rest.
  const longest = Math.max(...rows.map(a => Array.from(String(a.name || "")).length), 4);
  const nameW = Math.min(W * 0.3, longest * 12 * 0.6 + 8);
  return rows.map(a => {
    const L = agentLine(a);
    const isOpen = open.has(a.id);
    const top = big ? LINE_H : CARD_H;
    let body = big ? lineSvg(a, W, nameW, isOpen) : cardSvg(a, W, isOpen), H = top;
    let alt = `${a.name}: ${L.word}${L.detail ? ", " + L.detail : ""}${a.fullId ? ", ID " + a.fullId : ""}`;
    if (isOpen) {
      const d = v.details && v.details[a.id];
      const det = detailsSvg(a, d, big ? 24 : 40, top, W, now);
      body += det.svg;
      H += det.height;
      if (d) {
        alt += `\nTask: ${d.task}` +
          (d.steps.length ? "\nRecent steps: " + [...d.steps].reverse().map(st => st.text + (st.failed ? " (failed)" : "")).join("; ") : "") +
          (d.files.length ? "\nFiles changed: " + d.files.join(", ") : "");
      }
    }
    body += `<line class="ln" x1="0" y1="${H - 0.5}" x2="${W}" y2="${H - 0.5}"/>`;
    return { id: a.id, source: svg(W, H, body), height: H, alt };
  });
}

const CHECK = {
  ok: (cx, cy) => `<circle class="ok" cx="${cx}" cy="${cy}" r="6"/><path d="M${cx - 3} ${cy}l2 2 4-4" fill="none" stroke="#fff" stroke-width="1.5"/>`,
  bad: (cx, cy) => `<circle class="bad" cx="${cx}" cy="${cy}" r="6"/><path d="M${cx - 2.5} ${cy - 2.5}l5 5m0-5l-5 5" stroke="#fff" stroke-width="1.5"/>`,
  warn: (cx, cy) => `<circle class="warn" cx="${cx}" cy="${cy}" r="6"/><path d="M${cx} ${cy - 3}v3.5m0 2v.5" stroke="#fff" stroke-width="1.5" stroke-linecap="round"/>`,
  plain: (cx, cy) => `<circle class="mS" cx="${cx}" cy="${cy}" r="5" fill="none" stroke-width="1.5"/>`,
};

// Each check in full: its result, then its detail and any explanation on lines of their own, wrapped.
function checksSvg(v, W) {
  if (!v.chips || !v.chips.length) return null;
  let body = text(0, 12, "Checks", W, "s", 11, ' font-weight="600"');
  let y = 22;
  const px = W - 22;
  v.chips.forEach((c, k) => {
    const tone = CHECK[c.tone] ? c.tone : "plain";
    let g = CHECK[tone](7, y + 8);
    const head = wrap(c.text, px, 12, Infinity);
    head.forEach((line, i) => {
      g += `<text class="${tone === "plain" ? "s" : "t"}" x="22" y="${y + 12 + i * 16}" font-family="${FONT}" font-size="12">` +
        escapeXml(line) + "</text>";
    });
    y += 16 * Math.max(1, head.length);
    for (const extra of [c.sub, c.more]) {
      wrap(extra, px, 11, Infinity).forEach(line => {
        g += `<text class="m" x="22" y="${y + 10}" font-family="${FONT}" font-size="11">${escapeXml(line)}</text>`;
        y += 14;
      });
    }
    body += `<g data-check="${k}">${g}</g>`;
    y += 6;
  });
  const H = y + 2;
  const alt = v.chips.map(c => [c.text, c.sub, c.more].filter(Boolean).join(", ")).join("; ");
  return { source: svg(W, H, body), height: H, alt };
}

// The panel's drawings around the stage, each { source, height, alt }: the header, one per agent (with
// its id), and the checks (null without any). `openIds` are the agents whose details are open, drawn
// in their cards; `now` (seconds) says how long ago each step was.
export function cardsSvg(view, width, time, openIds, now) {
  const W = clampW(width);
  return { header: headerSvg(view, W, time || ""), agents: agentDrawings(view, W, openIds, now || 0), checks: checksSvg(view, W) };
}


// The desktop app counts a picture as one row for each 20 px of its height, but its rows are about
// 18.6 px (13 px text), so a pane of tall pictures stopped scrolling before its end. Each picture
// therefore sits in a box this many rows tall: the app counts a box's rows exactly, and the box is
// never shorter than the picture.
export const ROW_PX = 18.5;
export function rowsFor(height) {
  return Math.max(1, Math.ceil(height / ROW_PX));
}
