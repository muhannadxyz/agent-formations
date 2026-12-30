# Running formations in Hermes

Read this first if you are Hermes Agent. SKILL.md and running.md use Claude
Code's words; everything in them holds here, with these changes. `<root>` is
the folder two levels above the `skill_dir` that `skill_view` gave you. Open
the other files with
`skill_view(name="agent-formations:run", file_path="running.md")`.

| Where they say | In Hermes |
|---|---|
| `/formations:run <words>` | The person's message, for example "run critic-pair: fix the rounding bug". The first word that names a formation or command counts |
| `fm` | `python3 "<root>/scripts/fm.py"`, with `<root>` written out in full |
| Agent call, "start a sub-agent" | `delegate_task` with one entry in `tasks` |
| "one message with several Agent calls" | One `delegate_task` with one entry per agent |
| Wait for an agent, its reply | The result of `delegate_task` |
| SendMessage | Not available: start the agent again with what it needs to know |
| Bash | `terminal` |
| Edit or Write tool | `patch` or `write_file` |
| Read, Grep, Glob | `read_file`, `search_files` |
| WebSearch, WebFetch | `web_search`, `web_extract` |
| `subagent_type: formations:<kind>` | Hermes has no plugin agents: see "Starting an agent" |

## Starting an agent

- **`goal` begins with the agent id and a colon**: `builder: fix the rounding
  bug`, `entrant-a: ...`, `helper-2: ...`. The plugin records an agent's work
  under that name, so a wrong name means no proof. For a second start of the
  same agent add the round: `builder-r2: ...`.
- `context` holds the label, role and run id as in SKILL.md, then the whole
  body of `<root>/agents/<kind>.md` (below its `---` lines), for **every**
  kind, then the task. The plugin enforces each kind's limits whatever the
  agent is called, so SKILL.md's rule against doing this for `critic`, `judge`
  and `reader` doesn't apply.
- Add these lines to every `context`:
  "You run in Hermes. Run commands with `terminal`, in the foreground, and
  change files only with `write_file` or `patch`, always with full paths that
  start with `/`. `execute_code` and `browser_exec` are off."
- An agent with its own copy of the project: give the full path of its folder
  and add "Pass it as `workdir` in every `terminal` call and change files only
  inside it."
- Agents run on the model set in Hermes; it can't be chosen per agent.
- Hermes starts at most `delegation.max_concurrent_children` agents in one call
  (10 unless the person changed it). Start a larger group in parts.

## What is different here

- **Team runs as Hub**: agents don't message each other.
- **No agents panel and no status line.** Offer `fm view`, the page in the
  browser. Skip the `panel` and `statusline` commands.
- **One-shot runs** (`hermes chat -q`) may start only 2 agents in total unless
  `delegation.oneshot_max_children` is raised. Ask the person to use a normal
  chat instead.
- **Nothing recorded?** After the first agent stops, look at
  `fm events --agent <id>`. If it lists no commands, the plugin is off: stop
  the run and ask the person to run `hermes plugins enable agent-formations`
  and restart Hermes. Never carry on without it; nothing would be checked.
