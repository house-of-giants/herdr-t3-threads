#!/usr/bin/env python3
"""Show the active T3 Code threads in Herdr's list of agents.

usage: sidebar.py setup [--data DIRECTORY] [--url ADDRESS] [--no-detect]
       sidebar.py status | tab | remove
       sidebar.py run [--data DIRECTORY] [--url ADDRESS] [--no-detect]

  setup   start the program in the background, now and after each login
  status  say what the program does now, and its last problem
  tab     show the threads that have no agent in Herdr below this tab of Herdr
  remove  stop the program, and undo `setup`
  run     be the program. `setup` makes a service that runs this command

Use it on the machine that has T3 Code. Each active thread gets a row below the agent that started
it, but not the older finished ones. The program needs no tab. Herdr shows a row only below an agent
that has a tab. Thus the other threads need a tab with the command `tab`. That tab is the agent "T3 threads".

A row is a small terminal that this program starts in herdr-core. Its program is `cat`, which prints
what comes through a pipe. This program has the only other end of the pipe. Thus each row ends when
this program ends, also after `kill -9`, and this program never needs to end another terminal.

Herdr does not keep a link that a terminal printed before the person opened it. Thus a second `cat`
in each row sends the focus reports of the terminal back, and the row then prints its text again.

Herdr shows the rows below an agent in the order of their starts, and no call changes that order. Thus a
row moves only when it ends and starts again. `Sidebar.reorder` has the rules that keep this rare.
"""
import argparse
import fcntl
import glob
import json
import os
import re
import resource
import select
import shlex
import shutil
import signal
import socket
import sys
import tempfile
import termios
import threading
import time
import unicodedata
import urllib.parse
from datetime import datetime, timedelta, timezone

import finder
import reader
import service
import threads

POLL = 5  # Seconds between two reads.
OLD = 12  # Seconds after which the last good answer is too old to show.
ANSWER = 3  # Seconds to wait for an answer of herdr-core.
CRASHED = "The program had an error and ended"
STARTING, WAITING = "Starting", "Waiting for old rows"
WAIT = 5  # Seconds that `setup` waits for the first read.
LOOK = 1  # Seconds between two looks of the tab at the status.
PAUSE = 60  # Seconds between two moves of rows below the same agent.
ENDING = 1  # Seconds to wait for the end of a row. herdr-core needs half a second if a program ignores its signal.

WORDS = {"needs_you": "Needs you", "working": "Working", "waiting": "Waiting", "failed": "Failed",
         "done": "Done", "stopped": "Stopped", "unknown": "Unknown"}
# The states of Herdr for a row. Herdr shows `blocked` and `error` as "Needs you". All other rows are idle.
STATES = {"needs_you": "blocked", "working": "working", "failed": "error"}

# The place of a status below its agent. The panel has the same order, in model.js.
FINISHED = 3
PLACES = {"needs_you": 0, "failed": 0, "working": 1, "waiting": 2, "done": FINISHED, "stopped": FINISHED, "unknown": FINISHED}
# A finished thread has a row only for this time after the end of its last run, and only the newest ones below each agent.
# All other threads always have a row, because nobody saw a failure or a question that goes away by itself.
SHOWN_FOR, SHOWN = timedelta(hours=24), 5

# The shell opens the pipe for both directions first, because that never waits. If this program is gone
# at that time, `cat` finds the end of the pipe at once.
ROW = 'exec 4<>"$1" 3<"$1" 4>&- 5<>"$2"; stty -echo -icanon -ixon; "$3" </dev/tty >&5 & exec "$3" <&3'
# Ubuntu 26.04 has two programs. `gnucat` needs about a tenth of the memory of its `cat`.
CAT = shutil.which("gnucat") or "cat"
PROGRAM, LABEL = "T3 thread", "t3-threads"  # The name of the program of a row, and the label of its terminal.
HERE = os.path.dirname(os.path.realpath(__file__)) if "__file__" in globals() else None  # The panel has no file for its source.
FOCUS_REPORTS = "\x1b[?1004h"
# A question about images. herdr-core cannot answer it, but each Herdr window that shows the row does.
QUESTION = "\x1b_Gi=1,s=1,v=1,a=q,t=d,f=24;AAAA\x1b\\"
HEARD = re.compile(rb"\x1b\[([IO])|\x1b_Gi=1;")  # The row got the focus or lost it, or a window answered the question.

NAME_LENGTH = 32  # The limit of herdr-core.
LONG = 10000  # The longest title in a preview.
TRIES = 5  # How many names to try for a row.
FILES = 4096  # How many files the program can have open. Each row needs two, and the normal limit is 1024 or lower.
MOST = 1024  # `select` fails for a file with this number or a higher one. With 500 rows, a program can have such files.


class CoreError(Exception):
    """herdr-core refused a call. `kind` is its name for the reason."""

    def __init__(self, error):
        super().__init__(error.get("message"))
        self.kind = (error.get("data") or {}).get("kind")


class Core:
    """The connection to herdr-core. It has two calls: list the terminals, and start a row."""

    def __init__(self, path):
        self.path = path
        self.connection = None
        self.until = float("inf")  # The time when each call must have its answer, because the rows are too old then.

    def call(self, method, **params):
        """Make one call. An error of the connection is an OSError, and the next call connects again."""
        end = min(time.monotonic() + ANSWER, self.until)
        request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode() + b"\n"
        line = b""
        try:
            if not self.connection:
                self.connection = socket.socket(socket.AF_UNIX)
                self.wait_until(end)
                self.connection.connect(self.path)
            self.wait_until(end)
            self.connection.sendall(request)
            while not line.endswith(b"\n"):
                self.wait_until(end)
                part = self.connection.recv(1 << 20)
                if not part:
                    raise ConnectionError("herdr-core closed the connection")
                line += part
            answer = json.loads(line)
        except (OSError, ValueError) as error:
            self.close()
            raise ConnectionError(f"no answer from herdr-core: {error}") from error
        if "error" in answer:
            raise CoreError(answer["error"])
        return answer["result"]

    def wait_until(self, end):
        """Let the next step of a call wait only until this time. An answer can come in many parts."""
        left = end - time.monotonic()
        if left <= 0:
            raise TimeoutError("timed out")
        self.connection.settimeout(left)

    def close(self):
        """Close the connection. An answer that comes late must not be the answer of the next call."""
        if self.connection:
            self.connection.close()
            self.connection = None

    def terminals(self):
        """Give the live terminals of this machine as {address: terminal}. On another machine, it is `machine/t7`."""
        return {each["address"]: each for each in self.call("terminal.list")["terminals"]
                if each["state"] == "live" and "/" not in each["address"]}

    def start(self, name, parent, pipes, thread_id):
        # `rm` removes the terminal when it ends. `no_notify` keeps notes about it out of the agent.
        return self.call("terminal.run", argv=["sh", "-c", ROW, PROGRAM, *pipes, CAT], name=name, parent=parent,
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

    def __init__(self, pipe, keys, number):
        self.pipe, self.keys = pipe, keys  # `keys` gets what the terminal sends to its program.
        self.number = number  # A row with a higher number started later. Herdr shows it below the others.
        self.heard = b""  # The end of the last read of `keys`, because a report can come in two reads.
        self.is_open = False  # True if the person opened the row and did not close it.
        self.size = None  # The size of the terminal. Each program that shows a terminal changes it.
        self.asks = self.asked = False  # The question must go out, and it went out.
        self.answered = False  # True if a window showed the row after the question.
        self.is_kept = False  # True if the row has a pane of its own.
        self.is_live = False  # True after herdr-core has the first state of the row. Before that, its start can fail.
        self.state = self.text = None  # What the row must show.
        self.sent_state = None
        self.is_due = False  # True if the pipe must still get the text from its first byte.
        self.rest = b""  # The part of a text that the pipe did not take yet.

    def is_in(self, terminals):
        """Tell if the terminal of the row still has the program of this row. The number is None while herdr-core starts it."""
        own = terminals.get(self.address)
        return bool(own and own["pid"] == self.pid)

    def close(self):
        """End the programs of the row."""
        self.pipe.close()
        self.keys.close()

    def look_at(self, own):
        """Take the new facts from the terminal of the row."""
        self.is_live = self.is_live or bool(own["status"])
        # Herdr gives a pane to a terminal that the person keeps.
        self.is_kept = bool(own.get("keep") or own["labels"].get("herdr.tab"))
        size = own.get("cols"), own.get("rows")
        if self.size not in (None, size):
            self.is_open = True  # `hc attach` in a simple terminal gives no other sign.
        self.size = size

    def hear(self):
        """Read what the terminal sent, without a wait. Tell if the person opened the row."""
        try:
            self.heard += os.read(self.keys.end, 4096)
        except BlockingIOError:
            return False
        was_opened, end = False, 0
        for found in HEARD.finditer(self.heard):
            end = found.end()
            # A window can still show a row that lost the focus, for example behind a dialog. Only a new question tells.
            self.answered = True
            if found[1]:
                self.is_open = found[1] == b"I"
                was_opened = was_opened or self.is_open
                self.size = None  # The size can change until the row is closed.
        self.heard = self.heard[end:][-8:]  # No part of a report is longer.
        return was_opened

    def ask(self):
        """Ask the windows that show the row for an answer. Only a read much later knows that there is none."""
        self.asks, self.asked, self.answered = True, True, False
        self.send()

    def can_move(self):
        """Tell if nobody shows the row, so that it can end and start again."""
        return not (self.is_kept or self.is_open or self.answered)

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
        while self.rest or self.is_due or self.asks:
            if not self.rest:
                change = report(self.state) if self.state != self.sent_state else ""
                text = change + (self.text if self.is_due else "") + (QUESTION if self.asks else "")
                self.rest, self.sent_state, self.is_due, self.asks = text.encode(), self.state, False, False
            try:
                self.rest = self.rest[os.write(self.pipe.end, self.rest):]
            except BlockingIOError:
                return  # The pipe is full. Sidebar.wait sends the rest.


def version_of(thread):
    """Give the part of a thread that must change before a closed row comes back."""
    return thread["status"], thread["since"], thread["asked"]


def time_in(thread, now):
    """Give the time of the last change of a thread. A time after now counts as now, and an unknown time is the oldest one."""
    moment = reader.time_of(thread["since"])
    return min(moment, now) if moment else datetime.min.replace(tzinfo=timezone.utc)


def short_list(active, now):
    """Give the threads that have a row: all that are not finished, and the newest finished ones of each agent.

    The threads without an agent are one group. An unknown time does not hide a thread.
    """
    finished = {}
    for thread in active:
        if PLACES[thread["status"]] == FINISHED and (not reader.time_of(thread["since"]) or now - time_in(thread, now) <= SHOWN_FOR):
            finished.setdefault(thread["agent"], []).append(thread)
    newest = {thread["id"] for group in finished.values()
              for thread in sorted(group, key=lambda each: time_in(each, now), reverse=True)[:SHOWN]}
    return [thread for thread in active if PLACES[thread["status"]] != FINISHED or thread["id"] in newest]


class Sidebar:
    """Keep one row for each thread of the short list."""

    def __init__(self, core, folder):
        self.core, self.folder = core, folder
        self.tab = None  # The address of the tab for the threads without an agent, if it is open.
        self.rows = {}  # {thread id: Row}
        self.names = {}  # {thread id: name}. A name stays the same while the thread is active.
        self.closed = {}  # {thread id: version}. The rows that the person closed.
        self.ending = {}  # {thread id: Row}. These rows have no pipe, but herdr-core can still have them.
        self.missing = None  # The reason why a thread has no row after the last update.
        self.started = 0
        self.places = {}  # {thread id: (place of its status, time)}. The time is the one of the change to this place.
        self.waiting = {}  # {address of an agent: thread ids}. These rows must move if the next read says the same.
        self.moved = {}  # {address of an agent: time of the last move below it}

    def notice_ends(self, terminals):
        """Forget the rows that ended. If the agent of a row still runs, the person closed the row.

        A row that ended before herdr-core had its first state is a failed start. The next read tries again.
        """
        self.ending = {thread_id: row for thread_id, row in self.ending.items() if row.is_in(terminals)}
        for thread_id, row in list(self.rows.items()):
            if row.is_in(terminals):
                row.look_at(terminals[row.address])
                continue
            parent = terminals.get(row.parent)
            if not row.is_live:
                self.missing = "its row ended directly after the start"
            elif parent and parent["pid"] == row.parent_pid:
                self.closed[thread_id] = row.version
            self.rows.pop(thread_id).close()

    def end(self, thread_id):
        row = self.ending[thread_id] = self.rows.pop(thread_id)
        row.close()

    def uncertain(self, terminals):
        """Give the threads whose agent has another program in its terminal now. After a failed read, their rows must end."""
        return [thread_id for thread_id, row in self.rows.items()
                if row.parent in terminals and agent_in(terminals[row.parent]) != row.agent]

    def parent_of(self, thread):
        """Give the terminal for the row of a thread, or None. Herdr shows a row only below an agent that has a tab."""
        return thread["agent"] or self.tab

    def clear(self):
        self.missing = None
        for thread_id in list(self.rows):
            self.end(thread_id)

    def leave_tab(self):
        """End the rows below the tab, because its program ended. The terminal of the tab can stay, with a shell."""
        for thread_id, row in list(self.rows.items()):
            if row.parent == self.tab:
                self.end(thread_id)
        self.tab = None

    def wait(self, seconds):
        """Wait for the next read. In this time, send the rest of each text that a pipe did not take completely.

        If the person opens a row, print it again.
        """
        end = time.monotonic() + seconds
        for row in self.rows.values():
            if max(row.keys.end, row.pipe.end) >= MOST:
                if row.hear():
                    row.show_again()
                row.send()
        while (left := end - time.monotonic()) > 0:
            rows = [row for row in self.rows.values() if max(row.keys.end, row.pipe.end) < MOST]
            full = {row.pipe.end: row for row in rows if row.rest}
            keys = {row.keys.end: row for row in rows}
            heard, free, _ = select.select(list(keys), list(full), [], left)
            for each in free:
                full[each].send()
            for each in heard:
                if keys[each].hear():
                    keys[each].show_again()

    def wait_for_ends(self, terminals):
        """Wait a short time until herdr-core has none of the rows that this program ended. Give its terminals."""
        end = time.monotonic() + ENDING
        while self.ending:
            terminals = self.core.terminals()
            self.notice_ends(terminals)
            if not self.ending or time.monotonic() > end:
                break
            time.sleep(0.01)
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

    def update(self, active, shown, terminals, show):
        """Change and end the rows that are there. This makes no call to herdr-core.

        `active` has all threads, and `shown` has the ones with a row. `show` gives the text of a thread.
        """
        listed = {thread["id"]: thread for thread in active}
        self.closed = {each: version for each, version in self.closed.items()
                       if each in listed and version_of(listed[each]) == version}
        self.names = {each: name for each, name in self.names.items() if each in listed}
        self.places = {each: self.places[each] for each in listed if each in self.places}
        for each, thread in listed.items():
            place = PLACES[thread["status"]]
            if self.places.get(each, (None,))[0] != place or each not in self.rows:
                self.places[each] = place, time_in(thread, datetime.now(timezone.utc))
        listed = {thread["id"]: thread for thread in shown}
        for thread_id, row in list(self.rows.items()):
            thread = listed.get(thread_id)
            if thread and self.parent_of(thread) == row.parent:
                self.fill(row, thread, terminals, show)
            else:
                self.end(thread_id)  # herdr-core cannot give a terminal another parent.

    def fill(self, row, thread, terminals, show):
        row.version, row.agent = version_of(thread), agent_in(terminals.get(row.parent, {}))
        row.show(STATES.get(thread["status"], "idle"), show(thread))

    def add(self, shown, terminals, show):
        """Start the rows that are not there."""
        self.missing = None
        terminals = self.wait_for_ends(terminals)
        for thread in sorted(shown, key=lambda each: self.order_of(each["id"])):
            if thread["id"] not in self.rows and thread["id"] not in self.closed and self.parent_of(thread):
                row = self.start(thread, terminals)
                if row:
                    self.fill(row, thread, terminals, show)
        self.wait_for_starts()

    def order_of(self, thread_id):
        """Give the place of a thread below its agent. The newest finished thread is the first finished one.

        All other threads with the same place keep the order of their rows.
        """
        place, since = self.places[thread_id]
        return place, -since.timestamp() if place == FINISHED else 0

    def out_of_order(self, rows, can_move):
        """Give the threads whose rows must start again, in the order of these starts. `rows` is {thread id: Row}.

        A new start puts a row below all others. Thus the first rows that have the right order stay, and all rows after them move.
        A row that cannot move stays where it is, and the others move below it if they must.
        """
        late, last = [], 0
        for thread_id in sorted(rows, key=lambda each: (*self.order_of(each), rows[each].number)):
            row = rows[thread_id]
            if can_move(row) and (late or row.number < last):
                late.append(thread_id)
            else:
                last = max(last, row.number)
        return late

    def reorder(self, shown, terminals, show):
        """Put the rows below each agent in order.

        Rows move only if two reads one after the other want the same move, and if the last move below that agent
        is PAUSE seconds ago. Thus threads that change often do not make the list jump. Between these two reads, each
        window that shows one of the rows answers a question. A row that the person shows or keeps does not move.
        No row moves while a row is missing, because herdr-core can refuse the next start too.
        """
        threads, now = {thread["id"]: thread for thread in shown}, time.monotonic()
        self.moved = {parent: moved for parent, moved in self.moved.items() if now - moved < PAUSE}
        before, self.waiting = self.waiting, {}
        if self.missing:
            return
        for parent in {row.parent for row in self.rows.values()} - set(self.moved):
            rows = {each: row for each, row in self.rows.items() if row.parent == parent}
            late = self.out_of_order(rows, Row.can_move)
            if late and late == before.get(parent) and all(rows[each].asked and not rows[each].rest for each in late):
                self.moved[parent] = now
                if not self.move([threads[each] for each in late], terminals, show):
                    return
                continue
            if late:  # The time of a finished thread moves no row, but a move uses the newest times.
                for each in rows:
                    self.places[each] = self.places[each][0], time_in(threads[each], datetime.now(timezone.utc))
                late = self.out_of_order(rows, Row.can_move)
            self.waiting[parent] = late
            asked = self.out_of_order(rows, lambda row: not (row.is_kept or row.is_open))
            for thread_id, row in rows.items():
                row.asked = row.answered = False
                if thread_id in asked:
                    row.ask()

    def move(self, late, terminals, show):
        """Start the rows of these threads again, one after the other. Thus only one row is away at a time. Tell if all started."""
        for thread in late:
            row = self.rows.get(thread["id"])
            if not row:
                continue  # The person closed it a moment ago.
            if row.hear():
                row.show_again()
            if not row.can_move():
                continue  # The person opened it a moment ago.
            self.end(thread["id"])
            terminals = self.wait_for_ends(terminals)
            row = self.start(thread, terminals)
            if not row:
                return False  # The next read tries again.
            self.fill(row, thread, terminals, show)
            self.wait_for_starts()
            if self.missing:
                return False
        return True

    def start(self, thread, terminals):
        """Start the row of a thread. If herdr-core refuses it, give None and keep the reason.

        Without an answer, this is an error. The next rows would then only wait for the same time.
        """
        parent = terminals.get(self.parent_of(thread))
        if thread["id"] in map(thread_of, terminals.values()) or not parent:
            # A second row for the same thread is worse than no row until the next read.
            self.missing = "its old row did not end" if parent else "its agent ended"
            return None
        self.started += 1
        row = Row(Pipe(self.folder, self.started), Pipe(self.folder, f"{self.started}-keys"), self.started)
        taken = {each["name"] for each in terminals.values()} | set(self.names.values())
        name = self.names.get(thread["id"]) or name_of(thread, taken)
        for _ in range(TRIES):
            try:
                own = self.core.start(name, parent["address"], (row.pipe.path, row.keys.path), thread["id"])
            except OSError:
                row.close()
                raise
            except CoreError as error:
                reason = reader.clean(str(error))
                if error.kind != "name_taken":
                    break
                taken.add(name)  # Another program has it.
                name = name_of(thread, taken)
            else:
                row.address, row.pid, row.parent, row.parent_pid = own["address"], own["pid"], parent["address"], parent["pid"]
                self.names[thread["id"]], self.rows[thread["id"]] = name, row
                return row
        self.missing = reason
        row.close()
        return None


def problem_of(document):
    """Give the reason why there are no rows, as (state of the T3 agent, title, text), or None."""
    if document["state"] == "not_found":
        return "error", "T3 Code not found", f"There is no T3 Code data in {reader.clean(document['data'])}. Give its directory in the panel, or with --data."
    if document["state"] == "unsupported":
        version = f"T3 Code {document['version']}" if document.get("version") else "this T3 Code version"
        return "error", "T3 Code version not supported", f"This program cannot read the data of {version}: {document['reason']}. Look for an update."
    if document["running"] is False:
        # Herdr shows `done` until the person looks at the tab. A stop is news, but not a question.
        return "done", "T3 Code is not running", "The threads show again when T3 Code runs."
    return None


def summary_of(active, shown):
    """Say how many threads there are, and how many finished ones have no row because of their age or their number."""
    urgent = sum(thread["status"] == "needs_you" for thread in active)
    count = f"{len(active)} active thread{'' if len(active) == 1 else 's'}"
    count = f"{count}, {urgent} need{'s' if urgent == 1 else ''} you." if urgent else f"{count}."
    older = len(active) - len(shown)
    return f"{count} {older} older finished {'one is' if older == 1 else 'ones are'} only in the panel." if older else count


def hint_of(active, shown, tab):
    """Say how many threads of the short list have no agent in Herdr, and how to see them if there is no tab."""
    count = sum(not thread["agent"] for thread in shown)
    if not count:
        return ""
    has, it = ("has", "it") if count == 1 else ("have", "them")
    how = f"The tab for {it} is open." if tab else f"To see {it}, run this in a new tab of Herdr: {command_of('tab')}"
    return f"{count} of {'them' if len(shown) == len(active) else 'the others'} {has} no agent in Herdr. {how}"


class Lock:
    """A file that only one program can have. The system removes the lock when that program ends, also after `kill -9`."""

    def __init__(self, path, owner, taken):
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        self.file = open(path, "a+", encoding="utf-8")
        for _ in range(20):
            try:
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.05)  # `owner_of` also has the lock for a moment.
        else:
            sys.exit(taken)
        self.file.truncate(0)
        self.file.write(owner)
        self.file.flush()

    def check(self):
        """End this program if its lock is gone, because a second program can then start."""
        try:
            is_there = os.path.samestat(os.stat(self.file.name), os.fstat(self.file.fileno()))
        except FileNotFoundError:
            is_there = False
        if not is_there:
            sys.exit(f"Something removed {self.file.name}, which this program needs. Start it again.")


def owner_of(path):
    """Give the text that the program with this lock wrote, or None if no program has the lock."""
    try:
        with open(path, encoding="utf-8") as file:
            try:
                fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return reader.clean(file.read())
    except FileNotFoundError:
        pass
    return None


def process_here():
    """Give the name of this process for its lock and its status."""
    return f"process {os.getpid()}"


def folder_here():
    """Give the folder of this Herdr session. It has the two locks, the status and the pipes.

    The name comes from the socket, because two programs for one socket must have the same lock. It is `SESSION.sock`.
    """
    session = os.path.splitext(os.path.basename(service.socket_of_core()))[0]
    return os.path.join(os.path.expanduser(reader.RECORDS), "sidebar-" + urllib.parse.quote(session, safe=""))


def saved_status(folder):
    try:
        with open(os.path.join(folder, "status.json"), encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return {}


def has_read(now):
    """Tell if a program had a complete read of T3 Code before it gave this status."""
    return now["state"] != "error" and now["title"] not in (STARTING, WAITING)


class Status:
    """What the program does now, and its last problem. The commands `status` and `tab` read it from a file."""

    def __init__(self, folder):
        saved = saved_status(folder)
        self.folder, self.now, self.problem = folder, None, saved.get("problem")
        self.worked = saved.get("worked")  # The folder of the last program that had a complete read. An error does not change it.
        self.starts()

    def starts(self):
        self.show("idle", STARTING, "The first read is not complete.")

    def show(self, state, title, text, hint=""):
        now = {"state": state, "title": title, "text": text, "hint": hint}
        if now == self.now:
            return
        self.now, stamped = now, {**now, "since": time.time()}
        if state != "idle":
            self.problem = stamped
        if has_read(now):
            self.worked = HERE
        print(f"{title}: {text}", flush=True)
        path = os.path.join(self.folder, "status.json")
        about = {"program": HERE, "process": process_here(), "worked": self.worked}
        try:
            with open(path + ".new", "w", encoding="utf-8") as file:
                json.dump({"now": stamped, "problem": self.problem, **about}, file)
            os.replace(path + ".new", path)
        except OSError:
            self.now = None  # The disk can be full. The next read tries again.


def current(folder):
    """Give the status of the program and its last problem. The file stays after the end of the program, but the lock does not."""
    saved, owner = saved_status(folder), owner_of(os.path.join(folder, "lock"))
    now = saved.get("now") or {"state": "idle", "title": STARTING, "text": ""}
    if owner is None:
        text = f"To start it in the background: {command_of('setup')}"
        if os.path.exists(service.unit_path()):
            text = service.manager.advice()
        now = {"state": "error", "title": "The program does not run", "text": text}
    elif re.fullmatch(r"t[0-9][0-9a-z]*", owner):  # The first version ran in a tab, and wrote the address of its terminal.
        now = dict(zip(("state", "title", "text"), earlier_version(owner)))
    return now, saved.get("problem")


def earlier_version(address):
    return "error", "An earlier version still runs", (f"It is in terminal {address}. End it with this command in the same Herdr:"
                                                       f" hc kill {address}. A few seconds later, the service starts this version.")


def earlier_in(terminals, folder):
    """Give the terminal of a first version for this herdr-core, or None. The name of its folder can be different."""
    for path in glob.glob(os.path.join(glob.escape(os.path.dirname(folder)), "sidebar-*", "lock")):
        terminal = terminals.get(owner_of(path))
        words = described(terminal)["argv"] if terminal else []
        # This version runs `sidebar.py tab` or `sidebar.py run` in a terminal. The first version had only options.
        if any(word.endswith("sidebar.py") and after[:1] in ("", "-") for word, after in zip(words, [*words[1:], ""])):
            return terminal["address"]
    return None


def wait_for_old_rows(core, status, lock, folder):
    """Wait until herdr-core has no earlier program and no row of one, because a thread must not have two rows.

    They normally end in less than a second. If something removed the folder of that program, it ends after its next read.
    """
    start = time.monotonic()
    while True:
        lock.check()
        try:
            terminals = core.terminals()
            earlier = earlier_in(terminals, folder)
            if not earlier and not any(map(thread_of, terminals.values())):
                return
        except (CoreError, OSError) as error:
            problem = failure_of(error)
        else:
            problem = "idle", WAITING, "Herdr still has rows of an earlier program."
            if earlier:
                problem = earlier_version(earlier)
        is_long = time.monotonic() - start > 2 * ENDING
        if is_long:
            status.show(*problem)
        time.sleep(ENDING if is_long else 0.05)


def failure_of(error):
    """Give the reason why a read failed, as (state of the T3 agent, title, text)."""
    if isinstance(error, (CoreError, ConnectionError)):
        return "error", "No answer from Herdr", f"The threads show again after an answer. The reason: {reader.clean(str(error))}."
    return "error", "Cannot read T3 Code", f"{type(error).__name__}: {reader.clean(str(error))}"


class Reads:
    """Read files in a second thread, because a slow disk or a locked database must not keep old rows on the screen."""

    def __init__(self):
        self.worker = None

    def wait(self, until, look):
        """Wait for the end of the read. A normal read is much faster than one second. During a slow one, call `look` each second."""
        while self.worker.is_alive() and time.monotonic() < until:
            self.worker.join(max(0, min(1, until - time.monotonic())))
            if self.worker.is_alive():
                look()

    def do(self, read, until, look):
        """Give the result of `read`, or an error if it is not there at the time `until`."""
        if self.worker:
            self.wait(until, look)  # The last read did not end in time.
        if not self.worker or not self.worker.is_alive():
            result = []
            self.worker = threading.Thread(target=self.work, args=(read, result), daemon=True)
            self.worker.start()
            self.wait(until, look)
            if result:
                self.worker, (answer, error) = None, result[0]
                if error:
                    raise error
                return answer
        raise TimeoutError("the data of T3 Code gave no answer in time")

    def work(self, read, result):
        try:
            result.append((read(), None))
        except Exception as error:  # `do` raises it again in the main thread.
            result.append((None, error))


def finder_for(options):
    """Give the object that finds the agents of the threads in their logs, or None if the person does not want it."""
    folder = os.path.join(os.path.expanduser(reader.RECORDS), reader.FOUND)
    if options.no_detect:
        shutil.rmtree(folder, ignore_errors=True)
        return None
    return finder.Finder(threads.AGENTS, folder)


def run(core, sidebar, status, options, folder, lock, finder):
    good = full = time.monotonic()  # The times of the last good read of T3 Code, and of the last time that no row was missing.
    failure, reads = None, Reads()  # `failure` is the reason why the last read or the last start had no answer.

    hint = ""  # What the last good read says about the threads without an agent.

    def left():
        """Give the seconds until the next of the two limits. The program must not wait longer for something else."""
        now = time.monotonic()
        return min([OLD, *(each + OLD - now for each in (good, full) if each + OLD > now)])

    def show_problem():
        """If a limit is over, end the old rows and say why. Tell if there is such a problem."""
        nonlocal full
        now = time.monotonic()
        if failure and now - good >= OLD:
            sidebar.clear()
            full = now
            status.show(*failure)
        elif (failure or sidebar.missing) and now - full >= OLD:
            status.show(*(failure or ("error", "A thread has no row", f"Herdr cannot show each active thread: {sidebar.missing}.", hint)))
        else:
            return False
        return True

    def look():
        """During a slow read, end each row whose agent has another program in its terminal now."""
        for thread_id in sidebar.uncertain(core.terminals()):
            sidebar.end(thread_id)

    while True:
        lock.check()
        tab = owner_of(os.path.join(folder, "tab"))
        if sidebar.tab != tab:
            sidebar.leave_tab()  # This must not wait for a good read.
        show_problem()
        terminals, core.until = {}, time.monotonic() + left()
        try:
            terminals = core.terminals()
            sidebar.notice_ends(terminals)
            before = [described(each) for each in terminals.values()]
            document = reads.do(lambda: threads.read(options.data, before, finder, detects=bool(finder)), core.until, look)
            # The read was about the agents before it. Another agent or another session can have a terminal now.
            terminals = core.terminals()
            sidebar.notice_ends(terminals)
            after = [described(each) for each in terminals.values()]
            document = reads.do(lambda: threads.place(document, after), core.until, look)
            placed, terminals = terminals, core.terminals()
            sidebar.notice_ends(terminals)
            active, problem, good = document.get("threads", []), problem_of(document), time.monotonic()
            for thread in active:
                # Also `place` can be slow. If another agent took the terminal, the next read knows more.
                if agent_in(placed.get(thread["agent"], {})) != agent_in(terminals.get(thread["agent"], {})):
                    thread["agent"] = None
            now = datetime.now(timezone.utc)
            shown = short_list(active, now)
            if problem:
                sidebar.clear()
            else:
                show = lambda thread: preview(thread, document, options.url, now)
                sidebar.tab = tab if tab in terminals and described(terminals[tab])["listed"] else None
                sidebar.update(active, shown, terminals, show)
                sidebar.add(shown, terminals, show)
                sidebar.reorder(shown, terminals, show)
        except (CoreError, *threads.ERRORS) as error:
            failure = failure_of(error)
            for thread_id in sidebar.uncertain(terminals):
                sidebar.end(thread_id)
            show_problem()
        else:
            failure, hint = None, hint_of(active, shown, sidebar.tab)
            if not sidebar.missing:
                full = time.monotonic()
            if not show_problem():
                status.show(*(problem or ("idle", "T3 threads", summary_of(active, shown), hint)))
        sidebar.wait(min(POLL, left()))


def serve(options, folder):
    """Be the program that has the rows."""
    service.manager.begin()
    files, most = resource.getrlimit(resource.RLIMIT_NOFILE)
    if 0 <= files < FILES:  # A negative number means that there is no limit.
        resource.setrlimit(resource.RLIMIT_NOFILE, (FILES if most < 0 else min(FILES, most), most))
    lock = Lock(os.path.join(folder, "lock"), process_here(),
                f"The program already runs. To see what it does: {command_of('status')}")
    for name in os.listdir(folder):
        if name.startswith("pipes-"):
            shutil.rmtree(os.path.join(folder, name))  # A program that ended with `kill -9` left its pipes.
    # Each program has its own folder. Thus it can never remove a pipe of another program.
    pipes = tempfile.mkdtemp(prefix="pipes-", dir=folder)
    core, status, found = Core(service.socket_of_core()), Status(folder), finder_for(options)
    sidebar = Sidebar(core, pipes)
    try:
        with Keys():
            wait_for_old_rows(core, status, lock, folder)
            status.starts()  # The set-up must see that the wait is over, but the read is not.
            run(core, sidebar, status, options, folder, lock, found)
    except Exception as error:
        status.show("error", CRASHED, f"{type(error).__name__}: {reader.clean(str(error))}")
        raise
    finally:
        sidebar.clear()
        shutil.rmtree(pipes, ignore_errors=True)


class Keys:
    """The keys of the terminal. Ctrl+S and Ctrl+Z must not stop the program or the tab, because old rows or an old text would stay."""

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


def show_tab(folder):
    """Be the agent "T3 threads" in Herdr. The program finds this tab by its lock, and puts rows below it."""
    address, state, shown = os.environ.get("HC_TERMINAL_ID"), None, None
    if not address:
        sys.exit("Run this command in a tab of Herdr, on the machine that has T3 Code.")
    try:
        own = Core(service.socket_of_core()).terminals().get(address)
    except (CoreError, OSError) as error:
        sys.exit(f"Try again in a moment: {reader.clean(str(error))}")
    if not own or not own["labels"].get("herdr.tab"):
        sys.exit("This terminal is not in a tab of Herdr. Open a new tab, and run the command there.")
    path = os.path.join(folder, "tab")
    lock = Lock(path, address, f"The T3 threads already have a tab. It is terminal {owner_of(path)}.")
    try:
        with Keys():
            while True:
                lock.check()
                now, _ = current(folder)
                about = ["", "The threads that have no agent in Herdr show below this tab, but not the older finished ones.",
                         "You can close it. The program and all other rows continue."] if "since" in now else []
                lines = page(f"\x1b[1m{now['title']}\x1b[22m", now["text"], *about)
                if (now["state"], lines) != (state, shown):
                    # Herdr shows `done` only after `working`.
                    first = report("working") if now["state"] == "done" else ""
                    states = "" if now["state"] == state else first + report(now["state"])
                    state, shown = now["state"], lines
                    print(f"\x1b]0;{now['title']}\x07{states}{lines}", end="", flush=True)
                time.sleep(LOOK)
    finally:
        try:
            # The tab can still have a shell. It must not look like a list that runs.
            print(f"\x1b]0;\x07{report('idle')}{page()}\x1b[?25h", end="", flush=True)
        except OSError:
            pass  # The tab is closed.


def print_status(folder):
    """Print the status. Give 0 if the program runs, and 1 if not."""
    now, problem = current(folder)
    at = lambda each: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(each["since"]))
    print(f"{now['title']}\n{now['text']}")
    if now.get("hint"):
        print(now["hint"])
    if "since" in now:
        print(f"Since {at(now)}.")
    if problem and problem != now:
        print(f"\nThe last problem, {at(problem)}: {problem['title']}. {problem['text']}")
    return 0 if "since" in now else 1


def setup(options, folder):
    data = options.data or os.environ.get("T3CODE_HOME")
    given = [*(["--data", os.path.abspath(os.path.expanduser(data))] if data else []), *(["--url", options.url] if options.url else []),
             *(["--no-detect"] if options.no_detect else [])]
    begin = time.time()
    service.setup([service.manager.python(), os.path.abspath(__file__), "run", *given])
    end = time.monotonic() + WAIT
    while time.monotonic() < end:
        now, _ = current(folder)
        # A program from before this set-up can leave an old status for a moment.
        if now["title"] not in (STARTING, "The program does not run") and now.get("since", begin) >= begin:
            break
        time.sleep(0.1)
    print(f"The program starts now and after {service.manager.LOGIN}. To stop and remove it: {command_of('remove')}\n")
    return print_status(folder)


def web_address(text):
    if not re.fullmatch(r"https?://[^/?#\s]+(/[^?#\s]*)?", text) or reader.clean(text) != text:
        raise argparse.ArgumentTypeError('use the address of T3 Code, for example https://t3.example.com, without "?" or "#"')
    return text


def command_of(word):
    """Give a command of this program that a person can run in each folder and in each shell."""
    path, home = os.path.abspath(__file__), os.path.expanduser("~")
    shown = "~/" + shlex.quote(path[len(home) + 1:]) if path.startswith(home + "/") else shlex.quote(path)
    return f"python3 {shown} {word}"


def main():
    parser = argparse.ArgumentParser(usage=__doc__.split("usage: ")[1].split("\n\nUse it")[0])
    parser.add_argument("command", nargs="?", choices=["setup", "status", "tab", "remove", "run"])
    parser.add_argument("--data", metavar="DIRECTORY", help="the T3 Code data directory, by default T3CODE_HOME or ~/.t3")
    parser.add_argument("--url", metavar="ADDRESS", type=web_address,
                        help="open threads at this address of T3 Code, and not in its desktop app")
    parser.add_argument("--no-detect", action="store_true", help="do not read the session logs of agents")
    options = parser.parse_args()
    if not options.command:
        sys.exit(f"The program runs in the background now, and not in a tab. Set it up one time, with the same options: {command_of('setup')}")
    if options.command not in ("setup", "run") and (options.data or options.url or options.no_detect):
        parser.error("only setup and run have options")
    for ending in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, lambda *_: sys.exit(0))
    if options.command == "remove":
        path = service.unit_path()
        if not service.remove():
            sys.exit(f"There is no {path}, so there is nothing to remove.")
        return print(f"The program stopped. Removed {path}")
    if options.command == "status":
        service.use_environment()  # A shell outside Herdr must find the program too.
    folder = folder_here()
    if options.command in ("setup", "run"):
        return (setup if options.command == "setup" else serve)(options, folder)
    return (print_status if options.command == "status" else show_tab)(folder)


if __name__ == "__main__":
    sys.exit(main())
