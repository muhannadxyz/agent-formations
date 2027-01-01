// What the agents panel shows for one run, computed from the run's files with the
// replay page's own functions (model.js), so the panel and the page always agree.
import { buildStory, commandKind, stateAt, trustItems, nowSentence, scenePlan, characterOf, jobOf, nameOf, toolIds, isGuess, isSwarm,
  plainFormation, siteOf, stationWord, isWatcher, STATION_ENGINES, ICONS, CARRIES } from "./model.js";

const TONES = { ok: "ok", bad: "bad", warn: "warn" };
const ENDED = { done: "Done", stopped: "Stopped", failed: "Failed" };

function text(v) { return v === undefined || v === null ? "" : String(v); }

// One JSON object per line; blank, cut-off or broken lines are skipped.
export function parseEvents(raw) {
  const out = [];
  for (const line of text(raw).split("\n")) {
    if (!line.trim()) { continue; }
    try {
      const e = JSON.parse(line);
      if (e && typeof e === "object" && !Array.isArray(e)) { out.push(e); }
    } catch (_) { /* a line still being written */ }
  }
  return out;
}

function layoutOf(live) {
  const plan = scenePlan(live).layout;
  if (plan === "swarm" || plan === "contest") { return plan; }
  // Factory line and its kin: agents by station, left to right.
  if (STATION_ENGINES[live.engine] && live.agents.some(a => Number.isInteger(a.station))) { return "line"; }
  // A Hub or Team always shows its lead, even with one or two agents.
  if (live.engine === "split") { return "hub"; }
  if (live.engine === "shared") { return "team"; }
  if (plan === "solo" || plan === "pair") { return plan; }
  return "row";
}

function queueOf(live) {
  const q = Array.isArray(live.queue) ? live.queue.filter(x => x && typeof x === "object") : [];
  return {
    done: q.filter(x => x.state === "done").length,
    total: q.length,
    next: q.filter(x => x.state === "open").slice(0, 4).map(x => text(x.task)),
  };
}

function foldersOf(live) {
  const out = {};
  const parts = live.parts && typeof live.parts === "object" ? live.parts : {};
  for (const id of Object.keys(parts)) {
    const files = parts[id] && Array.isArray(parts[id].files) ? parts[id].files : [];
    if (files.length) { out[id] = text(files[0]); }
  }
  return out;
}

function wiresOf(live, layout, st, agents, folders) {
  const working = id => st.agents[id] === "working";
  if (layout === "hub") {
    return agents.map(a => ({ from: "lead", to: a.id, label: folders[a.id] || "", isLive: working(a.id), both: true }));
  }
  if (layout === "swarm") {
    return agents.map(a => ({ from: a.id, to: "hive", label: "", isLive: working(a.id) }));
  }
  if (layout === "contest") {
    const judges = agents.filter(a => a.kind === "judge");
    const judging = judges.some(j => working(j.id));
    return agents.filter(a => a.kind !== "judge").flatMap(a =>
      judges.map(j => ({ from: a.id, to: j.id, label: "", isLive: judging && st.agents[a.id] === "done" })));
  }
  if (layout === "team") {
    // Each teammate reports to the lead (the main session), and neighbours message each other.
    const toLead = agents.map(a => ({ from: "lead", to: a.id, label: "", isLive: working(a.id), both: true }));
    const peers = agents.slice(1).map((a, k) => ({ from: agents[k].id, to: a.id, label: "",
      isLive: working(a.id) && working(agents[k].id), both: true }));
    return [...toLead, ...peers];
  }
  const byRole = role => agents.filter(a => a.role === role);
  const out = [];
  (Array.isArray(live.wiring) ? live.wiring : []).forEach((w, idx) => {
    for (const from of byRole(w.from)) {
      for (const to of byRole(w.to)) {
        if (from.id === to.id) { continue; }
        out.push({ from: from.id, to: to.id, label: CARRIES[w.carries] || text(w.carries),
          isLive: st.lit.indexOf(idx) >= 0 });
      }
    }
  });
  return out;
}

function pillOf(live, layout, st, agents, queue) {
  if (live.state !== "active") { return ENDED[live.state] || "Done"; }
  if (layout === "swarm") { return queue.done + " of " + queue.total + " done"; }
  if (layout === "contest") {
    return agents.some(a => a.kind === "judge" && st.agents[a.id] === "working") ? "Judging" : "Building entries";
  }
  if (layout === "hub") {
    return agents.filter(a => st.agents[a.id] === "working").length + " of " + agents.length + " working";
  }
  const cap = live.round_cap || (live.limits && live.limits.rounds) || 1;
  if (live.engine === "loop" || live.engine === "duel" || live.engine === "tree") { return "Round " + st.round + " of " + cap; }
  return "Working";
}

function lastTeamNote(live, events) {
  for (let k = events.length - 1; k >= 0; k--) {
    const e = events[k], d = e.data || {};
    if (e.kind === "team" && d.task_subject) {
      const who = d.teammate_name || e.agent;
      return (who ? nameOf(live, who) + ": " : "") + text(d.task_subject);
    }
  }
  return "";
}

const STEP_MAX = 6, FILES_MAX = 8;
const EDITS = { Edit: "Changed", MultiEdit: "Changed", NotebookEdit: "Changed", Write: "Wrote" };
const READS = { Read: "Read", Grep: "Searched", Glob: "Searched" };

// The run's task in a line or two: the words before the acceptance criteria.
function taskSummary(live) {
  const t = text(live.task).split(/\n\s*\n|\n\s*acceptance criteria/i)[0].replace(/\s+/g, " ").trim();
  return t.length > 220 ? t.slice(0, 219) + "…" : t;
}

// A command as a person would read it: first line, without a leading `cd <dir> &&`.
function shortCommand(cmd) {
  const line = text(cmd).split("\n")[0].replace(/^\s*cd\s+("[^"]*"|'[^']*'|\S+)\s*&&\s*/, "").trim();
  return line.length > 70 ? line.slice(0, 69) + "…" : line;
}

function stepOf(e) {
  const d = e.data || {};
  if (e.kind === "team") {
    const step = d.event === "TaskCompleted" ? "Finished the shared task: " + text(d.task_subject)
      : d.event === "TeammateIdle" ? "Went idle, waiting for a task" : "";
    return step ? { text: step, ts: typeof e.ts === "number" ? e.ts : 0 } : null;
  }
  const failed = d.failed === true || (typeof d.exit_code === "number" && d.exit_code !== 0);
  let words = "";
  if (EDITS[d.tool_name] && d.file_path) words = EDITS[d.tool_name] + " " + text(d.file_path);
  else if (READS[d.tool_name]) words = READS[d.tool_name] + (d.file_path ? " " + text(d.file_path) : " the code");
  else if (d.tool_name === "Bash") {
    const kind = commandKind(d.command);
    words = kind === "app" ? "Started the app and tried it" : kind ? "Ran the " + kind : "Ran: " + shortCommand(d.command);
  } else if (d.tool_name === "WebSearch") words = "Searched the web" + (d.query ? ": " + shortCommand(d.query) : "");
  else if (d.tool_name === "WebFetch" && d.url) words = (d.opened === true ? "Opened " : "Could not open ") + siteOf(d.url);
  else if (d.tool_name && d.tool_name !== "Agent") words = "Used " + text(d.tool_name);
  if (!words) return null;
  const step = { text: words, ts: typeof e.ts === "number" ? e.ts : 0 };
  if (failed) step.failed = true;
  return step;
}

function taskOf(live, a, layout, summary) {
  const role = text(a.role), kind = text(a.kind);
  const part = live.parts && typeof live.parts === "object" ? live.parts[a.id] : null;
  if (part && typeof part === "object") {
    const files = Array.isArray(part.files) ? part.files.map(text).filter(Boolean) : [];
    return text(part.task) + (files.length ? ` (in ${files.join(", ")})` : "");
  }
  if (isSwarm(live)) {
    const q = (Array.isArray(live.queue) ? live.queue : []).find(j => j && j.worker === a.id && j.state === "taken");
    const done = (Array.isArray(live.queue) ? live.queue : []).filter(j => j && j.worker === a.id && j.state === "done").length;
    return (q ? `Job: ${text(q.task)}` : "Taking jobs from the queue") + (done ? ` · ${done} done` : "");
  }
  const council = live.options && typeof live.options === "object" ? live.options[a.id] : "";
  if (council) return "Argue for: " + text(council);
  if (role === "watcher") return "Keep the agents from secrets, production and destructive commands, then check the work";
  if (role === "combiner") return "Check the readers' quotes and join them into one answer: " + summary;
  if (role === "decider") return "Weigh the arguments and pick an option: " + summary;
  if (live.engine === "board") return "Look for clues and share them on the board: " + summary;
  if (role === "searcher") return "Go through every file alone and report each find: " + summary;
  if (role === "checker") return "Join the finds and test each one: " + summary;
  if (live.engine === "duel") return (kind === "critic" ? "Try to break this and prove each hole: " : "Close the holes red proves: ") + summary;
  if (role === "app-check") return "Start the app and try it as a person would: " + summary;
  if (kind === "critic" || role === "critic") return "Check the change and try to break it: " + summary;
  if (kind === "judge" || role === "judge") return "Compare the entries and pick one";
  if (role === "entrant" || /^entrant/.test(text(a.id))) return "Make an entry for: " + summary;
  if (role === "source-check") return "Open the scouts' pages and check they say it: " + summary;
  if (live.engine === "gather" && kind === "reader") return "Search one angle of: " + summary;
  if (kind === "reader") return "Read and report on: " + summary;
  return summary;
}

function detailsOf(live, events, agents, layout) {
  const summary = taskSummary(live);
  const out = {};
  for (const a of agents) {
    const id = text(a.id);
    const steps = [], files = [];
    for (const e of events) {
      if (!e) continue;
      const named = e.kind === "team" && agents.some(x => text(x.id) === text((e.data || {}).teammate_name));
      const own = named ? text(e.data.teammate_name) === id : e.agent === id;
      if (!own || (e.kind !== "tool" && e.kind !== "team")) continue;
      const step = stepOf(e);
      if (step) steps.push(step);
      const d = e.data || {};
      if (EDITS[d.tool_name] && d.file_path && !files.includes(text(d.file_path))) files.push(text(d.file_path));
    }
    out[id] = { task: taskOf(live, a, layout, summary), steps: steps.slice(-STEP_MAX), files: files.slice(0, FILES_MAX) };
  }
  return out;
}

// A working agent's own job when no step says more: its part of a hub, or the queue job it took.
function ownJob(live, a) {
  const part = live.parts && typeof live.parts === "object" ? live.parts[a.id] : null;
  if (part && typeof part === "object" && part.task) return text(part.task);
  const q = (Array.isArray(live.queue) ? live.queue : []).find(j => j && j.worker === a.id && j.state === "taken");
  return q && q.task ? text(q.task) : "";
}

// What a working agent is doing: its latest step, else its own job, else its kind's usual job.
function doingOf(live, a, said) {
  const usual = jobOf(live, a);
  return (said && said !== usual ? said : "") || ownJob(live, a) || usual;
}

// Every string in the view without control characters, which no surface may draw.
function clean(v) {
  if (typeof v === "string") return v.replace(/[\u0000-\u001f\u007f-\u009f]/g, " ");
  if (Array.isArray(v)) return v.map(clean);
  if (v && typeof v === "object") { const o = {}; for (const k of Object.keys(v)) o[k] = clean(v[k]); return o; }
  return v;
}

export function buildView(live, events) {
  return clean(viewOf(live, events));
}

function viewOf(live, events) {
  live = live && typeof live === "object" ? live : {};
  // Only agents with an id and wires with both ends: a hand-edited or cut-off run.json still draws.
  live = { ...live,
    agents: (Array.isArray(live.agents) ? live.agents : []).filter(a => a && typeof a === "object" && typeof a.id === "string" && a.id),
    wiring: (Array.isArray(live.wiring) ? live.wiring : []).filter(w => w && typeof w === "object" && typeof w.from === "string" && typeof w.to === "string") };
  events = Array.isArray(events) ? events : [];
  const agents = live.agents;
  const crew = agents.filter(a => !isWatcher(a));  // the watcher stands beside them, outside the lines of work
  const pos = events.length - 1;
  const st = stateAt(events, live, pos, true);
  const story = buildStory(events, live);
  const layout = layoutOf(live);
  const queue = queueOf(live);
  const folders = foldersOf(live);
  const isLive = live.state === "active";
  const pill = pillOf(live, layout, st, crew, queue);
  const now = nowSentence(st, story, pos, live);
  const rows = agents.map(a => {
    const state = ICONS[st.agents[a.id]] ? st.agents[a.id] : "waiting";
    const character = characterOf(live, a);
    const row = { id: text(a.id), name: nameOf(live, a.id), role: text(a.role), character, state,
      doing: state === "working" ? doingOf(live, a, st.doing[a.id]) : state, model: text(a.model),
      fullId: text(live.id) + "/" + a.id, toolId: text((toolIds(live, a.id).pop() || {}).id) };
    if (isGuess(live, a.id)) { row.isGuess = true; }
    if (a.effort) { row.effort = text(a.effort); }
    if (Number.isInteger(a.station) && a.station > 0) { row.station = a.station; row.kind = text(a.kind); row.word = stationWord(live, a.role, a.station, true) || ""; }
    if (character === "entrant") { row.letter = ((/-([a-z0-9])[a-z0-9]*$/i.exec(text(a.id)) || ["", "?"])[1]).toUpperCase(); }
    return row;
  });
  const doneShare = agents.length ? agents.filter(a => st.agents[a.id] === "done").length / agents.length : 0;
  const formation = plainFormation(live.formation) + (live.custom ? " (custom)" : "");
  return {
    runId: text(live.id),
    formation,
    layout,
    back: live.engine === "duel" ? "next round" : live.engine === "tree" ? "review" : "",
    pill,
    isLive,
    startedTs: typeof live.started_ts === "number" ? live.started_ts : 0,
    now,
    agents: rows,
    details: detailsOf(live, events, agents, layout),
    wires: wiresOf(live, layout, st, crew, folders),
    chips: trustItems(st, live).map(c => {
      const chip = { text: text(c.text), tone: TONES[c.status] || "plain" };
      if (c.sub) { chip.sub = text(c.sub); }
      if (c.more) { chip.more = text(c.more); }
      return chip;
    }),
    band: { text: formation + " · " + pill + " · " + now,
      progress: !isLive ? 1 : layout === "swarm" && queue.total ? queue.done / queue.total : doneShare },
    folders,
    queue,
    lastTeamNote: layout === "team" ? lastTeamNote(live, events) : "",
    round: { now: st.round, cap: live.round_cap || (live.limits && live.limits.rounds) || 1 },
    isSwarm: isSwarm(live),
  };
}
