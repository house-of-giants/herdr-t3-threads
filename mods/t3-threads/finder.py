"""Find the agent that started a thread, from the session logs of the agents that run now.

An agent started a thread if one call in its own log has all of these:

  1. The command runs `t3 thread start`. See shell.py.
  2. The output of the same call has the id of the thread, and the command does not have it.
  3. T3 Code created the thread between the start and the end of the call.
  4. Not more threads fit 2 and 3 than the call has starts.

There is one limit. If a start fails, and the same call prints the id of a thread that somebody else created
in that same time, this session gets the thread.

Two sessions with such a call give no agent, now and after a new start. The logs have private text.
This file keeps only the ids of threads, their times, and the name and the session of the agent. It has
no message with a part of a log.
"""
import os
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


class Finder:
    def __init__(self, agents, folder):
        self.agents, self.folder = agents, folder
        # For each session that is open now: what its file in AGENTS knows about its log, and the calls that can
        # start a thread, as (largest number of threads, begin, end, the ids in the output).
        self.sessions = {}
        self.hidden = {}  # The time of each thread that is in an output and not in the list. It never changes.
        threading.Thread(target=self.look, daemon=True).start()

    def look(self):
        while True:
            try:
                time.sleep(LOOK if pi.look() else 1)
            except Exception:  # A session that is not known is not an error.
                time.sleep(1)

    def read(self, sessions):
        """Read what is new in the logs of these sessions, {agent: {address: [session ids]}}, and forget all others."""
        until = time.monotonic() + WORK
        now = {(agent, session) for agent, found in sessions.items() for each in found.values() for session in each}
        self.sessions = {each: self.sessions.get(each) or ({}, []) for each in sorted(now)}
        for (agent, session), (memory, calls) in self.sessions.items():
            try:
                for start, begin, end, output in self.agents[agent].calls(session, memory, until):
                    if all(isinstance(each, (int, float)) for each in (begin, end)) and isinstance(output, str):
                        calls.append((start.most, begin, end, start.ids_in(output)))
            except Exception:  # A log can have each form after an update of its agent. Then its threads have no agent.
                continue

    def owner_of(self, thread, created):
        """Give the only session that started a thread, NOBODY for more than one, or None. `created` has the time of each thread."""
        own = thread["id"]
        kind = own.rpartition(":")[0]

        def fits(each, begin, end):
            if each not in created:  # T3 Code does not know it. It can be the thread that the call started.
                return each.rpartition(":")[0] == kind
            return begin - CLOCK <= created[each] <= end + CLOCK

        owners = {owner for owner, (_, calls) in self.sessions.items() for most, begin, end, ids in calls
                  if own in ids and own in created and fits(own, begin, end) and sum(fits(each, begin, end) for each in ids) <= most}
        if thread["found"] and thread["found"]["session"]:
            owners.add((thread["found"]["agent"], thread["found"]["session"]))
        return NOBODY if len(owners) > 1 else owners.pop() if owners else None

    def update(self, threads, sessions, created_of):
        """Give each thread its found owner in `found`, and keep it in one small file for the panel.

        `created_of` gives {id: time} for the threads that are not in the list. A list of an agent can have old ones.
        """
        self.read(sessions)
        listed = {thread["id"]: thread["created"] for thread in threads}
        ids = {each for _, calls in self.sessions.values() for call in calls for each in call[3]} - set(listed)
        self.hidden = {each: self.hidden[each] for each in ids if each in self.hidden}
        self.hidden.update(created_of(sorted(ids - set(self.hidden))))
        created = {each: moment.timestamp() for each, text in {**self.hidden, **listed}.items() if (moment := reader.time_of(text))}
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
