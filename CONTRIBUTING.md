# Contributing

Thanks for helping. Issues and pull requests are welcome.

## Ground rules

- **Standard library only.** Python 3.11+, no third-party packages, no
  network calls, no telemetry.
- **State only under `.formations/`** in the user's project. Never write to
  the user's main branch, except `approve`, which merges a finished run only
  when the person types it, and never pushes.
- **No tracebacks for users.** Errors are one line, `error: ... Fix: ...`,
  with exit code 1 (a mistyped command or option gets the usual usage
  message and exit code 2). Hooks always exit 0 and stay fast when no run is active.
- **Plain text in the live view.** Only `textContent`; never `innerHTML` or
  `eval`.
- Keep words plain and short in skills, agents and docs.

## Checks

Run both before opening a pull request:

```sh
python3 -m unittest discover -s tests
claude plugin validate --strict .
```

Add a test for every change in `scripts/`. Bug fixes start with a failing
test.

The agents panel (`hooks/panel/`) has its own tests; run them with
`claude plugin test .`. It shares the replay page's pure functions: after
editing the block between `/* pure:start` and `/* pure:end */` in
`view/view.html`, run `python3 scripts/sync_panel_model.py` to copy it into
`hooks/panel/model.js`.

## Layout

| Path | What |
|---|---|
| `.claude-plugin/` | plugin and marketplace manifests, icon |
| `skills/run/` | the `/formations:run` skill |
| `skills/run/sdlc.md`, `scripts/fmlib/sdlc.py` | AI SDLC: the steps, and the file that remembers them |
| `agents/` | builder, critic, judge, worker and reader sub-agents |
| `.codex-plugin/`, `hooks/codex.json`, `scripts/fmlib/codex.py`, `skills/run/codex.md` | the same plugin in Codex |
| `.hermes-plugin/`, `scripts/fmlib/hermes.py`, `skills/run/hermes.md` | the same plugin in Hermes Agent |
| `skills/run/other-tools.md`, `scripts/fmlib/record.py`, `scripts/fmlib/hosts.py` | running in every other tool: agents run commands through `fm.py run` |
| `.antigravity-plugin/`, `.cursor-plugin/`, `.factory-plugin/`, `.kimi-plugin/`, `.muse-plugin/`, `.opencode/`, `gemini-extension.json`, `package.json`, `index.js` | what those tools need to install it; keep every version the same |
| `hooks/hooks.json`, `scripts/hook.py` | hooks that record facts and lock tests |
| `scripts/fm.py`, `scripts/fmlib/` | the command-line tool the skill and hooks call |
| `formations/` | built-in formation files |
| `view/view.html` | live view and replay |
| `hooks/panel/`, `types/` | the agents panel in Claude Code desktop |
| `examples/calc/` | a tiny app with a planted bug for trying it out |

## New formations

A new built-in formation is one TOML file in `formations/`. It must pass
`python3 scripts/fm.py validate <file>`. Explain in the pull request when it
helps and its rough cost compared with Solo (`cost_x_solo`).

## License

By contributing you agree that your contributions are licensed under the
Apache License 2.0, as stated in its section 5.
