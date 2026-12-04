"""The server a command works on: its files and the programs it runs.

Every command reaches the server through a System, never through open() on an absolute path or subprocess
directly. A test gives one with a temporary folder as the root and a recorder for the programs, so a command is
tested with the files it writes and the programs it runs, and the server it runs on is never touched.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import inspect
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

from harbor.core import apache_lock

# The lane a thread works in (System.lanes): its steps are named with it, as Multi action names a site's
_LANE = threading.local()
_PRINT = threading.Lock()
# How many lanes run at once. Each is an SSH login or more: sshd lets 10 wait (MaxStartups), as Multi action found
LANES = 4


def lane():
    return getattr(_LANE, "name", "")


@contextmanager
def in_lane(name):
    before = lane()
    _LANE.name = name
    try:
        yield
    finally:
        _LANE.name = before


@dataclass
class Result:
    returncode: int
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self):
        return self.returncode == 0


class Stop(Exception):
    """A command stops with a message and an exit code, as a script's echo >&2; exit"""

    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


class CommandFailed(Exception):
    def __init__(self, argv, result):
        self.argv = list(argv)
        self.result = result
        detail = (result.stderr or result.stdout).strip()
        super().__init__(f"{' '.join(self.argv)} failed (exit {result.returncode})" + (f": {detail}" if detail else ""))


# The admin runs a command with HARBOR_PROGRESS=1 and shows its steps in a window of their own. They come as an OSC
# sequence, which a terminal does not show, so the command's output reads the same in a terminal.
PROGRESS = "\x1b]7777;harbor;{}\x07"


def progress_wanted():
    return os.environ.get("HARBOR_PROGRESS") == "1"


class System:
    """This server. root is where / is, which is / except in tests."""

    def __init__(self, root="/"):
        self.root = Path(root)

    def path(self, absolute):
        """A path on the server, such as /etc/apache2, under the root"""
        absolute = str(absolute)
        if not absolute.startswith("/"):
            raise ValueError(f"Not an absolute path: {absolute}")
        return self.root / absolute.lstrip("/")

    def run(self, *argv, check=True, capture=False, input=None, env=None, cwd=None):
        """Run a program. Without capture its output goes to the terminal as it comes, as a script's would.
        env adds variables, such as a password a program reads from its environment rather than its arguments.
        cwd is a folder on the server to run it in. A program that changes or reloads Apache waits for any other
        change to it on the server first (harbor/core/apache_lock.py)."""
        argv = [str(item) for item in argv]

        def run():
            try:
                completed = subprocess.run(argv, input=input, text=True, capture_output=capture,
                                           env=os.environ | env if env else None, cwd=self.path(cwd) if cwd else None)
            except FileNotFoundError:
                return Result(127, "", f"{argv[0]}: command not found")
            return Result(completed.returncode, completed.stdout or "", completed.stderr or "")
        result = self.apache_locked(argv, run)
        if check and not result.ok:
            raise CommandFailed(argv, result)
        return result

    def output(self, *argv, check=True, env=None):
        """What a program prints, without its trailing line break"""
        return self.run(*argv, check=check, capture=True, env=env).stdout.rstrip("\n")

    def stream(self, *argv, on_line, input=None):
        """Run a program and hand each line it prints (\\r ends one too, as progress is written) to on_line as it comes.
        Its output and errors as one, the last lines kept in the result's stderr for what is said when it fails"""
        argv = [str(item) for item in argv]
        return self.apache_locked(argv, lambda: self._stream(argv, on_line, input))

    @contextmanager
    def apache_change(self):
        """A change to Apache from its first write to its reload: no other change or reload of Apache on the server in
        between (harbor/core/apache_lock.py). This server's only: under a test's root it holds nothing"""
        if self.root != Path("/"):
            yield
            return
        with apache_lock.held(waiting=lambda: self.say(apache_lock.WAITING)):
            yield

    def apache_locked(self, argv, run):
        """run() holding the server's Apache lock when the program changes or reloads Apache, and Apache running after
        a reload. This server's only: under a test's root the program is run as it is"""
        if self.root != Path("/"):
            return run()
        return apache_lock.locked_run(argv, run, waiting=self.say, stopped=self.warn)

    def _stream(self, argv, on_line, input):
        try:
            process = subprocess.Popen(argv, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT)
        except FileNotFoundError:
            return Result(127, "", f"{argv[0]}: command not found")
        if input is not None:
            process.stdin.write(input.encode())
            process.stdin.close()
        last, pending = [], b""
        while True:
            chunk = process.stdout.read1(65536) if hasattr(process.stdout, "read1") else process.stdout.read(4096)
            if not chunk:
                break
            pending += chunk
            *lines, pending = pending.replace(b"\r", b"\n").split(b"\n")
            for raw in lines:
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    on_line(line)
                    last = (last + [line])[-20:]
        if pending.strip():
            line = pending.decode("utf-8", "replace").strip()
            on_line(line)
            last = (last + [line])[-20:]
        return Result(process.wait(), "", "\n".join(last))

    def detail(self, text, percent=None):
        """How far the step that runs has come (a copy's size and speed, say): shown under it in the admin's window"""
        self.progress({"type": "detail", "text": text, **({"percent": percent} if percent is not None else {})})

    def sleep(self, seconds):
        time.sleep(seconds)

    def which(self, program):
        """Whether a program is installed, as command -v"""
        return shutil.which(program) is not None

    def ask(self, prompt, secret=False):
        """A question in the terminal, as read -r -p. Nothing when there is nobody to answer. A secret is not shown
        (read -s), and stops the command when nobody answers, as the scripts did."""
        try:
            if secret:
                import getpass
                return getpass.getpass(prompt)
            return input(prompt)
        except EOFError:
            if secret:
                print()
                raise Stop("", 1) from None
            return ""

    def interactive(self):
        """Whether someone is at the terminal to answer a question"""
        return sys.stdin.isatty()

    def progress(self, data):
        """An event for the admin's window, named with the lane it came in"""
        if progress_wanted():
            with _PRINT:
                sys.stdout.write(PROGRESS.format(json.dumps({**data, **({"site": lane()} if lane() else {})})))
                sys.stdout.flush()

    def event(self, kind, text):
        self.progress({"type": kind, "text": text})

    def plan(self, steps):
        """The steps the command will take, before it takes the first: the admin's window shows those still to come.
        Each step() then is the next of them; a step that is not in the plan is shown where it comes."""
        self.progress({"type": "plan", "steps": list(steps)})

    def plan_lanes(self, lanes):
        """The steps of each lane ({name: steps}), before any of them starts. Those of "" are in no lane."""
        for name, steps in lanes.items():
            with in_lane(name):
                self.plan(steps)

    def lanes(self, work, items, parallel=True):
        """work(name, item) for each (name, item), several at once (LANES), each in a lane of its own: the admin's
        window shows its steps under it, running, done or failed. Inside Multi action, which runs sites at once already,
        one at a time. What each returned, or the exception it raised, in the order given."""
        def one(entry):
            name, item = entry
            with in_lane(name):
                self.progress({"type": "site", "state": "running"})
                try:
                    result = work(name, item)
                except Exception as error:  # noqa: BLE001  (told by the caller, which knows what it means)
                    self.progress({"type": "site", "state": "failed"})
                    return error
                self.progress({"type": "site", "state": "failed" if result is False else "done"})
                return result
        items = list(items)
        at_once = 1 if not parallel or os.environ.get("HARBOR_MULTI") == "1" else min(LANES, len(items))
        if at_once <= 1:
            return [one(entry) for entry in items]
        with ThreadPoolExecutor(max_workers=at_once) as executor:
            return list(executor.map(one, items))

    def step(self, text):
        """A step of the command: a line of output, and a step in the admin's window"""
        self.event("step", text)
        self.say(text)

    def skip(self, text):
        """A planned step that turned out not to be needed (a site that is gone, say): shown as not taken"""
        self.event("skip", text)

    def finished(self):
        """The command has ended well"""

    def say(self, text):
        with _PRINT:
            print(f"[{lane()}] {text}" if lane() else text, flush=True)

    def warn(self, text):
        self.event("warning", text)
        with _PRINT:
            print(f"[{lane()}] {text}" if lane() else text, file=sys.stderr, flush=True)


class PlanMismatch(AssertionError):
    """In a test: a command's steps are not those it planned, so the admin's window would show them wrong"""


@dataclass
class RecordingSystem(System):
    """A System for tests: files under a temporary root, and programs recorded instead of run.
    answers maps the start of a command line to what it prints and returns, such as {"hostname -f": "web.local"}."""
    root: Path = Path(".")
    answers: dict = field(default_factory=dict)
    commands: list = field(default_factory=list)
    environments: list = field(default_factory=list)
    inputs: list = field(default_factory=list)
    said: list = field(default_factory=list)
    slept: list = field(default_factory=list)
    events: list = field(default_factory=list)
    programs: set = field(default_factory=set)
    replies: list = field(default_factory=list)
    asked: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    planned: bool = False
    warned: bool = False

    def __post_init__(self):
        self.root = Path(self.root)

    def run(self, *argv, check=True, capture=False, input=None, env=None, cwd=None):
        argv = [str(item) for item in argv]
        line = " ".join(argv)
        self.commands.append(line)
        self.environments.append(dict(env or {}))
        self.inputs.append(input)
        # The longest start that fits answers, so "hostname -f" is told from "hostname"
        starts = sorted((start for start in self.answers if line == start or line.startswith(start + " ")), key=len, reverse=True)
        answer = self.answers[starts[0]] if starts else ""
        if callable(answer):
            # An answer that takes two arguments gets what came on stdin too, one that takes three also the variables
            given = len(inspect.signature(answer).parameters)
            answer = answer(argv, input, dict(env or {})) if given == 3 else answer(argv, input) if given == 2 else answer(argv)
        result = answer if isinstance(answer, Result) else Result(0, answer + ("\n" if answer else ""), "")
        if check and not result.ok:
            raise CommandFailed(argv, result)
        return result

    def stream(self, *argv, on_line, input=None):
        """As run, each line of the answer's output handed to on_line; what it says when it fails in stderr"""
        result = self.run(*argv, input=input, check=False, capture=True)
        for line in (result.stdout or "").replace("\r", "\n").splitlines():
            if line.strip():
                on_line(line.strip())
        return result

    def detail(self, text, percent=None):
        self.events.append(("detail", text))

    def sleep(self, seconds):
        self.slept.append(seconds)

    def event(self, kind, text):
        self.events.append((kind, text))

    def plan(self, steps):
        """As the admin's window: a plan made while another runs (a command within a command) comes before the rest of it"""
        self.events.append(("plan", list(steps)))
        self.planned = True
        self.pending[:0] = list(steps)

    def progress(self, data):
        if data.get("type") == "site":
            self.events.append(("site", f"{lane()}: {data['state']}"))

    def plan_lanes(self, lanes):
        """As the admin's window: each lane's steps, in the order the lanes come"""
        self.plan([step for steps in lanes.values() for step in steps])

    def lanes(self, work, items, parallel=True):
        """One at a time, so a test sees the same order each time"""
        return super().lanes(work, items, parallel=False)

    def step(self, text):
        """Once a command has a plan, each step is the next of it"""
        if not self.planned:
            raise PlanMismatch(f"Step {text!r} comes without a plan: the admin's window cannot show it from the start")
        if self.planned:
            # After a warning (one of several sites failed, say) the steps before this one were not taken, as the window shows
            if self.warned and text in self.pending:
                del self.pending[:self.pending.index(text)]
            if not self.pending or self.pending[0] != text:
                raise PlanMismatch(f"Step {text!r} is not the next of the plan, which has {self.pending!r} still to come")
            self.pending.pop(0)
            self.warned = False
        super().step(text)

    def skip(self, text):
        if self.planned:
            if not self.pending or self.pending[0] != text:
                raise PlanMismatch(f"Skipped {text!r} is not the next of the plan, which has {self.pending!r} still to come")
            self.pending.pop(0)
        self.events.append(("skip", text))

    def finished(self):
        if self.pending:
            raise PlanMismatch(f"The command ended well without the steps it planned: {self.pending!r}")

    def which(self, program):
        return program in self.programs

    def interactive(self):
        return bool(self.replies)

    def ask(self, prompt, secret=False):
        self.asked.append(prompt)
        if not self.replies and secret:
            raise Stop("", 1)
        return self.replies.pop(0) if self.replies else ""

    def say(self, text):
        self.said.append(text)

    def warn(self, text):
        self.warned = True
        self.said.append(text)
