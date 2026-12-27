# Agent Formations

**The formations layer for Claude Code: how your agents line up and prove
their work.**

An agent that says "tests pass" may not have run them. Agent Formations is a
Claude Code plugin that records every command your agents run and checks what
they claim against that record. You pick one of 15 formations: one worker
alone, a builder checked by a critic, attempts judged against each other,
helpers splitting the work, a factory line of spec, build, reviews and your
sign-off, attackers against a defender, a council on a hard choice, and more.
Each run has caps, work that changes files stays on its own branch, and
merging is your call.

![The cast: the lead, builder, critic, planner, judge, entrant and worker; Factory line's spec writer, security, code, UX and UI reviewers, app check and approver; the newer formations' combiner, advocate, decider, team lead, investigator, watcher, red and blue; and the swarm bees](docs/images/cast.svg)

## Table of Contents

- [A real run](#a-real-run)
- [How it works](#how-it-works)
- [Installation](#installation)
- [Quick start](#quick-start)
- [The formations](#the-formations)
- [Commands](#commands)
- [Agents panel](#agents-panel)
- [Lessons](#lessons)
- [When something goes wrong](#when-something-goes-wrong)
- [What's inside](#whats-inside)
- [Making your own](#making-your-own)
- [Safety and privacy](#safety-and-privacy)
- [Contributing](#contributing)
- [Updating](#updating)
- [License](#license)

## A real run

A Critic pair run from December 2026, about 70 seconds long, shortened from
its record. The task: add a `median()` function to a small calculator.

| The builder claimed | What the plugin had on record | Verdict |
|---|---|---|
| The full test suite passes, 6 tests | `python3 -m unittest -v`, exit 0 | supported |
| The new tests fail on the old code | The same tests run on the starting commit, exit 1 | supported |
| Only `calc.py` changed and one test file was added | `git status --short`, exit 0 | supported |
| `average()` skips the first number; a separate task | Nothing: it ran no command to show it | **unsupported** |

Then the critic, a second agent, read the change, ran the tests again and
compared `median()` with Python's own on 20,000 random lists. It found no
mismatch, and the run ended as done.

The last claim happens to be true: that bug is planted in the sample project.
Unsupported means "nobody has shown this yet", so you know which line to
check yourself. To try it, copy `examples/calc` as in
[Quick start](#quick-start) and ask for `critic-pair fix average() in calc.py`.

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
worktree), so they can't overwrite each other. The plugin commits their work there itself, on
`formation/...` branches only and without running your git hooks; your checks
run after the work is merged together.

While the agents work, hooks record every command they run, its exit code
and every file they edit. When an agent finishes, it writes a hand-off note
with its claims ("tests pass", "this test fails on the old code"), and the
plugin checks each claim against what was actually recorded. A claim with no
matching proof is marked unsupported; a claim the record disagrees with is
marked contradicted. Facts win.

At the end, Claude merges the agents' work onto the run branch, runs the
checks and tells you what happened. Merging into `main` is your call.

## Installation

Needs Claude Code, Python 3.11 or newer (`python3` on your `PATH`, on macOS and Linux) and git.
No other dependencies. The Team formation also needs Claude Code's agent
teams (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`); without them it runs as Hub.
Real agent teams only run in the terminal (`claude`) for now: in the Claude
desktop app, teammates run as ordinary helpers, so Team works like Hub there.

On Windows, install [Git for Windows](https://git-scm.com/downloads/win) (the
plugin runs its commands in the Git Bash that comes with it) and Python 3.11
or newer from [python.org](https://www.python.org/downloads/), then restart
Claude Code. `python3` doesn't have to work there: the plugin also looks for
`py` and `python`.

The plugin installs from this GitHub repository, which works as its own
plugin marketplace. It isn't in Anthropic's plugin directory, so it won't
appear when you browse plugins in Claude Code: add the marketplace first,
then install. No GitHub account is needed.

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

Then restart Claude Code and run `/formations:run` to check it's loaded.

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

   The replay page shows who's in charge, every agent at its station and
   what happened in each round:

   ![The replay page for a Factory line run: you hand over to main Claude as the lead, then spec, build, four reviews, a try of the running app and approval](docs/images/replay-page.png)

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
who checks whose work, and who decides when it's done. There are 15. Eleven
change code; Scout, Fan-out, Council and Board only answer a question and
leave your files alone. Not sure? Use `auto` and Claude suggests one.

| ![Solo: one worker does the task](docs/images/solo.svg) | ![Critic pair: a builder and a critic who tries to break the change](docs/images/critic-pair.svg) | ![Relay: a planner, a builder and a tester take turns](docs/images/relay.svg) | ![Contest: three entrants build the same change, a judge picks one](docs/images/contest.svg) |
|:---:|:---:|:---:|:---:|
| **Solo**<br>One worker does the task | **Critic pair**<br>A builder, and a critic who tries to break it | **Relay**<br>Plan, build, then test | **Contest**<br>Three attempts, a judge picks one |

| ![Hub: the main session hands parts to helpers](docs/images/hub.svg) | ![Team: a lead hands out tasks and teammates message each other](docs/images/team.svg) | ![Swarm: workers pull small tasks from a queue](docs/images/swarm.svg) |
|:---:|:---:|:---:|
| **Hub**<br>Helpers each do a separate part | **Team**<br>Teammates own areas and talk | **Swarm**<br>Workers empty a queue of small tasks |

| ![Factory line: spec, build, four reviews at once, a try of the running app, then approval](docs/images/factory-line.svg) | ![Scout: scouts search the web at once, a source checker reopens every page, then one answer with links](docs/images/scout.svg) |
|:---:|:---:|
| **Factory line**<br>Spec, build, four reviews at once, a try of the app, then your sign-off | **Scout**<br>Web research with checked sources |

| ![Fan-out: readers each take a share of the files at once, a combiner joins what they quote](docs/images/fan-out.svg) | ![Council: advocates argue for one option each, a decider picks one and writes down why](docs/images/council.svg) | ![Chain of command: main hands areas to a database, a backend and a frontend lead, who hand orders to their workers and review their work](docs/images/chain-of-command.svg) |
|:---:|:---:|:---:|
| **Fan-out**<br>Read many files at once, one answer | **Council**<br>Argue the options, write down why | **Chain of command**<br>Database, backend and frontend teams |

| ![Board: investigators post clues to one shared board, and the answer rests on confirmed clues](docs/images/board.svg) | ![Watcher: a guard blocks agents from secrets, production and destructive commands](docs/images/watcher.svg) | ![Red vs blue: attackers prove holes and a defender closes them, round after round](docs/images/red-vs-blue.svg) |
|:---:|:---:|:---:|
| **Board**<br>Investigators share their clues | **Watcher**<br>A guard you can add to the others | **Red vs blue**<br>Attack, fix, attack again |

Ratings are estimates (● = more). Cost is usage compared with Solo.

| Formation | Cost | Speed | Catches bugs | Finds better ideas | Good for | Watch out for |
|---|---|---|---|---|---|---|
| **Solo** | 1× | ●●●● | ● | ● | Small, clear changes | No second pair of eyes on risky work |
| **Critic pair** | 1.5–3× | ●●● | ●●●● | ●● | Login, payments, personal data | Can go round without agreeing; the round cap ends it and hands it to you |
| **Relay** | 2–3× | ●●● | ●●●● | ●● | Changes that need a look around first | Slower: one agent at a time |
| **Contest** | 3–4× | ●●● | ●●● | ●●●●● | When the best approach is unclear | Several entries to read |
| **Hub** | 1.5–3× | ●●●● | ●● | ●● | Separate parts in separate files | Parts that turn out to depend on each other |
| **Team** | 3–7× | ●●● | ●●● | ●●●● | Work that needs discussion | The most expensive; needs agent teams |
| **Swarm** | 2–10×, grows with tasks | ●●●●● | ● | ● | Many small, similar tasks | Tasks that share files wait for each other |
| **Factory line** | 4–8× | ●● | ●●●●● | ●● | Features that need a spec, several reviews and your sign-off | The slowest; risky changes always come back to you |
| **Scout** | 3–6× | ●●●● | n/a | ●●●● | Questions that need several searches: comparing tools, prices, what changed | Checks that a page says it, not that the page is right |
| **Fan-out** | 2–4× | ●●●● | n/a | ●● | Questions about many of your own files | Checks that a quote is real, not that the conclusion is right |
| **Council** | 2–4× | ●●● | n/a | ●●●●● | Design choices that are hard to undo | It's advice; you decide |
| **Chain of command** | 5–10× | ●●● | ●●●● | ●● | Large jobs across many parts | Up to 9 agents, so it always asks first |
| **Board** | 2–4× | ●●● | ●●●● | ●●● | Finding out why something happens | It finds the cause; the fix is another run |
| **Watcher** | 1.5–2×, or a little on top of another | ●●● | ●● | ● | Work near secrets, data or production | A strong fence, not a sandbox |
| **Red vs blue** | 4–6× | ●● | ●●●●● | ●● | Security-critical features | Lowers risk; doesn't prove code is safe |

**Solo.** One worker does the whole task and the main session checks it.

**Critic pair.** A builder makes the change; a fresh critic (on Opus by
default, or Fable on risky work or when the builder is on Opus) tries to
break it. A finding counts only with proof: a failing test,
or a command and its output. The builder fixes proven problems, for up to 3
rounds. If the same proven problem comes back twice, it stops and hands it
to you.

**Relay.** A planner reads the code (it can't edit or run anything) and
writes a numbered plan. A builder follows it, then a fresh tester (set up
like the critic in Critic pair, and never shown the plan) tries to break
the result with proof. The builder fixes proven problems, for up to 2
rounds; the planner doesn't run again.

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
your shell or your settings' `env`, then restart Claude Code. Without it,
`/formations:run` tells you before anything starts, and Team runs as
Hub if you agree. Real teams only run in the terminal for now; in the
desktop app, teammates can't message each other, so the lead passes
messages between them and Team works like Hub.

**Swarm.** Claude breaks the work into many small tasks, each naming its
files, and workers (on Haiku) keep taking the next one until the queue is
empty: up to 24 workers in total, 6 at a time. Each worker takes at most 5
tasks, then a fresh one takes its place. A worker that takes a task owns its
files for the run, so two workers never edit the same file. Their branches
are merged one at a time, with checks after every few, and a branch that
breaks the checks is found and left out.

**Factory line.** A software-factory line in one formation. A spec writer
turns the request into numbered acceptance criteria; a builder builds it;
the checks run; then four reviewers look at the change at the same time
(security on Opus; code, UX and UI design on Sonnet, with UX and UI skipped
when no screen files changed). Every finding must come with a command that
fails because of the problem, and it stays open until that same command
passes after the fix, for up to 2 fix rounds. Then the app check starts your
app, uses it as a person would and stops it again; a run can't finish as done
until that passes on the final code, or Claude tells you why the app can't be
started. It uses a browser tool only if you already have one, and says so when
it couldn't look at the screens. An approver ticks each
criterion with a passing command and says ready or needs you. Login,
payments, migrations, CI or deploy files and new dependencies always need
you. Nothing is merged until you type `approve`, and nothing is ever pushed.

**Scout.** For a question, not a code change. Claude splits it into 3 to 6
angles and shows you them; one scout per angle searches the web at the same
time. A source checker, who isn't told which scout found what, reopens the
pages and drops claims they don't support. You get one answer with links and
a list of what stayed unsure. A claim counts only if the plugin recorded that
scout opening that page: a search result or the model's memory isn't enough.
Scouts have only web search and web fetch, so they can't read or change your
files, and the run makes no branch.

**Fan-out.** For a question about many of your own files, such as "where do
we handle retries, and do they agree?". Up to 6 readers each take a share of
the files at the same time. A claim counts only with a quote, and the plugin
checks that the reader opened that file and that the quote is really in it. A
combiner rechecks the claims that matter and joins them into one answer. The
run can't finish as done while an assigned file was never opened, unless it was
left out for a reason you're told.

**Council.** For a choice that's hard to undo. Two to four advocates each argue
for one option, then answer each other's arguments. A decider picks one, or none,
and the decision is written down: why, why each other option lost, what is
still unsure and when to look at it again. The plugin refuses a decision that
skips an option or comes before everyone was heard.

**Chain of command.** For a large job. Claude splits the project into two or
three teams: database, backend and frontend when the job touches all three, or
the teams you name. Each has a team lead (on Opus) who plans its area and writes
orders for its workers, usually two. The plugin refuses orders outside a lead's own area. The workers
build at the same time, Claude merges their work, and each lead reviews its area
with the same proof rules as a critic. Claude starts every agent and passes the
orders on, because agents in a formation don't start agents of their own.

**Board.** For "why does this happen?". Up to 4 investigators look in different
places at the same time and share one board of clues, ideas and dead ends. Each
clue is tied by the plugin to the command or file its author had just run or
opened. The answer can only rest on clues that a second investigator confirmed.
They can run commands but not edit files.

**Watcher.** A guard for work near secrets, data or production. Use it alone
(`watcher <task>`) or add `--watch` to any formation that changes files or runs
commands, for example `critic-pair --watch <task>`. Agents are blocked from secret files,
production settings, live systems, databases, other machines, publishing and
bulk deletes; when main Claude reaches for one, you're asked. At the end a
watcher reads the change, and the run can't finish as done until it says the
work is clear. It goes by file names and commands, so a script that hides what
it does can get past it.

**Red vs blue.** Two attackers try to break your code, and each hole needs a
command that fails while the hole is open. A defender closes it and adds a test,
then the attackers try again, for up to 4 rounds. The run can't finish as done
until every hole's own command passes and both attackers tried the final code
and got nowhere. Attacks stay on your computer, against your project's code.

![Factory line's cast: spec writer, builder, security, code, UX and UI reviewers, the app check and the approver](docs/images/factory-line-cast.svg)

![Factory line in the agents panel: spec, build, four reviews at once, a try of the app, then approval, with the way back for fix rounds](docs/images/factory-line-panel.svg)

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
| `panel` | Open or close the agents panel beside the chat |
| `blame <file>` | Show which agent, formation and round wrote each line |
| `new "<description>"` | Draft your own formation from plain words |
| `records` | List past runs |
| `records clear` | Delete all run records (asks first) |
| `export` | Write a shareable copy of run records with secrets removed |
| `statusline` | Add a one-line run status to your status line (asks first) |
| `approve <run>` | Merge a finished run's branch into the branch it started from. Never pushes |
| `rework <run> "<what to change>"` | Send a finished run back: a new run on the same branch with your note |
| `reject <run>` | Drop a finished run; its branch is kept |
| `lessons` | Show the private lessons file: mistakes from earlier runs that agents are told about next time |

With nothing after it, the command shows the current mode, the formations
you can use and this list.

Options when starting a formation:

| Option | Example | What it does |
|---|---|---|
| `--max-rounds N` | `--max-rounds 2` | A lower round cap than the formation's own |
| `--names` | `--names friendly` or `--names builder=Ada,critic=Rex` | Name the agents (by default they're named after their role: `builder`, `entrant-b`, `helper-2`) |
| `--models` | `--models critic=opus` | Choose the model for a role |
| `--watch` | `hub --watch <task>` | Add the Watcher: agents are kept from secrets, production and destructive commands |
| `--effort` | `--effort critic=high,worker=low` | Choose how hard a role thinks: `low`, `medium`, `high`, `xhigh` or `max` |

Without `--effort`, agents use Claude Code's usual effort. A custom formation
can also set `effort` on a role. Effort needs Claude Code 2.1.292 or later,
and Claude Code decides whether it applies to Team teammates.

## Agents panel

In the Claude Code desktop app, a panel beside the chat shows the formation
at work: who is working, who is waiting, what each agent is doing and what
passes between them. Each formation has its own picture: a builder and critic
trading the change, contest entrants and their judge, a hub's helpers with
their folders, a team around a shared task list, a swarm of bees working
through a queue. A one-line band above the prompt shows the round and the
current step.

In the desktop app the panel opens by itself once when a run starts. In the
terminal it stays closed unless you ask for it (a note at the start of each
run says `/formations:run panel`, recommended), and progress shows in the
chat instead, one line as each station or group of agents starts and
finishes. `/formations:run panel` opens or closes it anywhere, and so does
the Agents panel button in the band. Factory line draws its stations left to
right: spec, build, the reviews side by side, the app check, then approval, with the way
back for fix rounds. Claude Code's own list of running agents (under the
prompt in the terminal, the Background tasks pane in the desktop app) shows
each agent too.

The panel needs Claude Code 2.1.287 or later. It reads the run files in
`.formations/` (and the git index, to skip a `.formations` folder that git
tracks), sends nothing anywhere and shows no token or cost counts.

## Lessons

When a mistake costs a round and could happen again (a finding that came
back after a fix, the same check failing twice, a claim the facts
contradicted, or you correcting the work), Claude adds one line to
`.formations/lessons.md` and tells you. At the start of later runs the agents
it fits get those lessons. The file is yours: it stays on your machine,
git ignores it, and you can edit or delete any line.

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
- **builder**: makes the change and proves it with tests (also Factory
  line's builder, Contest's entrants and Red vs blue's defender).
- **critic**: tries to break the change; can't edit files (also Relay's
  tester and Factory line's security, code, UX and UI reviewers and app check, Chain of command's team
  leads, Board's investigators and Red vs blue's attackers).
- **judge**: runs each contest entry's tests and picks one; can't edit files
  (also Factory line's approver).
- **worker**: does the whole task in Solo, or one part, area or queue task
  in Hub, Team, Swarm and Chain of command.
- **reader**: reads files and web pages and reports; can't edit files or run
  commands (Relay's planner, Factory line's spec writer, Scout's scouts and
  source checker, Fan-out's and Council's agents, the watcher, and reader roles in custom formations).

**Formations**: one TOML file each in `formations/`, naming the roles, their
tools and models, who hands what to whom, the caps and what counts as done.

**Hooks**: record what agents run and edit, stop agents' edits outside
their own copy, part or queue task, refuse to start more agents at once
than the formation allows, and hold back risky calls in a watched run.

**App runner**: `scripts/apprun.py` starts your app, waits for it on a local
address, runs one check and stops it. It never contacts another computer.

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

Every custom formation must have caps (up to 50 agents in total and 16 at
once; more than 8 asks you first), no role may get more tools than its
kind allows, and a role that reads web pages can't also edit files or run
commands. A file that breaks a rule is refused with the reason and a
suggested fix. During a run, each role gets exactly the tools its file
lists: a role listed with only `Read` and `Grep` can't edit or run commands.
Which shell commands are allowed is up to your Claude Code permission
settings, which sub-agents follow like the main session.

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
- What it runs: the hooks run `scripts/hook.py` (Python) when agents use
  tools, to record each call in `.formations/` and allow or stop it. To tell
  sub-agents apart, the hook reads only Claude Code's small start record for
  each one (its type and the id of the call that started it), never the
  conversation. `scripts/fm.py` runs local `git` commands in your project
  (branches, worktrees, status and diffs) and, for `view`, opens the local
  replay page in your browser. The page is served by a small server on
  `127.0.0.1` that only this computer can reach, answers only for the page and
  the run files, and stops after an hour unused (`view --file` skips it). The agents panel reads only the run files in
  `.formations/` and the git index, and sends nothing anywhere.
- No telemetry, and the plugin itself makes no calls to the internet. Scout's
  agents search and open web pages with Claude Code's own web tools; the
  addresses and search words are recorded in `.formations/`. Run records stay in `.formations/` in
  your project, which ignores itself in git. `export` writes a copy with
  secrets removed, for you to share if you choose.

See [SECURITY.md](SECURITY.md) and [PRIVACY.md](PRIVACY.md).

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

Then restart Claude Code. Claude Code doesn't auto-update plugins from
marketplaces outside Anthropic's own unless you turn it on for this one in
the `/plugin` menu. To remove the plugin, inside Claude Code:
`/plugin uninstall formations@agent-formations`.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
