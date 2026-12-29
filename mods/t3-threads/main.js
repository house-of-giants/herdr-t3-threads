import { View, div, svg, image } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { agents, appHome, checking, exec, notify, props, readTextFile, run, spaces, terminals, theme, window } from "herdr";
import { AGENTS, STATUS, groupsOf, labelOf, linkOf, messageOf, problemOf, programsOf, settingsOf, shownThreads, warningOf } from "./model.js";

const MOD = "mods/t3-threads";
const POLL = 5000;
const POLL_WITHOUT_PYTHON = 60000;
const NARROW = 210; // Below this width, a row has no status word.

const file = name => readTextFile(`${appHome()}/${MOD}/${name}`);

/** Run one of the Python programs of this mod on the machine that has T3 Code. `-c` sends the
 *  source, so there is no copy of the program on that machine. `-I` keeps its folders out of it. */
async function python(name, input, machine) {
  const result = await exec("python3", ["-I", "-c", await file(name), JSON.stringify(input)], { on: machine, timeout: 20000 });
  if (result.code !== 0) throw result;
  return JSON.parse(result.stdout);
}

function folds() {
  try { return new Set(JSON.parse(localStorage.getItem("folded") ?? "[]")); } catch { return new Set(); }
}

export default class T3Threads extends View {
  init(_props, cx) {
    this.settings = settingsOf(null).settings;
    this.settingsError = null;
    this.document = null; // The last complete answer of reader.py.
    this.readAt = 0;
    this.problem = null; // Why the last read failed.
    this.sessions = {};
    this.width = 280;
    this.reads = false;
    if (checking()) return;
    cx.timer.every(POLL, cx => {
      // Without Python, macOS can open an install dialog for each start of python3. Thus wait longer.
      const waits = this.problem?.kind === "python" && Date.now() - this.startedAt < POLL_WITHOUT_PYTHON;
      if (window()?.visible && !waits) this.read(cx);
    });
    this.read(cx);
  }

  read(cx) {
    if (this.reads) return;
    this.reads = true;
    this.startedAt = Date.now();
    cx.spawn(async cx => {
      const before = this.state();
      try { await this.readAll(); } finally { this.reads = false; }
      // Each redraw of a mod draws the full window. Thus draw only a change.
      if (this.state() !== before || this.warning()) cx.notify();
    });
  }

  state() {
    return JSON.stringify([this.document, this.problem, this.sessions, this.settingsError]);
  }

  async readAll() {
    const { settings, error } = settingsOf(await file("settings.json"));
    this.settingsError = error;
    if (error) return;
    this.settings = settings;
    const [document] = await Promise.all([
      python("reader.py", { data: settings.data }, settings.machine).then(
        document => ({ document }), error => ({ problem: problemOf(error?.code === undefined ? { error: String(error?.message ?? error) } : error, settings.machine) })),
      ...AGENTS.map(agent => this.readSessions(agent)),
    ]);
    this.problem = document.problem ?? null;
    if (document.document) {
      this.document = document.document;
      this.readAt = Date.now();
    }
  }

  async readSessions(agent) {
    const programs = programsOf(agent, terminals(), this.settings.machine);
    if (!Object.keys(programs).length) {
      this.sessions[agent] = {};
      return;
    }
    // After a failure the last sessions stay. Thus a thread does not move between groups.
    try { this.sessions[agent] = await python(`agents/${agent}.py`, programs, this.settings.machine); } catch {}
  }

  warning() {
    return warningOf({ document: this.document, problem: this.problem, age: Date.now() - this.readAt });
  }

  toggle(key, cx) {
    const folded = folds();
    if (!folded.delete(key)) folded.add(key);
    // A terminal address does not come back. Thus forget the folds of terminals that ended.
    const live = new Set(["t3", ...terminals().map(terminal => terminal.address)]);
    localStorage.setItem("folded", JSON.stringify([...folded].filter(each => live.has(each))));
    cx.notify();
  }

  open(thread, cx) {
    const link = linkOf(thread, this.document, this.settings);
    if (link.startsWith("http")) {
      cx.open_url(link);
      return;
    }
    // Herdr opens only web addresses. The system knows the link of the T3 Code app.
    const failed = reason => notify({ title: "Cannot open the T3 Code app", body: `${reason}. To use a browser, set "url" in the settings.json of this mod.`, level: "error" });
    cx.spawn(async () => {
      try {
        const result = await exec(window()?.platform === "macos" ? "open" : "xdg-open", [link]);
        if (result.code !== 0) failed("This computer has no app for t3code:// links");
      } catch (error) { failed(String(error?.message ?? error)); }
    });
  }

  mark(t, status) {
    const slot = h_flex().w(14).h(14).flex_none().items_center().justify_center();
    const icon = (name, size, color) => slot.child(svg(`${MOD}/${name}.svg`).size(size).text_color(color));
    if (status === "working") return slot.child(svg(`${MOD}/spinner.svg`).size(12).text_color(t.working).spin(900));
    if (status === "failed") return icon("cross", 10, t.ansi1);
    if (status === "stopped") return icon("stop", 8, t.dim);
    if (status === "in_review") return slot.child(div().size(8).rounded_full().border(1.5).border_color(t.working));
    if (status === "unknown") return slot.text_size(11).text_color(t.unknown).child("?");
    return slot.child(div().size(7).rounded_full().bg(status === "done" ? t.done : t.blocked));
  }

  row(t, thread) {
    const needsYou = thread.status === "needs_you";
    const label = STATUS[thread.status];
    const about = [thread.title, thread.project, label].filter(Boolean).join(" · ");
    return h_flex().id(`thread-${thread.id}`).h(26).pl(22).pr(8).gap(7).rounded(7).flex_none().items_center()
      .role("button").accessibility_label(`${about}. Open in T3 Code`)
      .hover(s => s.bg(t.hover)).cursor_pointer().tooltip(about)
      .on_click((_event, cx) => this.open(thread, cx))
      .child(this.mark(t, thread.status))
      .child(div().flex_1().min_w(0).truncate().text_color(needsYou ? t.foreground : t.muted).child(thread.title))
      .when(needsYou, el => el.child(h_flex().h(18).px(6).flex_none().items_center().rounded(5).bg(t.blocked + "26")
        .text_color(t.blocked).text_size(10.5).font_semibold().child(this.width < NARROW ? "!" : label)))
      .when(!needsYou && this.width >= NARROW, el => el.child(div().flex_none().text_size(10.5).text_color(t.dim).child(label)));
  }

  group(t, group, isFolded) {
    const { agent, key, threads } = group;
    const { space, detail } = agent ? labelOf(agent, spaces()) : { space: "T3", detail: "" };
    const name = [space, detail].filter(Boolean).join(" · ");
    const chevron = div().id(`fold-${key}`).p(2).ml(-2).rounded(4).flex_none().text_color(t.dim).cursor_pointer()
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
          .child(div().min_w(0).max_w(detail ? 112 : 200).truncate().child(space))
          .when(Boolean(detail) && this.width >= NARROW, el => el.child(div().flex_1().min_w(0).truncate().text_color(t.dim).child(`· ${detail}`))))
        .child(div().flex_none().text_size(11.5).text_color(t.dim).child(String(threads.length))))
      .children(shownThreads(group, isFolded).map(thread => this.row(t, thread)));
  }

  message(t, { title, text, reason }) {
    return v_flex().id("message").px(16).py(6).gap(4)
      .child(div().text_color(t.foreground).whitespace_normal().child(title))
      .when(Boolean(text), el => el.child(div().text_size(12).text_color(t.muted).whitespace_normal().child(text)))
      .when(Boolean(reason), el => el.child(div().text_size(11).text_color(t.dim).whitespace_normal().child(reason)));
  }

  render() {
    const t = theme();
    const threads = this.document?.state === "ok" ? this.document.threads : [];
    const message = messageOf({ document: this.document, problem: this.problem, settingsError: this.settingsError, machine: this.settings.machine, rows: threads.length });
    const warning = message ? null : this.warning();
    const folded = folds();
    const groups = message ? [] : groupsOf(threads, { agents: agents(), terminals: terminals(), sessions: this.sessions, machine: this.settings.machine });
    return v_flex().id("t3-threads").size_full().text_size(13).text_color(t.foreground)
      .when(!props()?.overlay, el => el.bg(t.chrome)) // Herdr draws the background of an overlay.
      .on_size_change((size, cx) => {
        if (size.width === this.width) return;
        this.width = size.width;
        cx.notify();
      })
      .child(h_flex().h(34).mt(props()?.overlay ? 0 : 11).px(16).gap(7).flex_none().items_center().text_size(11.5).text_color(t.muted)
        .child("T3 threads").when(!message, el => el.child(div().text_color(t.dim).child(String(threads.length)))))
      .when(Boolean(warning), el => el.child(div().mx(8).mb(4).px(8).py(5).rounded(7).flex_none().bg(t.raised)
        .text_size(11.5).text_color(t.muted).whitespace_normal().child(warning ?? "")))
      .child(message ? this.message(t, message)
        : v_flex().id("list").flex_1().min_h(0).px(8).pb(8).gap(6).overflow_y_scrollbar()
          .when(Boolean(this.problem && warning), el => el.opacity(0.55))
          .children(groups.map(group => this.group(t, group, folded.has(group.key)))));
  }
}
