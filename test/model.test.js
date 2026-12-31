import assert from "node:assert/strict";
import { test } from "node:test";
import { answerOf, certain, groupsOf, isWebAddress, labelOf, linkOf, messageOf, problemOf, settingsOf, shownThreads, terminalsOf, warningOf } from "../mods/t3-threads/model.js";

const thread = (id, agent = null, status = "working") => ({ id, status, agent });
/** Give the groups as [[key, [thread id]]]. */
const grouped = (threads, agents, machine = null) =>
  groupsOf(threads, agents.map(address => ({ address })), machine).map(group => [group.key, group.threads.map(each => each.id)]);

test("a thread shows one time, under its agent or in the T3 group", () => {
  const threads = [thread("a", "t2"), thread("b"), thread("c", "t1"), thread("d", "t2"), thread("closed since the read", "t9")];
  assert.deepEqual(grouped(threads, ["t1", "t2", "t5"]), [["t1", ["c"]], ["t2", ["a", "d"]], ["others", ["b", "closed since the read"]]]);
});

test("the agent in terminal t3 has its own group and not the T3 group", () => {
  assert.deepEqual(grouped([thread("a", "t3"), thread("b")], ["t3"]), [["t3", ["a"]], ["others", ["b"]]]);
});

test("with T3 on another machine, an agent is on that machine", () => {
  assert.deepEqual(grouped([thread("a", "t1")], ["t1", "box/t1"], "box"), [["box/t1", ["a"]]]);
});

test("threads.py gets the terminals of the T3 machine with their addresses there", () => {
  const program = { key: "hermes", name: "Hermes" }, foreground = { pid: 7, argv: ["hermes", "x".repeat(5000)], cwd: "/private" };
  const terminals = [{ address: "t1", state: "live", created_ms: 5 }, { address: "box/t2", state: "live", created_ms: 6, program, foreground, parent: "box/t4" },
    { address: "box/t4", state: "live", created_ms: 4, program: { key: "claude-code" }, foreground: { pid: 8, argv: ["claude", "secret"] }, parent: "vps/t1" },
    { address: "box/t5", state: "finished", created_ms: 3, parent: "box/t4" }];
  const agents = [{ address: "box/t4" }, { address: "t2" }];
  assert.deepEqual(terminalsOf(terminals, agents, "box"), [
    { address: "t2", agent: "hermes", pid: 7, argv: ["hermes", ""], created: 6, parent: "t4", listed: false },
    { address: "t4", agent: "claude-code", pid: 8, argv: [], created: 4, parent: null, listed: true }], "only Hermes needs its arguments");
  assert.deepEqual(terminalsOf(terminals, agents, null).map(each => [each.address, each.listed]), [["t1", false]]);
});

test("after a failed read, a thread stays only with the program that had it", () => {
  const terminal = (address, agent, pid, created = 5) => ({ address, agent, pid, created });
  const before = [terminal("t1", "hermes", 7), terminal("t2", "hermes", 8), terminal("t3", "codex", 9), terminal("t4", "codex", 10)];
  const now = [terminal("t1", "hermes", 7), terminal("t2", "codex", 8), terminal("t3", "codex", 11)];
  const threads = ["t1", "t2", "t3", "t4", null].map((agent, index) => thread(`${index}`, agent));
  assert.deepEqual(certain(threads, before, now).map(each => each.agent), ["t1", null, null, null, null]);
});

test("a group has the order of the sidebar, and a fold does not hide a thread that needs you", () => {
  const done = (id, status, hour) => ({ ...thread(id, null, status), since: hour && `2026-06-01T${hour}:00:00.000Z` });
  const threads = [done("no time", "unknown", null), done("early", "done", "08"), thread("waits", null, "waiting"), thread("works 1"), done("late", "stopped", "10"),
    thread("asks 1", null, "needs_you"), done("middle", "done", "09"), thread("fails", null, "failed"), thread("works 2"), thread("asks 2", null, "needs_you")];
  const [group] = groupsOf(threads, [], null);
  assert.deepEqual(shownThreads(group, false).map(each => each.id), ["asks 1", "fails", "asks 2", "works 1", "works 2", "waits", "late", "middle", "early", "no time"]);
  assert.deepEqual(shownThreads(group, true).map(each => each.id), ["asks 1", "asks 2"]);
});

test("an agent has the space and the name that Herdr shows", () => {
  const agent = { address: "t1", tab: "x", tab_name: "2", space_name: "Storefront", program: { key: "hermes", name: "Hermes" }, title: "t1", pane_name: null };
  const name = (more, named = false) => labelOf({ ...agent, ...more }, [{ tabs: [{ id: "x", named }] }]);
  assert.deepEqual(name({}), { space: "Storefront", detail: "Hermes" });
  assert.equal(name({ title: "✳ Checkout bug" }).detail, "Checkout bug");
  assert.equal(name({ title: "me@host: ~/code" }).detail, "Hermes");
  assert.equal(name({ title: "~/code" }).detail, "Hermes");
  assert.equal(name({ title: "Checkout bug", tab_name: "Release" }, true).detail, "Release");
  assert.equal(name({ title: "Checkout bug", tab_name: "Release", pane_name: "Lead" }, true).detail, "Lead");
});

test("a click opens the thread in the T3 that has it", () => {
  const document = { environment: "env-1", origin: "http://127.0.0.1:3773", app: false, running: true };
  const link = (settings, more) => linkOf({ id: "thread:a/b" }, { ...document, ...more }, { machine: null, url: null, ...settings });
  assert.equal(link({}), "http://127.0.0.1:3773/env-1/thread%3Aa%2Fb");
  assert.equal(link({}, { app: true }), "t3code://threads/env-1/thread%3Aa%2Fb");
  assert.equal(link({}, { origin: null, running: null }), "t3code://threads/env-1/thread%3Aa%2Fb");
  assert.equal(link({ machine: "box" }), "t3code://threads/env-1/thread%3Aa%2Fb", "127.0.0.1 is another computer here");
  assert.equal(link({ machine: "box", url: "https://t3.example.com/" }, { app: true }), "https://t3.example.com/env-1/thread%3Aa%2Fb");
});

test("without the app, a click has no address while T3 Code does not run", () => {
  const link = (settings, more) => linkOf({ id: "a" }, { environment: "e", origin: null, app: false, running: false, ...more }, { machine: null, url: null, ...settings });
  assert.equal(link({}), null);
  assert.equal(link({}, { origin: "http://127.0.0.1:3773" }), null, "T3 ended without a cleanup");
  assert.equal(link({}, { app: true }), "t3code://threads/e/a", "the link starts the app");
  assert.equal(link({ url: "https://t3.example.com" }), "https://t3.example.com/e/a");
});

test("settings have defaults, and an error names the problem", () => {
  const defaults = { machine: null, data: null, url: null };
  assert.deepEqual(settingsOf(null), { settings: defaults, error: null });
  assert.equal(isWebAddress("https://t3.example.com/a"), true);
  assert.equal(isWebAddress("https://t3\u200b.example.com"), false, "sidebar.py refuses a sign that nobody sees");
  assert.deepEqual(settingsOf('{"machine": " box ", "data": ""}'), { settings: { ...defaults, machine: "box" }, error: null });
  for (const [text, word] of [["{", /JSON/], ["[]", /object/], ['{"machin": "box"}', /machin/], ['{"data": 3}', /data/], ['{"url": "t3.example.com"}', /http/],
    ['{"url": "https://t3.example.com/?tab=1"}', /url/], ['{"url": "https://t3.example.com/#top"}', /url/], ['{"url": "https://?a"}', /url/], ['{"toString": "x"}', /toString/]]) {
    assert.match(settingsOf(text).error, word);
  }
});

test("each problem has its own text", () => {
  const ok = { state: "ok", threads: [] };
  const title = more => messageOf({ document: ok, problem: null, settingsError: null, machine: null, rows: 0, ...more })?.title;
  assert.equal(title({ document: null }), "Reading T3 Code…");
  assert.equal(title({}), "No active threads");
  assert.match(messageOf({ document: { ...ok, running: false }, rows: 0 }).text, /not running/);
  assert.equal(title({ rows: 2 }), undefined);
  assert.equal(title({ document: { state: "not_found", data: "/x/.t3" } }), "T3 Code not found");
  assert.equal(title({ document: { state: "unsupported", reason: "r" } }), "T3 Code version not supported");
  assert.equal(title({ settingsError: "bad", rows: 2 }), "Settings have an error");
  assert.match(messageOf({ document: { state: "not_found", data: "/x/.t3" }, machine: "box" }).text, /\/x\/\.t3 on box/);
});

test("a failed read is never an empty list", () => {
  const problem = problemOf({ code: 1, stderr: "Traceback\nOperationalError: database is locked" }, null);
  assert.deepEqual([problem.kind, problem.reason], ["read", "OperationalError: database is locked"]);
  for (const document of [null, { state: "ok", threads: [] }]) {
    assert.equal(messageOf({ document, problem, rows: 0 }).title, "Cannot read T3 Code");
  }
  const offline = problemOf({ error: "`herdr.exec`: box is unreachable: Connection refused" }, "box");
  assert.deepEqual([offline.title, offline.reason], ["Cannot reach box", "Connection refused"]);
  assert.equal(problemOf({ error: "`herdr.exec`: box is unreachable: cannot reach me@box.example.com: Connection refused" }, "box").reason, "Connection refused");
  assert.equal(problemOf({ code: 1, stderr: "xcode-select: note: no developer tools were found" }, null).kind, "python");
  assert.deepEqual(["This Mac has no Python 3.\n", "sh: 1: exec: python3: not found"].map(stderr => problemOf({ code: 127, stderr }, "mini")).map(each => [each.title, each.reason.includes("xcode-select --install")]),
    [["Python 3 not found", true], ["Python 3 not found", false]], "only a Mac has this command");
});

test("a failed read shows its own problem and not the last answer without a list", () => {
  const problem = problemOf({ error: "timeout" }, "box");
  for (const document of [{ state: "not_found", data: "~/.t3" }, { state: "unsupported", reason: "r" }]) {
    assert.equal(messageOf({ document, problem, machine: "box", rows: 0 }).title, "Cannot reach box");
  }
  assert.equal(messageOf({ document: { state: "ok" }, problem, machine: "box", rows: 2 }), null, "the last list stays");
});

test("the answer is the last line, and a different answer is not a problem of the connection", () => {
  const row = { id: "a", title: "A", status: "working", agent: null };
  const answer = { state: "ok", environment: "env-1", threads: [row] };
  assert.deepEqual(answerOf(`Welcome to box\n${JSON.stringify(answer)}\n`), answer);
  assert.deepEqual(answerOf('{"state": "not_found", "data": "~/.t3"}').data, "~/.t3");
  for (const text of ["", "Welcome to box", `${JSON.stringify(answer)}\n{}`, "null", '{"state": "ok"}', '{"state": "ok", "threads": []}',
    '{"state": "ok", "environment": "e", "threads": [null]}', '{"state": "ok", "environment": "e", "threads": [{"id": "a"}]}']) {
    assert.throws(() => answerOf(text), error => problemOf(error, "box").title === "Cannot read T3 Code", text);
  }
});

test("an old list says how old it is", () => {
  const document = { state: "ok", running: true };
  const problem = problemOf({ error: "timeout" }, "box");
  assert.equal(warningOf({ document, problem, age: 5000 }), null);
  assert.equal(warningOf({ document, problem, age: 185000 }), "Cannot reach box. This list is from 3 min ago.");
  assert.equal(warningOf({ document, problem: null, age: 0 }), null);
  const stopped = { state: "ok", running: false };
  for (const each of [null, problem]) assert.match(warningOf({ document: stopped, problem: each, age: 5000 }), /not running/);
  assert.match(warningOf({ document: stopped, problem, age: 13000 }), /Cannot reach box/);
});
