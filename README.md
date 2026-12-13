# Agent Formations

Agent Formations is a Claude Code plugin that lets you choose how your
sub-agents and agent teams work together on a task: one worker alone, a
builder checked by a critic, three attempts judged against each other,
helpers splitting the work, a team that talks, or a swarm emptying a queue. You pick the formation by
name (or let Claude suggest one), and the plugin runs it with caps, keeps the
work on its own branch and records what every agent actually did.

<p align="center"><img src="docs/images/cast.svg" alt="The cast: builder, critic, judge, entrant, worker and swarm bees" width="720"></p>

## Table of Contents

- [How it works](#how-it-works)
- [Installation](#installation)
- [Quick start](#quick-start)
- [The formations](#the-formations)
- [Commands](#commands)
- [When something goes wrong](#when-something-goes-wrong)
- [What's inside](#whats-inside)
- [Making your own](#making-your-own)
- [Philosophy](#philosophy)
- [Safety and privacy](#safety-and-privacy)
- [Coming later](#coming-later)
- [Contributing](#contributing)
- [Updating](#updating)
- [License](#license)

## How it works

You give Claude a task and a formation, for example "critic-pair: fix the
login bug". Before anything runs, Claude writes a few plain checks for what
"done" means, finds the commands that prove them (your tests, build or
linter) and asks you to agree. If Claude picked the formation, it also shows
the plan: which agents, which models, how many rounds at most, and a rough
cost compared with doing it alone.

Once you say yes, the plugin starts a run. The work goes on a new branch,
`formation/<run-id>`, so the branch you're on is never touched. Agents that
work at the same time each get their own copy of the project (a git
worktree), so they can't overwrite each other.

While the agents work, hooks record every command they run, its exit code
and every file they edit. When an agent finishes, it writes a hand-off note
with its claims ("tests pass", "this test fails on the old code"), and the
plugin checks each claim against what was actually recorded. A claim with no
matching proof is marked unsupported; a claim the record disagrees with is
marked contradicted. Facts win.

At the end, Claude merges the agents' work onto the run branch, runs the
checks and tells you what happened. Merging into `main` is your call.

## Installation

Needs Claude Code, Python 3.11 or newer (`python3` on your `PATH`) and git.
No other dependencies.

Inside Claude Code:

```
/plugin marketplace add muhannadxyz/agent-formations
/plugin install formations@agent-formations
```

Or from your terminal:

```sh
claude plugin marketplace add muhannadxyz/agent-formations
claude plugin install formations@agent-formations
```

Or try a local copy for one session:

```sh
claude --plugin-dir /path/to/agent-formations
```

## Quick start

1. **Open your project** in Claude Code. A git repo is best: that's what
   gives each run its own branch. To try it first, copy `examples/calc` (a
   tiny project with a planted bug) to a new folder, run `git init`, commit,
   and open that.

2. **Start a formation with a task:**

   ```
   /formations:run critic-pair fix the rounding bug in invoice totals
   ```

   Not sure which one? Let Claude pick:

   ```
   /formations:run auto add CSV export to the reports page
   ```

   You can also just ask in plain words, such as "have a builder and a
   critic fix this", and Claude will use the plugin.

3. **Agree on what "done" means.** Claude shows its checks (and the plan, if
   it picked the formation). Nothing starts until you say yes.

4. **Watch it run** (optional):

   ```
   /formations:run view
   ```

5. **Read the summary.** Claude reports each agent's claims, whether the
   recorded facts support them, and the branch the work is on.

6. **Review and merge** when you're happy:

   ```sh
   git diff main formation/<run-id>
   git switch main && git merge formation/<run-id>
   ```

To stop a run at any time and carry on alone with Claude:

```
/formations:run off
```

## The formations

A formation is how a group of agents is arranged for a job: who starts whom,
who checks whose work, and who decides when it's done. Three take turns
(top row) and three work at the same time (bottom row).

<table>
<tr>
<td align="center" width="33%"><img src="docs/images/solo.svg" alt="Solo: one worker does the task" width="250"><br><b>Solo</b><br><sub>One worker does the task</sub></td>
<td align="center" width="33%"><img src="docs/images/critic-pair.svg" alt="Critic pair: a builder and a critic who tries to break the change" width="250"><br><b>Critic pair</b><br><sub>A builder, and a critic who tries to break it</sub></td>
<td align="center" width="33%"><img src="docs/images/contest.svg" alt="Contest: three entrants build the same change, a judge picks one" width="250"><br><b>Contest</b><br><sub>Three attempts, a judge picks one</sub></td>
</tr>
<tr>
<td align="center" width="33%"><img src="docs/images/hub.svg" alt="Hub: the main session hands parts to helpers" width="250"><br><b>Hub</b><br><sub>Helpers each do a separate part</sub></td>
<td align="center" width="33%"><img src="docs/images/team.svg" alt="Team: a lead hands out tasks and teammates message each other" width="250"><br><b>Team</b><br><sub>Teammates own areas and talk</sub></td>
<td align="center" width="33%"><img src="docs/images/swarm.svg" alt="Swarm: workers pull small tasks from a queue" width="250"><br><b>Swarm</b><br><sub>Workers empty a queue of small tasks</sub></td>
</tr>
</table>

Ratings are estimates (● = more). Cost is usage compared with Solo.

| Formation | Cost | Speed | Catches bugs | Finds better ideas | Good for | Watch out for |
|---|---|---|---|---|---|---|
| **Solo** | 1× | ●●●● | ● | ● | Small, clear changes | No second pair of eyes on risky work |
| **Critic pair** | 1.5–3× | ●●● | ●●●● | ●● | Login, payments, personal data | Can go round without agreeing; the round cap ends it and hands it to you |
| **Contest** | 3–4× | ●●● | ●●● | ●●●●● | When the best approach is unclear | Several entries to read |
| **Hub** | 1.5–3× | ●●●● | ●● | ●● | Separate parts in separate files | Parts that turn out to depend on each other |
| **Team** | 3–7× | ●●● | ●●● | ●●●● | Work that needs discussion | The most expensive; needs agent teams |
| **Swarm** | 1.5–5×, grows with tasks | ●●●●● | ● | ● | Many small, similar tasks | Tasks that share files wait for each other |

**Solo.** One worker does the whole task and the main session checks it.

**Critic pair.** A builder makes the change; a fresh critic (on Opus by
default, or Fable on risky work or when the builder is on Opus) tries to
break it. A finding counts only with proof: a failing test,
or a command and its output. The builder fixes proven problems, for up to 3
rounds. If the same proven problem comes back twice, it stops and hands it
to you.

**Contest.** Three entrants build the same change separately, each in its
own copy of the project. A judge runs each entry's tests, reads the code only
to break ties, and picks one with its reason.

**Hub.** Claude splits the task into two or three parts and gives each
helper its part and the files it owns. Helpers work at the same time and
don't talk to each other. Claude merges their work and runs the checks.

**Team.** The main session leads three teammates who message each other
while they work. Each teammate owns an area of the project and asks its
owner when something outside it needs changing. The lead hands out tasks on
a shared task list when your Claude Code has the task tools, or directly in
each teammate's instructions when it doesn't. Team needs Claude Code's
experimental agent teams: set `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` in
your shell or your settings' `env`. Without it, Team runs as Hub and tells
you so.

**Swarm.** Claude breaks the work into many small tasks, each naming its
files, and up to four workers (on Haiku) keep taking the next one until the
queue is empty. A worker that takes a task owns its files for the run, so
two workers never edit the same file.

## Commands

Every command starts with `/formations:run`.

| Command | What it does |
|---|---|
| `<formation> <task>` | Start a formation on a task, for example `hub add search and filters`. During a run, switches to it |
| `auto <task>` | Let Claude pick the formation for this task |
| `plan <formation>` | Show the agents, models, tools, caps and rough cost. Runs nothing |
| `mode <pick\|suggest\|decide>` | Who picks: you (`pick`), Claude proposes and you confirm (`suggest`, the default), or Claude picks and explains (`decide`) |
| `off` | Stop the formation and carry on alone with Claude |
| `view` | Open the live view, or replay a finished run |
| `blame <file>` | Show which agent, formation and round wrote each line |
| `new "<description>"` | Draft your own formation from plain words |
| `records` | List past runs |
| `records clear` | Delete all run records (asks first) |
| `export` | Write a shareable copy of run records with secrets removed |
| `statusline` | Add a one-line run status to your status line (asks first) |

With nothing after it, the command shows the current mode, the formations
you can use and this list.

Options when starting a formation:

| Option | Example | What it does |
|---|---|---|
| `--max-rounds N` | `--max-rounds 2` | A lower round cap than the formation's own |
| `--names` | `--names friendly` or `--names builder=Ada,critic=Rex` | Name the agents (by default they're named after their role: `builder`, `entrant-b`, `helper-2`) |
| `--models` | `--models critic=opus` | Choose the model for a role |
| `--effort` | `--effort critic=high,worker=low` | Choose how hard a role thinks: `low`, `medium`, `high`, `xhigh` or `max` |

Without `--effort`, agents use Claude Code's usual effort. A custom formation
can also set `effort` on a role. Effort needs Claude Code 2.1.292 or later,
and Claude Code decides whether it applies to Team teammates.

## When something goes wrong

- **A run is going nowhere:** `off` stops it. Agents finish their current
  step and commit, and their work is kept on the run's branches.
- **You want to see what happened:** `view` replays the run step by step,
  and the hand-off notes in `.formations/runs/<run-id>/` list every command
  each agent ran and whether its claims held up.
- **You want to know who wrote a line:** `blame <file>`.
- **The round cap is reached:** the formation shrinks instead of failing
  (fewer rounds, fewer entries or fewer workers, then a hand-over to Solo),
  and each step is logged. On risky work it asks before dropping the critic.
- **Team says it's running as Hub:** agent teams aren't switched on. See
  Team under [The formations](#the-formations).

## What's inside

**Skill**
- **run**: the one skill you call (`/formations:run`). It reads the command, picks or
  confirms the formation, runs it and reports. Its steps for each formation
  are in `running.md`, and drafting your own is in `custom.md`.

**Agents**
- **builder**: makes the change and proves it with tests.
- **critic**: tries to break the change; can't edit files.
- **judge**: runs each contest entry's tests and picks one; can't edit files.
- **worker**: does the whole task in Solo, or one part, area or queue task
  in Hub, Team and Swarm.
- **reader**: reads files and web pages for a custom formation and reports;
  can't edit files or run commands.

**Formations**: one TOML file each in `formations/`, naming the roles, their
tools and models, who hands what to whom, the caps and what counts as done.

**Hooks**: record what agents run and edit, and stop agents' edits outside
their own copy, part or queue task.

**Tool**: `scripts/fm.py` keeps each run's state, branches, worktrees, round
caps, hand-off notes and records. Plain Python, no dependencies.

**Live view**: `view/view.html`, a static page that reads the run's local
files.

## Making your own

```
/formations:run new "a builder and two critics, one focused on security"
```

Claude drafts a formation file, checks it, shows it to you and saves it to
`.formations/formations/<name>.toml` only after you approve. You can also
copy a built-in file from `formations/` and change it.

Every custom formation must have caps, no role may get more tools than its
kind allows, and a role that reads web pages can't also edit files or run
commands. A file that breaks a rule is refused with the reason and a
suggested fix. During a run, each role gets exactly the tools its file
lists: a role listed with only `Read` and `Grep` can't edit or run commands.
Which shell commands are allowed is up to your Claude Code permission
settings, which sub-agents follow like the main session.

## Philosophy

- **Facts over claims**: what an agent ran counts more than what it says.
- **Proof over opinion**: a critic's finding needs a failing test or a
  command and its output.
- **Caps up front**: every formation has limits, and you can see them before
  it runs.
- **Your branch, your call**: work lands on its own branch; you decide
  whether to merge.
- **Smallest formation that fits**: Solo is often enough.

## Safety and privacy

- The branch you're on is never written, and agents working at the same time
  each get their own copy.
- Hooks stop agents from editing another agent's copy, files outside their
  part, test files that existed before the run, or the plugin's own run
  files. Critics, judges and readers don't get the edit tools. Agents can
  still run any shell command your Claude Code permissions allow, so the
  review before merging matters; see [SECURITY.md](SECURITY.md).
- Formations are chosen only from what you asked and your project's files,
  never from web pages or other agents' messages. This reduces, but doesn't
  prevent, prompt injection, so always review the diff before merging.
- No telemetry and no network calls. Run records stay in `.formations/` in
  your project, which ignores itself in git. `export` writes a copy with
  secrets removed, for you to share if you choose.

See [SECURITY.md](SECURITY.md) and [PRIVACY.md](PRIVACY.md).

## Coming later

These are designed but **not built yet**. Their ratings are estimates.

| Formation | Shape | Good for | Rough cost |
|---|---|---|---|
| **Fan-out** | Split into parts, done at once, combined | Independent pieces, research across many files | 2–4× |
| **Relay** | Plan → build → test | A fixed sequence of steps | 2–3× |
| **Council** | Agents argue, a decider writes down why | Design decisions and trade-offs | 2–4× |
| **Chain of command** | Main → leads → workers | Large jobs across many parts | 5×+ |
| **Board** | Agents share one file of findings | Investigations where clues build up | 2–4× |
| **Watcher** | A guard on top of any formation | Work near secrets, data or production | 1.5–2× |
| **Red vs blue** | Attackers ⇄ defenders, in rounds | Security-critical features | 4–6× |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The tests use plain `unittest`:

```sh
python3 -m unittest discover -s tests
```

## Updating

From your terminal:

```sh
claude plugin marketplace update agent-formations
claude plugin update formations@agent-formations
```

Then restart Claude Code. To remove the plugin, inside Claude Code:
`/plugin uninstall formations@agent-formations`.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
