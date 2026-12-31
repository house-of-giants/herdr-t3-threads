// The rules of the panel: settings, matching, links and texts. This file has no Herdr calls,
// so `node --test` can run it.

export const STATUS = {
  needs_you: "Needs you",
  working: "Working",
  waiting: "Waiting",
  failed: "Failed",
  done: "Done",
  stopped: "Stopped",
  unknown: "Unknown",
};

export const needsYou = thread => thread.status === "needs_you";

/** Tell if a text is the base address of T3 Code in a browser. */
export const isWebAddress = text => /^https?:\/\/[^/?#\s]+(\/[^?#\s]*)?$/.test(text) && !/\p{C}/u.test(text); // sidebar.py refuses hidden signs too.

/** Read settings.json. A missing file gives the defaults. */
export function settingsOf(text) {
  const settings = { machine: null, data: null, url: null };
  if (text === null || !text.trim()) return { settings, error: null };
  let given;
  try { given = JSON.parse(text); } catch { return { settings, error: "The file is not valid JSON." }; }
  if (!given || typeof given !== "object" || Array.isArray(given)) return { settings, error: "The file must have one JSON object." };
  for (const [name, value] of Object.entries(given)) {
    if (!Object.hasOwn(settings, name)) return { settings, error: `There is no setting "${name}". Use "machine", "data" or "url".` };
    if (value !== null && typeof value !== "string") return { settings, error: `"${name}" must be a text.` };
    settings[name] = value?.trim() || null;
  }
  if (settings.url && !isWebAddress(settings.url)) {
    return { settings, error: '"url" must be the address of T3 Code, for example https://t3.example.com, without "?" or "#".' };
  }
  return { settings, error: null };
}

/** Herdr writes a terminal on another machine as `machine/t7`, and a terminal on this computer as `t7`. */
export const addressOn = (machine, terminal) => machine ? `${machine}/${terminal}` : terminal;
const machineOf = address => address.includes("/") ? address.slice(0, address.lastIndexOf("/")) : null;

const WITH_SESSIONS = ["hermes"]; // The agents whose file in AGENTS of threads.py needs the arguments of the program.

/** Give the live terminals of the T3 machine in the form that threads.py needs. That file has the
 *  rule for the agent of a thread. The arguments of other programs stay out, because other people on
 *  that machine can see the input. An argument with a long prompt also stays out. */
export function terminalsOf(terminals, agents, machine) {
  const listed = new Set(agents.map(agent => agent.address));
  const local = address => address && machineOf(address) === machine ? address.slice(machine ? machine.length + 1 : 0) : null;
  const argvOf = terminal => WITH_SESSIONS.includes(terminal.program?.key) ? terminal.foreground?.argv ?? [] : [];
  return terminals.filter(terminal => terminal.state === "live" && machineOf(terminal.address) === machine).map(terminal => ({
    address: local(terminal.address), agent: terminal.program?.key ?? null,
    pid: terminal.foreground?.pid ?? null, argv: argvOf(terminal).map(each => each.length > 4000 ? "" : each),
    created: terminal.created_ms ?? 0, parent: local(terminal.parent), listed: listed.has(terminal.address),
  }));
}

/** After a failed read, remove the agent of a thread if its terminal has another program now. The two
 *  lists are answers of terminalsOf, from the last good read and from now. */
export function certain(threads, before, now) {
  const programOf = (list, address) => {
    const terminal = list.find(each => each.address === address);
    return terminal && `${terminal.created} ${terminal.agent} ${terminal.pid}`;
  };
  return threads.map(thread => thread.agent && programOf(before, thread.agent) !== programOf(now, thread.agent) ? { ...thread, agent: null } : thread);
}

const PART = 100000; // Linux takes at most 131072 bytes in one argument.

/** Give a value as JSON in one or more arguments of a program. All signs are ASCII, so one sign is one byte. */
export function partsOf(value) {
  const text = JSON.stringify(value).replace(/[\u007f-\uffff]/g, sign => `\\u${sign.charCodeAt(0).toString(16).padStart(4, "0")}`);
  return text.match(new RegExp(`.{1,${PART}}`, "g"));
}

/** The key of the T3 group. The other groups have a terminal address as their key, for example `t3`. */
export const OTHERS = "others";

const FINISHED = 3;
const PLACES = { needs_you: 0, failed: 0, working: 1, waiting: 2 }; // The sidebar has the same order, in sidebar.py.
const placeOf = thread => PLACES[thread.status] ?? FINISHED;
const timeOf = thread => Date.parse(thread.since) || 0;

/** Compare two threads of a group. The newest finished thread is the first finished one. All others with the same place keep their order. */
const byPlace = (a, b) => placeOf(a) - placeOf(b) || (placeOf(a) === FINISHED ? timeOf(b) - timeOf(a) : 0);

/** Put each thread in one group. The groups have the order of Herdr's agents, and the T3 group is last. */
export function groupsOf(threads, agents, machine) {
  const groups = new Map(agents.map(agent => [agent.address, { key: agent.address, agent, threads: [] }]));
  const others = { key: OTHERS, agent: null, threads: [] };
  for (const thread of threads) {
    (thread.agent && groups.get(addressOn(machine, thread.agent)) || others).threads.push(thread);
  }
  return [...groups.values(), others].filter(group => group.threads.length).map(group => ({ ...group, threads: [...group.threads].sort(byPlace) }));
}

/** The rows that a group shows. A fold never hides a thread that needs the person. */
export const shownThreads = (group, isFolded) => isFolded ? group.threads.filter(needsYou) : group.threads;

/** Give the name of an agent as Herdr's own list shows it: its space, then its tab or its title. */
export function labelOf(agent, spaces) {
  const tab = spaces.flatMap(space => space.tabs).find(each => each.id === agent.tab);
  const program = agent.program?.name ?? "";
  const title = (agent.title ?? "").replace(/^[^\p{L}\p{N}\p{Ps}~/]+/u, "").trim();
  const isTelling = title && title !== agent.address.split("/").pop() && !/^[~/]|@/.test(title)
    && ![program.toLowerCase(), agent.program?.key].includes(title.toLowerCase());
  const tabName = /^\d+$/.test(agent.tab_name ?? "") || agent.tab_name === program ? null : agent.tab_name;
  const detail = agent.pane_name || (tab?.named && tabName) || (isTelling ? title : tabName) || program;
  return { space: agent.space_name || program, detail };
}

/** Give the web address that opens threads, or null if the T3 Code app opens them. Without its app, T3 Code on this computer
 *  has an address in its state file. That address is only good on the machine that has T3 Code. */
export const webOf = (document, settings) => settings.url ?? (settings.machine || document.app ? null : document.origin ?? null);

/** Give the address that opens a thread in T3 Code, or null when no T3 Code can open it now. */
export function linkOf(thread, document, settings) {
  if (!settings.url && !settings.machine && !document.app && document.running === false) return null;
  const path = `${encodeURIComponent(document.environment)}/${encodeURIComponent(thread.id)}`;
  const web = webOf(document, settings);
  return web ? `${web.replace(/\/+$/, "")}/${path}` : `t3code://threads/${path}`;
}

export function ageOf(ms) {
  const minutes = Math.floor(ms / 60000);
  if (minutes < 1) return "less than a minute ago";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours} h ago` : hours < 48 ? "1 day ago" : `${Math.floor(hours / 24)} days ago`;
}

const isText = value => typeof value === "string";
const isRow = value => isText(value?.id) && isText(value.title) && isText(value.status);

/** Tell if a value is a complete answer of threads.py. */
export const isDocument = value => value?.state === "ok"
  ? isText(value.environment) && Array.isArray(value.threads) && value.threads.every(isRow)
  : ["not_found", "unsupported"].includes(value?.state);

/** Read the answer of a Python program. A login script on another machine can print lines before it. */
export function answerOf(stdout) {
  let answer;
  try { answer = JSON.parse(stdout.trim().split("\n").pop()); } catch {}
  if (answer === undefined || !isDocument(answer)) throw { stderr: "The answer of python3 is not complete." };
  return answer;
}

const lastLine = text => (text ?? "").trim().split("\n").pop().slice(0, 200);

/** Turn a failed read into a problem. `error` is what Herdr said when it could not start a program. */
export function problemOf({ code, stderr, error }, machine) {
  const said = error?.replace(/^`herdr\.exec`: /, "") ?? stderr;
  const reason = lastLine(said).replace(/^(?:(?:cannot reach \S+|\S+ is unreachable): )+/, ""); // The title says it.
  const noPython = code === 127 || /no developer tools|xcode-select/i.test(stderr ?? "")
    || (error && /\bsh\b/.test(error) && /not found|no such file|not installed/i.test(error));
  const onMac = /^This Mac has no Python 3/m.test(stderr ?? "") ? "On a Mac, this command in a terminal installs it: xcode-select --install" : "";
  if (noPython) return { kind: "python", title: "Python 3 not found", text: `This panel needs Python 3.9 or later on ${machine ?? "this computer"}. Install it there.`, reason: onMac };
  const old = /^Python (\d+\.\d+) is too old/m.exec(stderr ?? "");
  if (old) return { kind: "old", title: "Python is too old", text: `${machine ?? "This computer"} has Python ${old[1]}. Install Python 3.9 or later there.`, reason: "" };
  if (error && machine) return { kind: "machine", title: `Cannot reach ${machine}`, text: "Check that the machine is on and that Herdr can connect to it.", reason };
  return { kind: "read", title: "Cannot read T3 Code", text: "The panel tries again every 5 seconds.", reason };
}

/** Give the text that takes the place of the list, or null when the list shows. */
export function messageOf({ document, problem, settingsError, machine, rows, hasFile }) {
  if (settingsError) return { title: "Settings have an error", text: settingsError, reason: "mods/t3-threads/settings.json" };
  if (!document) return problem ?? { title: "Reading T3 Code…", text: "" };
  if (problem && document.state !== "ok") return problem;
  if (document.state === "not_found") return {
    title: "T3 Code not found",
    text: `There is no T3 Code data in ${document.data} on ${machine ?? "this computer"}. If T3 Code keeps it in another place, change ${hasFile ? '"data" in mods/t3-threads/settings.json' : "the directory under the sidebar rows below"}.`,
  };
  if (document.state === "unsupported") return {
    title: "T3 Code version not supported",
    text: `This panel cannot read the data of ${document.version ? `T3 Code ${document.version}` : "this T3 Code version"}. Look for an update of the mod.`,
    reason: document.reason,
  };
  if (rows === 0) return problem ?? {
    title: "No active threads",
    text: document.running === false ? "T3 Code is not running. Start it to see new threads." : "Threads that you start in T3 Code show here.",
  };
  return null;
}

/** Give the line above a list that can be old, or null. One failed read is not a reason for a line. */
export function warningOf({ document, problem, age }) {
  if (problem && age >= 12000) return `${problem.title}. This list is from ${ageOf(age)}.`;
  if (document?.state === "ok" && document.running === false) return "T3 Code is not running. Statuses can be out of date.";
  return null;
}
