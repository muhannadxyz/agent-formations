# Running formations in other tools

Read this first if you are Antigravity, Cursor, Devin CLI, Factory Droid, Gemini
CLI, GitHub Copilot CLI, Grok Build, Kimi Code, Muse, OpenCode, Pi, Qwen Code or
any tool other than Claude Code, Codex and Hermes. SKILL.md and running.md use
Claude Code's words; everything in them holds here, with these changes.
`<root>` is the folder two levels above this file.

These tools don't tell the plugin which agent ran a command. So agents run
their commands **through the plugin**, which records the result.

| Where they say | Here |
|---|---|
| `/formations:run <words>` | The person's message, for example "run critic-pair: fix the rounding bug". The first word that names a formation or command counts |
| `fm` | `python3 "<root>/scripts/fm.py"`, with `<root>` written out in full |
| `fm plan`, `fm start` | Add `--tool <your name>` from the table below, every time |
| "The hook marks it working / done" | You do: `fm agent <id> working` just before you start an agent, `fm agent <id> done` when it stops |
| A check command you run yourself | `fm run main '<command>'` |
| SendMessage, TaskStop | Your tool's own way, if it has one. If not, start the agent again with what it needs to know |
| Read, Grep, Glob, Edit, Write | Your tool's own tools for that |

| You are | `--tool` | Start a sub-agent with |
|---|---|---|
| Antigravity | `antigravity` | `invoke_subagent`, `TypeName: self` |
| Cursor | `cursor` | the Task tool, general purpose |
| Devin CLI | `devin` | `run_subagent`, a general profile that can edit |
| Factory Droid | `droid` | `Task`, `subagent_type: worker` |
| Gemini CLI | `gemini` | `invoke_agent`, `agent_name: generalist` |
| GitHub Copilot CLI | `copilot` | `task`, `agent_type: general-purpose` |
| Grok Build | `grok` | `spawn_subagent`, `background: false` |
| Kimi Code | `kimi` | `Agent`, `subagent_type: coder` |
| Muse | `muse` | `subagent_spawn` |
| OpenCode | `opencode` | `task`, `subagent_type: general` (`subagent`, `agent: general` in version 2) |
| Pi | `pi` | `subagent`, `agent: worker`, `async: false`; from the `pi-subagents` package |
| Qwen Code | `qwen` | `agent`, `subagent_type: general-purpose`, `run_in_background: false`; if it isn't listed, find it with `tool_search` |
| Anything else | `other` | its own sub-agent tool |

If a name isn't there in your version, use the closest general-purpose agent
that can edit files and run commands. **No sub-agent tool at all?** Say so and
do the parts yourself, one after another, as each agent in turn: the work still
gets done, but the critic is no longer a fresh pair of eyes. In Pi, first offer
`pi install npm:pi-subagents`.

## Starting an agent

- The prompt begins with the label, role and run id as in SKILL.md, then the
  whole body of `<root>/agents/<kind>.md` (below its `---` lines), for
  **every** kind, then the task. SKILL.md's rule against pasting it for
  `critic`, `judge` and `reader` doesn't apply.
- Add these lines to every prompt, with the id and paths filled in:
  "Run every check, test and proof command like this, from the folder it belongs
  in: `python3 "<root>/scripts/fm.py" run <id> '<command>'`. It runs the
  command, shows its output and exit code, and records both. A command you run
  any other way counts as not run. Write a single quote inside the command as
  `'\''`. Nothing stops you from breaking a rule here, so keep to them: change
  only files that are yours, and never a test that existed before."
- `reader` agents, Fan-out merged's searchers, and anyone who quotes a file, open files with
  `fm run <id> 'cat <file>'`, so the plugin can confirm the quote.
- An agent with its own copy of the project: give the full path of its folder
  and add "Work only in that folder, and start every command there."
- Several agents at once: start them in one message if your tool allows it. If
  it runs them one after another, that's fine.
- **Wait for an agent's report** before you mark it done or go on. Some tools,
  such as Factory Droid, always start agents in the background and wake you when
  they finish.
- Agents run on this session's model unless your tool lets you choose.

## After each agent

- Take the event numbers for its claims from `fm events --agent <id>`. No events
  means it didn't use `fm run`: its claims stay unsupported. Run the checks
  yourself with `fm run main`, and tell the next agent again.
- Fan-out merged: the plugin can't take the lists from the replies here. Write
  each one to a temp file word for word and run `fm finds add <searcher> <file>`,
  or `fm finds settle checker <file>`.
- Look at `git status --short`. Undo a change to a file that wasn't that
  agent's, or to an existing test, and tell the person.

## What is different here

- **Scout and Watcher don't run**, nor does `--watch`: they need to see each
  call as it happens.
- **Team runs as Hub**: agents don't message each other.
- **Rules are instructions, not locks.** In Claude Code a forbidden edit is
  refused; here you find it afterwards, as above.
- **No agents panel and no status line.** Offer `fm view`, the page in the
  browser. Skip the `panel` and `statusline` commands.
