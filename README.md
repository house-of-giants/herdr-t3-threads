# T3 threads for Herdr

Your active [T3 Code](https://github.com/pingdotgg/t3code) threads show in the list of agents of the [Herdr](https://herdr.dev) desktop app. Each thread is a row below the agent that started it, so you see which thread needs you without a look at T3 Code. A panel lists all threads with their full titles, and a click opens one in T3 Code.

![Herdr's own sidebar, with three T3 Code threads below the agent that started them](preview.png)

## Install

Give this line to an agent on the computer that shows Herdr:

```text
Read ~/.config/herdr-app/AGENTS.md, then add this mod: https://github.com/house-of-giants/herdr-t3-threads
```

Then open the command palette of Herdr, choose **T3 threads**, and click **Turn on**.

![The panel, before the click](panel.png)

The panel finds T3 Code on this computer or on a machine that Herdr is connected to. If it finds more than one, it asks. The button installs a small background program on the machine that has T3 Code. The rows show after a few seconds. Nothing installs before you click.

The machine with T3 Code needs Python 3.9 or later, and is a [Mac](#on-a-mac) or a Linux machine with systemd. On another Linux machine, you must [start the rows yourself](#without-systemd-or-launchd).

This project is not affiliated with T3 Code or Herdr.

### Install by hand

Without an agent, copy the folder of the mod yourself:

```sh
git clone https://github.com/house-of-giants/herdr-t3-threads.git
mkdir -p ~/.config/herdr-app/mods
cp -R herdr-t3-threads/mods/t3-threads ~/.config/herdr-app/mods/
```

Herdr loads the mod at once. You can delete the clone after that.

## The panel

The command palette has two entries. **T3 threads** opens the panel as a dialog, and **T3 threads in a pane** puts it beside your terminal. It does not change your layout. To dock it in a personal layout, add `{"id": "t3", "type": "block", "content": {"mod": "t3-threads"}, "size": {"px": 280}}` to the `children` of the first row in the file of that layout.

The panel has all active threads, also the ones without an agent in Herdr. Those are in the group "T3". A click on a thread opens it in T3 Code.

The line at the bottom says if the sidebar rows are on. Click it to see what the program does now and its last problem, and to change these:

- **Read the session logs of agents.** This is how a thread of Pi, Claude Code, Codex or Hermes Agent finds [its agent](#put-a-thread-below-its-agent). The logs have your conversations. The program [reads them on that machine only](#what-it-runs-and-reads). If you turn this off, only a thread that its agent [recorded](#all-other-agents) has a row.
- **Machine.** The machine that has T3 Code.
- **T3 Code data.** The directory where T3 Code keeps its data. The panel finds the default one, and each one that T3 Code uses at that moment.
- **Threads open in.** Without an address, a click opens the T3 Code desktop app on this computer. If T3 Code runs on this computer without that app, a click opens your browser at the local address of T3 Code, and the panel says so. To always open your browser, change it to the address that T3 Code has there, for example `https://t3.example.com`.

## On a Mac

The panel is the same, and launchd takes the place of systemd. The program starts:

- when you click **Turn on**,
- at each login at the screen of the Mac,
- about 5 seconds after it ended, for example after a crash.

It does not start at a login over SSH. This matters for a Mac that you use only over SSH. **Turn on** works there, and the program then runs until the Mac restarts. After the restart, the panel says **The program does not run**. Click **Start it again**, or log in at the screen. If the Mac logs you in by itself when it starts, the program starts too. When you log out at the screen, the program ends, and the next login there starts it again.

Python comes with the Command Line Tools of Apple or with Homebrew. If the Mac has neither, the panel says so. It never starts `/usr/bin/python3`, because that one opens the install window of Apple when the tools are not there.

macOS can tell you that a new item runs in the background. If you switch that item off in the system settings, a login does not start the program.

**What was tested:** one Mac with an Intel processor and macOS 15.7, over SSH and with nobody at its screen. Herdr ran on a Linux computer that was connected to it. It had herdr-core 0.1.23, the Python 3.9 of Apple, and test data in the form of T3 Code. The server of T3 Code 0.1.18 also ran there for a short time, and the program found its data.

**What was not tested:** a Mac with Apple silicon, the Herdr app on a Mac, a restart of the Mac, a login at the screen and what macOS shows there, a Python of Homebrew, and real sessions of the four agents.

## Update and remove

To update, give your agent the install line again, or copy the folder again. The next time the panel opens, it updates the background program too. Your options stay. If the new program does not start, the earlier one runs again, and the panel says why. An older mod never replaces a newer program.

An update waits up to 20 seconds for the first read of the new program, and the rows are away during that time. A change of your options does the same, and so does **Use the copy of this mod**. If there is no complete read by then, for example because Herdr or T3 Code gives no answer, the earlier program and options come back. The panel says why, and you can try again. Thus you cannot change an option while Herdr or T3 Code gives no answer, also not the switch for the session logs. **Remove** needs no answer from them.

If you ran the program from a clone before, open the panel, click the line at the bottom, and click **Use the copy of this mod**. It keeps your options and does not change the clone. You can delete the clone after that, if no other command uses it.

To remove the rows, click the line at the bottom of the panel and then **Remove**. This stops the background program and deletes it, with its service. It deletes only what the panel installed. If a power cut leaves files without a service, the panel shows **Delete them**. The small records that say which agent started which thread stay in `~/.local/state/herdr-t3-threads` on that machine. You can delete that folder.

To remove the panel too, delete `~/.config/herdr-app/mods/t3-threads` and `~/.config/herdr-app/data/t3-threads` after that. If you added the panel to a layout, first remove its block from the file of that layout.

## What it shows

| Status | In the sidebar | Meaning |
| --- | --- | --- |
| Needs you | Needs you | The thread, or a subagent below it, waits for an answer, an approval or a secret. |
| Working | Working | The newest run is active. |
| Waiting | Idle | The newest run is complete, but a subagent is still open or the thread watches a pull request. |
| Failed | Needs you | The newest run failed. |
| Done | Idle | The newest run is complete. |
| Stopped | Idle | The newest run was interrupted, cancelled or rolled back. |
| Unknown | Idle | The thread has no run, or T3 Code has a status that this program does not know. |

If more than one status fits, the first one in the table wins. Herdr has fewer states than T3 Code, so click a row to see the exact status. The preview that opens also has the full title, the project, the time since the last change, and a link that opens the thread in T3 Code. Hold Ctrl and click the link, or Cmd on a Mac.

The name of a row comes from the title of the thread, in small letters with hyphens, because Herdr permits no other form. The name stays the same while the thread is active.

The list has top-level threads. It hides archived, deleted, settled and snoozed threads, and threads that another T3 Code delegated to this one. A thread that is done, failed or stopped leaves the list after you open it in T3 Code.

The sidebar is shorter than the panel. A thread that is done, stopped or unknown has a row for 24 hours after the end of its last run, and only the 5 newest of them below each agent have one. The panel still shows the older ones, and the line at its bottom tells you how many there are when you click it. A thread that needs you, works, waits or failed always has a row. If an old thread starts again, its row comes back.

Below each agent, the threads that need you or failed come first. Then come the ones that work, then the ones that wait, and then the finished ones, with the newest first. The panel has the same groups in the same order. In the sidebar, a row moves only when the status of a thread changes or a new thread comes, and not directly: the change must last for two reads, which takes 5 to 10 seconds, and the rows below one agent move at most one time per minute. A row that you have open or gave its own pane stays where it is and moves after you close it.

To hide one row, open it and press Ctrl+C. It stays away until its thread changes, or until the program starts again.

Herdr shows a row only below an agent that has a tab. A thread without a live agent in Herdr has no row, but it is in the panel.

If T3 Code stops, or if an update changes its data, all rows go away, and the panel says why.

## Put a thread below its agent

T3 Code does not store which program started a thread. This program has two ways to know it. Nothing guesses from a title, a folder or a time alone.

### Pi, Claude Code, Codex and Hermes Agent

Ask the agent for a T3 Code thread, and the thread shows below it. The program finds the agent in the agent's own session log. It takes an agent only if one command in the log has all of these:

1. The command runs `t3 thread start`.
2. The output of the same command has the id of the thread, and the command itself does not.
3. T3 Code created the thread while this command ran.

An agent that only lists a thread, reads it or sends a message to it is thus not its agent. If two sessions fit, the thread has no agent. The thread belongs to the session of the agent, so it follows the agent when you resume the session in another tab. It leaves the tab when you start another agent or a new session there.

There is one limit: if a start fails, and the same command also prints the id of a thread that somebody else created in those same seconds, that thread shows below this agent. A [record](#all-other-agents) corrects it.

These threads have no certain proof, and so no agent:

- **Codex with its shared background server.** A Codex that you installed by itself can use one server for all its tabs, and nothing tells which tab has which session. Start it with `codex --no-daemon`. Herdr does that when it starts Codex. With the server, do not use `record.py` without options either, because the server gives each command the terminal of the tab that started the server.
- **A command in the background**, for example `run_in_background` of Claude Code, or a command that Claude Code moves to the background because it needs too long. The output is then not the result of the command.
- **A command with the ids of more new threads than it has starts**, for example `t3 thread start …; t3 thread list` at the moment when another agent also starts a thread. Older threads in the list are fine.
- **`--wait` with an output that goes to a pipe, a file or a variable**, for example `t3 thread start --wait … | tail -n 1` or `r=$(t3 thread start --wait --json …)`. The output of the call can then be only the reply of the thread, and a reply can name other threads. A pipe, a `>` or a `$( )` in a later command of the same call has the same effect, and so has a `case` with `|` or a list such as `a=(1 2)`. A `>` counts there also if it only compares, for example `[[ $a > $b ]]`, but `2>` and `>&2` do not count. `--wait` alone is fine. One rare form is not seen, an output that goes to a file by way of the errors, for example `2>r.json 1>&2`: if the reply then names a thread that somebody else created in that same time, that thread can show below this agent.
- **A start that is not in the command as such**, for example in a script file, a shell function, an alias or `eval`. For a script, the log has only its name. Some rare options before the start have the same effect, for example `xargs -d` or `bash -e -c`.
- **A thread that an agent starts with the MCP tools of T3 Code**, and not with the command `t3`.
- **Pi with an older herdr-core.** Since herdr-core 0.1.23, Herdr knows the session of Pi. With 0.1.14, the program can see it only while Pi runs a command, and only on Linux. After a start, a thread of Pi has no agent until Pi runs a command that needs a quarter of a second. After `/new`, the threads of the earlier session stay below Pi until then. `t3 thread start` needs longer than that. The panel does not know the session of Pi there. On a Mac, these threads have no agent, so update herdr-core there.
- **Hermes Agent after `/branch` with an older herdr-core.** The threads of the earlier session stay below the agent until the next start, `/new` or `/resume`, and the new ones have no agent until then.

If a session is open in two tabs, its threads have no agent until you close one of them. After `/new` or `/clear`, the threads of the earlier session have no agent until you resume that session.

### All other agents

An agent can record itself, with one command after it starts a thread. A record always wins over the detection. Tell your agent to use this in place of `t3 thread start`, for example in its `AGENTS.md`:

```sh
id="$(t3 thread start . "Fix the login page")"
python3 ~/.local/share/herdr-t3-threads/current/record.py "$id"
```

The button in the panel puts `record.py` there, and an update keeps its path. It takes the first of these that it finds in its environment:

1. `HERMES_SESSION_ID`, the session of a [Hermes Agent](https://github.com/NousResearch/hermes-agent).
2. `HC_TERMINAL_ID`, the Herdr terminal. Herdr sets it for each program in its terminals.

A record with a session follows the agent when you resume it in another tab. A record with a terminal is good while that terminal exists. It follows the terminal and not the agent: if you end the agent and start another one in the same terminal, the threads of the first agent show below the second one. When the terminal closes, its threads show only in the panel. The four agents above need no record, and without one their threads follow the session.

You can also name the source yourself:

```sh
python3 ~/.local/share/herdr-t3-threads/current/record.py THREAD_ID --terminal t7
python3 ~/.local/share/herdr-t3-threads/current/record.py THREAD_ID --agent hermes --session SESSION_ID
```

The record is a small JSON file on the machine that has T3 Code. Any program can write one. The name is the thread id with URL encoding, and the content has one of two forms:

```sh
~/.local/state/herdr-t3-threads/THREAD_ID.json

{"terminal": "t7", "created": 1764547200000}
{"agent": "hermes", "session": "SESSION_ID"}
```

`created` is the start of the terminal, `created_ms` in the output of `hc get t7 --json`. It is necessary because an address can come back, and two Herdr sessions can have the same address.

The agent must run on the machine that has T3 Code.

A session works for `pi`, `claude-code`, `codex` and `hermes`. All other agents can use the terminal.

### Add an agent

Write one small file like `pi.py`, with two functions, and add one line to `AGENTS` in `threads.py`:

- `sessions(terminals)` gives the session of each terminal with this agent. Leave a terminal out if its session is not certain.
- `calls(session, memory, until)` gives the new commands of a session that can start a thread, each with its start, its end and its output.

`logs.py` has the parts that most logs need, and `shell.py` finds the start in a command. For the panel, add the name of the file to `SOURCES` in `main.js`. If `sessions` needs the arguments of the program, add the agent to `WITH_SESSIONS` in `model.js` too.

## The icon of a row

Herdr takes the icon of a row from its table of programs. The rows report the app `t3`, which is not in that table, so Herdr shows its general icon for agents. You can set another icon, on the computer that shows Herdr:

1. Put an image file of your choice, SVG or PNG, in `~/.config/herdr-app/my-icons/`.
2. Add an entry `t3` to `programs` in `~/.config/herdr-app/programs.json`:

```json
{
  "programs": {
    "t3": {
      "name": "T3 Code",
      "icon": "my-icons/threads.svg",
      "tint": true,
      "tile": "#334155",
      "color": "#ffffff"
    }
  }
}
```

If you have a `programs.json` already, do not replace it. Add only the `t3` entry to its `programs`, and keep all the rest.

`icon` is a path in `~/.config/herdr-app`. With `"tint": true`, Herdr uses only the shape of the image and gives it one color. Use `false` for an image that has its own colors. `tile` and `color` are for layouts that draw the icon on a colored tile. Herdr reads the file when you save it. Rows that are already there can keep the old icon until one of them changes its status, or until you start the Herdr app again.

This project does not ship the T3 logo, because it belongs to T3 Tools, Inc., and the license of T3 Code's source code does not cover it. See the [trademark policy of T3 Code](https://github.com/pingdotgg/t3code/blob/main/TRADEMARK.md). You choose the image file.

## What it runs and reads

**Turn on** puts the files of the program in `~/.local/share/herdr-t3-threads` on the machine that has T3 Code, and makes a service of your user. On Linux, this is `~/.config/systemd/user/herdr-t3-threads.service`, and systemd starts it now, after each login, and again if it ends. On a Mac, this is `~/Library/LaunchAgents/herdr-t3-threads.plist`, and launchd starts it [at these times](#on-a-mac). It never uses `sudo`. The service waits for Herdr if Herdr is not there yet, and finds it again after a restart or an update. Nothing that you close in Herdr stops it.

In that folder, each version has a folder of its own with a file `.installed`, and the link `current` names the version in use. The panel deletes only folders that have this file with the name of their folder in it, and empty folders with a name such as `1.3.0-k3x9w2ab`. If a file of yours has the name `current`, `current.new` or `current.old` there, the panel installs nothing and gives you the path. During a step, two files can be beside the file of the service, with `.saved-by-t3-threads` or `.new-by-t3-threads` at the end. Do not use these names for a copy of your own. On a Mac, the errors of the program go to `~/.local/state/herdr-t3-threads/service.log`, and **Remove** deletes that file.

If the file of the service is there already and somebody else made it, the panel does not change it. On a Mac, [the commands](#the-command-line) do not change it either, and nothing here stops a job with the name `herdr-t3-threads` that comes from another file.

`sidebar.py` is that program. It reads T3 Code every 5 seconds. It has no tab and no window. Each row is a small terminal of Herdr with two `cat` programs that wait for text and do nothing else. The program lists terminals and starts its own rows. It has no function that ends, renames, labels or types into a terminal. When it ends in any way, also by `kill -9`, its rows end too. An agent gets no notes about the rows below it.

With 50 threads, all of it together used about 45 MB of memory, and the program 20 MB of that. The rows use GNU `cat`. Ubuntu 26.04 has it under the name `gnucat`, and its own `cat` needs ten times the memory. A Mac has only its own `cat`, and the rows use that one. The programs and herdr-core used less than 1% of one processor core.

The detection reads only the logs of agents that run now. It reads each log one time and then only what is new, with a limit of about half a second of work every 5 seconds. It does not read a line of more than 4 MB. With 50 threads and 800 MB of old logs of four agents, it used about one second of processor time after the start. After that, a read needed about 2 milliseconds.

`record.py` asks `hc` for the start of a terminal, and writes one file.

The panel starts `python3` (on a Mac, a small `sh` script looks for it first) on the machine that has T3 Code every 5 seconds, and only while the window is visible. Each open panel reads for itself. Before it knows the machine, it asks each machine that Herdr is connected to. The source goes there in the arguments, so a look leaves no file on a machine. To find T3 Code, it looks in `T3CODE_HOME`, in `~/.t3`, and in the names of the files that your programs have open now. On a Mac, `lsof` gives these names, and `ps` and `pgrep` tell about your programs. It remembers your choice in the shared state of Herdr. The arguments also have the numbers and addresses of your terminals there, and for Hermes the command line. The panel reads no command and no output in a session log. It uses what `sidebar.py` found.

Both read these files and write to none of them:

- `userdata/statev2.sqlite` in the T3 Code data directory, in read-only mode. This gives thread titles, project names, statuses and times. The program does not read messages or login data of T3 Code. While T3 Code is stopped, SQLite can create its two helper files, `-shm` and `-wal`, beside the database. T3 Code makes the same files when it runs. The same is true for `state.db` of Hermes.
- `environment-id`, `server-runtime.json` and `desktop-host-scope` in the same directory. A link needs the first two, and the third one tells if you use the desktop app. The process number in the second file tells if T3 Code runs. After a crash another program can have this number, so the program also looks at the start time of that process. If the time does not show that it is T3 Code, it must have the database open.
- The records in `~/.local/state/herdr-t3-threads`.
- To know which session a terminal has: `herdr-core/*/terminals.json` in `~/.local/state`, the state of herdr-core. For Claude Code, `~/.claude/sessions`. For Codex, the names of its open files. For Pi with an older herdr-core, `PI_SESSION_ID` in the environment of the commands that Pi runs. For Hermes, `~/.hermes/terminal-sessions` and the links between sessions in `~/.hermes/state.db`.

`sidebar.py` also reads the session logs of the four agents, but only of sessions that are open in Herdr now:

| Agent | Log |
| --- | --- |
| Pi | `~/.pi/agent/sessions` |
| Claude Code | `~/.claude/projects`, with the logs of its subagents |
| Codex | the log that Codex has open, by default in `~/.codex/sessions` |
| Hermes Agent | `~/.hermes/state.db` |

**These logs have your conversations.** The program reads them on this machine, looks for commands with `thread start` and their output, and forgets the rest. It writes nothing to them and sends nothing. It keeps only the thread id, the name of the agent and the session id, in one small file for each active thread in `~/.local/state/herdr-t3-threads/found`. It never prints a part of a log, also not in an error. A log with a form that it does not know gives no agent, and nothing else changes. To stop this, turn this off in [the panel](#the-panel).

If you set `CLAUDE_CONFIG_DIR`, `PI_CODING_AGENT_DIR`, `HERMES_HOME` or `XDG_STATE_HOME` for these programs, the service must have it too. **Turn on** takes them from the environment of Herdr on that machine, and `setup` takes them from your shell. An update keeps them.

`sidebar.py` keeps two locks, its status and its pipes in one folder beside the records. If something removes this folder, the program ends, and the service starts it again. Nothing here sends telemetry or has controls that change a thread or an agent. The only network use is a click on a link, and the connection that Herdr has to your machines.

## Limits

- In an agent, `hc wait --children` also counts the threads below that agent. `all` waits until none of them works, and `any` ends when one of them stops. A row that moves starts again. `any` does not notice that. `all` can end too early, but only if the row that moves is the only child that works at that moment. To wait for one helper, use its name: `hc wait NAME`.
- If Herdr refuses the new start of a row that moves, that row is away until a later start works, also if its thread works. The program tries again every few seconds, and if the row stays away, its status says that a thread has no row.
- If you give a row its own pane with **keep**, the pane is yours, but the row still follows its thread. It ends when the thread leaves the sidebar or moves to another agent, and when T3 Code or this program stops. When herdr-core stops, Herdr puts a shell in that pane.
- One user has one service on a machine, for one Herdr session and one T3 Code.
- The service is a program of your user. If a machine ends your programs when you log out, the rows come back at the next login there.
- Tested with Herdr 0.1.21, herdr-core 0.1.14 and 0.1.23, and T3 Code 0.1.15 and 0.1.17, on Linux. [On a Mac](#on-a-mac), less is tested. The detection is tested with Pi 1.12.0, Claude Code 2.1.354, Codex 0.180.0 and Hermes Agent 1.1.2, and with T3 Code 0.1.17, on Linux. It does not work on Windows.
- T3 Code's database is not a public interface. The program checks the tables on each read. If an update changes them, it says that the version is not supported.
- The session logs of agents are not public interfaces either. After an update of an agent, its new threads can have no agent.

## The command line

You need none of this if you use the panel. The files that **Turn on** installs are also commands, on the machine that has T3 Code:

```sh
python3 ~/.local/share/herdr-t3-threads/current/sidebar.py status
```

| Command | What it does |
| --- | --- |
| `sidebar.py status` | Says what the program does now, and its last problem. |
| `sidebar.py setup` | Makes the service, or makes it again with other options. |
| `sidebar.py run` | Runs the program in this terminal, without a service. |
| `sidebar.py tab` | Shows the threads that have no agent below this tab of Herdr. |
| `sidebar.py remove` | Stops the program, and removes the service and the installed files. |

Without the panel, get the files with `git clone` on the machine that has T3 Code, and use `herdr-t3-threads/mods/t3-threads/sidebar.py`. The service then runs from the clone. To update it, use `git pull` and then start it again: `systemctl --user restart herdr-t3-threads` on Linux, or `launchctl kickstart -k user/$(id -u)/herdr-t3-threads` on a Mac. After a restart of a Mac that you use only over SSH, launchd does not have the service yet, and that command cannot start it. Then use `launchctl bootstrap user/$(id -u) ~/Library/LaunchAgents/herdr-t3-threads.plist`. If you are logged in at the screen of the Mac, use `gui` in place of `user` in both commands.

### Options

`setup` and `run` have three options. A second `setup` replaces the first one, so give all the options that you want to keep.

- `--data DIRECTORY` is the T3 Code data directory. The default is `T3CODE_HOME`, or `~/.t3`.
- `--url ADDRESS` is the base address of T3 Code in your browser. Then the link in a preview opens this address. Without it, the link opens the T3 Code desktop app on the computer that shows Herdr. If T3 Code runs without its desktop app, there is a second link to its local address, which works only on the same machine.
- `--no-detect` reads no session log of an agent, and removes what the program found before.

If herdr-core has its own socket path or session name, run `setup` in a tab of that Herdr. The service file then also has the address of Herdr's socket.

### Without systemd or launchd

On a Linux machine without systemd, nothing starts the program for you. Run this in a tab of Herdr on the machine that has T3 Code, and leave the tab open:

```sh
python3 ~/.config/herdr-app/mods/t3-threads/sidebar.py run
```

If the mod is on another computer, get the files with `git clone` first. To update, end the program with Ctrl+C, get the new files, and start it again.

### Threads without an agent, in the sidebar

The panel shows these threads. To have them in the sidebar too, open a new tab in Herdr on the machine that has T3 Code and run `sidebar.py tab` there. The tab becomes the agent "T3 threads", and these threads show below it after a few seconds. You can close it at any time. Only its own rows go away. Leave the tab without a name of your own, because its title also tells you when something is wrong. After a restart of the computer, run the command again if you want the tab back.

If you press Ctrl+C in this tab, an older herdr-core, such as 0.1.14, keeps the tab in the list of agents until you close it.

### A settings file for the panel

The panel keeps your choices itself. If you want them in a file, for example to copy them to another computer, create `~/.config/herdr-app/mods/t3-threads/settings.json`. Each setting is optional, and the file comes before the choices in the panel:

```json
{
  "machine": "build-box",
  "data": "~/.t3",
  "url": "https://t3.example.com"
}
```

`machine` is the name of the machine that has T3 Code, from `hc machine ls`. Without it, the panel uses this computer. The panel reads the file as soon as you save it. A new copy of the mod does not change it.

## Tests

```sh
sh test/run.sh
```

The tests need Python 3.9 or later and Node.js 20 or later. They install nothing. A false `systemctl` and a false `launchctl` take the place of systemd and launchd, so all tests run on Linux and on a Mac.

`program.json` has the version of the program and the hash of each file. The panel compares the version to know if it must update, and the hashes so that it never installs files of two versions. After a change of a `.py` file in the mod, run `python3 test/program_json.py VERSION` with a higher version.

## License

[Apache-2.0](LICENSE)
