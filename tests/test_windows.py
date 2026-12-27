"""What the plugin needs to run on Windows: file locking, finding Python, and Windows paths in commands.

Most of these run everywhere; the real thing is the whole suite on the Windows CI runner.
"""
import errno
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

import helpers  # noqa: F401  (puts scripts/ on sys.path)
import fm
import hook
from fmlib import store
from fmlib.common import python_words
from helpers import REPO, SCRIPTS, ProjectCase

PYTHON_SH = SCRIPTS / "python.sh"


class TestLock(ProjectCase):
    def test_starts_without_fcntl(self):
        code = ("import subprocess, sys, types; sys.modules['fcntl'] = None; "
                "sys.modules.setdefault('msvcrt', types.ModuleType('msvcrt')); "
                f"sys.path.insert(0, {str(SCRIPTS)!r}); import fm")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_msvcrt_lock_waits_until_free(self):
        calls = []

        def locking(fd, mode, n):
            calls.append((mode, n))
            if mode == 1 and len(calls) < 3:
                raise OSError(errno.EACCES, "busy")

        fake = mock.Mock(LK_NBLCK=1, LK_UNLCK=0, locking=locking)
        with mock.patch.object(store, "fcntl", None), mock.patch.object(store, "msvcrt", fake, create=True), \
                open(self.project / "lock", "a") as fh:
            store._lock_file(fh)
            store._unlock_file(fh)
        self.assertEqual(calls, [(1, 1), (1, 1), (1, 1), (0, 1)])

    def test_parallel_processes_lose_no_event(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        before = len(fm.read_events(self.project, fm.active_id(self.project)))
        code = (f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import fm\n"
                f"for i in range(10): fm.log_event({str(self.project)!r}, 'note', {{'n': i}})")
        ps = [subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.PIPE, text=True, encoding="utf-8") for _ in range(4)]
        for p in ps:
            err = p.communicate()[1]
            self.assertEqual(p.returncode, 0, err)
        events = fm.read_events(self.project, fm.active_id(self.project))
        self.assertEqual(len(events), before + 40)
        self.assertEqual([e["i"] for e in events], list(range(len(events))))

    def test_replace_while_a_reader_has_the_file_open(self):
        f = self.project / "x.js"
        f.write_text("old", encoding="utf-8")
        fh = open(f)
        t = threading.Timer(0.2, fh.close)
        t.start()
        store._write_atomic(f, "new")
        t.join()
        self.assertEqual(f.read_text(encoding="utf-8"), "new")


class TestFindPython(unittest.TestCase):
    def test_python_words(self):
        for words, n in ((["python3", "x"], 1), (["/usr/bin/python3.12", "x"], 1), (["python", "x"], 1),
                         ([r"C:\Python312\python.exe", "x"], 1), (["py", "-3", "x"], 2), (["py", "-3.12", "x"], 2),
                         (["py.exe", "x"], 1), (["pytest", "x"], 0), (["pypy", "x"], 0), (["sh", "x"], 0), ([], 0)):
            self.assertEqual(python_words(words), n, words)

    @unittest.skipIf(os.name == "nt", "uses stand-in commands")
    def test_skips_the_store_shortcut(self):
        with tempfile.TemporaryDirectory() as d:
            def put(name, body):
                p = Path(d) / name
                p.write_text("#!/bin/sh\n" + body, encoding="utf-8")
                p.chmod(0o755)
            put("python3", "echo 'Python was not found; run without arguments to install' >&2\nexit 49\n")
            put("python", f'exec "{sys.executable}" "$@"\n')
            env = {"PATH": d, "OS": "Windows_NT"}

            def run():
                return subprocess.run([shutil.which("sh"), str(PYTHON_SH), "-c",
                                       "import sys; print(sys.stdin.read() + sys.argv[1])", "a b"],
                                      input="in ", capture_output=True, text=True, env=env, encoding="utf-8")
            self.assertEqual(run().stdout, "in a b\n")
            put("py", f'[ "$1" = -3 ] || exit 2\nshift\necho launcher\nexec "{sys.executable}" "$@"\n')
            self.assertEqual(run().stdout, "launcher\nin a b\n")
            (Path(d) / "py").unlink()
            (Path(d) / "python").unlink()
            r = run()
            self.assertEqual(r.returncode, 1)
            self.assertIn("python.org", r.stderr)

    def test_the_hook_command_runs(self):
        r = subprocess.run(["sh", str(PYTHON_SH), str(SCRIPTS / "hook.py")], input="{}", capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))


class TestWindowsCommands(unittest.TestCase):
    root, proj = r"C:\Users\Ann (x86)\plugins\f\scripts\fm.py", r"C:\work\my app"

    def guard(self, cmd):
        with mock.patch.object(hook, "WINDOWS", True), \
                mock.patch.object(hook, "__file__", self.root.replace("fm.py", "hook.py")), \
                mock.patch.object(hook, "Path", FakePath):
            return hook.fm_guard({"agent_id": "a"}, {"command": cmd}, "worker-1", FakePath(self.proj))

    def test_worker_may_use_its_queue(self):
        for py in ("python3", "python", "py -3"):
            for root, proj in ((self.root, self.proj), (self.root.replace("\\", "/"), self.proj.replace("\\", "/")),
                               (self.root.replace("C:", "c:"), self.proj)):
                cmd = f'{py} "{root}" --project "{proj}" queue next worker-1'
                self.assertIsNone(self.guard(cmd), cmd)

    def test_everything_else_is_still_refused(self):
        ok = f'py -3 "{self.root}" --project "{self.proj}" queue next worker-1'
        for cmd in (ok + " ; true", ok + " | cat", ok + " \\x", ok.replace("next worker-1", "next worker-2"),
                    ok.replace("queue next worker-1", "off"), ok.replace("py -3", "py -2"), ok.replace("py -3", "sh")):
            self.assertIsNotNone(self.guard(cmd), cmd)


class TestWindowsFolders(unittest.TestCase):
    home = r"C:\Users\Ann"

    def test_home_folder_is_removed_however_it_is_written(self):
        for text in (r"at C:\Users\Ann\x", r"at c:\users\ann\x", "at C:/Users/Ann/x", "at /c/Users/Ann/x", r"at C:\\Users\\Ann\\x"):
            self.assertIn(fm.redact(text, self.home).replace("\\", "/").replace("//", "/"), "at ~/x", text)
        for text in (r"at C:\Users\Annie\x", r"at D:\Users\Ann\x"):
            self.assertEqual(fm.redact(text, self.home), text)

    def test_watched_project_in_a_folder_called_production(self):
        run, root = {"watch": True}, r"C:\production\app"
        for p in (r"C:\production\app\a.json", "C:/production/app/a.json", "/c/production/app/a.json"):
            self.assertIsNone(fm.guard_reason(run, "Read", {"file_path": p}, [], root), p)
            self.assertIsNone(fm.guard_reason(run, "Bash", {"command": f"cat '{p}'"}, [], root), p)
        self.assertIsNotNone(fm.guard_reason(run, "Read", {"file_path": root + r"\.env"}, [], root))
        self.assertIsNotNone(fm.guard_reason(run, "Read", {"file_path": r"C:\production\other\a.json"}, [], root))

    def test_areas_must_be_inside_the_project(self):
        for bad in (r"C:\x\a.py", "C:/x/a.py", "C:a.py"):
            with self.assertRaises(fm.FormationError):
                fm.norm_area(bad)
        self.assertEqual(fm.norm_area("src\\a.py"), "src/a.py")


class FakePath(PureWindowsPath):
    def resolve(self):
        return self


class TestEncoding(ProjectCase):
    def test_output_is_utf8_whatever_the_console_uses(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        with mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}):
            r = subprocess.run([sys.executable, str(REPO / "scripts" / "fm.py"), "--project", str(self.project),
                                "statusline"], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("◆", r.stdout.decode("utf-8"))

    def test_git_paths_in_any_language(self):
        helpers.init_repo(self.project, {"naïve-日本.py": "x = 1\n"})
        r = store._git(self.project, "ls-files", "-z")
        self.assertIn("naïve-日本.py", r.stdout)


if __name__ == "__main__":
    unittest.main()
