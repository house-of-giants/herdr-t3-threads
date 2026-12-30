"""Find the Codex sessions of Herdr terminals, and the commands in their logs. This file only reads.

Codex can use one server for all its tabs. Then the server has the logs, and nothing tells which tab has
which session. Thus such a tab has no known session. `codex --no-daemon` does not use the server.
"""
import os
import re
import shlex

import logs
import reader

LOG = re.compile(r"rollout-.*-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl")
paths = {}  # The log of each session.


def written_by(pid):
    """Give the paths of the files that a process has open to write."""
    if not os.path.exists(reader.PROC):
        mode, found = "", []
        for line in reader.ask("lsof", "-w", "-n", "-P", "-a", "-p", str(pid), "-Fan").splitlines():
            mode = "" if line[:1] == "f" else line[1:] if line[:1] == "a" else mode
            if line[:1] == "n" and mode in ("w", "u"):
                found.append(line[1:])
        return found
    found = []
    try:
        names = os.listdir(f"{reader.PROC}/{pid}/fd")
    except OSError:
        return []  # The process ended.
    for name in names:
        try:
            path = os.readlink(f"{reader.PROC}/{pid}/fd/{name}")
            if LOG.search(path):
                with open(f"{reader.PROC}/{pid}/fdinfo/{name}", encoding="utf-8") as file:
                    flags = next(line.split()[1] for line in file if line.startswith("flags:"))
                if int(flags, 8) & os.O_ACCMODE:
                    found.append(path)
        except (OSError, ValueError, StopIteration):
            continue  # The process closed the file.
    return found


def is_server(pid):
    """Tell if a process is the shared server. The first tab starts it, and it has the logs of all tabs."""
    if not os.path.exists(reader.PROC):
        return "app-server" in reader.ask("ps", "-ww", "-o", "args=", "-p", str(pid)).split()
    try:
        with open(f"{reader.PROC}/{pid}/cmdline", "rb") as file:
            return b"app-server" in file.read().split(b"\0")
    except OSError:
        return False


def sessions(terminals):
    """Give {address: [session ids]} for terminals of Codex. A Codex with subagents has more than one session."""
    found = {}
    paths.clear()
    for terminal in terminals:
        # An npm package starts the program of Codex as a child.
        for pid in [terminal["pid"], *logs.children_of(terminal["pid"])]:
            if is_server(pid):
                continue
            logs_of_it = {LOG.fullmatch(os.path.basename(path)): path for path in written_by(pid)}
            ids = {match[1]: path for match, path in logs_of_it.items() if match}
            if ids:
                paths.update(ids)
                found[terminal["address"]] = sorted(ids)
                break
    return found


def calls(session, memory, until):
    """Give each new complete call of a session that can start a thread, in the form of logs.py."""
    def events(row):
        item = row["payload"]["item"]
        # A fork can have a copy of the older lines. They have the id of the first session.
        if item["type"] == "CommandExecution" and row["payload"]["thread_id"] == session:
            yield "call", item["id"], shlex.join(item["command"]), row["payload"]["started_at_ms"] / 1000
            yield "result", item["id"], item["aggregated_output"], row["payload"]["completed_at_ms"] / 1000

    if session in paths:
        yield from logs.calls(paths[session], memory, events, until)
