// The replay page's pixel characters (view/view.html), drawn as SVG strings.
// Each letter in a grid is a colour; "." is see-through.

const BLOB = [
  "....oooooooo....",
  "..oollbbbbbboo..",
  ".olllbbbbbbbbbo.",
  ".olbbbbbbbbbbbo.",
  "obbbwwbbbbwwbbbo",
  "obbbwkbbbbwkbbbo",
  "obhhbbbmmbbbhhbo",
  "obbbbbbbbbbbbbbo",
  "obbbbbbbbbbbbbbo",
  ".obbbbbbbbbbbbo.",
  "..oobbbbbbbboo..",
  "...ooo....ooo...",
];
const PROP_COLORS = { y: "#f5c518", Y: "#fff1a8", d: "#b8860b", g: "#a9b2bc", G: "#5b6470", n: "#9a6532",
  N: "#5e3b1a", c: "rgba(200,230,255,0.55)", r: "#d23c3c", W: "#f6f6f2", V: "#c9c9c0", k: "#1d1d2b",
  B: "#3f7fd6", s: "#2fa86f", S: "#1f7a4f", p: "#a98be6", q: "#e55fa0" };
const PROPS = {
  hardhat: [5, 5, ["....yyyyyy....", "..yyYYyyyyyy..", ".yyYyyyyyyyyy.", ".yyyyyyyyyyyy.", "dddddddddddddd"]],
  hammer: [19, 10, ["ggggg", "gGGGg", "..n..", "..n..", "..n..", "..n..", "..N.."]],
  glass: [15, 12, [".GGGG...", "GccccG..", "GcWccG..", "GccccG..", "GccccG..", ".GGGGG..", ".....nn.", "......nn"]],
  wig: [4, 7, ["...WWWWWWWWWW...", "..WWVWWVWWVWWW..", ".WWV........VWW.", "WWV..........VWW", "WV............VW",
    "WW............WW"]],
  gavel: [19, 12, ["NnnnN", "NnnnN", "..n..", "..n..", "..n..", "..n..", "..N.."]],
  bib: [8, 16, ["rrrrrrrr", "WWWWWWWW", "WWWWWWWW", "WWWWWWWW"]],
  wrench: [19, 11, ["g.g", "ggg", ".g.", ".g.", ".g.", ".g.", ".G."]],
  book: [7, 16, ["rrrr..rrrr", "rWWWrrWWWr", "rWkWrrWkWr", "rWWWrrWWWr", "rrrrrrrrrr"]],
  // Factory line's spec writer and four reviewers (the same art as the replay page)
  specs: [6, 12, ["kkkkkkkkkkkkk", "kWWkkk.kWWkkk", "kWkkkk.kWkkkk", "kkkkkk.kkkkkk"]],
  pencil: [2, 5, ["...Y", "..y.", ".y..", "k..."]],
  clipboard: [19, 12, [".GGG.", "nnGnn", "nWWWn", "nkkWn", "nWWWn", "nkkWn", "nWWWn", "nnnnn"]],
  helmet: [5, 6, ["....gggggg....", "..gggggggggg..", ".gggggggggggg.", "GGGGGGGGGGGGGG"]],
  shield: [17, 12, ["GGGGGG", "GBBkBG", "GBkkkG", "GBBkBG", "GBBkBG", ".GBBG.", "..GG.."]],
  codetag: [8, 3, [".p...p.p.", "p...p...p", ".p.p...p."]],
  cap: [5, 6, ["...ssssssss......", "..ssssssssss.....", ".sssssssssssssSSS"]],
  pointer: [19, 12, ["k....", "kk...", "kWk..", "kWWk.", "kWWWk", "kWkkk", "kk.k.", "....k"]],
  headset: [5, 6, ["....kkkkkk....", "..kk......kk..", ".kk........kk.", "GGG........GGG", "GgG........GgG", "GGG........GGG"]],
  screen: [17, 12, ["kkkkkkk", "kBBBBBk", "kBWBBBk", "kBWWBBk", "kBWBBBk", "kBBBBBk", "kkkkkkk", "..GGG.."]],
  beret: [5, 5, ["......k.......", "...BBBBBBBB...", ".BBBBBBBBBBBB.", "BBBBBBBBBBBBBB"]],
  // Scout's scouts and source checker
  explorer: [5, 5, ["....nnnnnn....", "...nnnnnnnn...", "...NNNNNNNN...", "nnnnnnnnnnnnnn"]],
  spyglass: [17, 13, [".....gG", "...yyGG", ".nnyy..", "nnn....", "nn....."]],
  visor: [5, 7, ["..ssssssssss..", ".ssssssssssss.", "SSSSSSSSSSSSSS"]],
  checked: [17, 11, ["WWWWWW.", "WVVVVW.", "WWWWWWs", "WVVWss.", "sWWss..", "WssssW.", "WWssWW."]],
  // combiner, council, team lead, investigator, watcher, red and blue
  papers: [17, 12, ["..WWWWW", ".VWkkkW", "VWWWWWW", "WkkkWkW", "WWWWWWW", "WkkWWWV", "WWWWWV."]],
  bubble: [17, 2, [".WWWWW.", "WWWWWWW", "WkWkWkW", "WWWWWWW", ".WWWWW.", ".WW....", ".W....."]],
  scales: [16, 11, ["...yy...", ".yyyyyy.", ".y.yy.y.", "ggg..ggg", ".g.yy.g.", "...yy...", "..dddd.."]],
  headband: [6, 10, ["rrrrrrrrrrrr"]],
  flag: [19, 5, ["Nrrrr", "Nrrrr", "Nrrr.", "Nr...", "N....", "N....", "N....", "N....", "N....", "N...."]],
  deerstalker: [4, 5, ["......nNNn......", "....nNnNnNnN....", "...NnNnNnNnNn...", "NNnNnNnNnNnNnNNN"]],
  eye: [7, 1, ["...kkkk...", ".kkWWWWkk.", "kWWBkkBWWk", ".kkWWWWkk.", "...kkkk..."]],
  horns: [4, 4, ["r..............r", "rr............rr", "rrr..........rrr", ".rrr........rrr.", "..rr........rr.."]],
  trident: [19, 6, ["r.r.r", "r.r.r", "rrrrr", "..r..", "..N..", "..N..", "..N..", "..N..", "..N.."]],
  brush: [20, 6, [".q.", "qqq", "qqq", ".g.", ".g.", ".n.", ".n.", ".n.", ".n.", ".n.", ".N."]],
};
const LOOKS = {
  builder: { body: "#4fb3a9", line: "#24625c", light: "#97e3d9", props: ["hardhat", "hammer"] },
  critic: { body: "#8e6ccf", line: "#4a3480", light: "#c4b0ee", props: ["glass"] },
  judge: { body: "#4a5480", line: "#232946", light: "#8791c0", props: ["wig", "gavel"] },
  entrant: { body: "#6cbf5a", line: "#33702a", light: "#ade39f", props: ["bib"] },
  worker: { body: "#4f8fd6", line: "#24507f", light: "#9cc4f0", props: ["wrench"] },
  reader: { body: "#d77aa6", line: "#8a3a62", light: "#f2b9d3", props: ["book"] },
  "spec-writer": { body: "#e3a14a", line: "#8a5a1a", light: "#f6cf8f", props: ["specs", "pencil", "clipboard"] },
  "security-review": { body: "#d95b5b", line: "#7a2222", light: "#f0a0a0", props: ["helmet", "shield"] },
  "code-review": { body: "#8e6ccf", line: "#4a3480", light: "#c4b0ee", props: ["codetag", "glass"] },
  "ux-review": { body: "#e07fae", line: "#8a3a62", light: "#f5bfd8", props: ["cap", "pointer"] },
  "ui-review": { body: "#e8c33e", line: "#8a6a10", light: "#f8e8a0", props: ["beret", "brush"] },
  "app-check": { body: "#5fb37a", line: "#235c38", light: "#a6e0b8", props: ["headset", "screen"] },
  scout: { body: "#5fa8b8", line: "#22525e", light: "#a8dbe6", props: ["explorer", "spyglass"] },
  "source-check": { body: "#b9a88f", line: "#5e4f38", light: "#e2d6c2", props: ["visor", "checked"] },
  combiner: { body: "#c98bd1", line: "#6b3a73", light: "#e6c3eb", props: ["papers"] },
  advocate: { body: "#f0935b", line: "#8a4417", light: "#f9c6a5", props: ["bubble"] },
  decider: { body: "#56657f", line: "#28324a", light: "#93a1b8", props: ["wig", "scales"] },
  "team-lead": { body: "#3f9fbf", line: "#1b5469", light: "#8fd0e4", props: ["headband", "flag"] },
  investigator: { body: "#c2a36b", line: "#66502a", light: "#e2cea6", props: ["deerstalker", "glass"] },
  searcher: { body: "#5f9ea0", line: "#27494b", light: "#a9d3d4", props: ["visor", "glass"] },
  checker: { body: "#b9a88f", line: "#5e4f38", light: "#e2d6c2", props: ["specs", "checked"] },
  watcher: { body: "#6f7a8c", line: "#333b48", light: "#a9b3c2", props: ["eye", "shield"] },
  red: { body: "#e05252", line: "#7a1f1f", light: "#f29c9c", props: ["horns", "trident"] },
  blue: { body: "#4a6fdc", line: "#213a82", light: "#9db3f2", props: ["helmet", "shield"] },
  base: { body: "#9aa3ad", line: "#525a63", light: "#cfd5db", props: [] },
};
const BEE = [
  "....CC...CC.....",
  "...CccC.CccC....",
  "...CccC.CccC....",
  "....CC...CC.....",
  "...kkkkkkkkkk...",
  "..kyykyykyykkk..",
  "kkyykyykyykwkk..",
  "..kyykyykyykkk..",
  "...kkkkkkkkkk...",
  "....k..k..k.....",
];
const BEE_COLORS = { C: "#8fb6d8", c: "rgba(225,242,255,0.95)", k: "#262626", y: "#f5c518", w: "#ffffff" };

// Characters are drawn in a 24 x 22 box (bees in 16 x 12, the hive in 22 x 24), in SVG units.
export const SIZES = { character: [24, 22], bee: [16, 12], hive: [22, 24] };

function paint(x0, y0, rows, colors) {
  let out = "";
  rows.forEach((row, y) => {
    for (let x = 0; x < row.length;) {
      const ch = row.charAt(x);
      let w = 1;
      while (row.charAt(x + w) === ch) { w++; }
      if (colors[ch]) { out += `<rect x="${x0 + x}" y="${y0 + y}" width="${w}" height="1" fill="${colors[ch]}"/>`; }
      x += w;
    }
  });
  return out;
}

export function characterSvg(character, letter) {
  if (character === "bee") { return paint(0, 1, BEE, BEE_COLORS); }
  const look = LOOKS[character] || LOOKS.base;
  let out = paint(4, 9, BLOB, { o: look.line, b: look.body, l: look.light, w: "#ffffff", k: "#1d1d2b",
    h: "#f29aa8", m: look.line });
  for (const name of look.props) { const [x, y, rows] = PROPS[name]; out += paint(x, y, rows, PROP_COLORS); }
  if (character === "entrant" && letter) {
    const safe = String(letter).replace(/[^A-Za-z0-9]/g, "").slice(0, 1).toUpperCase() || "?";
    out += `<text x="12" y="19.6" text-anchor="middle" font-size="3.6" font-weight="700" ` +
      `font-family="ui-monospace, Menlo, monospace" fill="#1d1d2b">${safe}</text>`;
  }
  return out;
}

// A honey-coloured hexagon hive, worked out pixel by pixel (as on the replay page).
export function hiveSvg() {
  const W = 22, H = 24, cx = 10.5, cy = 11.5, R = 11.5, rows = [];
  const inside = (x, y, r) => {
    const dx = Math.abs(x - cx), dy = Math.abs(y - cy);
    return dx <= r * 0.866 && dy <= r - dx * 0.577;
  };
  for (let y = 0; y < H; y++) {
    let row = "";
    for (let x = 0; x < W; x++) {
      if (!inside(x, y, R)) { row += "."; }
      else if (!inside(x, y, R - 1.6)) { row += "o"; }
      else if (y >= 17 && y <= 18 && Math.abs(x - cx) < 2) { row += "k"; }
      else if (y % 4 === 1) { row += "d"; }
      else { row += (x + (y % 8 < 4 ? 0 : 2)) % 4 === 0 ? "d" : "h"; }
    }
    rows.push(row);
  }
  return paint(0, 0, rows, { o: "#8a5a00", h: "#f2b632", d: "#d08f12", k: "#3b2504" });
}
