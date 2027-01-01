"""Draw the README pictures as static SVG files.

The pixel characters are the same ones the live view draws (view/view.html).
If you change a character there, change it here too, then run:

    python3 docs/images/make_images.py
"""
from pathlib import Path

OUT = Path(__file__).resolve().parent

BLOB = [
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
]
PROP_COLORS = {"y": "#f5c518", "Y": "#fff1a8", "d": "#b8860b", "g": "#a9b2bc", "G": "#5b6470",
               "n": "#9a6532", "N": "#5e3b1a", "c": "#c8e6ff", "r": "#d23c3c", "W": "#f6f6f2",
               "V": "#c9c9c0", "k": "#1d1d2b", "B": "#3f7fd6", "s": "#2fa86f", "S": "#1f7a4f",
               "p": "#a98be6", "q": "#e55fa0"}
PROPS = {
    "book": (7, 16, ["rrrr..rrrr", "rWWWrrWWWr", "rWkWrrWkWr", "rWWWrrWWWr", "rrrrrrrrrr"]),
    "hardhat": (5, 5, ["....yyyyyy....", "..yyYYyyyyyy..", ".yyYyyyyyyyyy.", ".yyyyyyyyyyyy.",
                       "dddddddddddddd"]),
    "hammer": (19, 10, ["ggggg", "gGGGg", "..n..", "..n..", "..n..", "..n..", "..N.."]),
    "glass": (15, 12, [".GGGG...", "GccccG..", "GcWccG..", "GccccG..", "GccccG..", ".GGGGG..",
                       ".....nn.", "......nn"]),
    "wig": (4, 7, ["...WWWWWWWWWW...", "..WWVWWVWWVWWW..", ".WWV........VWW.", "WWV..........VWW",
                   "WV............VW", "WW............WW"]),
    "gavel": (19, 12, ["NnnnN", "NnnnN", "..n..", "..n..", "..n..", "..n..", "..N.."]),
    "bib": (8, 16, ["rrrrrrrr", "WWWWWWWW", "WWWWWWWW", "WWWWWWWW"]),
    "wrench": (19, 11, ["g.g", "ggg", ".g.", ".g.", ".g.", ".g.", ".G."]),
    "star": (10, 3, ["..y..", ".yYy.", "yyyyy", ".y.y."]),
    "book": (7, 16, ["rrrr..rrrr", "rWWWrrWWWr", "rWkWrrWkWr", "rWWWrrWWWr", "rrrrrrrrrr"]),
    # Factory line's spec writer and four reviewers, and the lead's crown
    "specs": (6, 12, ["kkkkkkkkkkkkk", "kWWkkk.kWWkkk", "kWkkkk.kWkkkk", "kkkkkk.kkkkkk"]),
    "pencil": (2, 5, ["...Y", "..y.", ".y..", "k..."]),
    "clipboard": (19, 12, [".GGG.", "nnGnn", "nWWWn", "nkkWn", "nWWWn", "nkkWn", "nWWWn", "nnnnn"]),
    "helmet": (5, 6, ["....gggggg....", "..gggggggggg..", ".gggggggggggg.", "GGGGGGGGGGGGGG"]),
    "shield": (17, 12, ["GGGGGG", "GBBkBG", "GBkkkG", "GBBkBG", "GBBkBG", ".GBBG.", "..GG.."]),
    "codetag": (8, 3, [".p...p.p.", "p...p...p", ".p.p...p."]),
    "cap": (5, 6, ["...ssssssss......", "..ssssssssss.....", ".sssssssssssssSSS"]),
    "pointer": (19, 12, ["k....", "kk...", "kWk..", "kWWk.", "kWWWk", "kWkkk", "kk.k.", "....k"]),
    "headset": (5, 6, ["....kkkkkk....", "..kk......kk..", ".kk........kk.", "GGG........GGG", "GgG........GgG", "GGG........GGG"]),
    "screen": (17, 12, ["kkkkkkk", "kBBBBBk", "kBWBBBk", "kBWWBBk", "kBWBBBk", "kBBBBBk", "kkkkkkk", "..GGG.."]),
    "beret": (5, 5, ["......k.......", "...BBBBBBBB...", ".BBBBBBBBBBBB.", "BBBBBBBBBBBBBB"]),
    "brush": (20, 6, [".q.", "qqq", "qqq", ".g.", ".g.", ".n.", ".n.", ".n.", ".n.", ".n.", ".N."]),
    # Scout's scouts and source checker
    "explorer": (5, 5, ["....nnnnnn....", "...nnnnnnnn...", "...NNNNNNNN...", "nnnnnnnnnnnnnn"]),
    "spyglass": (17, 13, [".....gG", "...yyGG", ".nnyy..", "nnn....", "nn....."]),
    "visor": (5, 7, ["..ssssssssss..", ".ssssssssssss.", "SSSSSSSSSSSSSS"]),
    "checked": (17, 11, ["WWWWWW.", "WVVVVW.", "WWWWWWs", "WVVWss.", "sWWss..", "WssssW.", "WWssWW."]),
    # combiner, council, team lead, investigator, watcher, red and blue
    "papers": (17, 12, ["..WWWWW", ".VWkkkW", "VWWWWWW", "WkkkWkW", "WWWWWWW", "WkkWWWV", "WWWWWV."]),
    "bubble": (17, 2, [".WWWWW.", "WWWWWWW", "WkWkWkW", "WWWWWWW", ".WWWWW.", ".WW....", ".W....."]),
    "scales": (16, 11, ["...yy...", ".yyyyyy.", ".y.yy.y.", "ggg..ggg", ".g.yy.g.", "...yy...", "..dddd.."]),
    "headband": (6, 10, ["rrrrrrrrrrrr"]),
    "flag": (19, 5, ["Nrrrr", "Nrrrr", "Nrrr.", "Nr...", "N....", "N....", "N....", "N....", "N....", "N...."]),
    "deerstalker": (4, 5, ["......nNNn......", "....nNnNnNnN....", "...NnNnNnNnNn...", "NNnNnNnNnNnNnNNN"]),
    "eye": (7, 1, ["...kkkk...", ".kkWWWWkk.", "kWWBkkBWWk", ".kkWWWWkk.", "...kkkk..."]),
    "horns": (4, 4, ["r..............r", "rr............rr", "rrr..........rrr", ".rrr........rrr.", "..rr........rr.."]),
    "trident": (19, 6, ["r.r.r", "r.r.r", "rrrrr", "..r..", "..N..", "..N..", "..N..", "..N..", "..N.."]),
    "crown": (8, 5, ["y..yy..y", "yyyyyyyy", "yryyyyry", "dddddddd"]),
}
LOOKS = {
    "builder": ("#4fb3a9", "#24625c", "#97e3d9", ["hardhat", "hammer"]),
    "critic": ("#8e6ccf", "#4a3480", "#c4b0ee", ["glass"]),
    "judge": ("#4a5480", "#232946", "#8791c0", ["wig", "gavel"]),
    "entrant": ("#6cbf5a", "#33702a", "#ade39f", ["bib"]),
    "worker": ("#4f8fd6", "#24507f", "#9cc4f0", ["wrench"]),
    "main": ("#9aa3ad", "#525a63", "#cfd5db", ["star"]),
    "reader": ("#d77aa6", "#8a3a62", "#f2b9d3", ["book"]),
    "lead": ("#e9774f", "#8a3a1c", "#f6b39a", ["crown"]),
    "scout": ("#5fa8b8", "#22525e", "#a8dbe6", ["explorer", "spyglass"]),
    "source-check": ("#b9a88f", "#5e4f38", "#e2d6c2", ["visor", "checked"]),
    "combiner": ("#c98bd1", "#6b3a73", "#e6c3eb", ["papers"]),
    "advocate": ("#f0935b", "#8a4417", "#f9c6a5", ["bubble"]),
    "decider": ("#56657f", "#28324a", "#93a1b8", ["wig", "scales"]),
    "team-lead": ("#3f9fbf", "#1b5469", "#8fd0e4", ["headband", "flag"]),
    "investigator": ("#c2a36b", "#66502a", "#e2cea6", ["deerstalker", "glass"]),
    "searcher": ("#5f9ea0", "#27494b", "#a9d3d4", ["visor", "glass"]),
    "checker": ("#b9a88f", "#5e4f38", "#e2d6c2", ["specs", "checked"]),
    "watcher": ("#6f7a8c", "#333b48", "#a9b3c2", ["eye", "shield"]),
    "red": ("#e05252", "#7a1f1f", "#f29c9c", ["horns", "trident"]),
    "blue": ("#4a6fdc", "#213a82", "#9db3f2", ["helmet", "shield"]),
    "spec-writer": ("#e3a14a", "#8a5a1a", "#f6cf8f", ["specs", "pencil", "clipboard"]),
    "security-review": ("#d95b5b", "#7a2222", "#f0a0a0", ["helmet", "shield"]),
    "code-review": ("#8e6ccf", "#4a3480", "#c4b0ee", ["codetag", "glass"]),
    "ux-review": ("#e07fae", "#8a3a62", "#f5bfd8", ["cap", "pointer"]),
    "app-check": ("#5fb37a", "#235c38", "#a6e0b8", ["headset", "screen"]),
    "ui-review": ("#e8c33e", "#8a6a10", "#f8e8a0", ["beret", "brush"]),
}
# A clipboard with a task list, for Team; and a small task card, for Swarm's queue.
BOARD = [
    ".....nnnnnn.....",
    "NNNNNnGGGGnNNNNN",
    "NnnnnnnnnnnnnnnN",
    "NnWWWWWWWWWWWWnN",
    "NnWgWkkkkkkkWWnN",
    "NnWWWWWWWWWWWWnN",
    "NnWgWkkkkkWWWWnN",
    "NnWWWWWWWWWWWWnN",
    "NnWWWkkkkkkkkWnN",
    "NnWWWWWWWWWWWWnN",
    "NnWWWkkkkkkWWWnN",
    "NnWWWWWWWWWWWWnN",
    "NnnnnnnnnnnnnnnN",
    "NNNNNNNNNNNNNNNN",
]
BOARD_COLORS = dict(PROP_COLORS, g="#3fae5a", k="#9aa3ad")
CARD = ["WWWWWWW", "WkkkkWW", "WWWWWWW", "WkkkWWW", "WWWWWWW"]
CARD_COLORS = {"W": "#f6f6f2", "k": "#9aa3ad"}
HIVE_COLORS = {"o": "#8a5a00", "h": "#f2b632", "d": "#d08f12", "k": "#3b2504"}
BEE = [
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
]
BEE_COLORS = {"C": "#8fb6d8", "c": "#e1f2ff", "k": "#262626", "y": "#f5c518", "w": "#ffffff"}

TEXT = "#8b949e"  # reads on both GitHub's light and dark backgrounds
FONT = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"


def paint(x0, y0, rows, colors):
    out = []
    for y, row in enumerate(rows):
        x = 0
        while x < len(row):
            ch, w = row[x], 1
            while x + w < len(row) and row[x + w] == ch:
                w += 1
            if ch in colors:
                out.append(f'<rect x="{x0 + x}" y="{y0 + y}" width="{w}" height="1" fill="{colors[ch]}"/>')
            x += w
    return out


def character(kind, x, y, scale, letter=""):
    """A 24x22 character placed at (x, y) in the parent, scaled up."""
    body, line, light, props = LOOKS[kind]
    parts = paint(4, 9, BLOB, {"o": line, "b": body, "l": light, "w": "#ffffff", "k": "#1d1d2b",
                               "h": "#f29aa8", "m": line})
    for name in props:
        px, py, rows = PROPS[name]
        parts += paint(px, py, rows, PROP_COLORS)
    if letter:
        parts.append(f'<text x="12" y="19.6" text-anchor="middle" font-size="3.6" font-weight="700" '
                     f'font-family="Menlo, monospace" fill="#1d1d2b">{letter}</text>')
    return f'<g transform="translate({x} {y}) scale({scale})">' + "".join(parts) + "</g>"


def bee(x, y, scale):
    return f'<g transform="translate({x} {y}) scale({scale})">' + "".join(paint(0, 1, BEE, BEE_COLORS)) + "</g>"


def sprite(rows, colors, x, y, scale):
    return f'<g transform="translate({x} {y}) scale({scale})">' + "".join(paint(0, 0, rows, colors)) + "</g>"


def hive_rows():
    """The same hexagon hive the live view draws."""
    W, H, cx, cy, R, rows = 22, 24, 10.5, 11.5, 11.5, []

    def inside(x, y, r):
        dx, dy = abs(x - cx), abs(y - cy)
        return dx <= r * 0.866 and dy <= r - dx * 0.577

    for y in range(H):
        row = ""
        for x in range(W):
            if not inside(x, y, R):
                row += "."
            elif not inside(x, y, R - 1.6):
                row += "o"
            elif 17 <= y <= 18 and abs(x - cx) < 2:
                row += "k"
            elif y % 4 == 1:
                row += "d"
            else:
                row += "d" if (x + (0 if y % 8 < 4 else 2)) % 4 == 0 else "h"
        rows.append(row)
    return rows


def label(x, y, text, size=15, weight=600):
    return (f'<text x="{x}" y="{y}" text-anchor="middle" font-family="{FONT}" font-size="{size}" '
            f'font-weight="{weight}" fill="{TEXT}">{text}</text>')


def arrow(x1, y1, x2, y2):
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{TEXT}" stroke-width="2.5" '
            f'stroke-dasharray="6 5" marker-end="url(#head)"/>')


def svg(w, h, body, title):
    head = (f'<defs><marker id="head" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{TEXT}"/></marker></defs>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'shape-rendering="crispEdges" role="img" aria-label="{title}"><title>{title}</title>'
            + head + "".join(body) + "</svg>\n")


def cast():
    s = 4  # one pixel = 4 units, so a character is 96 x 88
    rows = [[("lead", "lead"), ("builder", "builder"), ("critic", "critic"), ("reader", "planner"),
             ("judge", "judge"), ("entrant", "entrant"), ("worker", "worker")],
            [("spec-writer", "spec writer"), ("security-review", "security"), ("code-review", "code review"),
             ("ux-review", "UX review"), ("ui-review", "UI review"), ("app-check", "app check"), ("judge", "approver"), None],
            [("combiner", "combiner"), ("advocate", "advocate"), ("decider", "decider"), ("team-lead", "team lead"),
             ("investigator", "investigator"), ("watcher", "watcher"), ("red", "red"), ("blue", "blue")]]
    body = []
    for r, people in enumerate(rows):
        y = 10 + r * 140
        for i, person in enumerate(people):
            x = 20 + i * 130 + (65 if len(people) < 8 else 0)
            if person is None:
                body.append(bee(x + 8, y + 10, 3))
                body.append(bee(x + 44, y + 44, 3))
                body.append(label(x + 48, y + 108, "swarm", 18))
                continue
            kind, name = person
            body.append(character(kind, x, y, s, "B" if kind == "entrant" else ""))
            body.append(label(x + 48, y + 108, name, 18))
    return svg(20 + 8 * 130, 430, body,
               "The cast: the lead, builder, critic, planner, judge, entrant and worker; Factory line's spec writer, "
               "security, code, UX and UI reviewers, app check and approver; the newer formations' combiner, advocate, decider, team lead, "
               "investigator, watcher, red and blue; and the swarm bees")


def scene_solo():
    s = 3
    body = [character("worker", 30, 10, s), label(66, 100, "worker", 14),
            label(250, 50, "one agent does the whole task", 14, 400),
            label(250, 72, "the main session checks it", 14, 400)]
    return svg(420, 112, body, "Solo: one worker does the task")


def scene_critic_pair():
    s = 3
    body = [character("builder", 20, 10, s), label(56, 100, "builder", 14),
            character("critic", 300, 10, s), label(336, 100, "critic", 14),
            arrow(100, 36, 292, 36), label(196, 28, "the change", 13, 400),
            arrow(292, 66, 100, 66), label(196, 84, "proven findings", 13, 400)]
    return svg(400, 112, body, "Critic pair: builder sends the change, critic sends back proven findings")


def scene_relay():
    s = 3
    body = [character("reader", 20, 10, s), label(56, 100, "planner", 14),
            character("builder", 250, 10, s), label(286, 100, "builder", 14),
            character("critic", 480, 10, s), label(516, 100, "tester", 14),
            arrow(100, 50, 242, 50), label(171, 42, "the plan", 13, 400),
            arrow(330, 36, 472, 36), label(401, 28, "the change", 13, 400),
            arrow(472, 66, 330, 66), label(401, 84, "proven findings", 13, 400)]
    return svg(580, 112, body, "Relay: a planner writes the plan, a builder follows it, a tester checks the result")


def scene_contest():
    s = 3
    body = []
    for i, letter in enumerate("ABC"):
        y = 4 + i * 92
        body.append(character("entrant", 20, y, s, letter))
        body.append(label(56, y + 84, f"entrant-{letter.lower()}", 13))
        body.append(arrow(98, y + 40, 300, 134))
    body += [character("judge", 306, 96, s), label(342, 186, "judge", 14),
             label(342, 210, "runs every entry's tests, picks one", 13, 400)]
    return svg(470, 276, body, "Contest: three entrants build the same change, a judge picks one")


def two_way(x1, y1, x2, y2):
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{TEXT}" stroke-width="2.5" '
            f'stroke-dasharray="6 5" marker-start="url(#head)" marker-end="url(#head)"/>')


def scene_hub():
    s = 3
    body = [character("main", 20, 92, s), label(56, 182, "main session", 13)]
    for i in range(3):
        y = 4 + i * 92
        body.append(character("worker", 330, y, s))
        body.append(label(366, y + 84, f"helper-{i + 1}", 13))
        body.append(two_way(100, 126 + i * 10, 322, y + 40))
    body.append(label(180, 40, "task out, result back", 13, 400))
    body.append(label(212, 290, "workers don't talk to each other", 13, 400))
    return svg(440, 300, body, "Hub: the main session sends tasks to workers, who each report back")


def scene_team():
    s = 3
    body = [character("main", 196, 0, s), label(232, 86, "lead", 13),
            sprite(BOARD, BOARD_COLORS, 208, 112, 3), label(336, 146, "tasks", 13, 400),
            arrow(232, 92, 232, 106)]
    xs = [30, 196, 362]
    for i, x in enumerate(xs):
        body.append(character("worker", x, 200, s))
        body.append(label(x + 36, 284, f"teammate-{i + 1}", 13))
    body += [two_way(62, 218, 204, 156), two_way(232, 226, 232, 180), two_way(402, 218, 260, 156),
             two_way(108, 262, 190, 262), two_way(274, 262, 356, 262),
             label(232, 306, "teammates own areas and message each other", 13, 400)]
    return svg(470, 316, body, "Team: a lead hands out tasks and teammates message each other")


def scene_swarm():
    body = []
    for i in range(6):
        body.append(sprite(CARD, CARD_COLORS, 20 + (i % 2) * 34, 20 + (i // 2) * 26, 4))
    body.append(label(64, 120, "queue of small tasks", 13, 400))
    spots = [(150, 30), (190, 70), (230, 20), (260, 80), (300, 40), (210, 110)]
    for x, y in spots:
        body.append(bee(x, y, 2.6))
    body.append(sprite(hive_rows(), HIVE_COLORS, 356, 10, 4.4))
    body.append(label(404, 128, "done", 13))
    body.append(label(250, 160, "many workers pull tasks until the queue is empty", 13, 400))
    return svg(470, 172, body, "Swarm: many bee workers pull small tasks from a queue")


def scene_factory_line():
    s = 3
    body = [character("spec-writer", 10, 60, s), label(46, 150, "spec", 13),
            character("builder", 120, 60, s), label(156, 150, "build", 13),
            arrow(84, 96, 116, 96), arrow(194, 96, 236, 60), arrow(194, 96, 236, 140)]
    for i, kind in enumerate(["security-review", "code-review", "ux-review", "ui-review"]):
        x, y = 240 + (i % 2) * 84, 4 + (i // 2) * 96
        body.append(character(kind, x, y, s))
        body.append(label(x + 36, y + 86, kind.split("-")[0].replace("ux", "UX").replace("ui", "UI"), 13))
    body += [arrow(408, 96, 440, 96), character("app-check", 446, 60, s), label(482, 150, "try the app", 13),
             arrow(524, 96, 556, 96), character("judge", 562, 60, s), label(598, 150, "approve", 13),
             label(330, 214, "reviews run at once, then the app is started and tried; proven findings go back to the builder", 13, 400)]
    return svg(656, 226, body, "Factory line: spec, build, four reviews at once, a try of the running app, then approval")


def factory_line_cast():
    people = [("spec-writer", "spec writer"), ("builder", "builder"), ("security-review", "security"),
              ("code-review", "code"), ("ux-review", "UX"), ("ui-review", "UI"), ("app-check", "app check"),
              ("judge", "approver")]
    body = []
    for i, (kind, name) in enumerate(people):
        body += [character(kind, 12 + i * 118, 8, 4), label(60 + i * 118, 128, name, 16)]
    return svg(24 + 8 * 118, 146, body, "Factory line's cast: spec writer, builder, security, code, UX and UI "
               "reviewers, app check and approver")


def scene_scout():
    s = 3
    body = []
    for i, angle in enumerate(["official docs", "prices", "reviews"]):
        y = 4 + i * 92
        body.append(character("scout", 20, y, s))
        body.append(label(56, y + 84, angle, 13))
        body.append(arrow(100, y + 40, 226, 126 + i * 8))
    body += [character("source-check", 234, 96, s), label(270, 186, "source checker", 13),
             label(270, 208, "reopens every page", 13, 400),
             arrow(314, 134, 372, 134), character("main", 380, 96, s), label(416, 186, "answer", 13),
             label(416, 208, "with links", 13, 400)]
    return svg(480, 276, body, "Scout: scouts search the web at once, a source checker reopens every page, "
               "and you get one answer with links")


def scene_fan_out():
    s = 3
    body = []
    for i, share in enumerate(["src/api/", "src/web/", "jobs/"]):
        y = 4 + i * 92
        body += [character("reader", 20, y, s), label(56, y + 84, share, 13), arrow(100, y + 40, 216, 126 + i * 8)]
    body += [character("combiner", 224, 96, s), label(260, 186, "combiner", 13), label(260, 208, "checks the quotes", 13, 400),
             arrow(304, 134, 362, 134), character("main", 370, 96, s), label(406, 186, "answer", 13)]
    return svg(470, 276, body, "Fan-out: readers each take a share of the files at once, a combiner checks their quotes "
               "and joins them into one answer")


def scene_fan_out_merged():
    s = 3
    body = []
    for i in range(3):
        y = 4 + i * 92
        body += [character("searcher", 20, y, s), label(56, y + 84, "every file", 13), arrow(100, y + 40, 216, 126 + i * 8)]
    body += [character("checker", 224, 96, s), label(260, 186, "checker", 13), label(260, 208, "tests each find", 13, 400),
             arrow(304, 134, 362, 134), character("main", 370, 96, s), label(406, 186, "answer", 13)]
    return svg(470, 276, body, "Fan-out merged: three searchers each go through every file, a checker joins their finds "
               "and tests each one")


def scene_council():
    s = 3
    body = []
    for i, x in enumerate([20, 126, 232]):
        body += [character("advocate", x, 40, s), label(x + 36, 128, f"option {'ABC'[i]}", 13)]
    body += [two_way(94, 92, 128, 92), two_way(200, 92, 234, 92), label(162, 20, "each argues, then answers the others", 13, 400),
             arrow(312, 80, 364, 80), character("decider", 370, 40, s), label(406, 128, "decider", 13),
             label(330, 152, "picks one and writes down why", 13, 400)]
    return svg(470, 166, body, "Council: advocates argue for one option each, a decider picks one and writes down why")


def scene_chain():
    s = 3
    body = [character("main", 264, 0, s), label(300, 84, "main Claude", 15)]
    for i, team in enumerate(["database", "backend", "frontend"]):
        m = 100 + i * 200
        body += [arrow([250, 300, 350][i], 94, m, 116), character("team-lead", m - 36, 108, s),
                 label(m, 196, f"{team} lead", 15)]
        for dx in (-46, 46):
            body += [two_way(m + dx // 4, 204, m + dx, 232), character("worker", m + dx - 36, 216, s)]
    body.append(label(300, 312, "leads plan and review, workers build", 15, 400))
    return svg(600, 322, body, "Chain of command: main hands areas to a database, a backend and a frontend lead, who "
               "hand orders to their workers and review their work")


def scene_board():
    s = 3
    body = [sprite(BOARD, BOARD_COLORS, 178, 66, 6), label(226, 168, "shared clues", 13)]
    for x, y, tx, ty in [(20, 0, 172, 84), (20, 100, 172, 126), (358, 0, 280, 84), (358, 100, 280, 126)]:
        body += [character("investigator", x, y, s), two_way(x + 78 if x < 200 else x - 6, y + 48, tx, ty)]
    body += [label(56, 190, "investigators", 13), label(226, 216, "the answer rests on clues someone else confirmed", 13, 400)]
    return svg(450, 228, body, "Board: investigators post clues to one shared board, and the answer rests on confirmed clues")


def scene_watcher():
    s = 3
    body = [character("worker", 20, 20, s), label(56, 110, "any formation", 13), arrow(100, 64, 172, 64),
            character("watcher", 180, 20, s), label(216, 110, "watcher", 13), arrow(260, 64, 332, 64),
            f'<rect x="342" y="24" width="112" height="70" rx="8" fill="none" stroke="{TEXT}" stroke-width="2.5"/>',
            label(398, 48, "secrets", 13), label(398, 66, "production", 13), label(398, 84, "deletes", 13),
            f'<path d="M286 52L306 76M306 52L286 76" stroke="#d23c3c" stroke-width="5"/>',
            label(236, 138, "blocks agents, and asks you before main Claude goes there", 13, 400)]
    return svg(470, 150, body, "Watcher: a guard blocks agents from secrets, production and destructive commands")


def scene_red_blue():
    s = 3
    body = [character("red", 20, 0, s), character("red", 20, 86, s), label(56, 176, "red attacks", 13),
            character("blue", 330, 44, s), label(366, 134, "blue defends", 13),
            arrow(104, 70, 322, 70), label(212, 60, "proven holes", 13, 400),
            arrow(322, 104, 104, 104), label(212, 124, "fixed code, attacked again", 13, 400),
            label(220, 200, "ends when a full round of attacks finds nothing", 13, 400)]
    return svg(440, 212, body, "Red vs blue: attackers prove holes and a defender closes them, round after round")


def main():
    files = {"cast.svg": cast(), "solo.svg": scene_solo(), "critic-pair.svg": scene_critic_pair(), "relay.svg": scene_relay(),
             "contest.svg": scene_contest(), "hub.svg": scene_hub(), "team.svg": scene_team(),
             "swarm.svg": scene_swarm(), "factory-line.svg": scene_factory_line(),
             "factory-line-cast.svg": factory_line_cast(),
             "scout.svg": scene_scout(), "fan-out.svg": scene_fan_out(), "fan-out-merged.svg": scene_fan_out_merged(), "council.svg": scene_council(),
             "chain-of-command.svg": scene_chain(), "board.svg": scene_board(), "watcher.svg": scene_watcher(),
             "red-vs-blue.svg": scene_red_blue()}
    for name, text in files.items():
        (OUT / name).write_text(text)
        print("wrote", name)


if __name__ == "__main__":
    main()
