// The rules of the panel: settings, matching, links and texts. This file has no Herdr calls,
// so `node --test` can run it.

/** Agents that have more than one session in the same terminal over time. The key is the key of
 *  the program in Herdr, and `agents/<key>.py` finds the sessions. Add a line here and a file there
 *  to support another agent. */
export const AGENTS = ["hermes"];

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
  if (settings.url && !/^https?:\/\/[^/?#\s]+(\/[^?#\s]*)?$/.test(settings.url)) {
    return { settings, error: '"url" must be the address of T3 Code, for example https://t3.example.com, without "?" or "#".' };
  }
  return { settings, error: null };
}

/** Herdr writes a terminal on another machine as `machine/t7`, and a terminal on this computer as `t7`. */
export const addressOn = (machine, terminal) => machine ? `${machine}/${terminal}` : terminal;
const machineOf = address => address.includes("/") ? address.slice(0, address.lastIndexOf("/")) : null;

/** The input of `agents/<agent>.py`: the program in each terminal of this agent on the T3 machine. */
export function programsOf(agent, terminals, machine) {
  const found = {};
  for (const terminal of terminals) {
    if (terminal.program?.key !== agent || !terminal.foreground?.pid || machineOf(terminal.address) !== machine) continue;
    found[terminal.address] = { pid: terminal.foreground.pid, argv: terminal.foreground.argv ?? [] };
  }
  return found;
}

/** Keep the sessions of the programs that still run, and forget the others. Then a program that takes
 *  a terminal does not get the threads of the program before it, also when a lookup is old or failed.
 *  `lookups` is { agent: { programs, sessions } }, with the input and the output of `agents/<agent>.py`. */
export function sessionsNow(lookups, terminals, machine) {
  return Object.fromEntries(Object.entries(lookups).map(([agent, { programs, sessions }]) => {
    const now = programsOf(agent, terminals, machine);
    const isSame = ([address]) => now[address] && JSON.stringify(now[address]) === JSON.stringify(programs[address]);
    return [agent, Object.fromEntries(Object.entries(sessions).filter(isSame))];
  }));
}

/** Give the terminal that a record names, or null when it is not certain.
 *  `sessions` is { agent: { address: [session id] } }. */
export function terminalOf(record, { terminals, sessions, machine }) {
  if (record?.session) {
    const owners = Object.entries(sessions[record.agent] ?? {}).filter(([, ids]) => ids.includes(record.session));
    // The same session in two terminals has no clear owner.
    return owners.length === 1 ? owners[0][0] : null;
  }
  if (!record?.terminal) return null;
  const address = addressOn(machine, record.terminal);
  const terminal = terminals.find(each => each.address === address);
  // A terminal that is newer than the record is a different terminal with the same address.
  return terminal && !(terminal.created_ms > record.written) ? address : null;
}

/** Give the agent that Herdr lists for a terminal. A helper belongs to the agent that started it. */
function listedAgent(address, agents, terminals) {
  const passed = new Set();
  while (address && !passed.has(address)) {
    const agent = agents.find(each => each.address === address);
    if (agent) return agent;
    passed.add(address);
    address = terminals.find(each => each.address === address)?.parent;
  }
  return null;
}

/** The key of the T3 group. The other groups have a terminal address as their key, for example `t3`. */
export const OTHERS = "others";

/** Put each thread in one group. The groups have the order of Herdr's agents, and the T3 group is last.
 *  Threads that need the person come first in their group. */
export function groupsOf(threads, live) {
  const groups = new Map(live.agents.map(agent => [agent.address, { key: agent.address, agent, threads: [] }]));
  const others = { key: OTHERS, agent: null, threads: [] };
  for (const thread of threads) {
    const address = terminalOf(thread.record, live);
    const agent = address && listedAgent(address, live.agents, live.terminals);
    (agent ? groups.get(agent.address) : others).threads.push(thread);
  }
  return [...groups.values(), others].filter(group => group.threads.length).map(group => ({
    ...group, threads: [...group.threads.filter(needsYou), ...group.threads.filter(thread => !needsYou(thread))],
  }));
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

/** Give the address that opens a thread in T3 Code, or null when no T3 Code can open it now. */
export function linkOf(thread, document, settings) {
  if (!settings.url && !settings.machine && !document.app && document.running === false) return null;
  const path = `${encodeURIComponent(document.environment)}/${encodeURIComponent(thread.id)}`;
  // The address in the T3 state file is only good on the machine that has T3.
  const web = settings.url ?? (settings.machine || document.app ? null : document.origin);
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

/** Tell if a value is a complete answer of reader.py. */
export const isDocument = value => value?.state === "ok"
  ? isText(value.environment) && Array.isArray(value.threads) && value.threads.every(isRow)
  : ["not_found", "unsupported"].includes(value?.state);

/** Tell if a value is an answer of `agents/<agent>.py`. */
export const isSessions = value => value !== null && typeof value === "object" && !Array.isArray(value)
  && Object.values(value).every(ids => Array.isArray(ids) && ids.every(isText));

/** Read the answer of a Python program. A login script on another machine can print lines before it. */
export function answerOf(stdout, isAnswer) {
  let answer;
  try { answer = JSON.parse(stdout.trim().split("\n").pop()); } catch {}
  if (answer === undefined || !isAnswer(answer)) throw { stderr: "The answer of python3 is not complete." };
  return answer;
}

const lastLine = text => (text ?? "").trim().split("\n").pop().slice(0, 200);

/** Turn a failed read into a problem. `error` is what Herdr said when it could not start python3. */
export function problemOf({ code, stderr, error }, machine) {
  const said = error?.replace(/^`herdr\.exec`: /, "") ?? stderr;
  const reason = lastLine(said).replace(/^(?:(?:cannot reach \S+|\S+ is unreachable): )+/, ""); // The title says it.
  const noPython = code === 127 || /no developer tools|xcode-select/i.test(stderr ?? "")
    || (error && /python3/.test(error) && /not found|no such file|not installed/i.test(error));
  if (noPython) return { kind: "python", title: "Python 3 not found", text: `This panel needs python3 on ${machine ?? "this computer"}.`, reason: "" };
  if (error && machine) return { kind: "machine", title: `Cannot reach ${machine}`, text: "Check the machine in Herdr, and its name in mods/t3-threads/settings.json.", reason };
  return { kind: "read", title: "Cannot read T3 Code", text: "The panel tries again every 5 seconds.", reason };
}

/** Give the text that takes the place of the list, or null when the list shows. */
export function messageOf({ document, problem, settingsError, machine, rows }) {
  if (settingsError) return { title: "Settings have an error", text: settingsError, reason: "mods/t3-threads/settings.json" };
  if (!document) return problem ?? { title: "Reading T3 Code…", text: "" };
  if (problem && document.state !== "ok") return problem;
  if (document.state === "not_found") return {
    title: "T3 Code not found",
    text: `There is no T3 Code data in ${document.data} on ${machine ?? "this computer"}. If T3 Code keeps it in another place, set "data" in mods/t3-threads/settings.json.`,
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
  if (problem) return age < 12000 ? null : `${problem.title}. This list is from ${ageOf(age)}.`;
  if (document?.state === "ok" && document.running === false) return "T3 Code is not running. Statuses can be out of date.";
  return null;
}
