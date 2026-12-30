"""Shared parts of the files that read the session log of an agent. This file only reads.

A log has private text. Thus no function here prints or raises a part of a log.
"""
import glob
import json
import math
import os
import re
import stat
import time

import reader
import shell

MARK = re.compile(rb"thread\W[\s\S]{0,20}?start")  # A line without these words, and without the id of an open call, is not important.
LONGEST = 4 * 1024 * 1024  # A longer line, for example with an image, is not read.
SESSION = re.compile(r"[\w.-]+")  # What a session id can have. It becomes a part of a path.


def start_of(pid):
    """Give the start of a process as Linux counts it, or None if there is no answer. macOS has no such answer."""
    try:
        with open(f"{reader.PROC}/{pid}/stat", encoding="utf-8", errors="replace") as file:
            return int(file.read().rpartition(")")[2].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def open_file(path):
    """Open a file to read it. Another kind of file, such as a pipe, is an OSError and does not wait."""
    handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    if not stat.S_ISREG(os.fstat(handle).st_mode):
        os.close(handle)
        raise OSError("not a file")
    return open(handle, "rb")


def children_of(pid):
    """Give the numbers of the processes that a process started and that still run."""
    if not os.path.exists(reader.PROC):
        return [int(each) for each in reader.ask("pgrep", "-P", str(pid)).split()]
    try:
        with open(f"{reader.PROC}/{pid}/task/{pid}/children", encoding="utf-8") as file:
            return [int(each) for each in file.read().split()]
    except (OSError, ValueError):
        return []


def resume_commands():
    """Give {pid: arguments}: the command that starts the session of each program again.

    A program tells it to Herdr with OSC 7577, and herdr-core keeps it in its state. herdr-core 0.1.23 does
    this, and 0.1.14 does not. The arguments are None when the program has no session that it can start again.
    """
    state = os.path.expanduser(os.environ.get("XDG_STATE_HOME") or "~/.local/state")
    found = {}
    for path in glob.glob(os.path.join(glob.escape(state), "herdr-core", "*", "terminals.json")):
        try:
            with open_file(path) as file:
                terminals = json.load(file)["terminals"].values()
        except Exception:  # The file is not there, or it has another form.
            continue
        for terminal in terminals:
            try:
                words = [(int(pid), word) for pid, word in terminal["resume"]["words"].items() if pid.isdecimal()]
            except Exception:  # The state of herdr-core is not a public form.
                continue
            for pid, word in words:
                argv = argv_in(word, start_of(pid))
                if argv:
                    found[pid] = argv
                elif argv is not False:
                    found.setdefault(pid, None)
    return found


def argv_in(word, start):
    """Give the arguments that herdr-core has for a process with this start, or None. A record of an earlier process gives False."""
    try:
        # Another program can have the number of a program that ended.
        record = word["record"]
        if start not in (None, record["owner"]["start"]):
            return False
        argv = record["argv"]
        return argv if all(isinstance(each, str) for each in argv) and isinstance(argv, list) else None
    except (KeyError, TypeError):  # The program has no session now, or the record has an unknown form.
        return None


def option(argv, *names):
    """Give the value of an option that is a session id, or None."""
    for name, value in zip(argv or [], (argv or [])[1:]):
        if name in names:
            return value if isinstance(value, str) and SESSION.fullmatch(value) else None
    return None


def seconds(stamp):
    """Read a time of a log. An unknown form is a ValueError."""
    moment = reader.time_of(stamp)
    if not moment:
        raise ValueError("no time")
    return moment.timestamp()


def text_of(content):
    """Give the text of a result. It is a text, or a list of blocks."""
    if isinstance(content, str):
        return content
    return "\n".join(each["text"] for each in content if each.get("type") == "text")


def first_time(line):
    """Give the time in the first line of a log. Without a time, each call in the log can be a copy."""
    try:
        return seconds(json.loads(line)["timestamp"])
    except Exception:
        return math.inf


def calls(path, state, events, until):
    """Give each new complete call that can start a thread, as (Start of shell.py, begin, end, output).

    The log has one JSON value in each line. `events` gives ("call", id, command, time) and ("result", id,
    output, time) for a line. `state` is a dict. It keeps the position in the file, the time of the first
    line, and the open calls without their commands. At the time `until`, stop. The next read goes on from there.
    """
    try:
        file = open_file(path)
    except OSError:
        return
    with file:
        facts = os.fstat(file.fileno())
        if state.get("file") != facts.st_ino or facts.st_size < state["position"]:  # This is a new log.
            state.update(file=facts.st_ino, position=0, first=None, is_cut=False, open={})
        if facts.st_size == state["position"]:
            return
        file.seek(state["position"])
        while True:
            line = file.readline(LONGEST)
            has_end = line.endswith(b"\n")
            if not has_end and len(line) < LONGEST:
                return  # This is the end, or the agent still writes this line.
            state["position"] += len(line)
            is_whole, state["is_cut"] = has_end and not state["is_cut"], not has_end
            if state["first"] is None:
                state["first"] = first_time(line)
            if is_whole and (b"thread" in line and MARK.search(line) or any(each in line for each in state["open"])):
                yield from complete(line, state["open"], events)
            if time.monotonic() > until:
                return


def complete(line, waiting, events):
    """Give the calls that end in this line. A line with an unknown form gives nothing."""
    found = []
    try:
        for kind, name, text, moment in events(json.loads(line)):
            if not isinstance(name, str):
                continue
            key = name.encode()
            if kind == "call" and (start := shell.start_in(text)):
                waiting[key] = start, moment
            elif kind == "result" and key in waiting:
                found.append((*waiting.pop(key), moment, text))
    except Exception:  # Each version of an agent can have another form.
        pass
    return found
