// A small copy of the modules that Herdr gives to a mod. A test changes `herdr` and then looks at the elements.

/** What Herdr has and what the panel did. */
export const herdr = {};
export function reset() {
  Object.assign(herdr, { visible: true, answer: null, fails: null, wait: null, execs: [], opened: [], notices: [], draws: 0, timers: [], tasks: [], runs: [], agents: [], terminals: [], settings: null, files: async () => "" });
  globalThis.localStorage = { getItem: () => null, setItem() {} };
}

/** Each cx of a callback. */
export const cx = {
  notify: () => { herdr.draws += 1; },
  open_url: link => herdr.opened.push(link),
  stop_propagation() {},
  spawn: task => herdr.tasks.push(task(cx)),
  timer: { every: (_ms, tick) => herdr.timers.push(tick) },
};

/** Run each timer one time, and wait for the tasks that it starts. */
export async function tick() {
  for (const timer of herdr.timers) timer(cx);
  await settled();
}
export const settled = () => Promise.all(herdr.tasks.splice(0));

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
export const find = (tree, key) => tree?.key === key ? tree : (tree?.content ?? []).map(each => find(each, key)).find(Boolean);
/** Give all the texts of an element, in their order. */
export const texts = tree => typeof tree === "string" ? [tree] : (tree?.content ?? []).flatMap(texts);

export class View {}
export { element as div, element as svg, element as image, element as h_flex, element as v_flex };

export const agents = () => herdr.agents, terminals = () => herdr.terminals, spaces = () => [], settings = () => ({ zoom: 1 }), props = () => ({});
export const theme = () => new Proxy({}, { get: () => "#000000" });
export const appHome = () => "", checking = () => false, run = (...given) => { herdr.runs.push(given); };
export const window = () => ({ visible: herdr.visible, platform: "linux" });
export const readTextFile = async name => name.endsWith("settings.json") ? herdr.settings : herdr.files(name);
export const notify = notice => herdr.notices.push(notice);
export const exec = async (...given) => {
  herdr.execs.push(given);
  await herdr.wait;
  return herdr.fails ?? { code: herdr.answer ? 0 : 1, stdout: JSON.stringify(herdr.answer), stderr: "" };
};
