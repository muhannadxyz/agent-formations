# Privacy

Agent Formations collects nothing and sends nothing.

- **No telemetry, no network calls.** No part of the plugin (the command-line
  tool, the hooks or the live view) contacts any server.
- **Where data lives:** everything the plugin records is in `.formations/` in
  your project: run state, the event log (commands, exit codes, the end of
  command output, edited file paths and text), hand-off notes, run records
  and your custom formations. The folder holds a `.gitignore` of `*`, so git
  ignores it and it is not committed or pushed by default.
- **No usage tracking.** The hooks never read agent transcripts or
  conversations, and the plugin does not count usage. Claude Code's `/usage`
  and `/cost` show it. To tell sub-agents apart, the hook reads only the small
  start record Claude Code writes for each sub-agent (its type and the id of
  the call that started it).
- **The live view** is a static HTML page copied to `.formations/view.html`.
  It reads only the local run files (as small script files it loads from
  the same folder) and shows their contents as text, never as page markup.
  It loads nothing from the internet.
- **Sharing is opt-in.** `/formations:run export` writes
  `.formations/export-<date>.json` with key-like strings, secret values and
  your home folder path removed. You decide whether to share that file.
  Check it before you do; redaction is pattern-based.
- **Deleting:** `/formations:run records clear` deletes all
  run records after asking. Deleting `.formations/` removes everything.

What the sub-agents themselves send to the model is governed by Claude Code
and your Anthropic account settings, exactly as for any other Claude Code
session.
