import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdir, mkdtemp, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { beforeEach, test } from "node:test";
import { cx, find, herdr, reset, settled, texts, tick, urlOf } from "./herdr_stub.js";

const { default: T3Threads } = await import(await urlOf("main.js"));

const thread = (id, status = "working") => ({ id, title: id, project: "p", status, agent: null });
const answer = more => ({ state: "ok", environment: "env-1", origin: "http://127.0.0.1:3773", app: false, running: true, threads: [thread("a"), thread("b"), thread("c")], ...more });

async function start(given) {
  herdr.answer = given;
  const panel = new T3Threads();
  panel.init({}, cx);
  await settled();
  return panel;
}
const click = (panel, id) => find(panel.render(), id).click({}, cx);

beforeEach(reset);

test("a click on a row opens the thread of that row", async () => {
  const panel = await start(answer());
  for (const id of ["b", "c", "a"]) click(panel, `thread-${id}`);
  assert.deepEqual(herdr.opened, ["b", "c", "a"].map(id => `http://127.0.0.1:3773/env-1/${id}`));
});

test("with the desktop app, a click gives the link of the thread to the system", async () => {
  const panel = await start(answer({ app: true }));
  herdr.execs = [];
  click(panel, "thread-b");
  assert.deepEqual(herdr.execs, [["xdg-open", ["t3code://threads/env-1/b"]]]);
  assert.deepEqual(herdr.opened, []);
});

test("a click while T3 Code does not run says so and opens nothing", async () => {
  const panel = await start(answer({ running: false, origin: null }));
  herdr.execs = [];
  click(panel, "thread-b");
  assert.equal(herdr.notices[0].title, "T3 Code is not running");
  assert.deepEqual([herdr.execs, herdr.opened], [[], []]);
});

/** Give a thread and its agent in a terminal of Herdr. */
const withAgent = (address, local = address) => {
  const program = { key: "hermes", name: "Hermes" };
  herdr.terminals = [{ address, state: "live", created_ms: 5, program, foreground: { pid: 7, argv: ["hermes"] }, parent: null }];
  herdr.agents = [{ address, program, pane: "pane-9", tab: "x", tab_name: "Checkout", space_name: "Storefront" }];
  return { ...thread("a"), agent: local };
};

test("a click on a group goes to the pane of its agent", async () => {
  const panel = await start(answer({ threads: [withAgent("t1")] }));
  click(panel, "group-t1");
  assert.deepEqual(herdr.runs, [["pane.focus", { pane: "pane-9" }]]);
});

test("a thread stays under its agent when one read fails", async () => {
  const panel = await start(answer({ threads: [withAgent("t1")] }));
  herdr.answer = null;
  await tick();
  assert.ok(find(panel.render(), "group-t1"));
  const program = { key: "codex", name: "Codex" };
  Object.assign(herdr.terminals[0], { program });
  Object.assign(herdr.agents[0], { program });
  await tick();
  assert.equal(find(panel.render(), "group-t1"), undefined, "another agent has the terminal now");
  assert.ok(find(panel.render(), "thread-a"));
});

test("a thread leaves an agent that is gone, also while the panel waits longer for Python", async () => {
  const panel = await start(answer({ threads: [withAgent("t1")] }));
  herdr.fails = { code: 127, stdout: "", stderr: "" };
  await tick();
  assert.ok(find(panel.render(), "group-t1"));
  const program = { key: "codex", name: "Codex" };
  Object.assign(herdr.terminals[0], { program });
  Object.assign(herdr.agents[0], { program });
  Object.assign(herdr, { execs: [], draws: 0 });
  await tick();
  assert.equal(herdr.draws, 1);
  assert.equal(herdr.execs.length, 0, "the panel waits before it starts Python again");
  assert.equal(find(panel.render(), "group-t1"), undefined);
  assert.ok(find(panel.render(), "thread-a"));
});

test("a thread stays away from an agent that another agent replaced during a slow read", async () => {
  const panel = await start(answer({ threads: [withAgent("t1")] }));
  assert.ok(find(panel.render(), "group-t1"));
  let answers;
  herdr.wait = new Promise(done => { answers = done; });
  for (const timer of herdr.timers) timer(cx);
  while (herdr.execs.length < 2) await new Promise(setImmediate);
  const program = { key: "codex", name: "Codex" };
  Object.assign(herdr.terminals[0], { program });
  Object.assign(herdr.agents[0], { program });
  answers();
  await settled();
  assert.equal(find(panel.render(), "group-t1"), undefined);
  assert.ok(find(panel.render(), "thread-a"));
});

test("with a machine in the settings, one program runs there and gets its terminals", async () => {
  herdr.settings = '{"machine": "box", "data": "/srv/t3"}';
  const panel = await start(answer({ threads: [withAgent("box/t1", "t1")] }));
  const [[program, given, { on }], ...others] = herdr.execs;
  assert.deepEqual([program, on, others.length], ["sh", "box", 0]);
  assert.deepEqual(JSON.parse(given[6]).input, { data: "/srv/t3", terminals: [
    { address: "t1", agent: "hermes", pid: 7, argv: ["hermes"], created: 5, parent: null, listed: true }] });
  assert.ok(find(panel.render(), "group-box/t1"));
});

test("the program that the panel sends runs without a file of the mod, also with many long terminals", async () => {
  herdr.settings = '{"data": "/no/such/文件夹 🎉"}';
  const program_of = { key: "hermes", name: "Hermes" }, argv = ["hermes", "é".repeat(3900)];
  herdr.terminals = Array.from({ length: 60 }, (_, index) => ({ address: `t${index}`, state: "live", created_ms: 5, program: program_of, foreground: { pid: 7, argv } }));
  await start(answer());
  const [[program, given]] = herdr.execs;
  const said = execFileSync(program, given, { cwd: "/", encoding: "utf8" });
  assert.deepEqual(JSON.parse(said), { state: "not_found", data: "/no/such/文件夹 🎉" });
});

test("on a Mac, the panel never starts /usr/bin/python3, which can open an install window", async () => {
  await start(answer());
  const [[program, given]] = herdr.execs;
  assert.ok(given[1].includes(" /opt/homebrew/bin /usr/local/bin "));
  const home = await mkdtemp(join(tmpdir(), "t3-python-"));
  try {
    const put = async (path, text) => {
      await mkdir(dirname(join(home, path)), { recursive: true });
      await writeFile(join(home, path), `#!/bin/sh\n${text}\n`, { mode: 0o755 });
    };
    const say = name => `echo "${name}: $*"`;
    await put("bin/uname", "echo Darwin");
    await put("bin/xcode-select", `[ "$*" = -p ] && [ -d "${home}/the tools" ] && echo "${home}/the tools"`);
    await mkdir(join(home, "link"));
    await symlink("/usr/bin/python3", join(home, "link/python3")); // Another name of the same file.
    // The real folders of Homebrew can have a Python on the computer that runs this test.
    const script = given[1].replace("/opt/homebrew/bin /usr/local/bin", `${home}/arm ${home}/intel`);
    const started = () => spawnSync(program, ["-c", script, "sh", "-I", "a  b"], { encoding: "utf8", env: { PATH: `${home}/link:${home}/bin:/usr/bin/:/usr/bin:/bin` } });
    const none = started();
    assert.deepEqual([none.status, none.stdout, none.stderr], [127, "", "This Mac has no Python 3.\n"]);
    for (const [path, name] of [["the tools/usr/bin/python3", "tools"], ["intel/python3", "intel"], ["arm/python3", "arm"], ["bin/python3", "own"]]) {
      await put(path, say(name));
      assert.equal(started().stdout, `${name}: -I a  b\n`, "the one in PATH comes first, and the developer tools come last");
    }
  } finally { await rm(home, { recursive: true }); }
});

test("a change of the settings removes the list of the old T3 Code", async () => {
  const panel = await start(answer());
  Object.assign(herdr, { settings: '{"machine": "box"}', answer: null });
  await tick();
  assert.equal(find(panel.render(), "thread-a"), undefined);
});

test("a click on a row of the old T3 Code does nothing while the panel reads the new one", async () => {
  const panel = await start(answer({ app: true }));
  const old = panel.render();
  let answers;
  herdr.wait = new Promise(done => { answers = done; });
  Object.assign(herdr, { settings: '{"machine": "box"}', execs: [], draws: 0 });
  for (const timer of herdr.timers) timer(cx);
  while (!herdr.execs.length) await new Promise(setImmediate);
  assert.equal(herdr.draws, 1, "the old list goes away before the new one is there");
  assert.equal(find(panel.render(), "thread-a"), undefined);
  find(old, "thread-a").click({}, cx); // Herdr did not draw yet.
  assert.deepEqual([herdr.execs.length, herdr.opened, herdr.notices], [1, [], []]);
  answers();
  await settled();
  assert.ok(find(panel.render(), "thread-a"));
});

test("an error of the old machine does not show with the name of the new one", async () => {
  Object.assign(herdr, { settings: '{"machine": "old-box"}', fails: { code: 1, stdout: "", stderr: "disk error" } });
  const panel = await start(answer());
  const said = () => JSON.stringify(texts(panel.render()));
  assert.match(said(), /on old-box.*disk error/);
  herdr.wait = new Promise(() => {}); // The first read of the new machine does not end.
  herdr.settings = '{"machine": "new-box"}';
  for (const timer of herdr.timers) timer(cx);
  while (herdr.execs.length < 2) await new Promise(setImmediate);
  assert.match(said(), /on new-box.*Reading T3 Code/);
  assert.doesNotMatch(said(), /disk error|Cannot read/);
  herdr.tasks = [];
});

test("the panel reads at each tick, but not while the window is hidden", async () => {
  await start(answer());
  const hidden = async () => { reset(); herdr.visible = false; new T3Threads().init({}, cx); await settled(); return herdr.execs.length; };
  const reads = async visible => {
    Object.assign(herdr, { visible, execs: [] });
    await tick();
    return herdr.execs.length;
  };
  assert.deepEqual([await reads(true), await reads(false), await reads(false), await reads(true)], [1, 0, 0, 1]);
  assert.equal(await hidden(), 0, "a panel that starts in a hidden window waits");
});

test("only a change draws the window again", async () => {
  await start(answer({ running: false }));
  assert.equal(herdr.draws, 1);
  await tick();
  await tick();
  assert.equal(herdr.draws, 1, "the same answer and the same warning");
  herdr.answer = answer({ running: false, threads: [thread("a", "done")] });
  await tick();
  assert.equal(herdr.draws, 2);
});

test("a row of an old draw opens only in the T3 Code that it is from", async () => {
  const panel = await start(answer());
  const old = panel.render();
  herdr.answer = answer({ threads: [thread("d"), thread("a")] }); // A new read of the same T3 Code.
  await tick();
  find(old, "thread-a").click({}, cx);
  assert.deepEqual(herdr.opened, ["http://127.0.0.1:3773/env-1/a"]);
  Object.assign(herdr, { opened: [], answer: answer({ environment: "env-2", threads: [thread("a")] }) });
  for (const change of [() => {}, () => { herdr.settings = '{"data": "/srv/two"}'; }]) {
    change();
    await tick();
    find(old, "thread-a").click({}, cx); // Herdr did not draw yet.
    assert.deepEqual([herdr.opened, herdr.notices], [[], []]);
  }
  click(panel, "thread-a");
  assert.deepEqual(herdr.opened, ["http://127.0.0.1:3773/env-2/a"]);
});
