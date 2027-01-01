# Making a custom formation

`/formations:run new "<words>"` turns a plain description into
a formation file. `fm` means `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fm.py"`.

## Steps

1. Pick the closest built-in as a starting point and read it from
   `<plugin root>/formations/<name>.toml`: `solo` (engine `one`),
   `critic-pair` (engine `loop`), `contest` (engine `copies-judge`), `hub`
   (engine `split`), `swarm` (engine `split` with `queue = true`), `team`
   (engine `shared`, `needs = "agent-teams"`), `relay` (engine `steps`) or
   `factory-line` (engine `line`), `scout` (engine `gather`), `fan-out` (engine
   `fan`), `fan-out-merged` (engine `sweep`), `council` (engine `debate`), `chain-of-command` (engine `tree`),
   `board` (engine `board`), `red-vs-blue` (engine `duel`) or `watcher`
   (engine `one` with `watch = true`).
2. Draft the TOML from the person's words only. Choose a name: lower case
   letters, digits and dashes, no `:` (for example `two-critics`).
3. Write the draft to a temp file **outside** the project and run
   `fm validate <temp file>`. Fix every problem it lists (each says
   `Fix: ...`) and validate again until it prints `ok`.
4. Show the person the whole file and a short plain summary: the agents and
   their jobs, who hands what to whom, the limits, and what counts as done.
   Also show `fm plan <name>` once it is saved, or the limits if not.
5. **Save only after the person approves.** Then copy it to
   `.formations/formations/<name>.toml` in the project and run
   `fm validate <name>`. A file with the name of a built-in replaces that
   built-in for this project; say so if that happens.
6. Tell the person they can start it with
   `/formations:run <name> <task>`, and that its run records are
   marked "custom".

If the person wants to share it with their team, they can commit the file
somewhere outside `.formations/` (which git ignores) and copy it in.

## File shape

```toml
name = "two-critics"
engine = "loop"          # one | split | steps | loop | copies-judge | shared | line | gather | fan | debate | tree | board | duel | sweep
summary = "A builder makes the change; two critics check it, one for security."
done = "all checks pass and no critic reports a proven problem"
avoid_when = "small, low-risk changes (use solo)"
shrink = ["fewer-rounds", "solo"]   # steps past the round cap: fewer-rounds, drop-entry, fewer-workers, solo
cost_x_solo = [2.0, 4.0]   # rough relative cost, shown in the plan

[limits]                 # required: agents and rounds, positive whole numbers
agents = 3               # in total over the run, at most 50
rounds = 3               # at most 10
# parallel = 3           # optional: working at the same time, at most 16; default is agents, up to 8

[[roles]]
name = "builder"
kind = "builder"         # builder | critic | judge | reader | worker
model = "inherit"        # usually inherit, opus, sonnet, haiku or fable
effort = "medium"        # optional: low, medium, high, xhigh or max; leave out for Claude Code's default
tools = ["Read", "Grep", "Glob", "Edit", "Write", "Bash"]

[[roles]]
name = "critic"
kind = "critic"
model = "opus"
copies = 2               # optional; copies are numbered critic-1, critic-2
tools = ["Read", "Grep", "Glob", "Bash"]

[[wiring]]
from = "builder"
to = "critic"
carries = "change"
```

## Rules the validator enforces

- It must have `[limits]` with agents and rounds, so a run can't grow
  without end. An older file's extra limit key is ignored with a one-line
  notice; usage is shown by Claude Code's `/usage` and `/cost`, not here. The total of `copies` can't be more than `limits.agents`.
- No role gets more tools than its kind allows: builder and worker may use
  Read, Grep, Glob, Edit, Write, Bash; critic and judge Read, Grep, Glob,
  Bash; reader Read, Grep, Glob, WebFetch, WebSearch.
- A role that reads web pages (WebFetch, WebSearch) can't also edit files or
  run commands.
- During a run, a hook holds each sub-agent to its role's `tools` list: a
  role that lists only Read and Grep can't edit, run commands or use any
  other listed tool, even though its kind could. Tools that change files
  (NotebookEdit, MultiEdit, MCP tools that write) need Edit or Write; other
  MCP tools and PowerShell count as running commands and need Bash.
- Wiring may only name roles in the file.
- Names (of the formation and its roles) use lower case letters, digits and
  single dashes, never `:`. `copies` is 1 or more; `copy_names` is
  `numbers` or `letters` (letters cover at most 26 copies).
- `shrink` lists only `fewer-rounds`, `drop-entry`, `fewer-workers` and
  `solo`; `cost_x_solo` is two numbers.
- `queue = true` needs `engine = "split"`; `needs` may only be
  `"agent-teams"`. `tasks_per_worker` (1 to 50) needs `queue = true`: a
  worker stops after that many tasks and a fresh one takes over.
- Engine `line` (like `factory-line`): every role has a `station` (1, 2,
  3 ... with no gap); roles at the same station run at once, so a station
  can't have more agents than `limits.parallel`. It needs a role of kind
  `builder`. A role may have `focus = "..."` (what a reviewer looks for) and
  `only_if`: `"screen-files"`, or `"runnable-app"` for a role that starts the
  app with `apprun.py` (the run can't finish as done until it passes or is
  skipped with a reason). `always_ask` lists changes the approver always
  hands to the person: `migrations`, `ci`, `deploy`, `new-dependency`.
  These keys only work with engine `line`, except `station`.
- Engine `gather` (like `scout`): web research. Every role is a `reader` with
  WebFetch and a `station`. The run gets no branch, and a claim counts only
  with a `source` page that agent opened.
- The other engines with a `station` for every role: `fan` (like `fan-out`)
  and `debate` (like `council`) use only `reader` roles with Read and no web
  tools; `board` only `critic` roles (with a single agent, like `check-up`, its own proof is enough); `sweep` (like `fan-out-merged`) `critic` searchers at station 1 and a `critic` checker after them; `tree` (like `chain-of-command`) `critic`
  leads and `worker` roles; `duel` (like `red-vs-blue`) `critic` attackers and a
  `builder`. `fan`, `sweep`, `debate` and `board` runs get no branch.
- `watch = true` turns the guard on and needs one `reader` role called
  `watcher`, without a station. It doesn't work with `gather`, `fan` or
  `debate`, which change no files and run no commands. To add it for one run
  only, use `--watch` instead of a new file.
- `limits.agents` is at most 50 and `limits.parallel` at most 16, and
  `parallel` can't be more than `agents`. A formation with more than 8
  agents asks the person before it starts.

The same stop protocol, hand-off notes and locked tests apply to custom
formations as to the built-in ones. Never weaken a rule to make a draft pass;
if the person's description needs something the rules forbid, tell them which
rule and why.
