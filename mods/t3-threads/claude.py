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
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def sessions(terminals):
    """Give {address: [session ids]} for terminals of Claude Code. An address is missing when its session is not known."""
    found = {terminal["address"]: session_of(terminal["pid"]) for terminal in terminals}
    return {address: [session] for address, session in found.items() if session}


def calls(sessions, memory, until):
    """Give each new complete call of these sessions and their subagents, as (session, command, begin, end, output)."""
    for session in sessions:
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

        if session not in memory:
            path = next(glob.iglob(os.path.join(glob.escape(home()), "projects", "*", f"{glob.escape(session)}.jsonl")), None)
            if not path:
                continue
            memory[session] = path
        folder = glob.escape(memory[session][:-len(".jsonl")])
        for path in [memory[session], *glob.iglob(os.path.join(folder, "subagents", "**", "*.jsonl"), recursive=True)]:
            for call in logs.calls(path, memory, events, until):
                yield (session, *call)
