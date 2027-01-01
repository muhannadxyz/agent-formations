# Privacy

Agent Formations collects nothing and sends nothing.

- **No telemetry, no network calls.** No part of the plugin (the command-line
  tool, the hooks or the live view) contacts any server.
- **Agents that use the web.** Scout, and custom formations with a web role,
  use Claude Code's own web search and fetch tools, so your question's words
  and the addresses opened leave your computer that way. Scout's agents get
  only those two tools and can't read your files.
- **Where data lives:** everything the plugin records is in `.formations/` in
  your project: run state, the event log (commands, exit codes, the end of
  command output, edited file paths and text, the web addresses agents open
  and the words they search for), hand-off notes, the short lines agents
  quote from your files (Fan-out, Council), the list of finds (Fan-out
  merged), the shared board, decisions,
  answers, run records and your custom formations. The folder holds a `.gitignore` of `*`, so git
  ignores it and it is not committed or pushed by default.
- **No usage tracking.** The hooks never read agent transcripts or
  conversations, and the plugin does not count usage. One exception, in a
  Fan-out merged run only: when a searcher or the checker stops, the hook keeps
  the list of finds that ends its last message. Claude Code's `/usage`
  and `/cost` show it. To tell sub-agents apart, the hook reads only the small
  start record Claude Code writes for each sub-agent (its type and the id of
  the call that started it).
- **The live view** is a static HTML page copied to `.formations/view.html`.
  It reads only the local run files (as small script files it loads from
  the same folder) and shows their contents as text, never as page markup.
  It loads nothing from the internet.
- **The agents panel** in Claude Code reads only local files and sends
  nothing anywhere. Once a second it looks for `.formations/active` in the
  session folder and the folders above it, then reads that run's `run.json`
  and `events.jsonl` (and the last run's, after it ends). It also reads the
  project's `.git` file or git index, only to check whether git tracks
  `.formations`; if it does, the panel shows no run, as the plugin's own
  hooks do. It does not read conversations.
- **Sharing is opt-in.** `/formations:run export` writes
  `.formations/export-<date>.json` with key-like strings, secret values and
  your home folder path removed. You decide whether to share that file.
  Check it before you do; redaction is pattern-based.
- **Deleting:** `/formations:run records clear` deletes all
  run records after asking. Deleting `.formations/` removes everything.

What the sub-agents themselves send to the model is governed by Claude Code
and your Anthropic account settings, exactly as for any other Claude Code
session.
