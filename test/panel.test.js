import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { beforeEach, test } from "node:test";
import { cx, find, herdr, reset, settled, tick } from "./herdr_stub.js";

// Herdr supplies three modules by name. Point them to the small copy, and run the real main.js.
const folder = new URL("../mods/t3-threads/", import.meta.url);
const source = (await readFile(new URL("main.js", folder), "utf8"))
  .replace(/from "(gpui-kit|gpui-base|herdr)"/g, `from "${new URL("herdr_stub.js", import.meta.url)}"`)
  .replace('from "./model.js"', `from "${new URL("model.js", folder)}"`);
const { default: T3Threads } = await import(`data:text/javascript,${encodeURIComponent(source)}`);

const thread = (id, status = "working") => ({ id, title: id, project: "p", status, record: null });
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

test("the panel reads at each tick, but not while the window is hidden", async () => {
  await start(answer());
  const reads = async visible => {
    Object.assign(herdr, { visible, execs: [] });
    await tick();
    return herdr.execs.length;
  };
  assert.deepEqual([await reads(true), await reads(false), await reads(false), await reads(true)], [1, 0, 0, 1]);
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
