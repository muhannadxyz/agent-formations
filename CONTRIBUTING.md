# Contributing

Thanks for helping. Issues and pull requests are welcome.

## Ground rules

- **Standard library only.** Python 3.11+, no third-party packages, no
  network calls, no telemetry.
- **State only under `.formations/`** in the user's project. Never write to
  the user's main branch.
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

## Layout

| Path | What |
|---|---|
| `.claude-plugin/` | plugin and marketplace manifests, icon |
| `skills/run/` | the `/formations:run` skill |
| `agents/` | builder, critic, judge, worker and reader sub-agents |
| `hooks/hooks.json`, `scripts/hook.py` | hooks that record facts and lock tests |
| `scripts/fm.py`, `scripts/fmlib/` | the command-line tool the skill and hooks call |
| `formations/` | built-in formation files |
| `view/view.html` | live view and replay |
| `examples/calc/` | a tiny app with a planted bug for trying it out |

## New formations

A new built-in formation is one TOML file in `formations/`. It must pass
`python3 scripts/fm.py validate <file>`. Explain in the pull request when it
helps and its rough cost compared with Solo (`cost_x_solo`).

## License

By contributing you agree that your contributions are licensed under the
Apache License 2.0, as stated in its section 5.
