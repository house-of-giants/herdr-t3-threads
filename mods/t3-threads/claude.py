"""Find the Claude Code sessions of Herdr terminals, and the commands in their logs. This file only reads."""
import glob
import json
import os

import logs
import reader


def home():
    return os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")


def session_of(pid):
    """Give the session of a process, or None. Claude Code keeps a small file for each of its processes."""
    try:
        with open(os.path.join(home(), "sessions", f"{pid}.json"), encoding="utf-8") as file:
            facts = json.load(file)
        process = reader.process_of(pid)
        # A file that is older than the process is from an earlier process with the same number.
        if process and facts["pid"] == pid and facts["updatedAt"] / 1000 >= process[1] and logs.SESSION.fullmatch(facts["sessionId"]):
            return facts["sessionId"]
    except Exception:  # The file is not there, or it has another form.
        pass
    return None


def sessions(terminals):
    """Give {address: [session ids]} for terminals of Claude Code. An address is missing when its session is not known."""
    found = {terminal["address"]: session_of(terminal["pid"]) for terminal in terminals}
    return {address: [session] for address, session in found.items() if session}


def calls(session, memory, until):
    """Give each new complete call of a session and its subagents that can start a thread, in the form of logs.py."""
    def events(row):
        # `/branch` and `--fork-session` copy the calls of the first session. A copy has the id of that session.
        if row["type"] not in ("assistant", "user") or row["sessionId"] != session \
                or row.get("requestSessionId", session) != session or row.get("forkedFrom"):
            return
        for block in row["message"]["content"]:
            if block["type"] == "tool_use" and block["name"] == "Bash":
                yield "call", block["id"], block["input"]["command"], logs.seconds(row["timestamp"])
            elif block["type"] == "tool_result":
                yield "result", block["tool_use_id"], logs.text_of(block["content"]), logs.seconds(row["timestamp"])

    path = memory.get("path") or next(glob.iglob(os.path.join(glob.escape(home()), "projects", "*", f"{glob.escape(session)}.jsonl")), None)
    if path:
        memory["path"] = path
        folder = glob.escape(path[:-len(".jsonl")])
        for each in [path, *glob.iglob(os.path.join(folder, "subagents", "**", "*.jsonl"), recursive=True)]:
            yield from logs.calls(each, memory.setdefault(("log", each), {}), events, until)
