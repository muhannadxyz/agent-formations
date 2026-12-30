# Running formations in Codex

Read this first if you are Codex. SKILL.md and running.md use Claude Code's
words; everything in them holds here, with these changes. Write
`<root>` for the folder two levels above this file.

| Where they say | In Codex |
|---|---|
| `/formations:run <words>` | The person's message, for example "run critic-pair: fix the rounding bug". The first word that names a formation or command counts |
| `fm` | `python3 "<root>/scripts/fm.py"`, with `<root>` written out in full |
| Agent call, "start a sub-agent" | `spawn_agent` with a `task_name` and `fork_turns: "none"` |
| "one message with several Agent calls" | One `spawn_agent` after another, without waiting in between |
| Wait for an agent, its reply | `wait_agent`, then read its final message |
| SendMessage, TaskStop | `send_message`, `interrupt_agent` |
| Edit or Write tool | `apply_patch` |
| Read, Grep, Glob | Plain commands: `sed -n '1,200p' file`, `cat file`, `rg text`, `rg --files` |
| `subagent_type: formations:<kind>` | Codex has no plugin agents: see "Starting an agent" |

## Starting an agent

- **`task_name` is the agent id with `_` for `-`**: `builder`, `entrant_a`,
  `helper_2`. The plugin records an agent's work under that name, so a wrong
  name means no proof. For a second start of the same agent add the round:
  `builder_r2`. Always start a new agent; don't wake a finished one.
- `message` begins with the label, role and run id as in SKILL.md, then the
  whole body of `<root>/agents/<kind>.md` (below its `---` lines), for
  **every** kind, then the task. The plugin enforces each kind's limits
  whatever the agent is called, so SKILL.md's rule against doing this for
  `critic`, `judge` and `reader` doesn't apply.
- Add these lines to every message:
  "You run in Codex. Change files only with apply_patch, never through the
  shell. Open files with plain commands such as `sed -n '1,200p' file`, one
  per command, with no redirects or variables. The plugin adds a line
  `[formations ... exit N]` after each command's output: N is its exit code."
- An agent with its own copy of the project: give the full path of its folder
  and add "Pass it as `workdir` in every command, and write it in front of
  every file name in apply_patch."
- Agents run on this session's model. Pass `model` only when `fm start`
  printed one other than `inherit`.
- If Codex refuses to start another agent because too many are open, wait for
  one to finish, then start the next.

## Git and the sandbox

Codex keeps `.git` read-only for normal commands. Commands that change it need
`sandbox_permissions: "require_escalated"` with a short `justification`: `fm`
`start`, `switch`, `worktrees`, `copy`, `approve` and `rework`, and your own
`git add`, `git commit` and `git merge`. For `fm`, also pass
`prefix_rule: ["python3", "<root>/scripts/fm.py"]` so the person is asked once.
Run these commands on their own, never joined to others.

## What is different here

- **Scout doesn't run**: Codex doesn't tell plugins which pages agents open.
- **Team runs as Hub**: agents don't message each other.
- **No agents panel and no status line.** Offer `fm view`, the page in the
  browser. Skip the `panel` and `statusline` commands.
- **Watcher:** a held-back call of your own is refused instead of asked about.
  Ask the person, then use `fm watch allow` or let them run it.
- **Nothing recorded?** After the first agent stops, look at
  `fm events --agent <id>`. If it lists no commands, the plugin's hooks are off:
  stop the run and ask the person to type `/hooks`, trust Agent Formations'
  hooks and start again. Never carry on without them; nothing would be checked.
