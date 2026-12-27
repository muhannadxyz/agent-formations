// The agents panel's stage: one SVG picture of the run, laid out for its formation.
import { characterSvg, hiveSvg, SIZES } from "./sprites.js";

const H = 200, PAD = 6;
const INK = "#2C2C2A", MUTED = "#5F5E5A", LIVE = "#378ADD", IDLE = "#B4B2A9", OK = "#3B6D11";
const STYLE = "<style>text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif}" +
  ".w{animation:b .6s steps(2,end) infinite}@keyframes b{50%{transform:translateY(-2px)}}" +
  ".i{opacity:.55}.f{stroke-dasharray:5 4;animation:d .8s linear infinite}@keyframes d{to{stroke-dashoffset:-9}}" +
  "@media (prefers-reduced-motion: reduce){*{animation:none!important}}</style>";

// Characters XML 1.0 does not allow (control codes, lone surrogates, U+FFFE/U+FFFF) are dropped.
const NOT_XML = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]|[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g;

const SWARM_SHOW = 12; // bees drawn in the swarm picture; the rest are counted

export function escapeXml(s) {
  return String(s === undefined || s === null ? "" : s).replace(NOT_XML, "").replace(/[&<>"']/g,
    c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

const n1 = v => Math.round(v * 10) / 10;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

function fit(s, px, size, bold) {
  const max = Math.max(1, Math.floor(px / (size * (bold ? 0.62 : 0.57))));
  const chars = Array.from(String(s === undefined || s === null ? "" : s));  // whole characters, never half an emoji
  return chars.length <= max ? chars.join("") : chars.slice(0, Math.max(1, max - 1)).join("") + "…";
}

function label(x, y, s, px, opts) {
  const o = opts || {};
  const size = o.size || 10;
  return `<text x="${n1(x)}" y="${n1(y)}" text-anchor="${o.anchor || "middle"}" font-size="${size}"` +
    `${o.bold ? ' font-weight="600"' : ""} fill="${o.fill || MUTED}">${escapeXml(fit(s, px, size, o.bold))}</text>`;
}

// One character with its name and what it's doing; returns its SVG and the box it takes.
function node(W, a, cx, cy, scale, textW, showText) {
  const [uw, uh] = a.character === "bee" ? SIZES.bee : SIZES.character;
  const w = uw * scale, h = uh * scale;
  const boxW = Math.max(w, showText ? textW : 0), boxH = h + (showText ? 28 : 0);
  cx = clamp(cx, PAD + boxW / 2, W - PAD - boxW / 2);
  cy = clamp(cy, PAD + h / 2, H - PAD - boxH + h / 2);
  const cls = a.state === "working" ? "w" : a.state === "waiting" ? "i" : "d";
  let svg = `<g transform="translate(${n1(cx - w / 2)},${n1(cy - h / 2)})">` +
    `<g data-agent="${escapeXml(a.id)}" class="${cls}"><g transform="scale(${n1(scale)})" shape-rendering="crispEdges">` +
    characterSvg(a.character, a.letter) + "</g></g>";
  if (a.state === "done") {
    svg += `<rect x="${n1(w - 9)}" y="-2" width="10" height="10" rx="2" fill="${OK}"/>` +
      `<path d="M${n1(w - 7)} 3l2 2 4-4" fill="none" stroke="#fff" stroke-width="1.5"/>`;
  }
  svg += "</g>";
  if (showText) {
    svg += label(cx, cy + h / 2 + 12, a.name, textW, { size: 11, bold: true, fill: INK });
    svg += label(cx, cy + h / 2 + 24, a.doing, textW, { fill: a.state === "done" ? OK : MUTED });
  }
  return { svg, id: a.id, cx, cy, w, h, box: { id: a.id, x: n1(cx - boxW / 2), y: n1(cy - h / 2), w: n1(boxW), h: n1(boxH) } };
}

function arrow(x1, y1, x2, y2, isLive, text, textW, above, extra) {
  const color = isLive ? LIVE : IDLE, m = `url(#${isLive ? "al" : "ai"})`, o = extra || {};
  let svg = `<line${o.link ? ` data-link="${escapeXml(o.link)}"` : ""} x1="${n1(x1)}" y1="${n1(y1)}" x2="${n1(x2)}" y2="${n1(y2)}" stroke="${color}" ` +
    `stroke-width="${isLive ? 2 : 1.2}"${isLive ? ' class="f"' : ' stroke-dasharray="3 3"'} ` +
    (o.plain ? "" : (o.both ? `marker-start="${m}" ` : "") + `marker-end="${m}"`) + "/>";
  if (text && textW >= 30) {
    svg += label((x1 + x2) / 2, (y1 + y2) / 2 + (above ? -5 : 12), text, textW, { fill: isLive ? LIVE : MUTED });
  }
  return svg;
}

// A rail: a run of straight pieces that several agents' lines share.
function rail(pts, isLive, key) {
  const xy = pts.map(p => p.map(n1));
  return `<path data-rail="${key}" data-points="${xy.map(p => p.join(",")).join(" ")}" ` +
    `d="M${xy.map(p => p.join(" ")).join("L")}" fill="none" ` + (isLive
      ? `class="f" stroke="${LIVE}" stroke-width="2"` : `stroke="${IDLE}" stroke-width="1.2" stroke-dasharray="3 3"`) + "/>";
}

// Lines from a lead to agents in a row below it: straight from just under the lead when they all
// clear the others, else a rail half-way down with a short drop to each agent.
function fromLead(L, nodes, wiresTo, useRail) {
  const top = { cx: L.cx, cy: L.cy + L.h / 2 + 2 };
  let svg = "";
  if (useRail) {
    const railY = n1((top.cy + Math.min(...nodes.map(N => N.cy - N.h / 2))) / 2);
    const xs = nodes.map(N => N.cx), live = nodes.some(N => (wiresTo(N) || {}).isLive);
    svg += rail([[top.cx, top.cy], [top.cx, railY]], live, "lead") +
      rail([[Math.min(...xs, top.cx), railY], [Math.max(...xs, top.cx), railY]], live, "row");
    nodes.forEach(N => {
      const w = wiresTo(N) || { isLive: false };
      svg += arrow(N.cx, railY, N.cx, N.cy - N.h / 2 - 3, w.isLive, "", 0, false, { both: w.both, link: "rail " + N.id });
    });
    return svg;
  }
  nodes.forEach(N => {
    const w = wiresTo(N) || { isLive: false };
    const [, , x2, y2] = between(top, N, 0, N.h / 2 + 3);
    svg += arrow(top.cx, top.cy, x2, y2, w.isLive, "", 0, false, { both: w.both, link: "lead " + N.id });
  });
  return svg;
}

// Shorten a line between two centres so it starts and ends `gap` away from them.
function between(a, b, gapA, gapB) {
  const dx = b.cx - a.cx, dy = b.cy - a.cy, d = Math.hypot(dx, dy) || 1;
  return [a.cx + dx / d * gapA, a.cy + dy / d * gapA, b.cx - dx / d * gapB, b.cy - dy / d * gapB];
}

function spread(W, list, cy, maxScale) {
  const slot = (W - 2 * PAD) / Math.max(1, list.length);
  const scale = clamp((slot - 8) / 24, 0.8, maxScale);
  const textW = Math.min(110, slot - 6);
  return list.map((a, k) => ({ a, cx: PAD + slot * (k + 0.5), cy, scale, textW, showText: slot >= 56 }));
}

function layoutPair(W, v) {
  const [left, right] = v.agents;
  const scale = W >= 380 ? 2.5 : 2, textW = Math.min(110, W * 0.36);
  const L = node(W, left, W * 0.22, 80, scale, textW, true), R = node(W, right, W * 0.78, 80, scale, textW, true);
  const x1 = L.box.x + L.box.w + 4, x2 = R.box.x - 4;
  const fwd = v.wires.find(w => w.from === left.id) || { label: "", isLive: false };
  const back = v.wires.find(w => w.from === right.id) || { label: "", isLive: false };
  let svg = L.svg + R.svg;
  if (x2 - x1 > 16) {
    svg += arrow(x1, 70, x2, 70, fwd.isLive, fwd.label + " →", x2 - x1, true, { link: left.id + " " + right.id });
    svg += arrow(x2, 94, x1, 94, back.isLive, "← " + back.label, x2 - x1, false, { link: right.id + " " + left.id });
  }
  if (v.round && v.round.cap > 1) {
    for (let k = 0; k < v.round.cap; k++) {
      const x = W / 2 + (k - (v.round.cap - 1) / 2) * 12;
      svg += `<circle cx="${n1(x)}" cy="${H - 14}" r="3.5" fill="${k < v.round.now ? LIVE : "none"}" stroke="${LIVE}"/>`;
    }
  }
  return { svg, boxes: [L.box, R.box] };
}

function layoutSolo(W, v) {
  const a = v.agents[0];
  const wide = W >= 320;
  const N = node(W, a, wide ? W * 0.28 : W / 2, 84, wide ? 3 : 2.5, Math.min(120, W - 2 * PAD), true);
  let svg = N.svg;
  const boxes = [N.box];
  if (wide) {
    const x = W * 0.52, tw = W - x - PAD;
    svg += label(x, 70, v.pill, tw, { anchor: "start", fill: MUTED });
    svg += label(x, 90, a.doing, tw, { anchor: "start", size: 13, fill: INK });
    svg += label(x, 108, [a.model, a.effort].filter(x => x && x !== "inherit").join(" · "), tw, { anchor: "start" });
    boxes.push({ id: "text", x: n1(x), y: 58, w: n1(tw), h: 54 });
  }
  return { svg, boxes };
}

function layoutContest(W, v) {
  const entrants = v.agents.filter(a => a.character !== "judge");
  const judges = v.agents.filter(a => a.character === "judge");
  const rh = Math.min(44, (H - 2 * PAD) / Math.max(1, entrants.length));
  const scale = clamp((rh - 4) / 22, 0.8, 2);
  const sw = 24 * scale, maxColW = Math.min(W * 0.5, 190);
  // The entrants' column is only as wide as their words, so each line starts right after them.
  const textW = s => Array.from(String(s || "")).length;
  const wordsW = Math.max(0, ...entrants.map(a => Math.max(textW(a.name) * 11 * 0.62, textW(a.doing) * 10 * 0.57)));
  const colW = Math.min(maxColW, PAD + sw + 6 + wordsW + 6);
  // The entrants, the arrows and the judge sit together in the middle, however wide the pane.
  const gap = clamp(W * 0.15, 40, 110), judgeW = Math.min(130, W * 0.4);
  const x0 = Math.max(0, (W - (colW + gap + judgeW)) / 2);
  let svg = "";
  const boxes = [];
  const ends = entrants.map((a, k) => {
    const cy = PAD + rh * (k + 0.5);
    const N = node(W, a, x0 + PAD + sw / 2, cy, scale, 0, false);
    const tx = x0 + PAD + sw + 6, tw = colW - sw - 6 - PAD;
    svg += N.svg + label(tx, cy - 1, a.name, tw, { anchor: "start", size: 11, bold: true, fill: INK }) +
      label(tx, cy + 11, a.doing, tw, { anchor: "start", fill: a.state === "done" ? OK : MUTED });
    boxes.push({ id: a.id, x: n1(x0 + PAD), y: n1(cy - rh / 2), w: n1(colW - PAD), h: n1(rh) });
    return { cx: x0 + colW, cy };
  });
  const trunkX = x0 + colW + gap / 2;
  const Js = judges.map((j, k) =>
    node(W, j, x0 + colW + gap + judgeW / 2, (H / (judges.length + 1)) * (k + 1) - 14, W >= 380 ? 2.5 : 2, judgeW, true));
  const liveFrom = id => v.wires.some(x => x.from === id && x.isLive);
  const anyLive = entrants.some(a => liveFrom(a.id));
  if (Js.length && ends.length) {
    const ys = [...ends.map(e => e.cy), ...Js.map(J => J.cy)];
    svg += rail([[trunkX, Math.min(...ys)], [trunkX, Math.max(...ys)]], anyLive, "bracket");
    ends.forEach((e, i) => {
      svg += arrow(e.cx + 2, e.cy, trunkX, e.cy, liveFrom(entrants[i].id), "", 0, false,
        { plain: true, link: entrants[i].id + " rail" });
    });
    Js.forEach((J, k) => {
      // The judge's picture has empty space on its left (4 of its 24 columns); the arrow ends where it's painted.
      const paintedLeft = J.cx - J.w / 2 + (J.w / 24) * 4;
      svg += arrow(trunkX, J.cy, paintedLeft - 3, J.cy, anyLive, "", 0, false, { link: "rail " + judges[k].id });
    });
  }
  Js.forEach(J => { svg += J.svg; boxes.push(J.box); });
  return { svg, boxes };
}

function layoutHub(W, v) {
  const lead = { id: "lead", name: "Main session", character: "base", state: "working", doing: "" };
  const M = node(W, lead, W / 2, 30, 1.5, 0, false);
  let svg = label(W / 2 + 26, 33, "Main", 60, { anchor: "start", size: 11, bold: true, fill: INK });
  svg = M.svg.replace(' class="w"', ' class="d"').replace('data-agent="lead"', 'data-lead="main"') + svg;
  const boxes = [M.box];
  const placed = spread(W, v.agents, 124, 2).map(p => ({ p, N: node(W, p.a, p.cx, p.cy, p.scale, p.textW, p.showText) }));
  svg += fromLead(M, placed.map(x => x.N), N => v.wires.find(x => x.to === N.id), v.agents.length >= 5);
  placed.forEach(({ p, N }) => {
    const w = v.wires.find(x => x.to === p.a.id) || { label: "", isLive: false };
    svg += N.svg;
    // The helper's folder goes under its name, so no words sit on the lines.
    if (w.label && p.showText) {
      svg += label(N.cx, N.cy + N.h / 2 + 36, "in " + w.label, p.textW, { fill: w.isLive ? LIVE : MUTED });
      N.box.h = n1(N.box.h + 12);
    }
    boxes.push(N.box);
  });
  return { svg, boxes };
}

// The lead (the main session) at the top, the teammates in a row below it (two rows past five), a
// two-way line from each teammate to the lead and between neighbours, and the last team note.
function layoutTeam(W, v) {
  const n = v.agents.length, two = n > 5, per = two ? Math.ceil(n / 2) : n;
  const lead = { id: "lead", name: "Lead", character: "base", state: "working", doing: "" };
  const L = node(W, lead, W / 2, 26, 1.5, 0, false);
  let svg = L.svg.replace(' class="w"', ' class="d"').replace('data-agent="lead"', 'data-lead="main"') +
    label(W / 2 + 26, 24, "Lead", 60, { anchor: "start", size: 11, bold: true, fill: INK }) +
    label(W / 2 + 26, 36, "main session", 80, { anchor: "start" });
  const nodes = v.agents.map((a, k) => {
    const row = Math.floor(k / per), col = k % per, count = row ? n - per : per;
    const slot = (W - 2 * PAD) / per, x0 = PAD + ((per - count) * slot) / 2;
    return node(W, a, x0 + slot * (col + 0.5), two ? (row ? 150 : 92) : 106, clamp((slot - 8) / 24, 0.8, 1.6),
      Math.min(110, slot - 6), !two && slot >= 56);
  });
  const at = id => nodes[v.agents.findIndex(a => a.id === id)];
  let links = "";
  // Two rows: rails instead of a fan, so no line crosses a teammate. A rail runs under the lead and
  // round the outside to a second rail between the rows; each teammate has a short drop from its rail.
  const RAIL1 = 56, RAIL2 = 121, XL = PAD + 2, XR = W - PAD - 2;
  if (two) {
    const anyLive = v.wires.some(w => w.from === "lead" && w.isLive);
    links += rail([[W / 2, L.cy + L.h / 2 + 2], [W / 2, RAIL1]], anyLive, 0) +
      rail([[XL, RAIL2], [XL, RAIL1], [XR, RAIL1], [XR, RAIL2]], anyLive, 1) + rail([[XL, RAIL2], [XR, RAIL2]], anyLive, 2);
  } else {
    links += fromLead(L, nodes, N => v.wires.find(w => w.from === "lead" && w.to === N.id), false);
  }
  for (const w of v.wires) {
    const B = at(w.to);
    if (!B) continue;
    if (w.from === "lead" && two) {
      const y0 = B.cy < RAIL2 ? RAIL1 : RAIL2;
      links += arrow(B.cx, y0, B.cx, B.cy - B.h / 2 - 3, w.isLive, "", 0, false, { both: w.both, link: "rail " + w.to });
      continue;
    }
    if (w.from === "lead") continue;  // drawn above
    const A = at(w.from);
    if (!A || Math.abs(A.cy - B.cy) > 1) continue;  // neighbours in the same row only
    links += arrow(A.cx + A.w / 2 + 3, A.cy, B.cx - B.w / 2 - 3, B.cy, w.isLive, "", 0, false,
      { both: w.both, link: w.from + " " + w.to });
  }
  const out = withNote(W, v, nodes, svg + links);
  out.boxes.unshift(L.box);
  return out;
}

function withNote(W, v, nodes, svg) {
  const cx = W / 2;
  svg += nodes.map(N => N.svg).join("");
  const boxes = nodes.map(N => N.box);
  if (v.lastTeamNote) {
    const tw = W - 2 * PAD - 8;
    svg += `<rect x="${n1(cx - tw / 2)}" y="${H - 26}" width="${n1(tw)}" height="18" rx="9" fill="#fff" stroke="${IDLE}"/>` +
      label(cx, H - 13, v.lastTeamNote, tw - 12, { fill: INK });
    boxes.push({ id: "note", x: n1(cx - tw / 2), y: H - 26, w: n1(tw), h: 18 });
  }
  return { svg, boxes };
}

function layoutSwarm(W, v) {
  const qw = Math.min(90, W * 0.28);
  let svg = label(PAD, 18, "Queue", qw, { anchor: "start", bold: true, fill: INK });
  (v.queue.next || []).slice(0, 4).forEach((t, k) => {
    svg += `<rect x="${PAD}" y="${26 + k * 22}" width="${n1(qw)}" height="18" rx="4" fill="#fff" stroke="${IDLE}"/>` +
      label(PAD + 5, 39 + k * 22, t, qw - 10, { anchor: "start", fill: INK });
  });
  svg += label(PAD, H - 12, v.queue.done + " of " + v.queue.total + " done", qw, { anchor: "start", fill: MUTED });
  const hs = W >= 380 ? 2.5 : 2, hw = SIZES.hive[0] * hs, hh = SIZES.hive[1] * hs;
  const hx = W - PAD - hw, hy = H / 2 - hh / 2;
  svg += `<g transform="translate(${n1(hx)},${n1(hy)}) scale(${hs})" shape-rendering="crispEdges">${hiveSvg()}</g>`;
  const boxes = [{ id: "queue", x: PAD, y: 6, w: n1(qw), h: H - 12 }, { id: "hive", x: n1(hx), y: n1(hy), w: n1(hw), h: n1(hh) }];
  // A big swarm shows its busiest bees (working, then failed, waiting, finished) and counts the rest.
  const rank = { working: 0, failed: 1, waiting: 2 };
  const order = v.agents.map((a, k) => [rank[a.state] ?? 3, k]).sort((p, q) => p[0] - q[0] || p[1] - q[1]);
  const keep = new Set(order.slice(0, SWARM_SHOW).map(p => p[1]));
  const shown = v.agents.filter((a, k) => keep.has(k)), rest = v.agents.filter((a, k) => !keep.has(k));
  const x0 = PAD + qw + 8, x1 = hx - 22, n = shown.length;
  const rows = n > 3 ? 2 : 1, cols = Math.max(1, Math.ceil(n / rows)), cell = (x1 - x0) / cols;
  const scale = clamp((cell - 6) / 16, 0.8, 2.2), show = cell >= 56;
  // Each row of bees hangs from a rail just above it, with a short drop from each bee; the rails meet
  // a trunk beside the hive, and one arrow goes in. No line runs over a bee or its words.
  const trunkX = hx - 12, hiveY = H / 2;
  const live = new Set(v.wires.filter(w => w.isLive).map(w => w.from));
  let rails = "", bees = "", anyLive = false;
  const railYs = [];
  for (let row = 0; row < rows; row++) {
    const cy = rows === 1 ? H / 2 - 4 : H / 2 - 40 + row * 82;
    const members = shown.slice(row * cols, (row + 1) * cols);
    const placed = members.map((a, col) => node(W, a, x0 + cell * (col + 0.5), cy, scale, cell - 4, show));
    if (!placed.length) continue;
    const isLive = members.some(a => live.has(a.id));
    anyLive = anyLive || isLive;
    const y = n1(placed[0].cy - placed[0].h / 2 - 8);
    railYs.push(y);
    rails += rail([[placed[0].cx, y], [trunkX, y]], isLive, row);
    placed.forEach(N => {
      rails += arrow(N.cx, y, N.cx, N.cy - N.h / 2 - 3, live.has(N.id), "", 0, false, { plain: true, link: N.id + " rail" });
      bees += N.svg;
      boxes.push(N.box);
    });
  }
  rails += rail([[trunkX, Math.min(hiveY, ...railYs)], [trunkX, Math.max(hiveY, ...railYs)]], anyLive, "trunk");
  rails += `<path d="M${n1(trunkX)} ${n1(hiveY)}H${n1(hx - 2)}" fill="none" stroke="${anyLive ? LIVE : IDLE}" ` +
    `stroke-width="${anyLive ? 2 : 1.2}"${anyLive ? ' class="f"' : ' stroke-dasharray="3 3"'} marker-end="url(#${anyLive ? "al" : "ai"})"/>`;
  if (rest.length) {
    const done = rest.filter(a => a.state === "done").length, waiting = rest.filter(a => a.state === "waiting").length;
    const parts = [done && done + " done", waiting && waiting + " waiting"].filter(Boolean);
    const words = "+" + rest.length + " more" + (parts.length ? " (" + parts.join(", ") + ")" : "");
    svg += label((x0 + x1) / 2, H - 5, words, x1 - x0, { fill: MUTED });
  }
  return { svg: svg + rails + bees, boxes };
}

// Any other formation: the agents in a row, and each line of work goes up from the sender, along its
// own lane above the row and down into the receiver, so no line runs over an agent or its words.
// Lanes are shared by lines whose spans do not overlap; what a line carries is written on its lane
// when there is room and no other line passes through the words.
function layoutRow(W, v) {
  const wires = v.wires.filter(w => w.from !== w.to);
  const spots = spread(W, v.agents, 0, 2.2);
  const [, uh] = SIZES.character;
  // Ports: each agent's lines leave and arrive spread along the top of its picture.
  const pos = new Map(v.agents.map((a, k) => [a.id, spots[k]]));
  const links = wires.filter(w => pos.has(w.from) && pos.has(w.to)).map(w => ({ w }));
  const ports = new Map(), used = new Map();
  links.forEach(l => { for (const id of [l.w.from, l.w.to]) ports.set(id, (ports.get(id) || 0) + 1); });
  const portX = id => {
    const p = pos.get(id), k = used.get(id) || 0, m = ports.get(id), w = 24 * p.scale;
    used.set(id, k + 1);
    return p.cx + (k - (m - 1) / 2) * Math.min(7, (w - 6) / Math.max(1, m - 1));
  };
  links.forEach(l => { l.xa = portX(l.w.from); l.xb = portX(l.w.to); l.lo = Math.min(l.xa, l.xb); l.hi = Math.max(l.xa, l.xb); });
  // Shorter lines take the lower lanes; a lane holds lines whose spans do not meet. Many lanes sit closer.
  const lanes = [];
  [...links].sort((p, q) => (p.hi - p.lo) - (q.hi - q.lo)).forEach(l => {
    let k = lanes.findIndex(lane => lane.every(o => o.hi + 4 < l.lo || l.hi + 4 < o.lo));
    if (k < 0) { lanes.push([]); k = lanes.length - 1; }
    lanes[k].push(l);
    l.lane = k;
  });
  const laneGap = Math.min(13, 92 / Math.max(1, lanes.length));
  const top = Math.max(42, Math.min(112, 24 + lanes.length * laneGap));  // the row's tops sit under the lanes
  links.forEach(l => { l.y = top - 10 - laneGap * l.lane; });
  const placed = spots.map(p => node(W, p.a, p.cx, top + (uh * p.scale) / 2, p.scale, p.textW, p.showText));
  links.forEach(l => {
    l.A = placed[v.agents.findIndex(a => a.id === l.w.from)];
    l.B = placed[v.agents.findIndex(a => a.id === l.w.to)];
  });
  let svg = "";
  for (const l of links) {
    const yb = l.B.cy - l.B.h / 2 - 3, ya = l.A.cy - l.A.h / 2 - 1;
    const color = l.w.isLive ? LIVE : IDLE, m = `url(#${l.w.isLive ? "al" : "ai"})`;
    svg += `<path data-link="${escapeXml(l.w.from + " " + l.w.to)}" d="M${n1(l.xa)} ${n1(ya)}V${n1(l.y)}H${n1(l.xb)}V${n1(yb)}" ` +
      `fill="none" stroke="${color}" stroke-width="${l.w.isLive ? 2 : 1.2}"` +
      `${l.w.isLive ? ' class="f"' : ' stroke-dasharray="3 3"'} marker-end="${m}"/>`;
  }
  // Words on a lane only where no upright line passes through them.
  const uprights = links.flatMap(l => [{ x: l.xa, y0: l.y, y1: l.A.cy }, { x: l.xb, y0: l.y, y1: l.B.cy }]);
  for (const l of links) {
    const txt = l.w.label || "", size = 10, wpx = Array.from(txt).length * size * 0.57;
    const span = l.hi - l.lo - 8;
    if (!txt || span < 30 || l.y - 12 < 2) continue;
    const shown = Math.min(wpx, span), cx = (l.lo + l.hi) / 2, x0 = cx - shown / 2, x1 = cx + shown / 2;
    const yTop = l.y - 11, yBot = l.y - 2;
    if (uprights.some(u => u.x > x0 - 2 && u.x < x1 + 2 && u.y0 < yBot && u.y1 > yTop)) continue;
    if (links.some(o => o !== l && o.y > yTop - 1 && o.y < yBot + 1 && o.lo < x1 && o.hi > x0)) continue;
    svg += label(cx, l.y - 3, txt, span, { fill: l.w.isLive ? LIVE : MUTED });
  }
  return { svg: svg + placed.map(N => N.svg).join(""), boxes: placed.map(N => N.box) };
}

// Factory line: one column per station, left to right (spec, build, reviews, approval), with the
// station's name on top, an arrow from each station to the next, and a dashed way back from the
// reviews to the builder for fix rounds. A station with more than two agents puts them two across.
const STATION_WORD = { reader: "Spec", builder: "Build", worker: "Build", critic: "Review", judge: "Approve" };

function layoutLine(W, v) {
  const nums = [...new Set(v.agents.map(a => a.station).filter(n => Number.isInteger(n)))].sort((p, q) => p - q);
  const cols = nums.map(n => {
    const list = v.agents.filter(a => a.station === n);
    const kinds = [...new Set(list.map(a => a.kind))];
    const word = list[0].word && list.every(a => a.word === list[0].word) ? list[0].word
      : kinds.length === 1 && STATION_WORD[kinds[0]] ? STATION_WORD[kinds[0]] : "Station";
    return { n, list, word, across: list.length > 2 ? 2 : 1 };
  });
  const units = cols.reduce((t, c) => t + c.across, 0) || 1, GAP = 18;
  const unit = (W - 2 * PAD - GAP * Math.max(0, cols.length - 1)) / units;
  const [uw, uh] = SIZES.character;
  const headY = 16, top = 26, bottom = H - 16;
  let x = PAD, svg = "";
  const placed = [];
  cols.forEach(c => {
    c.x0 = x;
    c.x1 = x + unit * c.across;
    x = c.x1 + GAP;
    const rows = Math.ceil(c.list.length / c.across);
    const cellW = unit, cellH = (bottom - top) / Math.max(1, rows);
    const showText = cellW >= 56 && cellH >= 52;
    const scale = clamp(Math.min((cellW - 8) / uw, (cellH - (showText ? 30 : 6)) / uh), 0.8, 2);
    const textW = Math.min(110, cellW - 6);
    svg += label((c.x0 + c.x1) / 2, headY, `${c.n} ${c.word}`, c.x1 - c.x0 + GAP - 4,
      { size: 10, bold: true, fill: c.list.some(a => a.state === "working") ? LIVE : MUTED });
    c.list.forEach((a, k) => {
      const col = k % c.across, row = Math.floor(k / c.across);
      const cx = c.x0 + unit * (col + 0.5);
      const cy = top + cellH * row + (uh * scale) / 2 + 4;
      const N = node(W, a, cx, cy, scale, textW, showText);
      placed.push(N);
    });
  });
  // An arrow between stations, half-way down, lit while the next station works.
  const midY = top + (uh * 1.2) / 2 + 4;
  for (let k = 0; k + 1 < cols.length; k++) {
    const a = cols[k], b = cols[k + 1];
    const live = b.list.some(x => x.state === "working");
    svg += arrow(a.x1 + 2, midY, b.x0 - 2, midY, live, "", 0, false, { link: `station ${a.n} ${b.n}` });
  }
  // Fix rounds: from the review station back to the build station, along the bottom.
  // Red vs blue and Chain of command go back from their second station to their first after every round.
  const build = v.back ? cols[0] : cols.find(c => c.word === "Build");
  const review = v.back ? cols[1] : cols.find(c => c.word === "Review");
  if (build && review && review.n > build.n) {
    const fixing = (v.round && v.round.now > 1) && build.list.some(a => a.state === "working");
    const y = H - 8, xa = (review.x0 + review.x1) / 2, xb = (build.x0 + build.x1) / 2;
    svg += rail([[xa, bottom], [xa, y], [xb, y]], fixing, "fixes") +
      arrow(xb, y, xb, bottom, fixing, "", 0, false, { link: "fixes" });
    if (xa - xb > 60) { svg += label((xa + xb) / 2, y - 3, v.back || "fix rounds", xa - xb - 20, { fill: fixing ? LIVE : MUTED }); }
  }
  return { svg: svg + placed.map(N => N.svg).join(""), boxes: placed.map(N => N.box) };
}

const LAYOUTS = { line: layoutLine, pair: layoutPair, solo: layoutSolo, contest: layoutContest, hub: layoutHub, team: layoutTeam,
  swarm: layoutSwarm, row: layoutRow };

export function stageSvg(view, width) {
  const W = clamp(Math.round(Number(width) || 380), 240, 900);
  const watchers = view.agents.filter(a => a.character === "watcher");
  if (watchers.length && watchers.length < view.agents.length) { return watchedStage(W, view, watchers); }
  const { svg, boxes, alt } = drawStage(W, view);
  return { source: frame(W, svg), height: H, alt, boxes };
}

// A watched run: the formation's own picture, and the watcher in a strip on its right.
const WATCH_W = 84;
function watchedStage(W, view, watchers) {
  const inner = drawStage(W - WATCH_W, { ...view, agents: view.agents.filter(a => a.character !== "watcher") });
  const N = node(W, watchers[0], W - WATCH_W / 2, 84, 1.8, WATCH_W - 2 * PAD, true);
  const x = W - WATCH_W;
  const svg = inner.svg + `<line x1="${x}" y1="14" x2="${x}" y2="${H - 14}" stroke="${IDLE}" stroke-dasharray="2 4"/>` +
    label(x + WATCH_W / 2, 22, "Guard", WATCH_W - 8, { bold: true }) + N.svg;
  return { source: frame(W, svg), height: H, alt: inner.alt, boxes: [...inner.boxes, N.box] };
}

function drawStage(W, view) {
  const layout = view.agents.length === 0 ? "row" :
    view.layout === "pair" && view.agents.length !== 2 ? "row" :
    view.layout === "solo" && view.agents.length !== 1 ? "row" : view.layout;
  const { svg, boxes } = (LAYOUTS[layout] || layoutRow)(W, view);
  return { svg, boxes, alt: view.formation + ": " + view.now };
}

function frame(W, svg) {
  const defs = "<defs>" + [["al", LIVE], ["ai", IDLE]].map(([id, c]) =>
    `<marker id="${id}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">` +
    `<path d="M2 1L8 5L2 9" fill="none" stroke="${c}" stroke-width="1.6"/></marker>`).join("") + "</defs>";
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" ` +
    `>${STYLE}${defs}` +
    `<rect x="0.5" y="0.5" width="${W - 1}" height="${H - 1}" rx="10" fill="#F1EFE8" stroke="#D3D1C7"/>` +
    `${svg}</svg>`;
}
