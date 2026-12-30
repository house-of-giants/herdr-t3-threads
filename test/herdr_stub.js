// A small copy of the modules that Herdr gives to a mod. A test changes `herdr` and then looks at the elements.
import { readFile } from "node:fs/promises";

const MOD = new URL("../mods/t3-threads/", import.meta.url);
const NAMES = /from "(gpui-kit|gpui-base|herdr)"/g;

/** Load a file of the mod. Herdr supplies three modules by name. Here they are this file. */
const urls = new Map();
export async function urlOf(name) {
  if (!urls.has(name)) {
    let source = (await readFile(new URL(name, MOD), "utf8")).replace(NAMES, `from "${import.meta.url}"`);
    for (const [text, other] of [...source.matchAll(/from "\.\/(\w+\.js)"/g)]) source = source.replace(text, `from "${await urlOf(other)}"`);
    urls.set(name, `data:text/javascript,${encodeURIComponent(source)}`);
  }
  return urls.get(name);
}

/** The answer of install.py for a machine where all is well. */
export const service = more => ({ kind: "own", path: "~/.local/share/herdr-t3-threads/current", version: "1.0.0", data: null, url: null, detect: true, runs: true,
  now: { state: "idle", title: "T3 threads", text: "2 active threads.", since: 5 }, problem: null, is_newer: false, is_old: false, ...more });
export const machine = more => ({ state: "ok", manager: "systemd", trouble: null, directories: [{ path: "~/.t3", runs: true }], service: null, ...more });

/** What Herdr has and what the panel did. `steps` has each call of install.py, and `install` gives its answers. */
export const herdr = {};
export function reset() {
  Object.assign(herdr, { checks: false, machines: [{ name: null, layout: "ready" }], shared: {}, steps: [], install: () => machine({ service: service() }), focus: 0, visible: true, answer: null, fails: null, wait: null, execs: [], opened: [], notices: [], draws: 0, timers: [], tasks: [], runs: [], agents: [], terminals: [], settings: null, files: name => readFile(new URL(name.split("/").pop(), MOD), "utf8") });
  globalThis.localStorage = { getItem: () => null, setItem() {} };
}

/** Each cx of a callback. */
export const cx = {
  notify: () => { herdr.draws += 1; },
  open_url: link => herdr.opened.push(link),
  stop_propagation() {},
  spawn: task => herdr.tasks.push(task(cx)),
  timer: { every: (_ms, tick) => herdr.timers.push(tick), after: () => {} },
};

/** Run each timer one time, and wait for the tasks that it starts. */
export async function tick() {
  for (const timer of herdr.timers) timer(cx);
  await settled();
}
export const settled = async () => { while (herdr.tasks.length) await Promise.all(herdr.tasks.splice(0)); };

/** An element keeps its id, its click handler and its content. It accepts each style. */
function element() {
  const own = { key: null, click: null, content: [] };
  const known = {
    id: key => { own.key = key; },
    on_click: click => { own.click = click; },
    child: each => { own.content.push(each); },
    children: all => { own.content.push(...all); },
    when: (is, change) => { if (is) change(self); },
  };
  const self = new Proxy(own, { get: (_own, name) => name in own ? own[name] : (...given) => { known[name]?.(...given); return self; } });
  return self;
}
/** Give all the ids of an element that a person can click. */
export const buttons = tree => typeof tree === "string" || !tree ? [] : [...tree.click ? [tree.key] : [], ...tree.content.flatMap(buttons)];
export const find = (tree, key) => tree?.key === key ? tree : (tree?.content ?? []).map(each => find(each, key)).find(Boolean);
/** Give all the texts of an element, in their order. */
export const texts = tree => typeof tree === "string" ? [tree] : (tree?.content ?? []).flatMap(texts);

export class View {}
export { element as div, element as svg, element as image, element as h_flex, element as v_flex };

export const agents = () => herdr.agents, terminals = () => herdr.terminals, spaces = () => [], settings = () => ({ zoom: 1 }), props = () => ({});
export const theme = () => new Proxy({}, { get: () => "#000000" });
export const appHome = () => "", checking = () => herdr.checks, run = (...given) => { herdr.runs.push(given); };
export const window = () => ({ visible: herdr.visible, platform: "linux" });
export const readTextFile = async name => name.endsWith("settings.json") ? herdr.settings : herdr.files(name);
export const notify = notice => herdr.notices.push(notice);
export const machines = () => herdr.machines, shared = key => herdr.shared[key], setShared = (key, value) => { herdr.shared[key] = value; };
/** A text field. `type` is what a person does. */
export const InputState = { new: ({ value }) => {
  const on = {};
  const self = { value: () => value, set_value: to => { value = to; }, focus: () => { herdr.focus += 1; }, on: (name, call) => { on[name] = call; },
    type: text => { value = text; on.change?.({}, cx); }, enter: () => on.submit?.({}, cx) };
  return self;
} };
export const Input = { new: () => element() };
export const exec = async (...given) => {
  const isPython = given[0] === "sh"; // The panel starts Python with a small script: sh -c SCRIPT sh -I -c PROGRAM PART…
  const input = isPython ? JSON.parse(given[1].slice(6).join("")).input : {};
  if (input.do) {
    const { program, do: step, ...options } = input;
    herdr.steps.push([step, given[2].on, options]);
    const answer = await herdr.install(step, given[2].on, options);
    return answer.code === undefined ? { code: 0, stdout: `${JSON.stringify(answer)}\n`, stderr: "" } : answer;
  }
  herdr.execs.push(given);
  await herdr.wait;
  return herdr.fails ?? { code: herdr.answer ? 0 : 1, stdout: JSON.stringify(herdr.answer), stderr: "" };
};
