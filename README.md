# Agent Formations

**Line up your AI coding agents, and make them prove their work.**

Agent Formations is a plugin for Claude Code, Codex, Cursor, Gemini CLI and
[11 more tools](#installation). It runs your agents in one of 17 formations, from
one worker alone to a full factory line, and checks what they say against the
commands they really ran.

> [!IMPORTANT]
> **Using Claude Code? The Team formation needs a setting that is OFF by
> default.** Without it, Team's helpers can't talk to each other.
> [Turn on agent teams](#agent-teams).

![The cast: the lead, builder, critic, planner, judge, entrant and worker; Factory line's spec writer, security, code, UX and UI reviewers, app check and approver; the newer formations' combiner, advocate, decider, team lead, investigator, watcher, red and blue; and the swarm bees](docs/images/cast.svg)

## Table of contents

- [How it works](#how-it-works)
- [Installation](#installation)
  - [Claude Code](#claude-code)
  - [Antigravity](#antigravity)
  - [Codex CLI](#codex-cli)
  - [Cursor](#cursor)
  - [Devin CLI](#devin-cli)
  - [Factory Droid](#factory-droid)
  - [Gemini CLI](#gemini-cli)
  - [GitHub Copilot CLI](#github-copilot-cli)
  - [Grok Build](#grok-build)
  - [Hermes Agent](#hermes-agent)
  - [Kimi Code](#kimi-code)
  - [Muse](#muse)
  - [OpenCode](#opencode)
  - [Pi](#pi)
  - [Qwen Code](#qwen-code)
- [The basic workflow](#the-basic-workflow)
- [AI SDLC: from idea to looking after it](#ai-sdlc-from-idea-to-looking-after-it)
- [When something goes wrong](#when-something-goes-wrong)
- [What's inside](#whats-inside)
  - [The formations](#the-formations)
  - [Commands](#commands)
  - [Agents panel](#agents-panel)
  - [Making your own](#making-your-own)
- [Safety and privacy](#safety-and-privacy)
- [Updating](#updating)
- [Contributing and license](#contributing-and-license)

## How it works

An agent that says "tests pass" may not have run them. This plugin records
every command your agents run, with its result, and checks each claim against
that record.

You pick a formation and give it a task. Your main session starts the agents
and passes work between them, while the plugin keeps them to the rules: who may
edit which files, how many rounds they get, and that they never change tests
that existed before. Work stays on its own branch, and merging is your call.

From a real Critic pair run that added a `median()` function:

| The builder claimed | What the plugin had on record | Verdict |
|---|---|---|
| The full test suite passes, 6 tests | `python3 -m unittest -v`, exit 0 | supported |
| The new tests fail on the old code | The same tests run on the starting commit, exit 1 | supported |
| Only `calc.py` changed and one test file was added | `git status --short`, exit 0 | supported |
| `average()` skips the first number; a separate task | Nothing: it ran no command to show it | **unsupported** |

Unsupported means nobody has shown it yet, so you know which line to check
yourself. Agents working at the same time each get their own copy of the
project, so they can't overwrite each other.

Every agent also has its own ID, such as `20270101-022648-scout/scout-1`. Hand-off
notes show it, and so does the replay page when you click an agent. Next to it is
the ID your AI tool gave the agent, which the plugin uses to correct a mix-up when
several agents start at once.

## Installation

Installation differs by tool. If you use more than one, install the plugin in
each. You need git and Python 3.11 or newer.

After installing, restart the tool and ask in plain words: "run critic-pair: fix
the rounding bug". In Claude Code you can also type `/formations:run`.

| | Claude Code | Codex CLI, Hermes Agent | All others |
|---|---|---|---|
| Status | Stable | Beta | Beta |
| Records the agents' commands | By itself | By itself | When agents run them through the plugin, as told |
| Tells the plugin each agent's ID | Yes | Yes | No, only the plugin's own ID shows |
| Stops forbidden edits | Yes | Yes | No, main checks afterwards |
| Formations | All 16 | All, but no Scout in Codex | 14 (no Scout or Watcher) |
| Team's agents message each other | In the terminal | No, runs as Hub | No, runs as Hub |
| Agents panel | Yes | No | No |
| Windows | Yes | Through WSL | Not tested |

<details>
<summary><b>What we tested in each tool</b></summary>

Outside Claude Code, no run with a live AI model has been done yet. We used the
real tool with scripted replies in place of the model. Please
[report problems](https://github.com/muhannadxyz/agent-formations/issues).

| Tool | Tested |
|---|---|
| Codex CLI, Hermes Agent | Installed; Critic pair and Contest runs |
| Gemini CLI, GitHub Copilot CLI, Grok Build, Kimi Code, OpenCode 1, Pi, Qwen Code | Installed; a short Critic pair run |
| Factory Droid | Installed and the skill loads; its sub-agents need an account, so not run |
| Antigravity, Cursor, Devin CLI, Muse, OpenCode 2 | Not run; built from their documentation or from another plugin's setup |

</details>

### Claude Code

- Add the marketplace and install the plugin, inside Claude Code:

  ```text
  /plugin marketplace add muhannadxyz/agent-formations
  /plugin install formations@agent-formations
  ```

- Restart Claude Code, then run `/formations:run` to check it's loaded.

- **On Windows**, first install [Git for Windows](https://git-scm.com/downloads/win)
  and Python from [python.org](https://www.python.org/downloads/). The plugin
  uses the Git Bash that comes with Git, and finds Python as `py`, `python3` or
  `python`.

<a name="agent-teams"></a>

#### Turn on agent teams

The Team formation needs Claude Code's experimental agent teams. Without them,
Team runs as Hub: the helpers work, but **they can't talk to each other**. The
other 14 formations work without this.

- Add this to `~/.claude/settings.json` (inside the outer `{ }` if the file
  already has settings):

  ```json
  {
    "env": {
      "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"
    }
  }
  ```

- Restart Claude Code, and start it in the terminal with `claude`. Teammates
  can't message each other in the desktop app yet.

While it's on, Claude may also start teammates
[outside this plugin](https://code.claude.com/docs/en/agent-teams).

### Antigravity

```sh
agy plugin install https://github.com/muhannadxyz/agent-formations
```

### Codex CLI

- Add the marketplace and install the plugin, in your terminal:

  ```sh
  codex plugin marketplace add muhannadxyz/agent-formations
  codex plugin add formations@agent-formations
  ```

- Start Codex, type `/hooks` and trust the plugin's hooks. They do the
  recording, so nothing is checked without them.

- Ask in plain words: "run critic-pair: fix the rounding bug".

### Cursor

Cursor installs from GitHub only through its marketplace, where this plugin isn't
listed. Copy it into the local plugins folder instead:

```sh
git clone https://github.com/muhannadxyz/agent-formations ~/.cursor/plugins/local/formations
```

Then run **Developer: Reload Window**.

### Devin CLI

```sh
devin plugins install muhannadxyz/agent-formations
```

### Factory Droid

```sh
droid plugin marketplace add https://github.com/muhannadxyz/agent-formations
droid plugin install formations@agent-formations
```

### Gemini CLI

```sh
gemini extensions install https://github.com/muhannadxyz/agent-formations
```

Gemini shows a few warnings about hooks and agents it doesn't know. They're
harmless: those parts are for Claude Code.

### GitHub Copilot CLI

```sh
copilot plugin marketplace add muhannadxyz/agent-formations
copilot plugin install formations@agent-formations
```

### Grok Build

```sh
grok plugin install muhannadxyz/agent-formations --trust
```

### Hermes Agent

- Install the plugin, in your terminal:

  ```sh
  hermes plugins install muhannadxyz/agent-formations --enable --force
  ```

  Hermes' safety scan flags this plugin, because its Watcher keeps a list of
  secret file names to guard. `--force` installs it anyway; read the scan's
  report first if you like.

- Restart Hermes, then ask in plain words: "run critic-pair: fix the rounding
  bug".

### Kimi Code

Inside Kimi Code:

```text
/plugins install https://github.com/muhannadxyz/agent-formations
```

Choose **Trust and install**, then start a new session with `/new`.

### Muse

```sh
git clone https://github.com/muhannadxyz/agent-formations
muse plugins install ./agent-formations
muse plugins approve formations
```

### OpenCode

```sh
opencode plugin -g "agent-formations@git+https://github.com/muhannadxyz/agent-formations.git"
```

In OpenCode 2, add `"plugins": ["agent-formations@git+https://github.com/muhannadxyz/agent-formations.git"]`
to your `opencode.json` instead.

### Pi

```sh
pi install git:github.com/muhannadxyz/agent-formations
pi install npm:pi-subagents
```

Pi has no sub-agents of its own; the second package adds them.

### Qwen Code

```sh
qwen extensions install https://github.com/muhannadxyz/agent-formations:formations
```

## The basic workflow

1. **Start a formation with a task**, in a project that uses git:

   ```text
   /formations:run factory-line add a search box to the orders page
   ```

   In other tools, say it in plain words instead. Not sure which formation?
   Use `auto` in place of the name and it suggests one.

2. **Agree on what "done" means.** You see the checks first. Nothing starts
   until you say yes.

3. **The agents work.** In Factory line, a spec writer writes the plan and a
   builder makes the change. Up to four reviewers then check it at once
   (security, code, UX and UI), an app check tries the running app, and an
   approver signs off.

4. **Claims are checked.** Each one is marked supported or unsupported by the
   recorded commands. Real problems go back for another round, up to a limit.

5. **Watch or replay it** if you like, with `/formations:run view`:

   ![The replay page for a Factory line run: you hand over to main Claude as the lead, then spec, build, four reviews, a try of the running app and approval](docs/images/replay-page.png)

6. **Review and merge** when you're happy:

   ```sh
   git diff main formation/<run-id>
   ```

   Then type `/formations:run approve <run-id>` to merge it.

`/formations:run off` stops a run at any time. To practise first, copy
`examples/calc` (a tiny project with a planted bug) to a new folder and run
`git init` and commit there.

## AI SDLC: from idea to looking after it

SDLC means software development lifecycle: all the steps from a first idea to
keeping the finished thing healthy. `sdlc` walks one idea through them. Agents
do most of the work and you decide at each stop.

```text
/formations:run sdlc let customers search their orders
```

```mermaid
flowchart LR
  I[Idea] -->|you OK the brief| P[Plan]
  P -->|you OK the plan| B[Build and test a piece]
  B -->|you approve it, next piece| B
  B --> S[Security, if risky]
  B --> H[Ship]
  S -->|you approve the fixes| H
  H -->|you merge| C[Check-up, when you ask]
  C -->|you pick what's next| I
```

- **Small pieces.** Each one aims for about 100 changed lines with its own
  tests, so you can read it before you approve it.
- **Three routes.** Critic pair builds small changes and Factory line builds
  features. Login, payments and personal data also get Red vs blue at the end.
- **It remembers.** A feature can take days. Type `/formations:run sdlc` alone
  to see where you are and carry on.
- **Nothing ships without you.** Your own branch stays untouched until you
  merge, and nothing is pushed before you say yes.

We have not measured yet whether this gives better code than one agent alone.

<details>
<summary><b>The advice it follows</b></summary>

| Practice | Who recommends it |
|---|---|
| Agree on a written spec and plan before any code, with a check after each phase | [GitHub Spec Kit](https://github.blog/ai-and-ml/generative-ai/spec-driven-development-with-ai-get-started-with-a-new-open-source-toolkit/), [Claude Code](https://code.claude.com/docs/en/best-practices) |
| Small, self-contained changes that bring their tests | [Google](https://google.github.io/eng-practices/review/developer/small-cls.html), [DORA](https://cloud.google.com/blog/products/ai-machine-learning/introducing-doras-inaugural-ai-capabilities-model) |
| A check the agent can run, and a reviewer who didn't write the code | [Claude Code](https://code.claude.com/docs/en/best-practices) |
| More care, and a person, where a mistake is expensive | [Addy Osmani](https://addyosmani.com/blog/software-factories/), [Runway](https://runway.com/news/engineering/building-a-software-factory) |
| An easy way back | [DORA](https://cloud.google.com/blog/products/ai-machine-learning/introducing-doras-inaugural-ai-capabilities-model) |
| Think about security while planning, and fix the cause of a hole | [NIST](https://csrc.nist.gov/projects/ssdf) |

</details>

## When something goes wrong

- **Team says it's running as Hub:** agent teams are off.
  [Turn them on](#agent-teams).
- **A run is going nowhere:** `off` stops it and keeps the work on its branches.
- **You want to see what happened:** `view` replays the run step by step.
- **You want to know who wrote a line:** `blame <file>`.
- **Nothing is recorded in Codex:** type `/hooks` and trust the plugin's hooks.
- **The round cap is reached:** the formation shrinks instead of failing, and
  asks first on risky work.
- **The same mistake keeps coming back:** Claude notes it in
  `.formations/lessons.md` and tells later agents. You can edit that file.

## What's inside

### The formations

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

| ![Fan-out merged: three searchers each go through every file, a checker joins their finds and tests each one](docs/images/fan-out-merged.svg) |
|:---:|
| **Fan-out merged**<br>Search everything three times, test each find |

| ![Board: investigators post clues to one shared board, and the answer rests on confirmed clues](docs/images/board.svg) | ![Watcher: a guard blocks agents from secrets, production and destructive commands](docs/images/watcher.svg) | ![Red vs blue: attackers prove holes and a defender closes them, round after round](docs/images/red-vs-blue.svg) |
|:---:|:---:|:---:|
| **Board**<br>Investigators share their clues | **Watcher**<br>A guard you can add to the others | **Red vs blue**<br>Attack, fix, attack again |

Scout, both Fan-outs, Council, Board and Check-up (one caretaker that lists what needs
fixing) leave your files alone.
The others change code.

<details>
<summary><b>Compare them: cost, speed and what each is good for</b></summary>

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
| **Fan-out merged** | 3–4.5× | ●● | ●●●● | ●● | Finding everything in files one agent can read | For finding more, not for saving time; not yet compared with plain Claude |
| **Council** | 2–4× | ●●● | n/a | ●●●●● | Design choices that are hard to undo | It's advice; you decide |
| **Chain of command** | 5–10× | ●●● | ●●●● | ●● | Large jobs across many parts | Up to 9 agents, so it always asks first |
| **Board** | 2–4× | ●●● | ●●●● | ●●● | Finding out why something happens | It finds the cause; the fix is another run |
| **Watcher** | 1.5–2×, or a little on top of another | ●●● | ●● | ● | Work near secrets, data or production | A strong fence, not a sandbox |
| **Check-up** | 0.5–1.5× | ●●●● | ●●● | ●● | Looking after a project that already works | Lists at most five things; the fix is another run |
| **Red vs blue** | 4–6× | ●● | ●●●●● | ●● | Security-critical features | Lowers risk; doesn't prove code is safe |

</details>

<details>
<summary><b>How each one works</b></summary>

- **Solo.** One worker does the task and the main session checks it.
- **Critic pair.** A fresh critic tries to break the builder's change. A
  finding counts only with a failing test or command. Up to 3 rounds.
- **Relay.** A planner reads the code and writes a plan, a builder follows it,
  and a tester who never saw the plan tries to break the result. Up to 2 rounds.
- **Contest.** Three entrants build the same change separately. A judge runs
  each one's tests and picks one.
- **Hub.** Two or three helpers each get a part and the files they own. They
  don't talk to each other; Claude merges their work.
- **Team.** Three teammates each own an area and message each other while they
  work. **Needs [agent teams](#agent-teams) turned on.**
- **Swarm.** Up to 24 workers, 6 at a time, empty a queue of small tasks. Two
  workers never edit the same file.
- **Factory line.** Spec, build, then security, code, UX and UI reviews at
  once, then a try of the running app. Each finding stays open until its own
  failing command passes. Nothing is merged until you type `approve`, and
  risky changes always come back to you.
- **Scout.** Scouts search the web from 3 to 6 angles, and a source checker
  reopens the pages. A claim counts only if a scout really opened that page.
- **Fan-out.** Up to 6 readers share out your files. Each claim needs a quote
  that the plugin finds in the file.
- **Fan-out merged.** Three searchers each go through every file without seeing
  each other's finds. A checker joins the lists and tests each find. There is
  no vote, and the run can't finish until every find has an outcome.
- **Council.** Advocates each argue for one option, a decider picks, and the
  reasons are written down.
- **Chain of command.** Two or three team leads (database, backend and
  frontend by default) plan their area, give orders to workers and review the
  result.
- **Board.** Up to 4 investigators share clues about why something happens.
  The answer rests only on clues a second investigator confirmed.
- **Watcher.** Keeps agents away from secrets, production and bulk deletes. Use
  it alone, or add `--watch` to a formation that changes files or runs
  commands. It goes by file names and commands, so it's a fence, not a sandbox.
- **Red vs blue.** Two attackers prove holes and a defender closes them, for up
  to 4 rounds. Attacks stay on your computer.

- **Check-up.** One caretaker runs your checks, looks at open issues and unsafe
  packages, and lists at most five problems with proof. You pick what's next.

![Factory line's cast: spec writer, builder, security, code, UX and UI reviewers, the app check and the approver](docs/images/factory-line-cast.svg)

![Factory line in the agents panel: spec, build, four reviews at once, a try of the app, then approval, with the way back for fix rounds](docs/images/factory-line-panel.svg)

</details>

### Commands

Every command starts with `/formations:run`. In other tools, say it in plain
words instead, without `panel` and `statusline`. The ones you'll use most are
`<formation> <task>`, `auto <task>`, `view` and `off`.

<details>
<summary><b>All commands and options</b></summary>

| Command | What it does |
|---|---|
| `<formation> <task>` | Start a formation on a task, for example `hub add search and filters`. During a run, switches to it |
| `sdlc <idea>` | Take an idea from brief to shipped, step by step. Alone, `sdlc` shows where you are and carries on |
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

| Option | Example | What it does |
|---|---|---|
| `--max-rounds N` | `--max-rounds 2` | A lower round cap than the formation's own |
| `--names` | `--names friendly` or `--names builder=Ada,critic=Rex` | Name the agents (by default they're named after their role: `builder`, `entrant-b`, `helper-2`) |
| `--models` | `--models critic=opus` | Choose the model for a role |
| `--watch` | `hub --watch <task>` | Add the Watcher: agents are kept from secrets, production and destructive commands |
| `--effort` | `--effort critic=high,worker=low` | Choose how hard a role thinks: `low`, `medium`, `high`, `xhigh` or `max` |

`--effort` needs Claude Code 2.1.292 or later.

</details>

### Agents panel

A panel beside the chat shows who is working, who is waiting and what passes
between them. In the desktop app it opens by itself when a run starts. In the
terminal, open it with `/formations:run panel`. It needs Claude Code 2.1.287
or later.

### Making your own

```
/formations:run new "a builder and two critics, one focused on security"
```

Claude drafts the formation, checks it and saves it only after you approve.
Caps are required (at most 50 agents, 16 at once), and no role gets more tools
than its kind allows.

## Safety and privacy

- The branch you're on is never written until you approve a merge.
- In Claude Code, Codex and Hermes, agents can't edit each other's copies, files
  outside their part or tests that existed before the run. In other tools they are
  told not to, and the main session checks afterwards. Everywhere, agents can run
  any shell command your tool's permissions allow, so **review the diff before
  merging**.
- No telemetry. Run records stay in `.formations/` in your project, which git
  ignores. The replay page is served only to your own computer.
- Only Scout's agents go online, with your tool's own web tools.

Details are in [SECURITY.md](SECURITY.md) and [PRIVACY.md](PRIVACY.md).

## Updating

**Claude Code**, then restart it:

```sh
claude plugin marketplace update agent-formations
claude plugin update formations@agent-formations
```

**Codex CLI**, then restart it:

```sh
codex plugin marketplace upgrade agent-formations
codex plugin add formations@agent-formations
```

**Hermes Agent**, then restart it:

```sh
hermes plugins update agent-formations --force
```

**Other tools:** `devin plugins update formations`, `droid plugin update
formations@agent-formations`, `gemini extensions update formations`,
`copilot plugin update formations`, `grok plugin update`, `pi update` or
`qwen extensions update formations`. For the rest, install again; in Cursor and
Muse, run `git pull` in the cloned folder first.

To remove the plugin from Claude Code, run
`/plugin uninstall formations@agent-formations` inside it.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md). Apache-2.0: see [LICENSE](LICENSE) and
[NOTICE](NOTICE).
