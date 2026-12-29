"""Shared parts of the files that read the session log of an agent. This file only reads.

A log has private text. Thus no function here prints or raises a part of a log.
"""
import glob
import json
import os
import re
import time

import reader

MARK = b"thread start"  # A line without these words, and without the id of an open call, is not important.
SESSION = re.compile(r"[\w.-]+")  # What a session id can have. It becomes a part of a path.


def start_of(pid):
    """Give the start of a process as Linux counts it, or None if there is no answer. macOS has no such answer."""
    try:
        with open(f"{reader.PROC}/{pid}/stat", encoding="utf-8", errors="replace") as file:
            return int(file.read().rpartition(")")[2].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def children_of(pid):
    """Give the numbers of the processes that a process started and that still run."""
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
            with open(path, encoding="utf-8") as file:
                terminals = json.load(file)["terminals"].values()
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            continue
        for terminal in terminals:
            try:
                for pid, word in terminal["resume"]["words"].items():
                    record = word["record"] or {}
                    # Another program can have the number of a program that ended.
                    if not record or start_of(pid) in (None, record["owner"]["start"]):
                        found[int(pid)] = record.get("argv")
            except (KeyError, AttributeError, TypeError, ValueError):
                continue
    return found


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
    except (ValueError, KeyError, TypeError):
        return float("inf")


def calls(path, memory, events, until):
    """Give each new complete call in a log with one JSON value in each line, as (command, begin, end, output).

    `memory` keeps the position in the file and the open calls. `events` gives ("call", id, command, time) and
    ("result", id, output, time) for a line. At the time `until`, stop. The next read goes on from there.
    """
    state = memory.setdefault(path, {"position": 0, "open": {}})
    try:
        file = open(path, "rb")
    except OSError:
        return
    with file:
        size = os.fstat(file.fileno()).st_size
        if size < state["position"]:  # This is a new file with the same name.
            state.update(position=0, open={})
        if size == state["position"]:
            return
        file.seek(state["position"])
        for line in file:
            if not line.endswith(b"\n"):
                return  # The agent still writes this line.
            state["position"] += len(line)
            if MARK in line or any(each in line for each in state["open"]):
                yield from complete(line, state["open"], events)
            if time.monotonic() > until:
                return


def complete(line, waiting, events):
    """Give the calls that end in this line. A line with an unknown form gives nothing."""
    found = []
    try:
        for kind, name, text, moment in events(json.loads(line)):
            key = str(name).encode()
            if not isinstance(text, str):
                continue
            if kind == "call" and MARK in text.encode("utf-8", "replace"):
                waiting[key] = text, moment
            elif kind == "result" and key in waiting:
                found.append((*waiting.pop(key), moment, text))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    return found
