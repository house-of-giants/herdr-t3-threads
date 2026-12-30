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
NAME = re.compile(r"(?:.*/)?codex(?:\.js|-[\w-]+)?")  # The program in a command line. A download can have the name of the system in it.
# Options of Codex without a value, and options whose value never has a space.
ALONE = {"--no-daemon", "--search", "--no-alt-screen", "--oss", "--cloud", "--worktree", "--strict-config", "--approve-for-me",
         "--dangerously-bypass-approvals-and-sandbox", "--dangerously-bypass-hook-trust"}
WITH_WORD = {"-m", "--model", "-s", "--sandbox", "-a", "--ask-for-approval", "--enable", "--disable"}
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


def starts_server(words):
    """Tell if the words after the program can start the shared server. The first word that is not an option is the command, or the prompt."""
    words = iter(words)
    for word in words:
        if word in WITH_WORD:
            next(words, None)
        elif word not in ALONE:
            # The value of another option can have spaces. Then nobody knows where the command is.
            return word == "app-server" or word.startswith("-") and "app-server" in words
    return False


def can_be_server(line):
    """Tell if a command line from `ps` can be the one of the shared server.

    `ps` does not show where an argument ends. If it is not certain, the answer is yes: a tab without a session is
    better than a tab that gets the sessions of all tabs.
    """
    words = line.split()
    if "app-server" not in words:
        return False
    # An npm package starts Codex as `node PATH`. A path can have a space, and then a later word can be its end.
    after = [words[at + 1:] for at, word in enumerate(words) if NAME.fullmatch(word) and (at == 0 or "/" in word)]
    return not after or any(map(starts_server, after))


def is_server(pid):
    """Tell if a process is the shared server. The first tab starts it, and it has the logs of all tabs."""
    if not os.path.exists(reader.PROC):
        return can_be_server(reader.ask("ps", "-ww", "-o", "args=", "-p", str(pid)))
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
