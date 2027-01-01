"""`fm.py run <agent> '<command>'`: run a command for an agent and record what happened.

For tools whose hooks don't report which agent ran what. The plugin runs the command itself, so the
exit code and output in the record are real.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

from .codex import opened_files
from .common import FormationError
from .finds import tested_in
from .hosts import unhooked
from .store import find_agent, load_run, log_event

COMMAND_MAX = 4000
OUTPUT_LINES, OUTPUT_MAX = 20, 8000  # as in hook.py


def _shell() -> str:
    if os.name == "nt":  # `bash` on PATH may be WSL's, which sees other paths: use the one that comes with Git
        git = shutil.which("git")
        found = [p / "bin" / "bash.exe" for p in Path(git).resolve().parents] if git else []
        sh = next((str(p) for p in found if p.is_file()), None)
    else:
        sh = shutil.which("bash") or shutil.which("sh")
    if not sh:
        raise FormationError("no bash or sh found. Fix: on Windows, install Git for Windows and run this from Git Bash.")
    return sh


def run_recorded(project: Path, who: str, command: str, cwd: Path | None = None) -> int:
    """Run `command` in `cwd`, show its output, record it for agent `who`. Returns its exit code."""
    run = load_run(project)
    if not unhooked(run):
        raise FormationError("this run's hooks already record commands. Fix: run the command directly.")
    if not command.strip():
        raise FormationError("there is no command. Fix: `fm.py run <agent> '<command>'`.")
    aid = "main" if who == "main" else find_agent(run, who)["id"]
    cwd, tail, began = Path(cwd or os.getcwd()), deque(maxlen=OUTPUT_LINES), time.monotonic()
    data = {"tool_name": "Bash", "command": command[:COMMAND_MAX], "exit_code": None, "attributed": "run"}
    interrupted, tested = False, {}
    p = subprocess.Popen([_shell(), "-c", command], cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    try:
        for line in p.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            tail.append(line.rstrip("\n"))
            if run.get("engine") == "sweep":  # the saved output is only its last lines; keep every test result
                tested.update({k: v for k, v in tested_in(line).items() if tested.get(k) != "SHOWN"})
        code = p.wait()
        data["exit_code"] = code if code >= 0 else 128 - code  # stopped by a signal, as a shell reports it
    except KeyboardInterrupt:
        p.kill()
        p.wait()
        data["interrupted"] = interrupted = True
    data["output"] = "\n".join(tail)[-OUTPUT_MAX:]
    if tested:
        data["tested"] = tested
    data["duration"] = round(time.monotonic() - began, 3)
    log_event(project, "tool", data, aid)
    if data["exit_code"] == 0:
        for f in opened_files(command) or []:
            rel = _inside(project, run, cwd, f)
            if rel:
                log_event(project, "tool", {"tool_name": "Read", "file_path": rel, "attributed": "run"}, aid)
    return 130 if interrupted else data["exit_code"]


def _inside(project: Path, run: dict, cwd: Path, name: str) -> str | None:
    """`name` as a path from the project folder, or None if it is outside it."""
    try:
        return (cwd / name).resolve().relative_to(Path(project).resolve()).as_posix()
    except ValueError:
        return None
