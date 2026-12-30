// The rules of the set-up: which machine, which data directory, and which screen. This file has no Herdr calls.
import { ageOf } from "./model.js";

export const nameOf = machine => machine ?? "this computer";
export const titleOf = machine => machine ?? "This computer";

/** Put the name of the machine in a text of install.py, which does not know that name. */
export const onMachine = (text, machine) => text.replace(/\bthis machine\b/gi, words => words[0] === "T" ? titleOf(machine) : nameOf(machine));

/** Tell if a machine has T3 Code, or a service that shows its threads. */
export const hasT3 = answer => Boolean(answer?.service || answer?.directories?.length);

/** Choose the machine with T3 Code from the answers of all machines, or give null if a person must choose. */
export function machineOf(answers) {
  const found = answers.filter(each => hasT3(each.answer));
  return found.length === 1 ? found[0] : null;
}

/** Say in a few words what a machine has. */
export function aboutOf({ answer, problem }) {
  if (problem) return problem.title;
  if (programOf(answer)) return "The sidebar rows are on here";
  if (answer.directories.some(each => each.runs)) return "T3 Code runs here";
  return answer.directories.length ? "Has T3 Code data" : "No T3 Code found";
}

/** Give the data directory as { data }, or say why a person must give it. A service without `data` uses the default. */
export function dataOf({ file, choice, answer }) {
  if (file?.data) return { data: file.data };
  if (programOf(answer)) return { data: answer.service.data };
  if (choice?.data) return answer && !answer.directories.length ? { missing: true } : { data: choice.data };
  if (!answer) return { unknown: true };
  if (answer.directories.length === 1) return { data: answer.directories[0].path };
  return answer.directories.length ? { ask: answer.directories } : { missing: true };
}

/** Say what the program does now, as { tone, title, text }. */
export function stateOf(service, busy) {
  if (busy === "update") return { tone: "busy", title: "Updating the program…", text: "The rows come back in a few seconds." };
  if (busy === "remove") return { tone: "busy", title: "Removing the program…", text: "" };
  if (busy === "clear") return { tone: "busy", title: "Deleting the files…", text: "" };
  if (busy) return { tone: "busy", title: "Starting the program…", text: "" };
  if (service.kind === "unknown") return { tone: "bad", title: "Another service has this name", text: `This panel did not make ${service.path}, so it does not change it.` };
  if (!service.runs) return { tone: "bad", title: "The program does not run", text: service.waits ? "After a restart, a Mac starts it only when you log in at the screen." : "It normally starts again by itself in a few seconds." };
  const { state, title, text } = service.now ?? { state: "idle", title: "Starting", text: "The first read is not complete." };
  if (title === "T3 threads") return { tone: "good", title: "The sidebar rows are on", text };
  return { tone: state === "error" ? "bad" : "wait", title, text };
}

/** Give the last problem in one line, or null if there is none or if it is the state of this moment. */
export function lastProblemOf(service, now) {
  const { problem } = service;
  if (!problem || problem.since === service.now?.since) return null;
  const ends = /[.!?]$/.test(problem.text) ? "" : ".";
  return `Last problem, ${ageOf(now - problem.since * 1000)}: ${problem.title}. ${problem.text}${ends}`;
}

/** Tell if the program is one that the panel can know and change. A file of another person can have the same name. */
export const programOf = answer => answer?.service && answer.service.kind !== "unknown" ? answer.service : null;

/** Give the short state for the line below the list. */
export function footerOf({ answer, busy, failure }) {
  if (busy === "update") return { tone: "busy", text: "Updating the sidebar rows…" };
  if (failure) return { tone: "bad", text: failure.title };
  if (!answer) return null;
  if (!answer.service) return { tone: "off", text: "Sidebar rows are off" };
  const state = stateOf(answer.service, busy);
  return { tone: state.tone, text: state.tone !== "good" ? state.title : answer.service.kind === "own" ? "Sidebar rows are on" : "Sidebar rows run from another folder" };
}
