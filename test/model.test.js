import assert from "node:assert/strict";
import { test } from "node:test";
import { answerOf, groupsOf, isDocument, isSessions, labelOf, linkOf, messageOf, problemOf, programsOf, sessionsNow, settingsOf, shownThreads, warningOf } from "../mods/t3-threads/model.js";

const thread = (id, record, status = "working") => ({ id, status, record: record && { terminal: null, agent: null, session: null, written: 1000, ...record } });
const terminal = (address, more) => ({ address, created_ms: 500, ...more });
const live = more => ({
  agents: [{ address: "t1" }, { address: "t2" }],
  terminals: [terminal("t1"), terminal("t2")],
  sessions: {}, machine: null, ...more,
});
/** Give the groups as { key: [thread id] }. */
const grouped = (threads, more) => Object.fromEntries(groupsOf(threads, live(more)).map(group => [group.key, group.threads.map(each => each.id)]));

test("a thread shows one time, under the agent in its record or in the T3 group", () => {
  const threads = [thread("a", { terminal: "t2" }), thread("b", null), thread("c", { terminal: "t1" }), thread("d", { terminal: "t2" }), thread("e", { terminal: "t9" })];
  assert.deepEqual(grouped(threads), { t1: ["c"], t2: ["a", "d"], others: ["b", "e"] });
});

test("the agent in terminal t3 has its own group and not the T3 group", () => {
  const more = { agents: [{ address: "t3" }], terminals: [terminal("t3")] };
  assert.deepEqual(grouped([thread("a", { terminal: "t3" }), thread("b")], more), { t3: ["a"], others: ["b"] });
});

test("groups have the order of the agents, T3 is last, and an agent without threads has no group", () => {
  const groups = groupsOf([thread("a"), thread("b", { terminal: "t2" })], live());
  assert.deepEqual(groups.map(group => group.key), ["t2", "others"]);
  assert.deepEqual(groups.map(group => group.agent?.address), ["t2", undefined]);
});

test("a session stays with its agent after a resume in another tab", () => {
  const threads = [thread("a", { agent: "hermes", session: "s1" })];
  assert.deepEqual(grouped(threads, { sessions: { hermes: { t1: ["s0", "s1"] } } }), { t1: ["a"] });
  assert.deepEqual(grouped(threads, { sessions: { hermes: { t1: ["s5"], t2: ["s1", "s2"] } } }), { t2: ["a"] });
});

test("a session that is closed, in two tabs or of another agent goes to the T3 group", () => {
  const threads = [thread("a", { agent: "hermes", session: "s1" })];
  for (const sessions of [{}, { hermes: {} }, { hermes: { t1: ["s1"], t2: ["s1"] } }, { other: { t1: ["s1"] } }]) {
    assert.deepEqual(grouped(threads, { sessions }), { others: ["a"] });
  }
});

test("a new terminal with an old address does not get the thread", () => {
  assert.deepEqual(grouped([thread("a", { terminal: "t1", written: 499 })]), { others: ["a"] });
  assert.deepEqual(grouped([thread("a", { terminal: "t1", written: 500 })]), { t1: ["a"] });
});

test("a thread from a helper goes to the agent that started the helper", () => {
  const terminals = [terminal("t1"), terminal("t5", { parent: "t1" }), terminal("t6", { parent: "t5" }), terminal("t7"), terminal("t8", { parent: "t8" })];
  const threads = [thread("a", { terminal: "t6" }), thread("shell", { terminal: "t7" }), thread("loop", { terminal: "t8" })];
  assert.deepEqual(grouped(threads, { terminals }), { t1: ["a"], others: ["shell", "loop"] });
});

test("with T3 on another machine, a terminal is on that machine", () => {
  const more = { agents: [{ address: "t1" }, { address: "box/t1" }], terminals: [terminal("t1"), terminal("box/t1")], machine: "box" };
  assert.deepEqual(grouped([thread("a", { terminal: "t1" })], more), { "box/t1": ["a"] });
});

test("only programs of the agent on the T3 machine go to the session lookup", () => {
  const hermes = { program: { key: "hermes" }, foreground: { pid: 7, argv: ["hermes"], cwd: "/private" } };
  const terminals = [terminal("t1", hermes), terminal("box/t2", hermes), terminal("t3", { ...hermes, program: { key: "claude" } }), terminal("t4", { ...hermes, foreground: null })];
  assert.deepEqual(programsOf("hermes", terminals, null), { t1: { pid: 7, argv: ["hermes"] } });
  assert.deepEqual(programsOf("hermes", terminals, "box"), { "box/t2": { pid: 7, argv: ["hermes"] } });
});

test("the sessions of a program are gone when another program takes its terminal", () => {
  const runs = (address, pid, argv) => terminal(address, { program: { key: "hermes" }, foreground: { pid, argv } });
  const before = [runs("t1", 7, ["hermes"]), runs("t2", 8, ["hermes"]), runs("t4", 9, ["hermes"])];
  const lookups = { hermes: { programs: programsOf("hermes", before, null), sessions: { t1: ["s1"], t2: ["s2"], t4: ["s4"] } } };
  assert.deepEqual(sessionsNow(lookups, before, null), { hermes: { t1: ["s1"], t2: ["s2"], t4: ["s4"] } });
  const now = [runs("t1", 7, ["hermes"]), runs("t2", 12, ["hermes"]), terminal("t4", { program: { key: "claude" }, foreground: { pid: 9, argv: ["claude"] } })];
  assert.deepEqual(sessionsNow(lookups, now, null), { hermes: { t1: ["s1"] } });
});

test("a thread that needs you is first in its group, and a fold does not hide it", () => {
  const threads = [thread("a"), thread("b", null, "done"), thread("c", null, "needs_you"), thread("d", null, "failed"), thread("e", null, "needs_you")];
  const [group] = groupsOf(threads, live());
  assert.deepEqual(shownThreads(group, false).map(each => each.id), ["c", "e", "a", "b", "d"]);
  assert.deepEqual(shownThreads(group, true).map(each => each.id), ["c", "e"]);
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
});

test("a failed read shows its own problem and not the last answer without a list", () => {
  const problem = problemOf({ error: "timeout" }, "box");
  for (const document of [{ state: "not_found", data: "~/.t3" }, { state: "unsupported", reason: "r" }]) {
    assert.equal(messageOf({ document, problem, machine: "box", rows: 0 }).title, "Cannot reach box");
  }
  assert.equal(messageOf({ document: { state: "ok" }, problem, machine: "box", rows: 2 }), null, "the last list stays");
});

test("the answer is the last line, and a different answer is not a problem of the connection", () => {
  const row = { id: "a", title: "A", status: "working", record: null };
  const answer = { state: "ok", environment: "env-1", threads: [row] };
  assert.deepEqual(answerOf(`Welcome to box\n${JSON.stringify(answer)}\n`, isDocument), answer);
  assert.deepEqual(answerOf('{"state": "not_found", "data": "~/.t3"}', isDocument).data, "~/.t3");
  assert.deepEqual(answerOf('{"t1": ["s1"]}', isSessions), { t1: ["s1"] });
  for (const [text, isAnswer] of [["", isDocument], ["Welcome to box", isDocument], [`${JSON.stringify(answer)}\n{}`, isDocument],
    ['{"state": "ok"}', isDocument], ["null", isDocument],
    ['{"state": "ok", "threads": []}', isDocument], ['{"state": "ok", "environment": "e", "threads": [null]}', isDocument],
    ['{"state": "ok", "environment": "e", "threads": [{"id": "a"}]}', isDocument],
    ["null", isSessions], ["[]", isSessions], ['{"t1": "s1"}', isSessions], ['{"t1": [null]}', isSessions]]) {
    assert.throws(() => answerOf(text, isAnswer), error => problemOf(error, "box").title === "Cannot read T3 Code", text);
  }
});

test("an old list says how old it is", () => {
  const document = { state: "ok", running: true };
  const problem = problemOf({ error: "timeout" }, "box");
  assert.equal(warningOf({ document, problem, age: 5000 }), null);
  assert.equal(warningOf({ document, problem, age: 185000 }), "Cannot reach box. This list is from 3 min ago.");
  assert.equal(warningOf({ document, problem: null, age: 0 }), null);
  assert.match(warningOf({ document: { state: "ok", running: false }, problem: null, age: 0 }), /not running/);
  assert.equal(warningOf({ document: { state: "ok", running: null }, problem: null, age: 0 }), null);
});
