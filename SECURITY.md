# Security policy

## Reporting a problem

Please report security problems privately through GitHub's private
vulnerability reporting ("Report a vulnerability" on the repository's
Security tab). Do not open a public issue. You will get a reply within 7
days.

Include the version (`.claude-plugin/plugin.json`), what you did, what
happened and, if you can, the smallest steps that show it.

## What the hooks can and can't do

The plugin installs hooks that Claude Code runs on tool use, when
sub-agents start and stop, and (with agent teams) when shared tasks are
created or completed and when a teammate goes idle.

- They run as you, with your permissions, like any Claude Code hook.
- They only read the tool event Claude Code passes them and the run files
  under `.formations/` in your project.
  They don't read agent transcripts or count usage.
- They write only inside `.formations/`. Sub-agents may not edit anything
  in `.formations/` themselves (only their own worktree inside it).
- They never send data over the network and never change your settings.
- When no formation run is active they exit at once and write nothing.
- During a run they can block:
  - an edit to a test file that existed before the run;
  - any edit by a critic, judge or reader, and any command run by a reader;
  - a sub-agent using a tool its role's `tools` list doesn't include;
  - an agent in a formation starting sub-agents of its own;
  - in formations where agents work at the same time (contest, hub, team,
    swarm), a sub-agent's edit outside its own copy of the project, outside
    its own part (hub, team) or outside the files of the queue task it holds
    (swarm);
  - a sub-agent running the plugin's `fm.py` for anything but taking and
    finishing its own queue tasks, or reading and posting to the shared
    board as itself (Board);
  - with the Watcher on (the Watcher formation, or `--watch`), an agent
    opening files that usually hold secrets or production settings, and
    commands that touch them, delete in bulk, push, publish, deploy or
    call another computer. When the main session tries one, you are asked
    instead.

  They block nothing else.

When agents work in their own copies of the project, the plugin commits their
files there itself, on `formation/...` branches only. It turns the project's git
hooks off for those commits, so nothing an agent changed in its copy runs as a
hook. Your check commands run on the merged code instead.

Hooks can't make you fully safe. An agent can still run any command your
Claude Code permissions allow. The real safety net is that work happens on a
separate branch (`formation/<run-id>`) or a separate worktree, never on your
main branch, so you review it before merging.

## Status line

The `statusline` command shows the change it would make to
`~/.claude/settings.json` and writes it only when you approve, keeping a
backup and your existing status line command.

## Known limits

- Choosing formations only from your request and project files reduces, but
  does not prevent, prompt injection. Review changes from runs that read
  outside content.
- The Watcher matches file names and command text. It catches the usual
  mistakes, not an agent that hides what it does, for example inside a
  script. Don't rely on it to protect real production access.
- Outside a git repo there is no separate branch; changes are made in place.
- Always review the diff before merging a formation's branch.
