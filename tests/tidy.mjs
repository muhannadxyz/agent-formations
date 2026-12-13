// Draws every formation at several pane widths and sizes, with ordinary and very long text, and
// reports anything untidy: a line that does not join the two agents it is for, a line that runs
// over an agent or over words, words that overlap other words or an agent, or words off the edge.
// Prints a JSON list of problems; an empty list means every drawing is tidy.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const load = p => import(pathToFileURL(path.join(root, p)).href);
const { buildView, parseEvents } = await load("hooks/panel/view.js");
const { stageSvg } = await load("hooks/panel/stage.js");
const { SIZES } = await load("hooks/panel/sprites.js");

const WIDTHS = [240, 300, 380, 460, 560];
const CASES = [
  ["solo", "worker", [1]], ["critic-pair", "critic", [2, 3, 4]], ["contest", "entrant", [2, 3, 4, 5]],
  ["hub", "helper", [1, 2, 3, 4, 5, 6, 8]], ["team", "teammate", [2, 3, 4, 5, 6, 8]],
  ["swarm", "worker", [1, 2, 3, 4, 5, 6, 8]], ["custom", "", [3, 4, 5]], ["everyone", "", [3, 4, 5, 6]],
];
const LONG = "Running the whole test suite again and reading the coverage report line by line";

function viewFor(name, role, n, long) {
  if (name === "custom" || name === "everyone") return customView(n, long, name === "everyone");
  const dir = path.join(root, "tests/fixtures/panel", name);
  const live = JSON.parse(fs.readFileSync(path.join(dir, "run.json"), "utf8"));
  const base = live.agents.find(a => a.role === role);
  const others = live.agents.filter(a => a.role !== role);
  const mine = live.agents.filter(a => a.role === role);
  const clones = Array.from({ length: Math.max(0, n - mine.length - (name === "critic-pair" ? 1 : 0)) },
    (_, k) => ({ ...base, id: `${role}-x${k + 1}`, name: `${base.name}${k + 4}` }));
  live.agents = name === "critic-pair" ? [...live.agents, ...clones.map(c => ({ ...c, role: "reader" }))].slice(0, n)
    : [...mine.slice(0, n), ...clones, ...others];
  const v = buildView(live, parseEvents(fs.readFileSync(path.join(dir, "events.jsonl"), "utf8")));
  if (long) {
    v.agents = v.agents.map((a, k) => ({ ...a, name: `Agent number ${k + 1} with a long name`, doing: LONG }));
    if (v.lastTeamNote) v.lastTeamNote = "Ash: " + LONG;
    if (v.queue) v.queue.next = (v.queue.next || []).map(() => LONG);
    v.wires = v.wires.map(w => ({ ...w, label: w.label ? "some/very/long/folder/name/" : "" }));
    v.now = LONG;
  }
  return v;
}

// A custom formation whose wiring passes work past the agents in between.
function customView(n, long, everyone) {
  const live = JSON.parse(fs.readFileSync(path.join(root, "tests/fixtures/panel/critic-pair/run.json"), "utf8"));
  const base = live.agents[0];
  live.engine = "custom";
  live.agents = Array.from({ length: n }, (_, k) => ({ ...base, id: `r${k + 1}`, role: `r${k + 1}`, name: "ABCDE"[k] + "sh" }));
  live.wiring = [["r1", "r2"], ["r1", "r3"], ["r3", "r1"], ["r2", `r${n}`], [`r${n}`, "r1"]]
    .map(([from, to]) => ({ from, to, carries: "notes" }));
  if (everyone) {  // every agent sends to every other one
    live.wiring = live.agents.flatMap(a => live.agents.filter(b => b !== a).map(b => ({ from: a.role, to: b.role, carries: "notes" })));
  }
  const v = buildView(live, []);
  if (long) v.agents = v.agents.map((a, k) => ({ ...a, name: `Agent number ${k + 1} with a long name`, doing: LONG }));
  return v;
}

const num = s => Number(s);
const unescape = s => s.replace(/&(amp|lt|gt|quot|#39);/g, "x");

function parse(src, v) {
  const sprites = [], texts = [], lines = [], rails = [];
  const sizeOf = id => {
    const a = v.agents.find(x => x.id === id);
    return a && a.character === "bee" ? SIZES.bee : SIZES.character;
  };
  for (const m of src.matchAll(/<g transform="translate\(([-\d.]+),([-\d.]+)\)"><g data-(agent|lead)="([^"]+)"[^>]*><g transform="scale\(([\d.]+)\)"/g)) {
    const [w, h] = sizeOf(m[4]).map(x => x * num(m[5]));
    sprites.push({ id: m[3] === "lead" ? "lead" : m[4], x: num(m[1]), y: num(m[2]), w, h });
  }
  for (const m of src.matchAll(/<g transform="translate\(([-\d.]+),([-\d.]+)\) scale\(([\d.]+)\)"[^>]*>/g)) {
    const s = num(m[3]);
    sprites.push({ id: "hive", x: num(m[1]), y: num(m[2]), w: SIZES.hive[0] * s, h: SIZES.hive[1] * s });
  }
  for (const m of src.matchAll(/<text x="([-\d.]+)" y="([-\d.]+)" text-anchor="(\w+)" font-size="([\d.]+)"([^>]*)>([^<]*)<\/text>/g)) {
    const size = num(m[4]), bold = /font-weight/.test(m[5]);
    if (size < 6) continue;  // the letter drawn on a character's chest is part of its picture
    const w = Array.from(unescape(m[6])).length * size * (bold ? 0.6 : 0.56);
    const x = num(m[1]), y = num(m[2]);
    const x0 = m[3] === "middle" ? x - w / 2 : m[3] === "end" ? x - w : x;
    texts.push({ text: m[6], x: x0, y: y - size * 0.78, w, h: size });
  }
  for (const m of src.matchAll(/<line([^>]*)\/>/g)) {
    const at = k => { const r = m[1].match(new RegExp(` ${k}="([^"]*)"`)); return r ? r[1] : null; };
    lines.push({ link: at("data-link"), x1: num(at("x1")), y1: num(at("y1")), x2: num(at("x2")), y2: num(at("y2")) });
  }
  for (const m of src.matchAll(/<path([^>]*) d="(M[^"]*)"([^>]*)\/>/g)) {
    if (!/data-rail|data-link|marker-end/.test(m[1] + m[3])) continue;  // lines only, not the shapes in a picture
    const link = (m[1].match(/data-link="([^"]*)"/) || [])[1];
    // M x y, H x, V y, L x y, Q cx cy x y (taken as a straight chord)
    let x = 0, y = 0;
    const pts = [];
    for (const c of m[2].matchAll(/([MHVLQ])([^MHVLQ]*)/g)) {
      const a = c[2].trim().split(/[\s,]+/).map(Number);
      if (c[1] === "M" || c[1] === "L") { x = a[0]; y = a[1]; }
      else if (c[1] === "H") x = a[0];
      else if (c[1] === "V") y = a[0];
      else if (c[1] === "Q") { x = a[2]; y = a[3]; }
      pts.push([x, y]);
    }
    const segs = pts.slice(1).map((p, k) => ({ x1: pts[k][0], y1: pts[k][1], x2: p[0], y2: p[1] }));
    if (link) lines.push({ link, x1: pts[0][0], y1: pts[0][1], x2: pts[pts.length - 1][0], y2: pts[pts.length - 1][1], segs });
    else rails.push(...segs);
  }
  const rects = [];
  for (const m of src.matchAll(/<rect x="([-\d.]+)" y="([-\d.]+)" width="([\d.]+)" height="([\d.]+)" rx="(4|9)"/g)) {
    rects.push({ x: num(m[1]), y: num(m[2]), w: num(m[3]), h: num(m[4]) });
  }
  return { sprites, texts, lines, rails, rects };
}

const inside = (p, r, pad) => p[0] > r.x + pad && p[0] < r.x + r.w - pad && p[1] > r.y + pad && p[1] < r.y + r.h - pad;
const overlap = (a, b, pad) => a.x + pad < b.x + b.w && b.x + pad < a.x + a.w && a.y + pad < b.y + b.h && b.y + pad < a.y + a.h;
const distTo = (p, r) => Math.hypot(Math.max(r.x - p[0], 0, p[0] - r.x - r.w), Math.max(r.y - p[1], 0, p[1] - r.y - r.h));
const onSeg = (p, s) => {
  const dx = s.x2 - s.x1, dy = s.y2 - s.y1, L = dx * dx + dy * dy || 1;
  const t = Math.max(0, Math.min(1, ((p[0] - s.x1) * dx + (p[1] - s.y1) * dy) / L));
  return Math.hypot(s.x1 + t * dx - p[0], s.y1 + t * dy - p[1]);
};
function crosses(s, r, pad) {
  const len = Math.hypot(s.x2 - s.x1, s.y2 - s.y1), steps = Math.max(2, Math.ceil(len / 1.5));
  for (let k = 1; k < steps; k++) {
    const t = k / steps;
    if (inside([s.x1 + (s.x2 - s.x1) * t, s.y1 + (s.y2 - s.y1) * t], r, pad)) return true;
  }
  return false;
}

function check(name, v, W) {
  const out = stageSvg(v, W), H = out.height, issues = [];
  const { sprites, texts, lines, rails, rects } = parse(out.source, v);
  const say = msg => issues.push(msg);
  const sprite = id => sprites.find(s => s.id === id);
  const shown = new Set(sprites.map(s => s.id));
  for (const a of v.agents) if (!shown.has(a.id)) say(`agent ${a.id} is not drawn`);
  // Pictures and words stay inside the stage and clear of each other.
  for (const s of sprites) if (s.x < 1 || s.y < 1 || s.x + s.w > W - 1 || s.y + s.h > H - 1) say(`agent ${s.id} is off the edge`);
  sprites.forEach((a, i) => sprites.slice(i + 1).forEach(b => { if (overlap(a, b, 0.5)) say(`agents ${a.id} and ${b.id} overlap`); }));
  for (const t of texts) {
    if (t.x < 2 || t.x + t.w > W - 2 || t.y < 1 || t.y + t.h > H - 1) say(`"${t.text}" runs off the edge`);
    for (const s of sprites) if (overlap(t, s, 0.5)) say(`"${t.text}" sits on agent ${s.id}`);
  }
  texts.forEach((a, i) => texts.slice(i + 1).forEach(b => { if (overlap(a, b, 0.5)) say(`"${a.text}" overlaps "${b.text}"`); }));
  // Every line says which two agents it joins, starts at one and ends at the other (or at a rail).
  const near = (p, id) => {
    if (id === "rail") return rails.some(r => onSeg(p, r) <= 1.5);
    const s = sprite(id), b = out.boxes.find(x => x.id === id);
    return (s && distTo(p, s) <= 14) || (b && distTo(p, b) <= 6) || false;
  };
  for (const l of lines) {
    if (!l.link) { say(`a line at ${l.x1},${l.y1} says nothing of which agents it joins`); continue; }
    const [f, t] = l.link.split(" ");
    const p1 = [l.x1, l.y1], p2 = [l.x2, l.y2];
    if (!((near(p1, f) && near(p2, t)) || (near(p1, t) && near(p2, f)))) say(`line ${l.link} does not run from ${f} to ${t}`);
  }
  // Each agent has a line, outside Solo.
  if (v.agents.length > 1) {
    const wired = new Set(v.wires.flatMap(w => [w.from, w.to]));
    for (const a of v.agents.filter(a => wired.has(a.id))) {
      const touched = lines.some(l => l.link && l.link.split(" ").includes(a.id));
      if (!touched) say(`agent ${a.id} has no line`);
    }
  }
  // No line or rail runs over an agent or over words, other than the agents it joins.
  const segs = [...lines.flatMap(l => (l.segs || [l]).map(s => ({ ...s, link: l.link, ends: (l.link || "").split(" ") }))),
    ...rails.map(r => ({ ...r, ends: ["lead", "hive"] }))];
  for (const s of segs) {
    for (const sp of sprites) if (!s.ends.includes(sp.id) && crosses(s, sp, 0.5)) say(`a line (${s.link || "rail"}) runs over agent ${sp.id}`);
    for (const t of texts) if (crosses(s, t, 0.5)) say(`a line (${s.link || "rail"}) runs over "${t.text}"`);
    for (const r of rects) if (crosses(s, r, 0.5)) say(`a line (${s.link || "rail"}) runs over a box`);
  }
  return issues;
}

const problems = [];
for (const [name, role, counts] of CASES) {
  for (const n of counts) {
    for (const long of [false, true]) {
      for (const W of WIDTHS) {
        for (const msg of check(name, viewFor(name, role, n, long), W)) {
          problems.push(`${name} x${n} ${long ? "long" : "short"} ${W}px: ${msg}`);
        }
      }
    }
  }
}
process.stdout.write(JSON.stringify(problems, null, 1));
