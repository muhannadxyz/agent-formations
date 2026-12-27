#!/bin/sh
# Run a Python script with whichever Python 3.11+ this computer has:
#     sh python.sh script.py [arguments]
# On Windows (Git Bash) `python3` is often only a shortcut to the Microsoft
# Store, so each name is tried before it is used.
if [ "$OS" = "Windows_NT" ]; then
  for py in "py -3" python3 python; do
    # $py is unquoted on purpose: "py -3" is a command and its option
    if $py -c 'import sys; sys.exit(sys.version_info < (3, 11))' </dev/null >/dev/null 2>&1; then
      exec $py "$@"
    fi
  done
  echo "Agent Formations needs Python 3.11 or newer. Fix: install it from python.org, then restart Claude Code." >&2
  exit 1
fi
exec python3 "$@"
