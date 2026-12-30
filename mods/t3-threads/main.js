import { View, div, svg, image } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { agents, checking, exec, notify, props, run, settings, spaces, terminals, theme, window } from "herdr";
import { OTHERS, STATUS, answerOf, certain, groupsOf, labelOf, linkOf, messageOf, needsYou, problemOf, settingsOf, shownThreads, terminalsOf, warningOf, webOf } from "./model.js";
import { MOD, READ, file, python } from "./run.js";
import { Setup, WITHOUT_PYTHON } from "./setup.js";

const POLL = 5000;
const NARROW = 210; // Below this width at a zoom of 1, a row has no status word and names are shorter.

const SOURCES = ["reader.py", "shell.py", "logs.py", "claude.py", "codex.py", "hermes.py", "pi.py", "threads.py"];

/** Read the threads on the machine that has T3 Code. */
const readThreads = async (input, machine) => answerOf(await python(READ, SOURCES, input, machine, 20000));

function folds() {
  try { return new Set(JSON.parse(localStorage.getItem("folded") ?? "[]")); } catch { return new Set(); }
}

export default class T3Threads extends View {
  init(_props, cx) {
    this.settings = settingsOf(null).settings;
    this.settingsError = null;
    this.document = null; // The last complete answer of threads.py.
    this.live = []; // The terminals of that answer.
    this.readAt = 0;
    this.problem = null; // Why the last read failed.
    this.width = 280;
    this.reads = false;
    this.drawn = null; // What the last draw showed.
    this.setup = new Setup({ update: (cx, isDue) => this.update(cx, isDue), read: (cx, isDue) => this.read(cx, isDue), usesBrowser: () => this.usesBrowser() });
    if (checking()) return;
    cx.timer.every(POLL, cx => {
      // An install of Python takes minutes. Thus ask again later.
      const waits = this.problem?.kind === "python" && Date.now() - this.startedAt < WITHOUT_PYTHON;
      if (!window()?.visible) return;
      this.check();
      if (this.reads || waits) this.update(cx); // A warning also shows while there is no new answer.
      else this.read(cx);
    });
    if (window()?.visible !== false) this.read(cx);
  }

  /** Read the threads, and look at the program. With `isDue`, look now. A call during a read comes after that read. */
  read(cx, isDue = false) {
    if (this.reads) {
      this.again = { isDue: isDue || Boolean(this.again?.isDue) };
      return;
    }
    this.reads = true;
    this.startedAt = Date.now();
    cx.spawn(async cx => {
      try { await this.readAll(cx, isDue); } finally { this.reads = false; }
      this.update(cx);
      const { again } = this;
      this.again = null;
      if (again) this.read(cx, again.isDue);
    });
  }

  /** An answer gets old. Take a thread away from an agent that is not in its terminal any more. */
  check() {
    if (!this.document?.threads) return;
    const now = terminalsOf(terminals(), agents(), this.settings.machine);
    this.document = { ...this.document, threads: certain(this.document.threads, this.live, now) };
  }

  /** Draw only a change, because each redraw of a mod draws the full window. */
  update(cx, isDue = false) {
    const now = JSON.stringify([this.document, this.problem, this.settings, this.settingsError, this.warning(), this.setup.state()]);
    if (now === this.drawn && !isDue) return;
    this.drawn = now;
    cx.notify();
  }

  async readAll(cx, isDue) {
    const { settings: written, error } = await file("settings.json").then(settingsOf, () => ({ error: "Herdr cannot read the file." }));
    this.settingsError = error;
    if (error) return;
    this.setup.file = Object.values(written).some(Boolean) ? written : null;
    // Without a machine or a directory, the first look must come before the first read. After that, a slow look must not keep the list.
    if (this.setup.place()) cx.spawn(async cx => { await this.setup.refresh(cx, isDue); this.update(cx); });
    else await this.setup.refresh(cx, isDue);
    const given = this.setup.place();
    if (!given) {
      this.document = this.problem = null;
      return;
    }
    // A list or an error of the old settings is not old. It is wrong.
    const isChanged = JSON.stringify(given) !== JSON.stringify(this.settings);
    if (isChanged) this.document = this.problem = null;
    this.settings = given;
    if (isChanged) this.update(cx);
    const live = terminalsOf(terminals(), agents(), given.machine);
    try {
      this.document = await readThreads({ data: given.data, terminals: live }, given.machine);
      this.live = live;
      this.check(); // An agent can end while the answer is on its way.
      this.readAt = Date.now();
      this.problem = null;
    } catch (error) {
      this.problem = problemOf(error, given.machine);
      this.check();
    }
  }

  /** Tell if the last read was for the machine and the directory of now. A second panel can change them before the next read. */
  isCurrent() {
    const place = this.setup.place();
    return place?.machine === this.settings.machine && place.data === this.settings.data;
  }

  /** Tell if a click opens a thread in the browser when there is no web address of the person. */
  usesBrowser() {
    return this.document?.state === "ok" && this.isCurrent() && Boolean(webOf(this.document, { ...this.settings, url: null }));
  }

  warning() {
    return warningOf({ document: this.document, problem: this.problem, age: Date.now() - this.readAt });
  }

  toggle(key, cx) {
    const folded = folds();
    if (!folded.delete(key)) folded.add(key);
    // A terminal address does not come back. Thus forget the folds of terminals that ended.
    const live = new Set([OTHERS, ...terminals().map(terminal => terminal.address)]);
    localStorage.setItem("folded", JSON.stringify([...folded].filter(each => live.has(each))));
    cx.notify();
  }

  /** Open a thread. `environment` is the T3 Code of its row. */
  open(thread, environment, cx) {
    if (this.document?.state !== "ok" || !this.isCurrent() || environment !== this.document.environment) return; // The list of this thread is gone, but Herdr did not draw yet.
    const link = linkOf(thread, this.document, this.settings);
    if (!link) {
      notify({ title: "T3 Code is not running", body: "Start T3 Code, then click the thread again.", level: "error" });
      return;
    }
    if (link.startsWith("http")) {
      cx.open_url(link);
      return;
    }
    // Herdr opens only web addresses. The system knows the link of the T3 Code app.
    const failed = reason => notify({ title: "Cannot open the T3 Code app", body: `${reason}. To use a browser, click the line at the bottom of the panel and change "Threads open in".`, level: "error" });
    cx.spawn(async () => {
      try {
        const result = await exec(window()?.platform === "macos" ? "open" : "xdg-open", [link]);
        if (result.code !== 0) failed("This computer has no app for t3code:// links");
      } catch (error) { failed(String(error?.message ?? error)); }
    });
  }

  isNarrow() {
    return this.width / (settings()?.zoom || 1) < NARROW; // The width is in pixels of the window.
  }

  mark(t, status) {
    const slot = h_flex().w(14).h(14).flex_none().items_center().justify_center();
    const icon = (name, size, color) => slot.child(svg(`${MOD}/${name}.svg`).size(size).text_color(color));
    if (status === "working") return slot.child(svg(`${MOD}/spinner.svg`).size(12).text_color(t.working).spin(900));
    if (status === "failed") return icon("cross", 10, t.ansi1);
    if (status === "stopped") return icon("stop", 8, t.dim);
    if (status === "waiting") return icon("half", 10, t.working);
    if (status === "unknown") return slot.text_size(11).text_color(t.unknown).child("?");
    return slot.child(div().size(7).rounded_full().bg(status === "done" ? t.done : t.blocked));
  }

  row(t, thread) {
    const isUrgent = needsYou(thread);
    const label = STATUS[thread.status];
    const about = [thread.title, thread.project, label].filter(Boolean).join(" · ");
    const { environment } = this.document;
    return h_flex().id(`thread-${thread.id}`).h(26).pl(27).pr(8).gap(6).rounded(7).flex_none().items_center()
      .role("button").accessibility_label(`${about}. Open in T3 Code`)
      .hover(s => s.bg(t.hover)).cursor_pointer().tooltip(about)
      .on_click((_event, cx) => this.open(thread, environment, cx))
      .child(this.mark(t, thread.status))
      .child(div().flex_1().min_w(0).truncate().text_color(isUrgent ? t.foreground : t.muted)
        .when(isUrgent, el => el.font_medium()).child(thread.title))
      .when(isUrgent, el => el.child(h_flex().h(18).px(6).flex_none().items_center().rounded(5).bg(t.blocked.slice(0, 7) + "26")
        .text_color(t.blocked).text_size(10.5).font_semibold().child(this.isNarrow() ? "!" : label)))
      .when(!isUrgent && !this.isNarrow(), el => el.child(div().flex_none().ml(4).text_size(11).text_color(t.dim).child(label)));
  }

  group(t, group, isFolded) {
    const { agent, key, threads } = group;
    const { space, detail } = agent ? labelOf(agent, spaces()) : { space: "T3", detail: "" };
    const name = [space, detail].filter(Boolean).join(" · ");
    const chevron = div().id(`fold-${key}`).p(4).ml(-6).rounded(5).flex_none().text_color(t.dim).cursor_pointer()
      .role("button").accessibility_label(`${isFolded ? "Show" : "Hide"} the threads of ${name}`)
      .hover(s => s.bg(t.hover).text_color(t.foreground)).tooltip(isFolded ? "Show threads" : "Hide threads")
      .on_click((_event, cx) => { cx.stop_propagation(); this.toggle(key, cx); })
      .child(svg(`${MOD}/chevron-${isFolded ? "right" : "down"}.svg`).size(11));
    const icon = agent?.program?.icon;
    const about = agent ? `Go to ${name}` : "Threads that no Herdr agent recorded";
    return v_flex().flex_none().gap(1)
      .child(h_flex().id(`group-${key}`).h(28).px(8).gap(6).rounded(7).flex_none().items_center().cursor_pointer()
        .role("button").accessibility_label(about).hover(s => s.bg(t.hover)).tooltip(about)
        .on_click((_event, cx) => agent ? run("pane.focus", { pane: agent.pane }) : this.toggle(key, cx))
        .child(chevron)
        .when(Boolean(icon), el => el.child(agent.program.tint
          ? svg(icon).size(14).flex_none().text_color(t.foreground) : image(icon).size(14).flex_none()))
        .child(h_flex().flex_1().min_w(0).gap(5).items_center()
          .child(div().min_w(0).max_w(!detail ? 200 : this.isNarrow() ? 48 : 112).truncate().child(space))
          .when(Boolean(detail), el => el.child(div().flex_1().min_w(0).truncate().text_color(t.dim).child(`· ${detail}`))))
        .child(div().flex_none().text_size(11.5).text_color(t.dim).child(String(threads.length))))
      .children(shownThreads(group, isFolded).map(thread => this.row(t, thread)));
  }

  message(t, { title, text, reason }) {
    return v_flex().id("message").px(16).py(6).gap(4)
      .child(div().text_color(t.foreground).whitespace_normal().child(title))
      .when(Boolean(text), el => el.child(div().text_size(12).text_color(t.muted).whitespace_normal().child(text)))
      .when(Boolean(reason), el => el.child(div().text_size(11).text_color(t.dim).whitespace_normal().child(reason)));
  }

  heading(t, threads) {
    const urgent = threads.filter(needsYou).length;
    const { machine } = this.settings;
    return h_flex().h(34).mt(props()?.overlay ? 0 : 11).px(16).gap(7).flex_none().items_center().text_size(11.5).text_color(t.muted)
      .child(div().flex_none().child("T3 threads"))
      .when(threads.length > 0, el => el.child(div().flex_none().text_color(t.dim).child(String(threads.length))))
      .child(div().flex_1().min_w(0).truncate().text_color(t.dim).child(machine ? `on ${machine}` : ""))
      .when(urgent > 0, el => el.child(div().flex_none().text_color(t.blocked).child(`${urgent} ${urgent === 1 ? "needs" : "need"} you`)));
  }

  render() {
    const t = theme();
    const { document, problem } = this.isCurrent() ? this : { document: null, problem: null };
    const threads = document?.state === "ok" ? document.threads : [];
    const asked = this.settingsError ? null : this.setup.screen();
    const screen = asked === "problem" && document && !this.setup.page ? null : asked; // The list is there without install.py too.
    const message = screen ? null : messageOf({ document, problem, settingsError: this.settingsError, machine: this.settings.machine, rows: threads.length, hasFile: Boolean(this.setup.file) });
    const warning = message || screen ? null : this.warning();
    const folded = folds();
    const groups = message || screen ? [] : groupsOf(threads, agents(), this.settings.machine);
    return v_flex().id("t3-threads").size_full().text_size(13).text_color(t.foreground)
      .when(!props()?.overlay, el => el.bg(t.chrome)) // Herdr draws the background of an overlay.
      .on_size_change((size, cx) => {
        if (size.width === this.width) return;
        this.width = size.width;
        cx.notify();
      })
      .child(this.heading(t, message || screen ? [] : threads))
      .when(Boolean(warning), el => el.child(h_flex().mx(8).mb(4).px(8).py(5).gap(7).rounded(7).flex_none().items_start().bg(t.raised)
        .child(div().size(6).mt(6).rounded_full().flex_none().bg(t.working))
        .child(div().flex_1().min_w(0).text_size(11.5).text_color(t.muted).whitespace_normal().child(warning ?? ""))))
      .child(screen ? this.setup.render(t, screen) : message ? this.message(t, message).flex_1()
        : v_flex().id("list").flex_1().min_h(0).px(8).pb(8).gap(6).overflow_y_scrollbar()
          .when(Boolean(problem && warning), el => el.opacity(0.7))
          .children(groups.map(group => this.group(t, group, folded.has(group.key)))))
      .children([screen || this.settingsError ? null : this.setup.footer(t)].filter(Boolean));
  }
}
