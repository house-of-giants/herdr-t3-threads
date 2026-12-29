"""Find the agent that started a thread, from the session logs of the agents that run now.

An agent started a thread if one call in its own log has all of these:

  1. The command runs `t3 thread start`.
  2. The result of the same call has the id of the thread.
  3. T3 Code created the thread between the start and the end of the call.

Two sessions with such a call give no agent, now and after a new start. The logs have private text. This file keeps only the id of a
thread, and the name and the session of its agent. It has no message with a part of a log.
"""
import os
import re
import threading
import time
import urllib.parse

import pi
import reader
import record

WORK = 0.5  # Seconds of work with logs in one read. After this time, the next read goes on.
LOOK = 0.25  # Seconds between two looks at the commands of Pi. `t3 thread start` needs more time than this.
CLOCK = 1  # Seconds that two programs can write a different time for the same moment.
NOBODY = "none", "none"  # The owner of a thread with two possible owners. No agent has this name, and the file keeps it.

NUMBER = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
ID = re.compile(rf"(?<![\w%-])([a-z]+:)?({NUMBER})(?![\w-])")  # `t3 thread start` gives ids such as `mcp:` and a number.
# What `t3 thread start` prints: the id, `Thread` and the id, or JSON. The other commands print other forms.
PRINTED = re.compile(rf"""^[ \t]*(?:Thread[ ])?((?:[a-z]+:)?{NUMBER})[ \t]*\r?$
  |"threadId"\s*:\s*"((?:[a-z]+:)?{NUMBER})"\s*,(?:\s*"projectId"\s*:\s*"[^"]*"\s*,)?\s*"runId\"""", re.MULTILINE | re.VERBOSE)

HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*(['\"]?)([\w.-]+)\2(?!<)")
# Words that can stand before the name of a program, and that run it.
BEFORE = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time", "exec", "command", "env", "nohup", "sudo",
          "timeout", "nice", "xargs", "npx", "bunx", "pnpx", "npm", "pnpm", "yarn", "bun", "dlx", "x"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}


def without_heredocs(text):
    """Remove the lines of each here-document. They are the input of a program, and not commands."""
    lines, ends = [], []
    for line in text.split("\n"):
        if ends:
            dash, word = ends[0]
            if (line.lstrip("\t") if dash else line) == word:
                ends.pop(0)
            continue
        lines.append(line)
        ends = [(match[1], match[3]) for match in HEREDOC.finditer(line)]
    return "\n".join(lines)


def commands_in(text):
    """Give the words of each simple command in a shell text, also of those in $( ), ( ) and ` `.

    A text in quotes stays in its word. After a part that this function cannot read, it gives no more commands.
    """
    text = without_heredocs(text)
    found, outer = [], []  # `outer` has the commands around a $( ), as (its closing sign, words, word, is quoted).
    words, word, quoted = [], None, False

    def end():
        nonlocal words, word
        if word is not None:
            words.append(word)
        if words:
            found.append(words)
        words, word = [], None

    at = 0
    while at < len(text):
        sign, pair = text[at], text[at:at + 2]
        at += 1
        if sign == "\\":
            if text[at:at + 1] != "\n":
                word = (word or "") + text[at:at + 1]
            at += 1
        elif sign == "'" and not quoted:
            close = text.find("'", at)
            if close < 0:
                return found
            word, at = (word or "") + text[at:close], close + 1
        elif sign == '"':
            word, quoted = word or "", not quoted
        elif outer and sign == outer[-1][0] and not quoted:
            end()
            _, words, word, quoted = outer.pop()
        elif pair == "$(" or sign == "`" or sign == "(" and not quoted:
            outer.append(("`" if sign == "`" else ")", words, word or "", quoted))
            words, word, quoted, at = [], None, False, at + (pair == "$(")
        elif quoted:
            word += sign
        elif sign in " \t\r":
            if word is not None:
                words.append(word)
                word = None
        elif sign in "\n;&|)":
            end()
        elif sign == "#" and word is None:
            at = text.find("\n", at) if "\n" in text[at:] else len(text)
        else:
            word = (word or "") + sign
    if not quoted and not outer:
        end()
    return found


def t3_commands(text, depth=0):
    """Give the words after `t3` for each command of T3 Code in a shell text."""
    found = []
    for words in commands_in(text):
        while words and (words[0] in BEFORE or re.match(r"\w+=|-|\d+(\.\d+)?[smhd]?$", words[0])):
            words = words[1:]
        name = os.path.basename(words[0]) if words else ""
        if re.fullmatch(r"t3(@[\w.-]+)?|\$\{?\w*t3\w*\}?", name, re.IGNORECASE):
            found.append(words[1:])
        elif name in SHELLS and depth < 3:
            for flag, script in zip(words[1:], words[2:]):
                if re.fullmatch(r"-[a-z]*c", flag):
                    found += t3_commands(script, depth + 1)
                    break
    return found


def started_in(command, output):
    """Give the ids that a call can have started, and the largest number of them, or None for each number."""
    ran = t3_commands(command)
    starts = [words for words in ran if words[:2] == ["thread", "start"]]
    if not starts:
        return set(), None
    if len(starts) == len(ran):
        # A loop can start more threads than its text has commands.
        return {each for match in ID.finditer(output) for each in (match[2], match[0])}, None
    # Another command of T3 Code can print the ids of other threads.
    return {match[1] or match[2] for match in PRINTED.finditer(output)}, len(starts)


class Finder:
    def __init__(self, agents, folder):
        self.agents, self.folder = agents, folder
        self.memory = {}  # What each file in AGENTS knows about its logs: positions and open calls.
        self.proofs = {}  # {thread id: {(agent, session): [(begin, end, all ids of the call, the largest number)]}}
        threading.Thread(target=self.look, daemon=True).start()

    def look(self):
        while True:
            try:
                time.sleep(LOOK if pi.look() else 1)
            except Exception:  # A session that is not known is not an error.
                time.sleep(1)

    def read(self, sessions):
        """Read what is new in the logs of these sessions, {agent: {address: [session ids]}}."""
        until = time.monotonic() + WORK
        for agent, found in sessions.items():
            ids = sorted({session for each in found.values() for session in each})
            try:
                for session, command, begin, end, output in self.agents[agent].calls(ids, self.memory.setdefault(agent, {}), until):
                    started, most = started_in(command, output)
                    for thread_id in started:
                        self.proofs.setdefault(thread_id, {}).setdefault((agent, session), []).append((begin, end, started, most))
            except Exception:  # A log can have each form after an update of its agent. Then its threads have no agent.
                continue

    def owner_of(self, thread, created):
        """Give the only session that started a thread, NOBODY for more than one, or None. `created` has the time of each thread."""
        def in_time(each, begin, end):
            # A thread that is not in the list has no time here. It can be the one that the call started.
            return each not in created or begin - CLOCK <= created[each] <= end + CLOCK

        owners = {owner for owner, calls in self.proofs.get(thread["id"], {}).items() for begin, end, ids, most in calls
                  if thread["id"] in created and in_time(thread["id"], begin, end) and (most is None or sum(in_time(each, begin, end) for each in ids) <= most)}
        if thread["found"] and thread["found"]["session"]:
            owners.add((thread["found"]["agent"], thread["found"]["session"]))
        return NOBODY if len(owners) > 1 else owners.pop() if owners else None

    def update(self, threads, sessions):
        """Give each thread its found owner in `found`, and keep it in one small file for the panel."""
        self.read(sessions)
        created = {thread["id"]: moment.timestamp() for thread in threads if (moment := reader.time_of(thread["created"]))}
        for thread in threads:
            owner, old = self.owner_of(thread, created), thread["found"]
            thread["found"] = {"terminal": None, "created": None, "agent": owner[0], "session": owner[1]} if owner else None
            if not owner or thread["found"] == old:
                continue
            try:
                record.write(self.folder, thread["id"], {"agent": owner[0], "session": owner[1]})
            except OSError:
                pass  # The disk can be full. Then only the panel does not know the owner.
        self.forget({urllib.parse.quote(thread["id"], safe="") + ".json" for thread in threads})

    def forget(self, names):
        """Remove the files of the threads that are not in the list any more."""
        try:
            for name in set(os.listdir(self.folder)) - names:
                os.unlink(os.path.join(self.folder, name))
        except OSError:
            pass
