#!/bin/sh
# Agent Formations status line for Claude Code.
# Reads Claude Code's status line JSON on stdin, goes to its
# workspace.current_dir and prints the active formation's one-line status.
# If FORMATIONS_WRAP holds another status line command, that command gets the
# same JSON and its output follows on the same line.
input=$(cat)
here=$(cd "$(dirname "$0")" && pwd)
dir=$(printf '%s' "$input" | sh "$here/python.sh" -I -c '
import json, sys
try:
    print((json.load(sys.stdin).get("workspace") or {}).get("current_dir") or "")
except Exception:
    pass' 2>/dev/null)
if [ -n "$dir" ]; then
  cd "$dir" 2>/dev/null || true
fi
ours=$(sh "$here/python.sh" "$here/fm.py" statusline 2>/dev/null)
theirs=""
if [ -n "$FORMATIONS_WRAP" ]; then
  theirs=$(printf '%s' "$input" | sh -c "$FORMATIONS_WRAP" 2>/dev/null | head -n 1)
fi
if [ -n "$ours" ] && [ -n "$theirs" ]; then
  printf '%s  %s\n' "$ours" "$theirs"
elif [ -n "$ours" ]; then
  printf '%s\n' "$ours"
elif [ -n "$theirs" ]; then
  printf '%s\n' "$theirs"
fi
exit 0
