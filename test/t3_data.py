"""Make a T3 Code data directory for tests. The tables have the columns and the indexes that the reader uses."""
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

START = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=90)  # A finished thread of yesterday has no row.
PAYLOAD = "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json, '$.{}') END"
SCHEMA = f"""
PRAGMA journal_mode = WAL;
CREATE TABLE projection_projects (project_id TEXT PRIMARY KEY, title TEXT NOT NULL);
CREATE TABLE orchestration_v2_projection_threads (
  thread_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, title TEXT NOT NULL, created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL, archived_at TEXT, deleted_at TEXT, payload_json TEXT NOT NULL);
CREATE INDEX orchestration_v2_projection_threads_active_shell_idx ON orchestration_v2_projection_threads(
  updated_at, thread_id, project_id, {PAYLOAD.format('lineage.relationshipToParent')},
  {PAYLOAD.format('lineage.sideChat')}, {PAYLOAD.format('settledOverride')}, {PAYLOAD.format('snoozedUntil')})
  WHERE deleted_at IS NULL AND archived_at IS NULL;
CREATE TABLE orchestration_v2_projection_runs (
  run_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, ordinal INTEGER NOT NULL, status TEXT NOT NULL,
  requested_at TEXT NOT NULL, completed_at TEXT, payload_json TEXT NOT NULL);
CREATE UNIQUE INDEX orchestration_v2_projection_runs_thread_ordinal_idx
  ON orchestration_v2_projection_runs(thread_id, ordinal);
CREATE INDEX orchestration_v2_projection_runs_recovery_idx ON orchestration_v2_projection_runs(status, thread_id)
  WHERE status IN ('queued', 'preparing', 'starting', 'running', 'waiting');
CREATE TABLE orchestration_v2_projection_turn_items (
  turn_item_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, type TEXT NOT NULL, status TEXT NOT NULL,
  payload_json TEXT NOT NULL);
CREATE INDEX orchestration_v2_projection_turn_items_thread_type_idx
  ON orchestration_v2_projection_turn_items(thread_id, type, status);
CREATE TABLE orchestration_v2_projection_subagents (
  subagent_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, run_id TEXT, status TEXT NOT NULL,
  completion_delivery_state TEXT);
CREATE INDEX orchestration_v2_projection_subagents_settled_idx
  ON orchestration_v2_projection_subagents(thread_id, status, completion_delivery_state, run_id);
"""


def at(minute):
    """Give a time in the T3 format. Minute 0 is 90 minutes before the tests, so its age is 1 h in the next 29 minutes too."""
    return (START + timedelta(minutes=minute)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class T3:
    def __init__(self, folder, environment="env-1"):
        self.data = folder
        self.state = os.path.join(folder, "userdata")
        os.makedirs(self.state)
        self.write("environment-id", environment + "\n")
        self.database = os.path.join(self.state, "statev2.sqlite")
        self.con = sqlite3.connect(self.database)
        self.con.executescript(SCHEMA)
        self.count = 0

    def write(self, name, text):
        with open(os.path.join(self.state, name), "w", encoding="utf-8") as file:
            file.write(text)

    def insert(self, table, **values):
        self.count += 1
        marks = ", ".join("?" * len(values))
        self.con.execute(f"insert into {table} ({', '.join(values)}) values ({marks})", tuple(values.values()))
        self.con.commit()

    def project(self, project_id, title):
        self.insert("projection_projects", project_id=project_id, title=title)

    def thread(self, thread_id, *runs, title=None, project="p", minute=0, archived=None, deleted=None,
               parent=None, relation="root", lineage=None, **payload):
        """Add a thread. Each run is a status, or a status with the minutes of its request and its end."""
        lineage = {"rootThreadId": parent or thread_id, "parentThreadId": parent,
                   "relationshipToParent": relation, **(lineage or {})}
        self.insert("orchestration_v2_projection_threads", thread_id=thread_id, project_id=project,
                    title=title or thread_id, created_at=at(minute), updated_at=at(minute),
                    archived_at=archived, deleted_at=deleted,
                    payload_json=json.dumps({"lineage": lineage, "pullRequests": [], **payload}))
        for ordinal, run in enumerate(runs, 1):
            status, asked, ended = run if isinstance(run, tuple) else (run, minute, minute + 5)
            started = None if status == "never started" else at(asked)
            status = "cancelled" if status == "never started" else status
            is_open = status in ("queued", "preparing", "starting", "running", "waiting")
            self.insert("orchestration_v2_projection_runs", run_id=f"{thread_id}-{ordinal}", thread_id=thread_id,
                        ordinal=ordinal, status=status, requested_at=at(asked),
                        completed_at=None if is_open else at(ended), payload_json=json.dumps({"startedAt": started}))

    def subagent(self, thread_id, parent, *runs, status="running", **more):
        """Add a subagent thread and the link that its parent has to it."""
        self.thread(thread_id, *runs, parent=parent, relation="subagent", **more)
        self.insert("orchestration_v2_projection_subagents", subagent_id=f"s-{thread_id}", thread_id=parent,
                    status=status)

    def request(self, thread_id, kind="user_input_request", status="waiting", minute=0):
        self.insert("orchestration_v2_projection_turn_items", turn_item_id=f"i-{self.count}", thread_id=thread_id,
                    type=kind, status=status, payload_json=json.dumps({"startedAt": at(minute)}))
