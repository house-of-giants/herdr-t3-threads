// The set-up of the sidebar rows: it finds T3 Code, asks what it cannot know, and lets install.py do the work.
import { div, svg } from "gpui-kit";
import { Input, InputState, h_flex, v_flex } from "gpui-base";
import { machines, setShared, shared } from "herdr";
import { isWebAddress, problemOf } from "./model.js";
import { MOD, setUp } from "./run.js";
import { aboutOf, dataOf, footerOf, hasT3, lastProblemOf, machineOf, nameOf, onMachine, programOf, stateOf, titleOf } from "./setup_model.js";

const KEY = "t3-threads"; // The choice of the person in the shared state of Herdr: { machine, data, url, later, detect }.
const LOADING = 10000; // How long to wait for machines that Herdr did not read yet.
const LOOK = 60000; // How often to look at the program while the list shows.
const EXAMPLES = { data: "~/.t3", url: "https://t3.example.com" };
export const WITHOUT_PYTHON = 60000; // How long to wait after a machine had no Python.

/** Tell if Herdr does not know all its machines yet. */
const isLoading = () => !machines().length || machines().some(each => each.layout === "loading");

export class Setup {
  /** `update` draws the panel again. `read` reads the threads at once, because the machine or the directory changed.
   *  `usesBrowser` tells if a click opens a thread in the browser when there is no web address of the person. */
  constructor({ update, read, usesBrowser }) {
    Object.assign(this, { update, read, usesBrowser });
    this.file = null; // settings.json, if it sets something. It comes before the choice in the panel.
    this.found = null; // A machine that is probably right, but not certain, because another machine did not answer.
    this.answers = null; // The answers of all machines.
    this.answer = null; // The last answer of the machine with T3 Code.
    this.about = null; // The machine and the directory that the answer and the open questions are for.
    this.problem = null; // Why that machine gave no answer.
    this.lookedAt = 0;
    this.busy = null; // What install.py does now, except for `look`.
    this.steps = 0; // The number of steps that ended. A look from before the end of a step can have an old answer.
    this.failure = null; // The last step that failed.
    this.page = null; // "details", "offer" or "machines", if the person opened it.
    this.field = null; // The name of the value that the person types now: "data" or "url".
    this.isSure = false; // True after the first click on Remove.
    this.updated = false; // True after the one try to update the program.
    this.looks = this.isDue = false; // A look runs now, and another one must come after it.
    this.withoutPython = new Map(); // The machines without Python, and when they said so.
    this.startedAt = Date.now();
  }

  // --- What is known

  choice() {
    const choice = shared(KEY);
    const isListed = !choice || isLoading() || machines().some(each => each.name === choice.machine);
    return choice && "machine" in choice && isListed ? choice : this.found;
  }

  /** Give the machine with T3 Code, null for this computer, or undefined if it is not known. */
  machine() {
    return this.file ? this.file.machine : this.choice()?.machine;
  }

  /** Give the choice of the directory and the web address. A choice for another machine does not count. */
  stored() {
    const choice = this.choice();
    return choice && choice.machine === this.machine() ? choice : null;
  }

  /** The switch for the session logs, while there is no program. */
  detect() {
    return shared(KEY)?.detect ?? true;
  }

  data() {
    return dataOf({ file: this.file, choice: this.stored(), answer: this.answer });
  }

  /** Give the directory that a person chose, or null. */
  directory() {
    return this.file?.data ?? this.stored()?.data ?? null;
  }

  subject() {
    const machine = this.machine();
    return JSON.stringify([machine === undefined ? "?" : machine, this.directory()]);
  }

  /** Forget what belongs to another machine or directory. A second panel or settings.json can change them at any time. */
  settle() {
    const now = this.subject();
    if (now !== this.about) Object.assign(this, { about: now, answer: null, problem: null, failure: null, isSure: false, field: null, mistake: null, updated: false });
  }

  /** Give a click handler for what shows now. If the machine changed after the draw, the click does nothing. */
  on(onClick) {
    const { about } = this;
    return (_event, cx) => {
      this.settle();
      if (about === this.about) onClick(cx);
      else this.update(cx);
    };
  }

  /** Give the settings of the panel, or null if a person must answer a question first. */
  place() {
    this.settle();
    const machine = this.machine(), { data } = this.data();
    if (machine === undefined || data === undefined) return null;
    const url = this.file?.url ?? (programOf(this.answer) ?? this.stored())?.url ?? null;
    return { machine, data, url };
  }

  /** Save a choice of this panel. With another directory on the same machine, the screen stays until the next answer. */
  save(change) {
    const machine = this.machine();
    setShared(KEY, { ...shared(KEY), ...change });
    if (machine === this.machine()) this.about = this.subject();
  }

  // --- What install.py does

  /** Let a machine look at itself. */
  async ask(machine, data) {
    // An install of Python takes minutes. Thus ask again later.
    const failed = this.withoutPython.get(machine);
    if (failed && Date.now() - failed.at < WITHOUT_PYTHON) throw failed.problem;
    try {
      const answer = await setUp({ do: "look", data }, machine);
      if (answer.state !== "ok") throw { stderr: answer.reason };
      this.withoutPython.delete(machine);
      return answer;
    } catch (error) {
      const problem = problemOf(error, machine);
      if (problem.kind === "python") this.withoutPython.set(machine, { at: Date.now(), problem });
      throw problem;
    }
  }

  /** Ask all machines for T3 Code, or only the one that is known. */
  async look() {
    this.lookedAt = Date.now();
    if (this.machine() === undefined || this.page === "machines") return this.scan();
    this.settle();
    const { about, steps } = this, isNow = () => { this.settle(); return about === this.about && steps === this.steps && !this.busy; };
    try {
      const answer = await this.ask(this.machine(), this.directory());
      if (!isNow()) return; // The person chose another machine or directory in the meantime, or a step changed what this look saw.
      this.answer = answer;
      this.problem = null;
    } catch (problem) {
      if (isNow()) this.problem = problem;
    }
  }

  async scan() {
    if (isLoading() && Date.now() - this.startedAt < LOADING) return;
    const ask = async ({ name: machine, layout }) => {
      if (layout !== "ready" && machine) return { machine, problem: { kind: "machine", title: "Not reachable now" } };
      try { return { machine, answer: await this.ask(machine, null) }; } catch (problem) { return { machine, problem }; }
    };
    this.answers = await Promise.all(machines().map(ask));
    const one = machineOf(this.answers);
    if (this.machine() !== undefined || !one) return;
    if (this.answers.some(each => each.problem)) this.found = { machine: one.machine };
    else this.save({ machine: one.machine, data: null, url: null }); // An earlier choice was for another machine.
    this.settle();
    this.answer = one.answer;
  }

  /** Look again if the last look is old, or if `isDue`. A program that is older than this mod gets the new files, because the person already agreed to it. */
  async refresh(cx, isDue = false) {
    if (isDue) this.withoutPython.clear();
    this.settle();
    this.isDue ||= isDue || !this.place() || Boolean(this.screen()) || !this.answer || Date.now() - this.lookedAt > LOOK;
    if (this.busy || this.looks) return;
    this.looks = true;
    try {
      while (this.isDue) {
        this.isDue = false;
        await this.look();
      }
    } finally { this.looks = false; }
    if (this.machine() === undefined && !this.answers) cx.timer.after(500, cx => this.read(cx, true));
    if (this.answer?.service?.is_old && !this.updated && !this.busy) {
      this.updated = true;
      this.run("update", {}, cx);
    }
  }

  /** Do one step. A second click during a step does nothing. */
  run(step, options, cx) {
    if (this.busy) return;
    const machine = this.machine(), service = this.answer?.service; // The answer can go away during the step.
    this.busy = step;
    this.failure = null;
    this.isSure = false;
    this.update(cx);
    cx.spawn(async cx => {
      try {
        const answer = await setUp({ do: step, ...options }, machine);
        this.settle();
        if (machine !== this.machine()) return; // This answer is not for the machine that shows now.
        if (answer.state === "ok") {
          if (step === "remove" && service) this.keep(service);
          this.answer = answer;
          this.lookedAt = Date.now();
          if (step === "install") this.page = "details";
          if (step === "remove") this.page = "offer";
          if (step === "change") this.field = null;
        } else this.failure = { ...answer, text: onMachine(answer.text, machine) };
      } catch (error) {
        this.settle();
        if (machine !== this.machine()) return;
        const problem = problemOf(error, machine);
        this.failure = problem.kind === "read" ? { title: "Could not change the sidebar rows", text: "Try again.", reason: problem.reason } : problem;
      } finally {
        this.busy = null;
        this.steps++;
        this.update(cx);
        this.read(cx);
      }
    });
  }

  /** After the end of the service, its options are the choice of the panel. */
  keep({ data, url, detect }) {
    this.save({ machine: this.machine(), data, url, detect, later: false });
  }

  install(cx) {
    const isThere = Boolean(this.answer?.service);
    const { data, url } = this.place() ?? {};
    this.run("install", isThere ? {} : { data, url, detect: this.detect() }, cx);
  }

  choose(change, cx) {
    const machine = "machine" in change ? change.machine : this.machine() ?? null;
    const isOther = machine !== shared(KEY)?.machine;
    this.save({ ...isOther && { data: null, url: null, later: false }, ...change, machine });
    this.found = null;
    this.settle();
    if (this.page === "machines") this.page = null;
    this.field = null;
    this.update(cx);
    this.read(cx, true);
  }

  // --- What the person types

  edit(name, value, cx) {
    this.input = InputState.new({ value: value ?? "", placeholder: EXAMPLES[name] });
    this.input.on("change", (_event, cx) => { this.mistake = null; this.update(cx, true); });
    this.input.on("submit", (_event, cx) => this.apply(cx));
    this.field = name;
    this.mistake = this.failure = null;
    this.input.focus();
    this.update(cx);
  }

  /** Use the value of the field. An empty web address removes the option. */
  apply(cx) {
    this.settle();
    const name = this.field, value = this.input.value().trim() || null;
    if (!name) return this.update(cx); // The machine changed, and the field is gone.
    if (name === "data" && !value) this.mistake = `Type the directory, for example ${EXAMPLES.data}`;
    if (name === "url" && value && !isWebAddress(value)) this.mistake = `Use the address of T3 Code, for example ${EXAMPLES.url}, without ? or #`;
    if (this.mistake) return this.update(cx, true);
    if (programOf(this.answer)) this.run("change", { [name]: value }, cx);
    else this.choose({ [name]: value }, cx);
  }

  // --- What shows

  /** Give the name of the screen that takes the place of the list, or null for the list. */
  screen() {
    this.settle();
    if (this.page === "machines") return "machines";
    if (this.machine() === undefined) return this.answers ? "machines" : "looking";
    if (!this.answer) return this.problem ? "problem" : this.place() ? null : "looking";
    const { ask, missing } = this.data();
    if (ask) return "directories";
    if (missing) return "missing";
    if (this.answer.service) return this.page ? "details" : null;
    return this.page === "offer" || !shared(KEY)?.later ? "offer" : null;
  }

  /** What a draw depends on. */
  state() {
    this.settle();
    return [this.machine() ?? "?", this.answers, this.answer, this.problem, this.busy, this.failure, this.page, this.field, this.mistake, this.isSure, shared(KEY)];
  }

  button(t, id, text, onClick, { isMain = false, isOff = false, isDanger = false } = {}) {
    return h_flex().id(id).h(30).px(13).flex_none().items_center().rounded(8).border_1().text_size(12.5).font_medium()
      .role("button").accessibility_label(text)
      .border_color(isMain ? t.solid : t.input).bg(isMain ? t.solid : t.raised).text_color(isDanger ? t.blocked : isMain ? t.solid_foreground : t.foreground)
      .when(isOff, el => el.opacity(0.5))
      .when(!isOff, el => el.cursor_pointer().hover(s => s.opacity(0.88)).on_click(this.on(onClick)))
      .child(text);
  }

  link(t, id, text, about, onClick, isOff = false) {
    return h_flex().id(id).h(28).px(6).mx(-6).flex_none().items_center().text_size(12).text_color(t.accent).role("button").accessibility_label(about)
      .when(isOff, el => el.opacity(0.5)).when(!isOff, el => el.cursor_pointer().hover(s => s.opacity(0.8)).on_click(this.on(onClick))).child(text);
  }

  toggle(t, id, isOn, about, onClick) {
    return div().id(id).w(36).h(20).p(2).flex_none().flex().rounded(10).cursor_pointer().bg(isOn ? t.accent : t.hover)
      .role("switch").accessibility_label(`${about}: ${isOn ? "on" : "off"}`)
      .when(isOn, el => el.justify_end()).when(Boolean(this.busy), el => el.opacity(0.5))
      .on_click(this.on(onClick))
      .child(div().w(16).h(16).rounded(8).bg(isOn ? t.accent_foreground : t.muted));
  }

  dot(t, tone) {
    const slot = h_flex().w(14).h(18).flex_none().items_center().justify_center();
    if (tone === "busy") return slot.child(svg(`${MOD}/spinner.svg`).size(12).text_color(t.working).spin(900));
    return slot.child(div().size(7).rounded_full().bg({ good: t.done, wait: t.working, bad: t.blocked, off: t.unknown }[tone]));
  }

  text(t, text, { size = 12, color = t.muted } = {}) {
    return div().text_size(size).text_color(color).whitespace_normal().child(text);
  }

  title(t, title, text) {
    return v_flex().flex_none().gap(5)
      .child(div().text_size(14).font_semibold().text_color(t.foreground).whitespace_normal().child(title))
      .when(Boolean(text), el => el.child(this.text(t, text, { size: 12.5 })));
  }

  /** A box with a mark, a title and a text. */
  box(t, tone, title, text, reason) {
    return h_flex().px(10).py(9).gap(7).flex_none().items_start().rounded(8).bg(t.raised).child(this.dot(t, tone))
      .child(v_flex().flex_1().min_w(0).gap(3)
        .child(div().text_size(12.5).font_medium().text_color(t.foreground).whitespace_normal().child(title))
        .when(Boolean(text), el => el.child(this.text(t, text)))
        .when(Boolean(reason), el => el.child(this.text(t, reason, { size: 11, color: t.dim }))));
  }

  failed(t) {
    const { failure } = this;
    return failure && this.box(t, "bad", failure.title, failure.text, failure.reason);
  }

  /** One line of the options: a name, its value, and a control at the right. */
  line(t, name, value, control) {
    return h_flex().py(7).gap(10).flex_none().items_center().border_t_1().border_color(t.border)
      .child(v_flex().flex_1().min_w(0).gap(1)
        .child(div().text_size(12.5).text_color(t.foreground).child(name))
        .child(this.text(t, value, { size: 11.5 })))
      .when(Boolean(control), el => el.child(control));
  }

  typing(t, label, action, onCancel) {
    return v_flex().flex_none().gap(7)
      .child(this.text(t, label, { color: t.foreground }))
      .child(Input.new(this.input).h(32).px(10).items_center().rounded(8).border_1().border_color(this.mistake ? t.blocked : t.input)
        .bg(t.background).text_size(12.5).text_color(t.foreground).accessibility_label(label))
      .when(Boolean(this.mistake), el => el.child(this.text(t, this.mistake ?? "", { color: t.blocked })))
      .child(h_flex().gap(8)
        .child(this.button(t, "apply", this.busy ? "Saving…" : action, cx => this.apply(cx), { isMain: true, isOff: Boolean(this.busy) }))
        .when(Boolean(onCancel), el => el.child(this.button(t, "cancel", "Cancel", onCancel))));
  }

  /** The lines for the machine, the directory and the web address. The person can always look at another machine. */
  options(t, { data, url }, isFixed = false) {
    const machine = this.machine(), isBrowser = this.usesBrowser();
    const stop = cx => { this.field = this.failure = this.mistake = null; this.update(cx); };
    const own = name => Boolean(this.file) && (name === "machine" || this.file[name] !== null);
    const control = (name, about, onClick) => own(name) ? this.text(t, "settings.json", { size: 11, color: t.dim })
      : isFixed && name !== "machine" ? null : this.link(t, `change-${name}`, "Change", about, onClick, Boolean(this.busy));
    const typed = (name, label) => div().py(9).flex_none().border_t_1().border_color(t.border).child(this.typing(t, label, "Save", stop));
    return v_flex().flex_none()
      .child(this.line(t, "Machine", titleOf(machine), control("machine", "Change the machine", cx => this.openMachines(cx))))
      .child(this.field === "data" ? typed("data", `Directory of T3 Code on ${nameOf(machine)}`)
        : this.line(t, "T3 Code data", data ?? "Default directory", control("data", "Change the directory of T3 Code", cx => this.edit("data", data, cx))))
      .child(this.field === "url" ? typed("url", `Web address of T3 Code. Leave it empty to use ${isBrowser ? "its address on this computer" : "the app"}.`)
        : this.line(t, "Threads open in", url ?? (isBrowser ? "Your browser, because T3 Code runs without its app" : "The T3 Code app"), control("url", "Change the web address of T3 Code", cx => this.edit("url", url, cx))));
  }

  openMachines(cx, page = "machines") {
    Object.assign(this, { page, answers: null, failure: null, field: null, isSure: false });
    this.update(cx);
    this.read(cx, true);
  }

  detection(t, isOn, onClick) {
    return this.line(t, "Read the session logs of agents", isOn ? "Finds the agent that started a thread. The logs stay on that machine."
      : "Off. Only a thread that its agent recorded has a row.", this.toggle(t, "detect", isOn, "Read the session logs of agents", onClick));
  }

  offer(t) {
    const machine = this.machine(), place = this.place(), isOff = Boolean(this.busy), isOn = this.detect();
    const close = cx => { this.save({ later: true }); this.page = this.failure = this.field = null; this.update(cx); };
    const { manager, trouble } = this.answer;
    if (trouble !== null) return [
      this.title(t, `The sidebar rows need ${manager}`, `${manager} does not answer on ${nameOf(machine)}, so nothing can start the background program there. This panel shows your threads without it.`),
      trouble ? this.text(t, trouble, { size: 11, color: t.dim }) : null,
      h_flex().flex_none().gap(8).child(this.button(t, "later", "Show the threads here", close, { isMain: true }))
        .child(this.button(t, "look-again", "Look again", cx => this.read(cx, true))),
      this.failed(t),
      this.options(t, place),
    ];
    return [
      this.title(t, "Show T3 Code threads in the sidebar", "Your threads get rows below the agents that started them, so you see which one needs you. Older finished ones are only in this panel."),
      this.text(t, `"Turn on" installs a small background program on ${nameOf(machine)}. It starts now and after each login${manager === "launchd" ? " at the screen" : ""}. It reads T3 Code and the session logs of your agents there, and sends nothing to anyone.`, { size: 12.5 }),
      this.failed(t),
      h_flex().flex_none().gap(8)
        .child(this.button(t, "turn-on", this.busy === "install" ? "Turning on…" : this.failure ? "Try again" : "Turn on", cx => this.install(cx), { isMain: true, isOff }))
        .when(!this.page, el => el.child(this.button(t, "later", "Not now", close, { isOff }))),
      v_flex().flex_none()
        .child(this.detection(t, isOn, cx => { if (!this.busy) this.save({ detect: !isOn }); this.update(cx); }))
        .child(this.options(t, place)),
    ];
  }

  /** Offer to delete the files of a step that something killed. This must not need T3 Code or systemd. On a Mac, it needs launchd, because a job without its file can still run. */
  left(t) {
    return h_flex().flex_none().gap(10).items_center()
      .child(div().flex_1().min_w(0).child(this.text(t, `An earlier step did not end, and its files are still on ${nameOf(this.machine())}.`)))
      .child(this.link(t, "clear", "Delete them", "Delete the files of the earlier step", cx => this.run("clear", { data: this.stored()?.data ?? null }, cx), Boolean(this.busy)));
  }

  details(t) {
    const { service } = this.answer, { busy } = this, state = stateOf(service, busy), machine = nameOf(this.machine());
    const last = busy ? null : lastProblemOf(service, Date.now());
    const isOwn = service.kind === "own";
    const parts = [
      this.box(t, state.tone, state.title, state.text),
      this.failed(t) ?? (last ? this.text(t, last, { size: 11.5, color: t.dim }) : null),
    ];
    if (service.kind === "unknown") return [...parts, this.options(t, this.place(), true)];
    if (isOwn && !service.runs && !busy) parts.push(h_flex().flex_none().child(this.button(t, "again", "Start it again", cx => this.install(cx), { isMain: true })));
    if (isOwn && service.is_old && this.updated && !busy) parts.push(h_flex().flex_none().child(this.button(t, "update", "Update the program", cx => this.run("update", {}, cx), { isMain: service.runs })));
    if (!isOwn) parts.push(v_flex().flex_none().gap(8)
      .child(this.text(t, service.is_newer ? `The program runs from ${service.path}, and that copy is newer than this mod. Update the mod to manage it here.`
        : `The program runs from ${service.path}. This mod can run its own copy in place of that one, and then updates it together with the panel. Your options and that folder stay.`))
      .when(!service.is_newer, el => el.child(h_flex().child(this.button(t, "take-over", busy ? "Changing…" : "Use the copy of this mod", cx => this.install(cx), { isMain: true, isOff: Boolean(busy) })))));
    parts.push(v_flex().flex_none()
      .when(isOwn, el => el.child(this.detection(t, service.detect, cx => this.run("change", { detect: !service.detect }, cx))))
      .child(this.options(t, service, !isOwn)));
    parts.push(this.isSure
      ? v_flex().flex_none().gap(8).child(this.text(t, `Remove the program from ${machine}? The rows go away. The records of your threads stay.`, { color: t.foreground }))
        .child(h_flex().gap(8).child(this.button(t, "remove-yes", "Remove", cx => this.run("remove", { data: service.data }, cx), { isDanger: true }))
          .child(this.button(t, "remove-no", "Keep it", cx => { this.isSure = false; this.update(cx); })))
      : h_flex().flex_none().gap(10).items_center()
        .child(this.button(t, "remove", "Remove…", cx => { this.isSure = true; this.update(cx); }, { isOff: Boolean(busy) }))
        .child(this.text(t, isOwn ? `Program ${service.version}` : "", { size: 11, color: t.dim })));
    return parts;
  }

  choices(t, rows) {
    return v_flex().flex_none().gap(6).children(rows.map(({ id, name, about, isOff, isNow, onClick }) =>
      h_flex().id(id).px(11).py(8).gap(8).items_center().rounded(8).border_1().border_color(t.border).bg(t.raised)
        .role("button").accessibility_label(`${name}. ${about}${isNow ? ". The panel uses it now" : ""}`)
        .when(isOff, el => el.opacity(0.6)).when(!isOff, el => el.cursor_pointer().hover(s => s.border_color(t.accent)).on_click(this.on(onClick)))
        .child(v_flex().flex_1().min_w(0).gap(1)
          .child(div().text_size(13).text_color(t.foreground).whitespace_normal().child(name))
          .child(this.text(t, about, { size: 11.5 })))
        .when(isNow, el => el.child(div().flex_none().text_size(11).text_color(t.dim).child("In use")))
        .when(!isOff && !isNow, el => el.child(svg(`${MOD}/chevron-right.svg`).size(11).flex_none().text_color(t.dim)))));
  }

  machineChoice(t) {
    if (!this.answers) return this.looking(t);
    const { answers } = this, found = answers.filter(each => hasT3(each.answer)), again = h_flex().flex_none().child(this.button(t, "look-again", "Look again", cx => this.openMachines(cx, this.page)));
    const single = answers.length === 1 && answers[0].problem;
    if (single) return [this.title(t, single.title, single.text), single.reason ? this.text(t, single.reason, { size: 11, color: t.dim }) : null, again];
    const isOn = programOf(this.answer);
    return [
      found.length ? this.title(t, "Where is T3 Code?", "Choose the machine with the threads that you want to see.")
        : this.title(t, "T3 Code not found", "Start T3 Code and look again. If it keeps its data in another directory, choose its machine and type the directory."),
      this.choices(t, answers.map(({ machine, answer, problem }) => ({
        id: `machine-${machine ?? ""}`, name: titleOf(machine), about: aboutOf({ answer, problem }), isOff: Boolean(problem), isNow: machine === this.machine(),
        onClick: cx => this.choose({ machine }, cx),
      }))),
      isOn ? this.text(t, `The program on ${nameOf(this.machine())} stays on if you choose another machine. Remove it first if you do not need it.`, { size: 11.5, color: t.dim }) : null,
      again,
    ];
  }

  directories(t) {
    const { ask } = this.data(), machine = nameOf(this.machine());
    return [
      this.title(t, "Which T3 Code?", `There are ${ask.length} T3 Code directories on ${machine}. Choose the one with your threads.`),
      this.choices(t, ask.map(({ path, runs }) => ({ id: `data-${path}`, name: path, about: runs ? "T3 Code uses it now" : "Nothing uses it now", onClick: cx => this.choose({ data: path }, cx) }))),
      this.field === "data" ? this.typing(t, `Directory of T3 Code on ${machine}`, "Use it", cx => { this.field = null; this.update(cx); })
        : h_flex().flex_none().child(this.link(t, "other-data", "Another directory", "Type another directory", cx => this.edit("data", "", cx))),
      this.failed(t),
      this.otherMachine(t),
    ];
  }

  otherMachine(t) {
    return this.file ? null : h_flex().flex_none().child(this.link(t, "change-machine", "Choose another machine", "Choose another machine", cx => this.openMachines(cx)));
  }

  missing(t) {
    const machine = nameOf(this.machine()), typed = this.stored()?.data;
    return [
      this.title(t, "T3 Code not found", typed ? `There is no T3 Code data in ${typed} on ${machine}.` : `There is no T3 Code data in the default directory on ${machine}, and T3 Code does not run there.`),
      this.field === "data" ? this.typing(t, `Directory of T3 Code on ${machine}`, "Use it", cx => { this.field = null; this.update(cx); })
        : this.text(t, "Start T3 Code and look again, or type the directory where it keeps its data."),
      this.field === "data" ? null : h_flex().flex_none().gap(8)
        .child(this.button(t, "look-again", "Look again", cx => { if (typed) this.save({ data: null }); this.update(cx); this.read(cx, true); }, { isMain: true }))
        .child(this.button(t, "other-data", "Type the directory", cx => this.edit("data", typed, cx))),
      this.failed(t),
      this.otherMachine(t),
    ];
  }

  looking(t) {
    return [h_flex().flex_none().gap(7).items_center().child(this.dot(t, "busy")).child(this.text(t, "Looking for T3 Code…", { size: 13 }))];
  }

  trouble(t) {
    const { kind, title, text, reason } = this.problem;
    const more = kind === "machine" && this.file ? " Also check its name in mods/t3-threads/settings.json." : "";
    return [
      this.title(t, title, text + more), reason ? this.text(t, reason, { size: 11, color: t.dim }) : null,
      h_flex().flex_none().gap(8).child(this.button(t, "look-again", "Look again", cx => this.read(cx, true), { isMain: true }))
        .when(!this.file, el => el.child(this.button(t, "change-machine", "Choose another machine", cx => this.openMachines(cx)))),
    ];
  }

  /** Draw a screen. The back button is there if the list is behind it. */
  render(t, screen) {
    const parts = { looking: this.looking, machines: this.machineChoice, directories: this.directories, missing: this.missing, problem: this.trouble, offer: this.offer, details: this.details }[screen].call(this, t);
    if (this.answer?.is_left && ["offer", "missing", "directories"].includes(screen)) parts.push(this.left(t));
    const hasList = Boolean(this.page) && Boolean(this.place());
    return v_flex().id("setup").flex_1().min_h(0).px(16).pb(16).gap(12).overflow_y_scrollbar()
      .when(hasList, el => el.child(h_flex().id("back").h(24).ml(-4).gap(3).flex_none().items_center().text_size(12).text_color(t.muted).cursor_pointer()
        .role("button").accessibility_label("Back to the threads").hover(s => s.text_color(t.foreground))
        .on_click(this.on(cx => { this.page = this.failure = this.field = null; this.isSure = false; if (screen === "offer") this.save({ later: true }); this.update(cx); }))
        .child(svg(`${MOD}/chevron-left.svg`).size(12)).child("Threads")))
      .children(parts.filter(Boolean));
  }

  /** The line below the list. It opens the screen with the program. */
  footer(t) {
    const state = footerOf(this);
    if (!state) return null;
    return h_flex().id("sidebar-rows").h(32).px(14).gap(6).flex_none().items_center().border_t_1().border_color(t.border).cursor_pointer()
      .role("button").accessibility_label(`${state.text}. Open`).hover(s => s.bg(t.hover))
      .on_click(this.on(cx => { this.page = this.answer?.service ? "details" : "offer"; this.update(cx); this.read(cx, true); }))
      .child(this.dot(t, state.tone))
      .child(div().flex_1().min_w(0).truncate().text_size(11.5).text_color(t.muted).child(state.text))
      .child(svg(`${MOD}/chevron-right.svg`).size(11).text_color(t.dim));
  }
}
