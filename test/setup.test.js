import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { buttons, cx, find, herdr, machine, reset, service, settled, texts, tick, urlOf } from "./herdr_stub.js";

const { default: T3Threads } = await import(await urlOf("main.js"));

const LOCAL = { name: null, layout: "ready" }, BOX = { name: "box", layout: "ready" };
const NOTHING = machine({ directories: [] });
const threads = { state: "ok", environment: "env-1", origin: "http://127.0.0.1:3773", app: false, running: true, threads: [{ id: "a", title: "a", project: "p", status: "working", agent: null }] };

/** Let each machine have an answer for `look`. A step that changes something gives the answer of `after`, and the next looks too. */
const answers = (looks, after = {}) => {
  herdr.install = async (step, on) => {
    const answer = await (step === "look" ? looks[on ?? "local"] : after[step]);
    if (answer.state === "ok") looks[on ?? "local"] = answer;
    return answer;
  };
};
async function open() {
  herdr.answer = threads;
  herdr.timers = [];
  const panel = new T3Threads();
  panel.init({}, cx);
  await settled();
  return panel;
}
const click = async (panel, id) => {
  const button = find(panel.render(), id);
  assert.ok(button?.click, `there is no button ${id} in ${buttons(panel.render())}`);
  button.click({}, cx);
  await settled();
};
const said = panel => texts(panel.render()).join("\n");
const changes = () => herdr.steps.filter(([step]) => step !== "look");
const has = (panel, id) => Boolean(find(panel.render(), id));

beforeEach(reset);

test("herdr-app check starts no program", async () => {
  herdr.checks = true;
  await open();
  assert.deepEqual([herdr.steps, herdr.execs, herdr.timers], [[], [], []]);
});

test("the panel installs nothing before the click, and one click installs with what it found", async () => {
  answers({ local: machine() }, { install: machine({ service: service({ data: "~/.t3" }) }) });
  const panel = await open();
  for (let count = 0; count < 3; count++) await tick();
  assert.deepEqual(changes(), []);
  assert.match(said(panel), /installs a small background program on this computer/);
  await click(panel, "turn-on");
  assert.deepEqual(changes(), [["install", null, { data: "~/.t3", url: null, detect: true }]]);
  assert.match(said(panel), /The sidebar rows are on\n2 active threads/);
  await click(panel, "back");
  assert.ok(has(panel, "thread-a"));
});

test("the offer says when the program starts on that system", async () => {
  for (const [manager, text] of [["systemd", /It starts now and after each login\. It reads/], ["launchd", /It starts now and after each login at the screen\. It reads/]]) {
    answers({ local: machine({ manager }) });
    assert.match(said(await open()), text, manager);
  }
});

test("a second click during the first one does nothing", async () => {
  let end;
  answers({ local: machine() }, { install: new Promise(done => { end = () => done(machine({ service: service() })); }) });
  const panel = await open();
  const button = find(panel.render(), "turn-on");
  button.click({}, cx);
  button.click({}, cx); // Herdr did not draw yet.
  assert.equal(find(panel.render(), "turn-on").click, null);
  assert.match(said(panel), /Turning on…/);
  end();
  await settled();
  assert.equal(changes().length, 1);
});

test("the panel finds the one connected machine with T3 Code, and does not ask", async () => {
  herdr.machines = [LOCAL, BOX];
  answers({ local: NOTHING, box: machine() }, { install: machine({ service: service() }) });
  const panel = await open();
  await click(panel, "turn-on");
  assert.deepEqual(changes(), [["install", "box", { data: "~/.t3", url: null, detect: true }]]);
  assert.ok(herdr.execs.every(([, , { on }]) => on === "box"), "the threads come from that machine");
  herdr.steps = [];
  await open();
  assert.deepEqual(herdr.steps.map(([, on]) => on), ["box"], "the panel remembers the machine");
});

test("with T3 Code on two machines, the person chooses", async () => {
  herdr.machines = [LOCAL, BOX];
  answers({ local: machine(), box: machine() });
  const panel = await open();
  assert.match(said(panel), /Where is T3 Code\?/);
  assert.equal(herdr.execs.length, 0, "the panel reads no threads before the choice");
  await click(panel, "machine-box");
  assert.equal(herdr.execs.at(-1)[2].on, "box");
  await tick();
  assert.ok(has(panel, "turn-on"));
});

test("a machine that does not answer keeps the choice open for the next time", async () => {
  herdr.machines = [LOCAL, { name: "box", layout: "unavailable" }];
  answers({ local: machine(), box: machine() });
  assert.ok(has(await open(), "turn-on"), "the other machine is enough for now");
  assert.equal(herdr.steps.some(([, on]) => on === "box"), false);
  herdr.machines = [LOCAL, BOX];
  assert.match(said(await open()), /Where is T3 Code\?/);
});

test("the panel waits for the machines that Herdr did not read yet", async () => {
  herdr.machines = [LOCAL, { name: "box", layout: "loading" }];
  answers({ local: machine(), box: machine() });
  const panel = await open();
  assert.deepEqual([herdr.steps, /Looking for T3 Code/.test(said(panel))], [[], true]);
  herdr.machines = [LOCAL, BOX];
  await tick();
  assert.match(said(panel), /Where is T3 Code\?/);
});

test("a machine that is gone from Herdr is not the choice any more", async () => {
  herdr.shared["t3-threads"] = { machine: "old-box", data: "/srv/t3" };
  answers({ local: machine() }, { install: machine({ service: service() }) });
  await click(await open(), "turn-on");
  assert.deepEqual(changes(), [["install", null, { data: "~/.t3", url: null, detect: true }]], "the directory was one of the old machine");
});

test("with two directories the person chooses, or types another one", async () => {
  const both = [{ path: "~/.t3", runs: true }, { path: "~/data/t3", runs: true }];
  herdr.install = (_step, _on, { data }) => machine({ directories: data ? [{ path: data, runs: true }] : both });
  const panel = await open();
  assert.match(said(panel), /There are 2 T3 Code directories on this computer/);
  assert.deepEqual([herdr.execs.length, has(panel, "turn-on")], [0, false]);
  await click(panel, "other-data");
  panel.setup.input.type("  /srv/t3 ");
  panel.setup.input.enter();
  await settled();
  await click(panel, "turn-on");
  assert.deepEqual(changes(), [["install", null, { data: "/srv/t3", url: null, detect: true }]]);
});

test("a directory without T3 Code is not used", async () => {
  answers({ local: NOTHING });
  herdr.shared["t3-threads"] = { machine: null };
  const panel = await open();
  assert.match(said(panel), /T3 Code not found/);
  await click(panel, "other-data");
  panel.setup.input.enter();
  assert.match(said(panel), /Type the directory/);
  panel.setup.input.type("~/nothing");
  panel.setup.input.enter();
  await settled();
  assert.match(said(panel), /There is no T3 Code data in ~\/nothing on this computer/);
  assert.equal(has(panel, "turn-on"), false);
});

test("the switch and the web address before the click are options of the install", async () => {
  answers({ local: machine() }, { install: machine({ service: service() }) });
  const panel = await open();
  await click(panel, "detect");
  await click(panel, "change-url");
  for (const wrong of ["t3.example.com", "https://t3.example.com/?a=b"]) {
    panel.setup.input.type(wrong);
    panel.setup.input.enter();
    await settled();
    assert.match(said(panel), /without \? or #/);
  }
  panel.setup.input.type("https://t3.example.com");
  panel.setup.input.enter();
  await settled();
  await click(panel, "turn-on");
  assert.deepEqual(changes(), [["install", null, { data: "~/.t3", url: "https://t3.example.com", detect: false }]]);
});

test("a change after the install changes only that option", async () => {
  answers({ local: machine({ service: service({ data: "/srv/t3", url: "https://t3.example.com" }) }) }, { change: machine({ service: service({ data: "/srv/t3" }) }) });
  const panel = await open();
  assert.equal(JSON.parse(herdr.execs[0][1].slice(6).join("")).input.data, "/srv/t3", "the panel shows the T3 Code of the service");
  await click(panel, "sidebar-rows");
  await click(panel, "detect");
  await click(panel, "change-url");
  panel.setup.input.type("");
  panel.setup.input.enter();
  await settled();
  assert.deepEqual(changes(), [["change", null, { detect: false }], ["change", null, { url: null }]]);
});

test("a text that the person types stays while the panel looks and reads", async () => {
  answers({ local: machine({ service: service() }) });
  const panel = await open();
  await click(panel, "sidebar-rows");
  await click(panel, "change-url");
  panel.setup.input.type("https://t3.exam");
  const { focus } = herdr;
  await tick();
  await tick();
  assert.deepEqual([panel.setup.input.value(), panel.setup.field, herdr.focus, changes()], ["https://t3.exam", "url", focus, []]);
});

test("an older program gets the new files one time and without a click", async () => {
  answers({ local: machine({ service: service({ is_old: true }) }) }, { update: { state: "failed", title: "No permission to write", text: "", reason: "~/.local/share" } });
  const panel = await open();
  for (let count = 0; count < 4; count++) await tick();
  assert.deepEqual(changes(), [["update", null, {}]]);
  assert.match(said(panel), /No permission to write/);
  assert.ok(has(panel, "thread-a"), "the list stays");
});

test("a program that is newer, or that is not from the mod, gets no files without a click", async () => {
  for (const more of [{ is_newer: true }, { kind: "other", path: "~/clone", version: null }, { kind: "unknown" }]) {
    reset();
    answers({ local: machine({ service: service(more) }) });
    await open();
    await tick();
    assert.deepEqual(changes(), []);
  }
});

test("a click takes over a service from another folder and sends no options", async () => {
  answers({ local: machine({ service: service({ kind: "other", path: "~/clone", version: null, data: "/srv/t3" }) }) }, { install: machine({ service: service({ data: "/srv/t3" }) }) });
  const panel = await open();
  assert.match(said(panel), /Sidebar rows run from another folder/);
  await click(panel, "sidebar-rows");
  assert.match(said(panel), /The program runs from ~\/clone/);
  await click(panel, "take-over");
  assert.deepEqual(changes(), [["install", null, { }]]);
});

test("Remove asks one time, and the options are there for the next install", async () => {
  answers({ local: machine({ service: service({ data: "/srv/t3", url: "https://t3.example.com", detect: false }) }) }, { remove: machine({ directories: [{ path: "/srv/t3", runs: true }] }), install: machine({ service: service() }) });
  const panel = await open();
  await click(panel, "sidebar-rows");
  await click(panel, "remove");
  assert.deepEqual(changes(), []);
  await click(panel, "remove-yes");
  await click(panel, "turn-on");
  assert.deepEqual(changes(), [["remove", null, { data: "/srv/t3" }], ["install", null, { data: "/srv/t3", url: "https://t3.example.com", detect: false }]]);
});

test("Not now shows the list, and the line below it opens the offer again", async () => {
  answers({ local: machine() });
  await click(await open(), "later");
  const panel = await open();
  assert.ok(has(panel, "thread-a"));
  assert.match(said(panel), /Sidebar rows are off/);
  await click(panel, "sidebar-rows");
  assert.ok(has(panel, "turn-on"));
  assert.deepEqual(changes(), []);
});

test("settings.json decides the machine and the directory, and the panel asks no other machine", async () => {
  herdr.machines = [LOCAL, BOX];
  herdr.settings = '{"machine": "box", "data": "/srv/t3", "url": "https://t3.example.com"}';
  answers({ local: machine(), box: machine({ directories: [{ path: "/srv/t3", runs: true }] }) }, { install: machine({ service: service() }) });
  const panel = await open();
  assert.deepEqual(herdr.steps.map(([step, on, { data }]) => [step, on, data]), [["look", "box", "/srv/t3"]]);
  assert.deepEqual(buttons(panel.render()).filter(id => id.startsWith("change-")), []);
  await click(panel, "turn-on");
  assert.deepEqual(changes(), [["install", "box", { data: "/srv/t3", url: "https://t3.example.com", detect: true }]]);
});

test("each failure has a plain text", async () => {
  const failed = { code: 1, stdout: "", stderr: "" };
  for (const [look, install, text] of [
    [{ ...failed, code: 127 }, null, /Python 3 not found\nThis panel needs Python 3\.9 or later on this computer/],
    [{ ...failed, stderr: "Python 3.7 is too old\n" }, null, /Python is too old\nThis computer has Python 3\.7/],
    [machine({ trouble: "no bus" }), null, /The sidebar rows need systemd[^]*This panel shows your threads without it[^]*no bus/],
    [machine({ manager: "launchd", trouble: "no domain" }), null, /The sidebar rows need launchd\nlaunchd does not answer on this computer[^]*no domain/],
    [NOTHING, null, /T3 Code not found/],
    [machine(), { state: "failed", title: "No permission to write", text: "Change that.", reason: "~/.config" }, /No permission to write\nChange that\.\n~\/\.config[^]*Try again/],
    [machine(), { ...failed, stderr: "Traceback\nOSError: no" }, /Could not change the sidebar rows\nTry again\.\nOSError: no/],
  ]) {
    reset();
    answers({ local: look }, { install });
    const panel = await open();
    if (install) await click(panel, "turn-on");
    assert.match(said(panel), text);
    assert.doesNotMatch(said(panel), /undefined|\[object/);
  }
});

test("the panel says that a click opens the browser when T3 Code runs here without its app", async () => {
  herdr.machines = [LOCAL, BOX];
  const cases = [
    ["this computer without the app", null, {}, /Threads open in\nYour browser/, /Leave it empty to use its address on this computer\./],
    ["this computer with the app", null, { app: true }, /Threads open in\nThe T3 Code app/, /Leave it empty to use the app\./],
    ["another machine", "box", {}, /Threads open in\nThe T3 Code app/, /Leave it empty to use the app\./],
    ["an address, and no app for an empty one", null, { url: "https://t3.example.com" }, /Threads open in\nhttps:\/\/t3\.example\.com/, /Leave it empty to use its address on this computer\./],
    ["an address, and the app for an empty one", null, { url: "https://t3.example.com", app: true }, /Threads open in\nhttps:\/\/t3\.example\.com/, /Leave it empty to use the app\./],
  ];
  for (const [name, on, { url = null, ...document }, text, label] of cases) {
    answers({ local: machine({ service: service({ url }) }), box: machine({ service: service() }) });
    herdr.shared["t3-threads"] = { machine: on };
    Object.assign(herdr, { opened: [], execs: [] });
    const panel = await open();
    herdr.answer = { ...threads, ...document };
    await tick();
    find(panel.render(), "thread-a").click({}, cx);
    await settled();
    assert.equal(herdr.opened.length === 1, Boolean(url) || on === null && !document.app, `${name}: the text must fit the click`);
    await click(panel, "sidebar-rows");
    assert.match(said(panel), text, name);
    await click(panel, "change-url");
    assert.match(said(panel), label, name);
  }
});

test("a program that only a login starts says so, and the panel can start it", async () => {
  answers({ local: machine({ service: service({ runs: false, now: null, waits: true }) }) }, { install: machine({ service: service() }) });
  const panel = await open();
  await click(panel, "sidebar-rows");
  assert.match(said(panel), /The program does not run\nAfter a restart, a Mac starts it only when you log in at the screen\./);
  await click(panel, "again");
  assert.deepEqual(changes(), [["install", null, {}]]);
  assert.match(said(panel), /The sidebar rows are on/);
});

test("a machine that Herdr cannot reach says so, also when it is the choice", async () => {
  herdr.machines = [LOCAL, BOX];
  herdr.install = () => { throw new Error("`herdr.exec`: cannot reach box: timed out"); };
  for (const choice of [{ machine: "box" }, { machine: "box", data: "~/.t3", later: true }]) {
    herdr.shared["t3-threads"] = choice;
    herdr.fails = { code: 255, stdout: "", stderr: "timed out" };
    const panel = await open();
    assert.match(said(panel), /Cannot reach box[^]*timed out/);
    assert.ok(has(panel, "change-machine"));
    herdr.fails = null;
    await tick();
    assert.equal(has(panel, "thread-a"), Boolean(choice.data), "a list is more important than this problem");
  }
});

test("a slow look does not keep the list, and no second look starts during it", async () => {
  answers({ local: machine({ service: service() }) });
  const panel = await open();
  herdr.steps = [];
  herdr.install = () => new Promise(() => {});
  panel.setup.lookedAt = 0;
  for (let count = 0; count < 3; count++) {
    panel.read(cx, true);
    while (panel.reads || !herdr.steps.length) await new Promise(setImmediate);
  }
  herdr.tasks = [];
  assert.deepEqual([herdr.steps.length, herdr.execs.length, has(panel, "thread-a")], [1, 4, true]);
});

test("without Python the panel does not start python3 at each tick, but a click looks at once", async () => {
  answers({ local: { code: 127, stdout: "", stderr: "" } });
  const panel = await open();
  for (let count = 0; count < 5; count++) await tick();
  assert.deepEqual([herdr.steps.length, herdr.execs.length], [1, 0]);
  await click(panel, "look-again");
  assert.equal(herdr.steps.length, 2);
});

test("a question for one machine never becomes an action on another one", async () => {
  herdr.machines = [LOCAL, BOX];
  herdr.shared["t3-threads"] = { machine: null };
  answers({ local: machine({ service: service() }), box: machine({ service: service({ data: "/srv/t3" }) }) }, { remove: machine() });
  const panel = await open();
  await click(panel, "sidebar-rows");
  await click(panel, "remove");
  const old = find(panel.render(), "remove-yes");
  herdr.shared["t3-threads"] = { machine: "box", data: null, url: null }; // A second panel did this.
  old.click({}, cx); // Herdr did not draw yet.
  await settled();
  assert.deepEqual([changes(), has(panel, "remove-yes")], [[], false]);
  await tick();
  await click(panel, "remove");
  assert.match(said(panel), /Remove the program from box\?/);
  await click(panel, "remove-yes");
  assert.deepEqual(changes(), [["remove", "box", { data: "/srv/t3" }]]);
});

test("the end of a step on one machine does not show as the state of another one", async () => {
  let end;
  herdr.machines = [LOCAL, BOX];
  herdr.shared["t3-threads"] = { machine: null, data: "~/.t3" };
  answers({ local: machine(), box: machine() }, { install: new Promise(done => { end = () => done(machine({ service: service() })); }) });
  const panel = await open();
  find(panel.render(), "turn-on").click({}, cx);
  herdr.shared["t3-threads"] = { machine: "box", data: "/srv/t3" };
  end();
  await settled();
  await tick();
  assert.match(said(panel), /"Turn on" installs a small background program on box/);
  assert.ok(has(panel, "later"), "this is the first offer for box, and not a page that the person opened");
  assert.deepEqual(herdr.shared["t3-threads"], { machine: "box", data: "/srv/t3" });
});

test("a late answer of the earlier machine is not the state of the new one", async () => {
  const looks = {};
  herdr.machines = [LOCAL, BOX];
  herdr.shared["t3-threads"] = { machine: null };
  herdr.install = (_step, on) => new Promise(done => { looks[on ?? "local"] = done; });
  herdr.answer = threads;
  const panel = new T3Threads();
  panel.init({}, cx);
  const until = async is => { while (!is()) await new Promise(setImmediate); };
  await until(() => looks.local);
  panel.setup.choose({ machine: "box" }, cx);
  looks.local(machine({ service: service({ data: "/srv/local" }) }));
  await until(() => looks.box);
  assert.equal(panel.setup.answer, null);
  looks.box(machine());
  await settled();
  assert.match(said(panel), /on box/);
});

test("the person can change the machine from each state of the program", async () => {
  for (const state of [{ trouble: "no bus" }, { service: service({ kind: "other", path: "~/clone" }) }, { service: service({ kind: "other", path: "~/clone", is_newer: true }) },
    { service: { kind: "unknown", path: "~/.config/systemd/user/herdr-t3-threads.service" } }]) {
    reset();
    herdr.machines = [LOCAL, BOX];
    herdr.shared["t3-threads"] = { machine: null };
    answers({ local: machine(state), box: machine() });
    const panel = await open();
    if (state.service) await click(panel, "sidebar-rows");
    await click(panel, "change-machine");
    await click(panel, "machine-box");
    assert.ok(has(panel, "turn-on"));
    assert.deepEqual(changes(), []);
  }
});

test("without systemd, the panel can look again after the person started it", async () => {
  const looks = { local: machine({ trouble: "no bus" }) };
  answers(looks);
  const panel = await open();
  looks.local = machine();
  await click(panel, "look-again");
  assert.ok(has(panel, "turn-on"));
});

test("Look again goes on to the offer when T3 Code is there now", async () => {
  for (const before of [NOTHING, { code: 127, stdout: "", stderr: "" }]) {
    reset();
    const looks = { local: before };
    answers(looks);
    const panel = await open();
    looks.local = machine();
    await click(panel, "look-again");
    assert.ok(has(panel, "turn-on"), said(panel));
  }
});

test("a settings.json with only a machine does not use the directory and the address of another machine", async () => {
  herdr.machines = [LOCAL, BOX];
  herdr.shared["t3-threads"] = { machine: null, data: "/srv/local", url: "https://local.example.com" };
  herdr.settings = '{"machine": "box"}';
  answers({ box: machine() }, { install: machine({ service: service() }) });
  await click(await open(), "turn-on");
  assert.deepEqual([herdr.steps[0], ...changes()], [["look", "box", { data: null }], ["install", "box", { data: "~/.t3", url: null, detect: true }]]);
});

test("a change of settings.json forgets the answer for the earlier settings", async () => {
  herdr.settings = '{"machine": "box", "data": "/srv/t3"}';
  herdr.install = (_step, _on, { data }) => machine({ directories: [{ path: data ?? "~/.t3", runs: true }] });
  const panel = await open();
  assert.match(said(panel), /\/srv\/t3/);
  herdr.settings = '{"machine": "box"}';
  herdr.execs = [];
  await tick();
  assert.deepEqual(herdr.execs.map(([, words]) => JSON.parse(words.slice(6).join("")).input.data), ["~/.t3"], "not one read of the earlier directory");
  await click(panel, "turn-on");
  assert.deepEqual(changes(), [["install", "box", { data: "~/.t3", url: null, detect: true }]]);
});

test("the switch for the session logs stays off after Remove, also in the next window", async () => {
  answers({ local: machine({ service: service({ detect: false }) }) }, { remove: machine(), install: machine({ service: service() }) });
  const panel = await open();
  await click(panel, "sidebar-rows");
  await click(panel, "remove");
  await click(panel, "remove-yes");
  await click(await open(), "turn-on");
  assert.equal(changes().at(-1)[2].detect, false);
});

test("after an update that failed, a click tries again", async () => {
  answers({ local: machine({ service: service({ is_old: true }) }) }, { update: { state: "failed", title: "No permission to write", text: "Your user cannot write this file on this machine.", reason: "" } });
  const panel = await open();
  await click(panel, "sidebar-rows");
  assert.match(said(panel), /cannot write this file on this computer\./);
  await click(panel, "update");
  assert.deepEqual(changes(), [["update", null, {}], ["update", null, {}]]);
});

test("the person can delete the files of a step that did not end", async () => {
  answers({ local: machine({ is_left: true }) }, { clear: machine() });
  const panel = await open();
  await click(panel, "clear");
  assert.deepEqual([changes(), has(panel, "clear"), has(panel, "turn-on")], [[["clear", null, { data: null }]], false, true]);
});

test("the files of a step that did not end can go away from each screen without a program", async () => {
  const two = [{ path: "~/.t3", runs: true }, { path: "~/data/t3", runs: true }];
  for (const more of [{ directories: [] }, { directories: two }, { trouble: "no bus" }]) {
    reset();
    herdr.shared["t3-threads"] = { machine: null };
    answers({ local: machine({ is_left: true, ...more }) }, { clear: { state: "failed", title: "No permission to write", text: "Change it.", reason: "" } });
    const panel = await open();
    await click(panel, "clear");
    assert.deepEqual(changes(), [["clear", null, { data: null }]]);
    assert.match(said(panel), /No permission to write/);
  }
});

test("a look that ends during Remove does not lose the options", async () => {
  const waits = [];
  const on = machine({ service: service({ data: "/srv/t3", detect: false }) });
  answers({ local: on });
  const panel = await open();
  await click(panel, "sidebar-rows");
  herdr.install = () => new Promise(done => waits.push(done));
  const until = async is => { while (!is()) await new Promise(setImmediate); };
  panel.read(cx, true);
  await until(() => waits.length === 1);
  find(panel.render(), "remove").click({}, cx);
  find(panel.render(), "remove-yes").click({}, cx);
  await until(() => waits.length === 2);
  waits[0](machine()); // The look saw the machine after the end of the service.
  for (let count = 0; count < 20; count++) await new Promise(setImmediate);
  herdr.install = () => machine();
  waits[1](machine());
  await settled();
  assert.doesNotMatch(said(panel), /Could not change/);
  assert.deepEqual(herdr.shared["t3-threads"], { machine: null, data: "/srv/t3", url: null, detect: false, later: false });
});

test("a directory that the person types next to a service of another person is a choice of the panel", async () => {
  const strange = { kind: "unknown", path: "~/.config/systemd/user/herdr-t3-threads.service" };
  herdr.shared["t3-threads"] = { machine: null };
  herdr.install = (_step, _on, { data }) => machine({ directories: data ? [{ path: data, runs: true }] : [], service: strange });
  const panel = await open();
  await click(panel, "other-data");
  panel.setup.input.type("/srv/t3");
  panel.setup.input.enter();
  await settled();
  assert.deepEqual([changes(), JSON.parse(herdr.execs.at(-1)[1].slice(6).join("")).input.data], [[], "/srv/t3"]);
});

/** Let each call of install.py wait for its answer. `until` waits for the next call. */
const waiting = () => {
  const waits = [];
  herdr.install = step => new Promise(done => waits.push({ step, done }));
  return { waits, until: async count => { while (waits.length < count) await new Promise(setImmediate); }, turn: async () => { for (let count = 0; count < 20; count++) await new Promise(setImmediate); } };
};

test("a look from before the end of a step does not replace the result of that step", async () => {
  const on = machine({ service: service() }), off = machine(), changed = machine({ service: service({ detect: false }) }), old = machine({ service: service({ is_old: true }) });
  for (const [step, before, after, start] of [["remove", on, off, panel => panel.setup.run("remove", {}, cx)], ["install", off, on, panel => panel.setup.install(cx)],
    ["change", on, changed, panel => panel.setup.run("change", { detect: false }, cx)], ["update", old, on, panel => panel.setup.run("update", {}, cx)]]) {
    for (const isDuring of [false, true]) {
      reset();
      herdr.shared["t3-threads"] = { machine: null };
      herdr.install = () => before;
      const panel = await open(), shown = panel.setup.answer;
      const { waits, until, turn } = waiting();
      panel.read(cx, true);
      await until(1);
      start(panel);
      await until(2);
      if (isDuring) {
        panel.read(cx, true);
        await turn();
        waits[0].done(before);
        await until(3);
        assert.equal(panel.setup.answer, shown, "a look that ends during a step changes nothing");
      }
      assert.deepEqual(waits.map(each => each.step), ["look", step, ...isDuring ? ["look"] : []]);
      waits[1].done(after);
      await turn();
      waits[isDuring ? 2 : 0].done(before);
      await turn();
      assert.deepEqual(panel.setup.answer, after, `${step}, ${isDuring ? "a look during it" : "a look before it"}`);
      herdr.install = () => after;
      for (const each of waits) each.done(after);
      await settled();
    }
  }
});

test("Remove keeps the options if a second panel shows another machine for a moment", async () => {
  herdr.machines = [LOCAL, BOX];
  herdr.shared["t3-threads"] = { machine: null };
  answers({ local: machine({ service: service({ data: "/srv/t3", detect: false }) }), box: machine() });
  const panel = await open();
  await click(panel, "sidebar-rows");
  await click(panel, "remove");
  const { waits, until } = waiting();
  find(panel.render(), "remove-yes").click({}, cx);
  await until(1);
  for (const name of ["box", null]) {
    herdr.shared["t3-threads"] = { machine: name, data: null, url: null };
    panel.render();
  }
  herdr.install = () => machine();
  waits[0].done(machine());
  await settled();
  assert.doesNotMatch(said(panel), /Could not change/);
  assert.deepEqual(herdr.shared["t3-threads"], { machine: null, data: "/srv/t3", url: null, detect: false, later: false });
});

test("a new directory from a second panel removes the answer for the earlier one", async () => {
  herdr.shared["t3-threads"] = { machine: null, data: "/srv/one" };
  herdr.install = (_step, _on, { data }) => machine({ directories: data === "/srv/one" ? [{ path: data, runs: true }] : [] });
  const panel = await open();
  assert.ok(has(panel, "turn-on"));
  const old = find(panel.render(), "turn-on");
  herdr.shared["t3-threads"] = { machine: null, data: "/srv/two" };
  old.click({}, cx); // Herdr did not draw yet.
  assert.deepEqual([has(panel, "turn-on"), changes()], [false, []]);
  await tick();
  assert.match(said(panel), /There is no T3 Code data in \/srv\/two/);
});

test("the own choice of a directory keeps the screen until the next answer", async () => {
  const both = [{ path: "~/.t3", runs: true }, { path: "~/data/t3", runs: true }];
  herdr.shared["t3-threads"] = { machine: null };
  herdr.install = () => machine({ directories: both });
  const panel = await open();
  const { waits, until } = waiting();
  find(panel.render(), "data-~/data/t3").click({}, cx);
  await until(1);
  assert.ok(has(panel, "turn-on"), said(panel));
  herdr.install = () => machine({ directories: [both[1]] });
  waits[0].done(machine({ directories: [both[1]] }));
  await settled();
  assert.ok(has(panel, "turn-on"));
});

test("Remove shows its result at once, also with a directory", async () => {
  herdr.shared["t3-threads"] = { machine: null };
  herdr.install = () => machine({ service: service({ data: "/srv/t3" }) });
  const panel = await open();
  const { waits, until, turn } = waiting(), after = machine({ directories: [{ path: "/srv/t3", runs: true }] });
  panel.setup.run("remove", {}, cx);
  await until(1);
  waits[0].done(after);
  await until(2); // The next look did not end yet.
  await turn();
  assert.deepEqual([panel.setup.answer, has(panel, "turn-on")], [after, true]);
  herdr.install = () => after;
  waits[1].done(after);
  await settled();
});

test("a new directory during a step does not hide the error of that step", async () => {
  for (const choose of [panel => { panel.setup.input.type("/srv/two"); panel.setup.input.enter(); }, () => { herdr.shared["t3-threads"] = { machine: null, data: "/srv/two" }; }]) {
    reset();
    herdr.shared["t3-threads"] = { machine: null };
    herdr.install = () => machine();
    const panel = await open();
    await click(panel, "change-data");
    const { waits, until } = waiting();
    find(panel.render(), "turn-on").click({}, cx);
    await until(1);
    choose(panel);
    panel.render();
    herdr.install = () => machine();
    waits[0].done({ state: "failed", title: "No permission to write", text: "Change it.", reason: "" });
    await settled();
    assert.match(said(panel), /No permission to write/);
  }
});

test("the choice of another machine removes the answer of the earlier one at once", async () => {
  herdr.machines = [LOCAL, BOX];
  herdr.shared["t3-threads"] = { machine: null };
  answers({ local: machine({ service: service() }), box: machine() });
  const panel = await open();
  const { waits, until } = waiting();
  panel.setup.choose({ machine: "box" }, cx);
  assert.equal(panel.setup.answer, null);
  await until(1);
  herdr.install = () => machine();
  waits[0].done(machine());
  await settled();
});

test("an error of a step on one machine does not show on another one", async () => {
  herdr.machines = [LOCAL, BOX];
  herdr.shared["t3-threads"] = { machine: null };
  answers({ local: machine(), box: machine() });
  const panel = await open();
  const { waits, until } = waiting();
  find(panel.render(), "turn-on").click({}, cx);
  await until(1);
  herdr.shared["t3-threads"] = { machine: "box" };
  herdr.install = () => machine();
  waits[0].done({ code: 1, stdout: "", stderr: "broken" });
  await settled();
  assert.equal(panel.setup.failure, null);
  assert.ok(has(panel, "turn-on"));
});

test("after a new directory from a second panel, no thread of the earlier directory shows or opens", async () => {
  const link = "https://t3.example.com", two = ["/srv/one", "/srv/two"].map(path => ({ path, runs: true }));
  herdr.shared["t3-threads"] = { machine: null, data: "/srv/one", url: link };
  herdr.install = () => machine({ directories: two });
  const panel = await open();
  herdr.shared["t3-threads"] = { ...herdr.shared["t3-threads"], later: true };
  const old = find(panel.render(), "thread-a");
  herdr.shared["t3-threads"] = { machine: null, data: "/srv/two", url: link, later: false };
  old.click({}, cx); // Herdr did not draw yet.
  assert.deepEqual([has(panel, "thread-a"), herdr.opened], [false, []]);
  assert.match(said(panel), /Reading T3 Code/);
  await tick();
  await click(panel, "later");
  await click(panel, "thread-a");
  assert.deepEqual(herdr.opened, [`${link}/env-1/a`]);
});

test("Remove from an old draw ends well, also if the answer went away before the click", async () => {
  herdr.machines = [LOCAL, BOX];
  herdr.shared["t3-threads"] = { machine: null };
  answers({ local: machine({ service: service() }), box: machine() }, { remove: machine() });
  const panel = await open();
  await click(panel, "sidebar-rows");
  await click(panel, "remove");
  const old = find(panel.render(), "remove-yes");
  for (const name of ["box", null]) {
    herdr.shared["t3-threads"] = { machine: name, data: null, url: null };
    panel.render();
  }
  old.click({}, cx); // Herdr did not draw yet.
  await settled();
  assert.deepEqual([changes(), panel.setup.failure], [[["remove", null, { data: null }]], null]);
  assert.ok(has(panel, "turn-on"));
});

test("after Look again, the next click works also before the answer", async () => {
  herdr.shared["t3-threads"] = { machine: null, data: "/srv/none" };
  herdr.install = () => machine({ directories: [] });
  const panel = await open();
  const { waits, until } = waiting();
  let shown = panel.render();
  const draws = herdr.draws;
  find(shown, "look-again").click({}, cx);
  if (herdr.draws > draws) shown = panel.render(); // Herdr draws only after a change that the panel told it.
  find(shown, "other-data").click({}, cx);
  assert.ok(has(panel, "apply"));
  await until(1);
  herdr.install = () => machine({ directories: [] });
  waits[0].done(machine({ directories: [] }));
  await settled();
});
