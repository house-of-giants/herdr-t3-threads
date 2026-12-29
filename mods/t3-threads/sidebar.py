#!/usr/bin/env python3
"""Show the active T3 Code threads in Herdr's list of agents.

usage: sidebar.py [--data DIRECTORY] [--url ADDRESS]

Run it in a tab of Herdr, on the machine that has T3 Code. The tab becomes the agent "T3 threads".
Each active thread gets a row below the agent that started it, or below this tab. Close the tab or
press Ctrl+C to stop it. All rows then go away.

A row is a small terminal that this program starts in herdr-core. Its program is `cat`, which prints
what comes through a pipe. This program has the only other end of the pipe. Thus each row ends when
this program ends, also after `kill -9`, and this program never needs to end another terminal.

Herdr does not keep a link that a terminal printed before the person opened it. Thus a second `cat`
in each row sends the focus reports of the terminal back, and the rows then print their text again.
"""
import argparse
import fcntl
import json
import os
import re
import select
import shlex
import shutil
import signal
import socket
import sys
import tempfile
import termios
import time
import unicodedata
import urllib.parse
from datetime import datetime, timezone

import reader
import threads

POLL = 5  # Seconds between two reads.
OLD = 12  # Seconds after which the last good answer is too old to show.
ENDING = 1  # Seconds to wait for the end of a row. herdr-core needs half a second if a program ignores its signal.

WORDS = {"needs_you": "Needs you", "working": "Working", "waiting": "Waiting", "failed": "Failed",
         "done": "Done", "stopped": "Stopped", "unknown": "Unknown"}
# The states of Herdr for a row. Herdr shows `blocked` and `error` as "Needs you". All other rows are idle.
STATES = {"needs_you": "blocked", "working": "working", "failed": "error"}

# The shell opens the pipe for both directions first, because that never waits. If this program is gone
# at that time, `cat` finds the end of the pipe at once.
ROW = 'exec 4<>"$1" 3<"$1" 4>&- 5<>"$2"; stty -echo -icanon -ixon; cat </dev/tty >&5 & exec cat <&3'
PROGRAM, LABEL = "T3 thread", "t3-threads"  # The name of the program of a row, and the label of its terminal.
FOCUS_REPORTS, FOCUS = "\x1b[?1004h", b"\x1b[I"

NAME_LENGTH = 32  # The limit of herdr-core.
LONG = 10000  # The longest title in a preview.
TRIES = 5  # How many names to try for a row.


class CoreError(Exception):
    """herdr-core refused a call. `kind` is its name for the reason."""

    def __init__(self, error):
        super().__init__(error.get("message"))
        self.kind = (error.get("data") or {}).get("kind")


class Core:
    """The connection to herdr-core. It has two calls: list the terminals, and start a row."""

    def __init__(self, path):
        self.path = path
        self.stream = None

    def call(self, method, **params):
        """Make one call. An error of the connection is an OSError, and the next call connects again."""
        try:
            if not self.stream:
                with socket.socket(socket.AF_UNIX) as connection:
                    connection.settimeout(10)
                    connection.connect(self.path)
                    self.stream = connection.makefile("rwb")
            request = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
            self.stream.write(json.dumps(request).encode() + b"\n")
            self.stream.flush()
            line = self.stream.readline()
            if not line.endswith(b"\n"):
                raise ConnectionError("herdr-core closed the connection")
            answer = json.loads(line)
        except (OSError, ValueError) as error:
            self.stream = None
            raise ConnectionError(f"no answer from herdr-core: {error}") from error
        if "error" in answer:
            raise CoreError(answer["error"])
        return answer["result"]

    def terminals(self):
        """Give the live terminals of this machine as {address: terminal}. On another machine, it is `machine/t7`."""
        return {each["address"]: each for each in self.call("terminal.list")["terminals"]
                if each["state"] == "live" and "/" not in each["address"]}

    def start(self, name, parent, pipes, thread_id):
        # `rm` removes the terminal when it ends. `no_notify` keeps notes about it out of the agent.
        return self.call("terminal.run", argv=["sh", "-c", ROW, PROGRAM, *pipes], name=name, parent=parent,
                         labels={LABEL: thread_id}, no_notify=True, rm=True)


def described(terminal):
    """Give a terminal of herdr-core in the form that threads.py needs."""
    program, status = terminal.get("foreground") or {}, terminal.get("status") or {}
    return {"address": terminal["address"], "agent": status.get("app"), "pid": program.get("pid"),
            "argv": program.get("argv") or [], "created": terminal["created_ms"], "parent": terminal["parent"],
            # Herdr lists a terminal that has a place in a tab and a program that reports a status.
            "listed": bool(status and terminal["labels"].get("herdr.tab"))}


def agent_in(terminal):
    """Give the agent in a terminal and the number of its process."""
    return (terminal.get("status") or {}).get("app"), (terminal.get("foreground") or {}).get("pid")


def thread_of(terminal):
    """Give the thread of a row, or None if the terminal is not a row. A shell in the place of a row keeps the label."""
    return terminal["labels"].get(LABEL) if terminal["argv"][3:4] == [PROGRAM] else None


def slug(text):
    """Give the letters, digits and hyphens of a text that a name can have. Cut a long text between two words."""
    plain = unicodedata.normalize("NFKD", text.casefold()).encode("ascii", "ignore").decode()
    words = "-".join(re.findall(r"[a-z0-9]+", plain.replace("'", "")))
    if len(words) <= NAME_LENGTH:
        return words
    return words[:NAME_LENGTH + 1].rpartition("-")[0] or words[:NAME_LENGTH]


def name_of(thread, taken):
    """Give a name for the row of a thread that no other live terminal has."""
    letters = [sign for sign in unicodedata.normalize("NFKD", thread["title"]) if sign.isalpha()]
    name = slug(thread["title"])
    # Without most of its letters, a title has no meaning. Then the project says more.
    if not name or sum(sign.isascii() for sign in letters) * 2 < len(letters):
        project = slug(thread["project"] or "")[:NAME_LENGTH - 7].rstrip("-")
        name = f"{project}-thread" if project else "thread"
    if re.fullmatch(r"t[0-9][0-9a-z]*", name):  # herdr-core keeps this form for addresses.
        name = f"thread-{name}"[:NAME_LENGTH]
    number, free = 1, name
    while free in taken:
        number += 1
        free = f"{name[:NAME_LENGTH - len(str(number)) - 1].rstrip('-')}-{number}"
    return free


def age_of(stamp, now):
    """Say how long ago a T3 time was, or None."""
    then = reader.time_of(stamp)
    if not then:
        return None
    minutes = int((now - then).total_seconds() // 60)
    if minutes < 1:
        return "less than a minute"
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes // 60
    return f"{hours} h" if hours < 24 else "1 day" if hours < 48 else f"{hours // 24} days"


def links_of(thread, document, url):
    """Give the links that open a thread, as (text, address)."""
    path = f"{urllib.parse.quote(document['environment'], safe='')}/{urllib.parse.quote(thread['id'], safe='')}"
    if url:
        return [("Open in T3 Code", f"{url.rstrip('/')}/{path}")]
    app = f"t3code://threads/{path}"
    # Without the desktop app here, it can still be on the computer that shows Herdr.
    if document["app"] or not document["origin"]:
        return [("Open in T3 Code", app)]
    return [("Open in the T3 Code app", app),
            ("Open in a browser on this machine", f"{document['origin'].rstrip('/')}/{path}")]


def report(state):
    """Give the sequence that tells Herdr the state of a terminal (OSC 7501)."""
    return f"\x1b]7501;state={state}:app=t3\x1b\\"


def page(*lines):
    """Give the sequence that shows only these lines, without a cursor."""
    return "\x1b[?25l\x1b[H\x1b[2J\x1b[3J" + "\n".join(lines)


def preview(thread, document, url, now):
    """Give the text of a row. reader.py made the title and the project safe for a terminal."""
    facts = [("Status", WORDS[thread["status"]]), ("For", age_of(thread["since"], now)), ("Project", thread["project"])]
    title = thread["title"]
    title = title if len(title) <= LONG else title[:LONG] + "…"
    return FOCUS_REPORTS + page(f"\x1b[1m{title}\x1b[22m", "",
                *(f"\x1b[2m{name:9}\x1b[22m{value}" for name, value in facts if value), "",
                *(f"\x1b]8;;{address}\x1b\\\x1b[4m{text}\x1b[24m\x1b]8;;\x1b\\" for text, address in
                  links_of(thread, document, url)),
                "\x1b[2mTo open a link, hold Ctrl and click it. On a Mac, hold Cmd.\x1b[22m")


class Pipe:
    """A pipe with a name. The programs of the rows open it."""

    def __init__(self, folder, number):
        self.path = os.path.join(folder, str(number))
        os.mkfifo(self.path, 0o600)
        self.end = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)  # Both directions, because that never waits.

    def close(self):
        os.close(self.end)
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass  # Another program removed the folder.


class Row:
    """One row that this program started."""

    def __init__(self, pipe):
        self.pipe = pipe
        self.is_live = False  # True after herdr-core has the first state of the row. Before that, its start can fail.
        self.state = self.text = None  # What the row must show.
        self.sent_state = None
        self.is_due = False  # True if the pipe must still get the text from its first byte.
        self.rest = b""  # The part of a text that the pipe did not take yet.

    def is_in(self, terminals):
        """Tell if the terminal of the row still has the program of this row. The number is None while herdr-core starts it."""
        own = terminals.get(self.address)
        return bool(own and own["pid"] == self.pid)

    def show(self, state, text):
        """Send only a change. Each text that a terminal prints makes work for Herdr."""
        if (state, text) != (self.state, self.text):
            self.state, self.text = state, text
            self.show_again()

    def show_again(self):
        self.is_due = True
        self.send()

    def send(self):
        """Write what the pipe takes now. A text that started must end first, because it can stop in a control sequence."""
        while self.rest or self.is_due:
            if not self.rest:
                change = report(self.state) if self.state != self.sent_state else ""
                self.rest, self.sent_state, self.is_due = (change + self.text).encode(), self.state, False
            try:
                self.rest = self.rest[os.write(self.pipe.end, self.rest):]
            except BlockingIOError:
                return  # The pipe is full. Sidebar.wait sends the rest.


def version_of(thread):
    """Give the part of a thread that must change before a closed row comes back."""
    return thread["status"], thread["since"], thread["asked"]


class Sidebar:
    """Keep one row for each active thread."""

    def __init__(self, core, address, folder):
        self.core, self.address, self.folder = core, address, folder
        self.focus = Pipe(folder, 0)  # All rows write their focus reports here.
        self.keys = b""  # The end of the last read, because a report can come in two reads.
        self.rows = {}  # {thread id: Row}
        self.names = {}  # {thread id: name}. A name stays the same while the thread is active.
        self.closed = {}  # {thread id: version}. The rows that the person closed.
        self.ending = {}  # {thread id: Row}. These rows have no pipe, but herdr-core can still have them.
        self.missing = None  # The reason why a thread has no row after the last update.
        self.started = 0

    def notice_ends(self, terminals):
        """Forget the rows that ended. If the agent of a row still runs, the person closed the row.

        A row that ended before herdr-core had its first state is a failed start. The next read tries again.
        """
        self.ending = {thread_id: row for thread_id, row in self.ending.items() if row.is_in(terminals)}
        for thread_id, row in list(self.rows.items()):
            if row.is_in(terminals):
                row.is_live = row.is_live or bool(terminals[row.address]["status"])
                continue
            parent = terminals.get(row.parent)
            if not row.is_live:
                self.missing = "its row ended directly after the start"
            elif parent and parent["pid"] == row.parent_pid:
                self.closed[thread_id] = row.version
            self.rows.pop(thread_id).pipe.close()

    def end(self, thread_id):
        row = self.ending[thread_id] = self.rows.pop(thread_id)
        row.pipe.close()

    def end_uncertain(self, terminals):
        """After a failed read, end each row whose agent has another program in its terminal now."""
        for thread_id, row in list(self.rows.items()):
            parent = terminals.get(row.parent)
            if parent and row.parent != self.address and agent_in(parent) != row.agent:
                self.end(thread_id)

    def clear(self):
        for thread_id in list(self.rows):
            self.end(thread_id)

    def wait(self, seconds):
        """Wait for the next read. In this time, send the rest of each text that a pipe did not take completely.

        If the person opens a row, print the rows again.
        """
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            full = {row.pipe.end: row for row in self.rows.values() if row.rest}
            keys, free, _ = select.select([self.focus.end], list(full), [], left)
            for each in free:
                full[each].send()
            if keys:
                keys = self.keys + os.read(self.focus.end, 4096)
                self.keys = keys[1 - len(FOCUS):]  # This is shorter than a report. Thus no report counts two times.
                if FOCUS in keys:
                    for row in self.rows.values():
                        row.show_again()

    def wait_for_ends(self, terminals):
        """Wait a short time until herdr-core has none of the rows that this program ended. Give its terminals."""
        end = time.monotonic() + ENDING
        while self.ending:
            terminals = self.core.terminals()
            self.notice_ends(terminals)
            if not self.ending or time.monotonic() > end:
                break
            time.sleep(0.05)
        return terminals

    def wait_for_starts(self):
        """Wait a short time until herdr-core has the first state of each new row, or until the row ended."""
        end = time.monotonic() + ENDING
        while not all(row.is_live for row in self.rows.values()):
            if time.monotonic() > end:
                self.missing = "its row did not start in time"
                break
            time.sleep(0.02)
            self.notice_ends(self.core.terminals())

    def update(self, active, terminals, show):
        """Make the rows the same as the active threads. `show` gives the text of a thread."""
        listed = {thread["id"]: thread for thread in active}
        self.closed = {each: version for each, version in self.closed.items()
                       if each in listed and version_of(listed[each]) == version}
        self.names = {each: name for each, name in self.names.items() if each in listed}
        for thread_id, row in list(self.rows.items()):
            thread = listed.get(thread_id)
            if not thread or (thread["agent"] or self.address) != row.parent:
                self.end(thread_id)  # herdr-core cannot give a terminal another parent.
        terminals = self.wait_for_ends(terminals)
        self.missing = None
        for thread in active:
            if thread["id"] in self.closed:
                continue
            row = self.rows.get(thread["id"]) or self.start(thread, terminals)
            if row:
                row.version, row.agent = version_of(thread), agent_in(terminals.get(row.parent, {}))
                row.show(STATES.get(thread["status"], "idle"), show(thread))
        self.wait_for_starts()

    def start(self, thread, terminals):
        """Start the row of a thread. If that is not possible now, give None and keep the reason."""
        parent = terminals.get(thread["agent"] or self.address)
        if thread["id"] in map(thread_of, terminals.values()) or not parent:
            # A second row for the same thread is worse than no row until the next read.
            self.missing = "its old row did not end" if parent else "its agent ended"
            return None
        self.started += 1
        row = Row(Pipe(self.folder, self.started))
        taken = {each["name"] for each in terminals.values()} | set(self.names.values())
        name = self.names.get(thread["id"]) or name_of(thread, taken)
        for _ in range(TRIES):
            try:
                own = self.core.start(name, parent["address"], (row.pipe.path, self.focus.path), thread["id"])
            except (CoreError, OSError) as error:
                reason = reader.clean(str(error))
                if getattr(error, "kind", None) != "name_taken":
                    break
                taken.add(name)  # Another program has it.
                name = name_of(thread, taken)
            else:
                row.address, row.pid, row.parent, row.parent_pid = own["address"], own["pid"], parent["address"], parent["pid"]
                self.names[thread["id"]], self.rows[thread["id"]] = name, row
                return row
        self.missing = reason
        row.pipe.close()
        return None


def problem_of(document):
    """Give the reason why there are no rows, as (state of the T3 agent, title, text), or None."""
    if document["state"] == "not_found":
        return "error", "T3 Code not found", f"There is no T3 Code data in {reader.clean(document['data'])}. Use --data to name the directory."
    if document["state"] == "unsupported":
        version = f"T3 Code {document['version']}" if document.get("version") else "this T3 Code version"
        return "error", "T3 Code version not supported", f"This program cannot read the data of {version}: {document['reason']}. Look for an update."
    if document["running"] is False:
        # Herdr shows `done` until the person looks at the tab. A stop is news, but not a question.
        return "done", "T3 Code is not running", "The threads show again when T3 Code runs."
    return None


def summary_of(active):
    urgent = sum(thread["status"] == "needs_you" for thread in active)
    count = f"{len(active)} active thread{'' if len(active) == 1 else 's'}"
    return f"{count}, {urgent} need{'s' if urgent == 1 else ''} you." if urgent else f"{count}."


class Tab:
    """The tab of this program. It is the agent "T3 threads" in Herdr."""

    def __init__(self, command):
        self.command, self.state, self.shown = command, None, None

    def show(self, state, title, text):
        lines = page(f"\x1b[1m{title}\x1b[22m", text, "", "To stop, close this tab or press Ctrl+C. The rows then go away.",
                     "After a restart of the computer, start it again:", f"  {self.command}")
        if (state, lines) == (self.state, self.shown):
            return
        # Herdr shows `done` only after `working`.
        states = "" if state == self.state else report("working") + report(state) if state == "done" else report(state)
        self.state, self.shown = state, lines
        print(f"\x1b]0;{title}\x07{states}{lines}", end="", flush=True)


def wait_for_old_rows(core, tab, folder):
    """Wait until herdr-core has no row of an earlier program, because a thread must not have two rows.

    They normally end in less than a second. If something removed the folder of that program, it ends after its next read.
    """
    start = time.monotonic()
    while True:
        folder.check()
        reason = "Herdr still has rows of an earlier program. If another tab shows T3 threads, close it."
        try:
            if not any(map(thread_of, core.terminals().values())):
                return
        except (CoreError, OSError) as error:
            reason = reader.clean(str(error))
        is_long = time.monotonic() - start > 2 * ENDING
        if is_long:
            tab.show("idle", "Waiting for old rows", reason)
        time.sleep(ENDING if is_long else 0.05)


def run(core, sidebar, tab, options, folder):
    good = full = time.monotonic()  # The times of the last good read, and of the last update without a missing row.
    while True:
        folder.check()
        terminals = {}
        try:
            terminals = core.terminals()
            sidebar.notice_ends(terminals)
            document = threads.read(options.data, [described(each) for each in terminals.values()])
            problem = problem_of(document)
            if problem:
                sidebar.clear()
            else:
                now = datetime.now(timezone.utc)
                sidebar.update(document["threads"], terminals, lambda thread: preview(thread, document, options.url, now))
        except (CoreError, *threads.ERRORS) as error:
            sidebar.end_uncertain(terminals)
            if time.monotonic() - good > OLD:
                sidebar.clear()
                tab.show("error", "Cannot read T3 Code", f"{type(error).__name__}: {reader.clean(str(error))}")
        else:
            good = time.monotonic()
            if problem or not sidebar.missing:
                full = good
            if good - full > OLD:
                problem = "error", "A thread has no row", f"Herdr cannot show each active thread: {sidebar.missing}."
            tab.show(*(problem or ("idle", "T3 threads", summary_of(document["threads"]))))
        sidebar.wait(POLL)


def web_address(text):
    if not re.fullmatch(r"https?://[^/?#\s]+(/[^?#\s]*)?", text) or reader.clean(text) != text:
        raise argparse.ArgumentTypeError('use the address of T3 Code, for example https://t3.example.com, without "?" or "#"')
    return text


class Folder:
    """The folder for the pipes of this Herdr session, and its lock. A second program cannot get the lock.

    The system removes the lock when this program ends, also after `kill -9`.
    """

    def __init__(self, session, address):
        self.path = os.path.join(os.path.expanduser(reader.RECORDS), "sidebar-" + urllib.parse.quote(session, safe=""))
        os.makedirs(self.path, mode=0o700, exist_ok=True)
        self.lock = open(os.path.join(self.path, "lock"), "a+", encoding="utf-8")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock.seek(0)
            sys.exit(f"The T3 threads already have a tab. It is terminal {reader.clean(self.lock.read())}. Close it first.")
        self.lock.truncate(0)
        self.lock.write(address)
        self.lock.flush()
        for name in os.listdir(self.path):
            if name.startswith("pipes-"):
                shutil.rmtree(os.path.join(self.path, name))  # A program that ended with `kill -9` left its pipes.
        # Each program has its own folder. Thus it can never remove a pipe of another program.
        self.pipes = tempfile.mkdtemp(prefix="pipes-", dir=self.path)

    def check(self):
        """End the program if its lock is gone, because a second program can then start."""
        try:
            is_there = os.path.samestat(os.stat(self.lock.name), os.fstat(self.lock.fileno()))
        except FileNotFoundError:
            is_there = False
        if not is_there:
            sys.exit(f"Something removed {self.path}, which this program needs. Start it again.")


class Keys:
    """The keys of the tab. Ctrl+S and Ctrl+Z must not stop this program, because its rows would then be out of date."""

    def __enter__(self):
        for number in (signal.SIGTSTP, signal.SIGTTOU):  # SIGTTOU stops a background program that changes the keys.
            signal.signal(number, signal.SIG_IGN)
        try:
            self.old = termios.tcgetattr(0)
            termios.tcsetattr(0, termios.TCSANOW, [self.old[0] & ~termios.IXON, *self.old[1:]])
        except termios.error:
            self.old = None  # The input is not a terminal.

    def __exit__(self, *_):
        try:
            if self.old:
                termios.tcsetattr(0, termios.TCSANOW, self.old)
        except termios.error:
            pass  # The tab is closed.


def command_of(path, data, url, home):
    """Give the command that starts this program again, from each folder and in each shell."""
    options = [*(["--data", os.path.abspath(os.path.expanduser(data))] if data else []), *(["--url", url] if url else [])]
    shown = lambda text: "~/" + shlex.quote(text[len(home) + 1:]) if text.startswith(home + "/") else shlex.quote(text)
    return " ".join(["python3", shown(path), *map(shown, options)])


def main():
    parser = argparse.ArgumentParser(description="Show the active T3 Code threads in Herdr's list of agents.")
    parser.add_argument("--data", metavar="DIRECTORY", help="the T3 Code data directory, by default T3CODE_HOME or ~/.t3")
    parser.add_argument("--url", metavar="ADDRESS", type=web_address,
                        help="open threads at this address of T3 Code, and not in its desktop app")
    options = parser.parse_args()
    address, path = os.environ.get("HC_TERMINAL_ID"), os.environ.get("HC_TERMINAL_SOCKET")
    if not address or not path:
        sys.exit("Run this command in a tab of Herdr, on the machine that has T3 Code.")
    core = Core(path)
    try:
        own = core.terminals().get(address)
    except (CoreError, OSError) as error:
        sys.exit(str(error))
    if not own or not own["labels"].get("herdr.tab"):
        sys.exit("This terminal is not in a tab of Herdr. Open a new tab, and run the command there.")
    folder = Folder(os.environ.get("HC_SESSION") or "default", address)
    for ending in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, lambda *_: sys.exit(0))
    sidebar = Sidebar(core, address, folder.pipes)
    command = command_of(os.path.abspath(__file__), options.data or os.environ.get("T3CODE_HOME"), options.url,
                         os.path.expanduser("~"))
    tab = Tab(" ".join(map(reader.clean, command.split(" "))))  # A name of a directory can have two spaces together.
    try:
        with Keys():
            wait_for_old_rows(core, tab, folder)
            run(core, sidebar, tab, options, folder)
    finally:
        sidebar.clear()
        sidebar.focus.close()
        shutil.rmtree(folder.pipes, ignore_errors=True)
        try:
            # The tab can still have a shell. It must not look like a list that runs.
            print(f"\x1b]0;\x07{report('idle')}{page()}\x1b[?25h", end="", flush=True)
        except OSError:
            pass  # The tab is closed.


if __name__ == "__main__":
    main()
