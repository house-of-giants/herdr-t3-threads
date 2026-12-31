# T3 threads

T3 threads shows your T3 Code threads in Herdr's sidebar, each one below the agent that started it. A mark on each row tells you which thread is working and which one needs you, so you do not have to open T3 Code to check.

![T3 threads](preview.png)

## What you see

**In the sidebar**, drawn by Herdr's shipped `sheet-side`:

- **Rows below the agents.** A row has a name from the title, for example `fix-the-total-in-the-cart`, and a mark.

| Status | State of the row | Herdr shows |
| --- | --- | --- |
| Needs you | `blocked` | Needs you |
| Working | `working` | the ring |
| Failed | `error` | Needs you |
| Waiting, Done, Stopped, Unknown | `idle` | an empty dot |

- **An agent "T3 threads"**, only while the optional tab is open. The threads that have no agent in Herdr are below it. Its title changes to the problem when there is one, for example "T3 Code is not running".
- **A preview** after a click on a row (`terminal.peek`): the full title in bold, the exact status, how long, the project, and an underlined link to the thread in T3 Code.

**In the panel**, a mod:

The panel opens as a dialog of 420 by 520, or in a pane with the `chrome` color. Text is 13px. Top to bottom:

- **Heading.** 34px high, 16px from the sides. "T3 threads" in 11.5px `muted`, then the number of threads in `dim`. With T3 Code on another machine, "on <machine>" follows in `dim`. At the right, "1 needs you" in `blocked`, only when a thread needs the person.
- **Warning**, only when there is one. A `raised` box with 7px corners, a 6px dot in `working` and 11.5px `muted` text.
- **Groups**, 6px apart, 8px from the sides, in a list that scrolls. A group row is 28px high: an 11px chevron in `dim` with a 19px click area, the 14px icon of the agent, the space in `foreground`, "· tab" in `dim`, and the number of threads at the right. The T3 group has no icon.
- **Threads**, 26px high, 27px from the left. A 14px slot for the mark, the title on one line, and the status in 11px `dim` at the right. The marks are below the icon of the agent, and the titles are below its name.

The marks:

| Status | Mark | Color |
| --- | --- | --- |
| Needs you | 7px dot, and an 18px chip with the words in place of the status | `blocked`, chip background `blocked` + `26` |
| Working | 12px ring that turns once in 900ms | `working` |
| Waiting | 10px circle, half full | `working` |
| Failed | 10px cross | `ansi1` |
| Done | 7px dot | `done` |
| Stopped | 8px square with round corners | `dim` |
| Unknown | "?" | `unknown` |

The title of a thread that needs the person is `foreground` with medium weight. All other titles are `muted`. Below 210px at a zoom of 1, the status words go away, the chip shows "!", and the space gets at most 48px so that the tab name still shows.

When there is no list, the panel has a 13px title and a 12px `muted` text: no active threads, T3 Code version not supported, cannot read T3 Code, or an error in the settings.

- **The line below the list**, 32px high with a `border` above it: a 7px dot, the state of the sidebar rows in 11.5px `muted`, and a chevron. The dot is `done` when the rows are on, `working` or a ring when something is on its way, `blocked` after a problem, and `unknown` when the rows are off.

**The set-up** takes the place of the list. It has 16px at the sides and 12px between its parts. A title is 14px, a text is 12 or 12.5px in `muted`, and a reason from a program is 11px in `dim`. A button is 30px high with 8px corners. The main button has `solid` and `solid_foreground`, and all others have `raised` and a border in `input`. The screens:

- **The offer.** What the rows are, what the button installs and on which machine, **Turn on** and **Not now**. Below that are the options: a switch for the session logs, the machine, the directory of T3 Code and the web address. Each option is one line with its value, and **Change** at the right. If something ended an earlier step, for example a power cut, a line offers to delete its files. T3 Code not found, no service manager and **Which T3 Code?** have the same line.
- **Where is T3 Code?** One card for each machine, with what the panel found there and a chevron, or "In use" at the machine of now. It shows only if more than one machine can be right, or none.
- **Which T3 Code?** One card for each directory, and a field for another one.
- **The state.** A `raised` box with what the program does now, the last problem, the same options, **Remove…** and the version. On a Mac that restarted, the text says that only a login at the screen starts the program, and **Start it again** starts it now. For a program from another folder, it has **Use the copy of this mod**. After an update that failed, it has **Update the program**. The button that confirms a remove has its text in `blocked`.
- **A problem.** T3 Code not found, Python 3 not found, Python is too old, no systemd or launchd, or cannot reach the machine. Each one says what to do, and has a button to look again and a way to choose another machine.

## How it behaves

In the sidebar:

- The program is a service of systemd, or of launchd on a Mac. It starts after each login, on a Mac only after a login at the screen, and needs no tab. If herdr-core is not there, it waits.
- A thread of Pi, Claude Code, Codex or Hermes Agent finds its agent without a command. The program reads the session logs of the agents that run now. With `--no-detect`, it reads no log.
- The program reads T3 Code every 5 seconds. It sends a row only a change.
- A done, stopped or unknown thread has a row for 24 hours after the end of its last run, and only the 5 newest of them below each agent have one. The threads below the optional tab are one group. The status says how many older ones are only in the panel. All other threads always have a row, because a failure that nobody saw must not go away.
- The order below an agent: needs you and failed, working, waiting, and then the finished ones with the newest first. Threads with the same place keep the order of their rows.
- Herdr shows the rows in the order of their starts. Thus a row moves only when it ends and starts again. The first rows that have the right order stay, and only the rows after them start again, one after the other. Each is away for some milliseconds and keeps its name.
- The rows below an agent move only if the status of a thread changed or a new thread came, and if two reads one after the other want the same move. The next move below that agent comes one minute later or after that. Thus threads that change often do not make the list jump.
- A row that the person has open or keeps in a pane does not move. The others can move below it. It moves after the person closed it.
- The optional tab shows what the program does now, without the last problem. Closing it removes only the rows below it.
- When its agent closes, a thread moves below the optional tab, or has no row if there is no tab. It moves back when the agent resumes in another tab.
- Ctrl+C in a preview closes the row. The row stays away until the status or the time of its thread changes, or until the thread has a new question.
- If a row ends before herdr-core has its first state, that is a failed start and not a closed row. The program tries again at the next read.
- If a thread has no row for 12 seconds, for example because herdr-core refuses it, the status says so.
- A new program starts no row before herdr-core has none of an earlier program. After 2 seconds, the status says that it waits.
- If one read fails, the rows stay for 12 seconds, but a row goes away if its agent has another program now. If T3 Code stops or has a different schema, the rows go away at once.
- A stop of T3 Code shows as `done`, which Herdr clears when the person looks at the tab. A schema that the program does not know shows as `error`.
- When the program ends in any way, all rows end.

In the panel:

- Each open panel reads T3 Code when it starts and then every 5 seconds, only while the window is visible. It draws again only after a change.
- A click on a thread opens it in T3 Code. A click on a group goes to the agent's pane. A click on the T3 group folds it. The chevron folds each group, and folds stay after a restart.
- A folded group still shows its threads that need the person. A group has the same order as the rows in the sidebar. Threads with the same place have the newest run first.
- Hover gives a row the `hover` color and a tooltip with the full title, the project and the status.
- If a read fails, the last list stays. After 12 seconds, the list gets 70% opacity, and a warning above it gives the reason and the age. At each tick, a thread goes to the T3 group if its agent has another program now, also while the panel waits longer for Python.
- If the T3 Code server is not running, a warning says that statuses can be out of date.

In the set-up:

- Nothing installs before a click, and `herdr-app check` starts no program.
- The panel asks each machine that Herdr has. If exactly one has T3 Code, it takes that one. If a machine does not answer, it asks again the next time. It never chooses between two machines or two directories.
- A click on **Turn on** puts the files in a new folder on the machine with T3 Code, changes one link to it, and starts the service. A second click, or a click in another window, waits and then finds nothing to do.
- If a step fails, the file of the service and the link go back to what they were, and the earlier program continues. A new program that ends before its first read, or has no complete read in 20 seconds, is such a failure too. An error or a wait for Herdr is not a read. Only the first program on a machine can stay without a read, because there is nothing to go back to. The panel shows the first error.
- When the panel opens and the installed program is older than the mod, it replaces the files and starts the program again, one time. A newer program stays.
- A service from another folder shows its options. It changes only after a click. Then only the path of the program in the file of the service changes.
- **Remove…** asks one time. Then the service, its file and the files of the program are gone. The records of the threads stay, and so do all files that the panel did not make, for example a clone in the same folder.
- The choices stay after a restart of Herdr. A `settings.json` comes before them. A directory and a web address belong to one machine, and the panel never uses them for another one.
- If a second panel or `settings.json` changes the machine or the directory, the earlier answer and open questions go away. A click on a button of the earlier choice does nothing.

In both:

- The first status that fits wins: needs you, working, waiting, failed, done, stopped. A request in a subagent thread counts for the top-level thread.
- A done, failed or stopped thread goes away after the person opened it in T3 Code.

## Built from

One folder, `mods/t3-threads`. It is a valid mod by itself.

- `sidebar.py` is the program for the sidebar, and its commands. It uses two calls of herdr-core, `terminal.list` and `terminal.run`. The socket is in `HC_TERMINAL_SOCKET`, or else in `$XDG_RUNTIME_DIR/herdr-core/<session>.sock`. macOS sets no `XDG_RUNTIME_DIR`, and the socket is then `~/.local/state/herdr-core/<session>/<session>.sock`.
- `service.py` writes the file of the service, starts the service, and removes both. It has the rules, which are the same on each system.
- `systemd.py` and `launchd.py` have the same functions. Each has only what its system does in its own way.
- `install.py` does the steps of the panel on the machine with T3 Code: look, install, update, change, remove and clear. It answers with one JSON line.
- `program.json` has the version of the program and the SHA-256 of each file. `test/program_json.py` writes it.
- `threads.py` has the rule that puts a thread below an agent. The sidebar and the panel both use it.
- `reader.py` reads the T3 Code database in read-only mode and has the rule for the status.
- `pi.py`, `claude.py`, `codex.py` and `hermes.py` find the session of each terminal with that agent, and give the new commands in its log. `logs.py` has their shared parts, and `shell.py` finds `t3 thread start` in a command.
- `finder.py` looks for the thread that a command started, and keeps the result. Only the program for the sidebar uses it.
- `record.py` is the command that all other agents run after `t3 thread start`.
- `main.js` draws the panel. It uses `agents`, `terminals`, `spaces`, `theme`, `window`, `settings`, `props`, `exec`, `readTextFile`, `appHome`, `notify`, `checking` and the command `pane.focus`.
- `setup.js` draws the set-up, and calls `install.py`. It also uses `machines`, `shared`, `setShared`, and `Input` of gpui-base. `setup_model.js` has its rules, without any Herdr call. `run.js` runs Python on a machine.
- `model.js` has the settings, the groups, the links and the texts of the panel, without any Herdr call.
- `mod.json` has `"place": "none"`, so the panel never changes a layout. It has two command palette entries, `mod.open` for a dialog and `pane.split` for a pane.
- Seven SVG icons: three chevrons, a ring, a half circle, a cross and a square.

A row is `terminal.run` with the agent as `parent`, `no_notify`, `rm` and the label `t3-threads=<thread id>`. Its program is `cat` on a named pipe (`gnucat` where it exists, because the `cat` of Ubuntu 26.04 needs ten times the memory). Only `sidebar.py` has the other end of the pipe, so the system ends the rows when that program ends.

The program and the tab each have a lock (`flock`) in one folder, with the address of the tab in the second one. The program reads that lock to find the tab. The name of the folder comes from the socket of herdr-core, so two programs for one socket always share the lock. The locks go away with their programs, also after `kill -9`. The status is a small JSON file in the same folder. It names the process that wrote it, so the set-up can tell a status of the earlier process from one of the new process. It also names the last program that had a complete read, because a failed update must go back to that one.

The panel runs `exec("sh", ["-c", find, "sh", "-I", "-c", loader, input], { on: machine })`. The script `find` starts `python3`. On a Mac, it looks for a real one first. The input has the source of the Python files that it needs, so it also runs on another machine without a copy. It goes in parts, because Linux takes at most 128 KiB in one argument. Only terminals of Hermes give their command line.

For the set-up, the input also has `install.py` and all files that it installs, about 130 KB. They go to `~/.local/share/herdr-t3-threads/<version>-<random>/`. The link `current` in the same folder names the one in use, and the file of the service has the path of that link. A lock (`flock`) lets only one set-up run at a time.

Each of these folders has a file `.installed` with the name of the folder in it. It is the first file that comes and the last one that goes. Only a folder with this file, or an empty one with such a name, is a folder of the panel. A link is one of the panel only if its folder has this file. During a step, `current.old` names the earlier version, and `<service file>.saved-by-t3-threads` is the copy of the file of the service.

The agent of a thread comes from a record file, `~/.local/state/herdr-t3-threads/<thread id>.json`, with a terminal or with an agent session. If there is no record, it comes from a file with the same form in the folder `found`, which `finder.py` writes. A terminal matches only if it has the start time that is in the record. A session matches only if exactly one terminal has it. If the terminal is a helper, its `parent` leads to the agent that Herdr lists.

`finder.py` takes a session as the agent of a thread only if one call in the log of that session has three things: the command runs `t3 thread start`, the output of the same call has the thread id, and T3 Code created the thread between the start and the end of the call. If more threads fit than the call has starts, none counts. Two such sessions give no agent, and the file then has the name `none`, so that a later start does not choose one of them. The panel reads only the files, and no command in a log.

## Watch out

- Herdr shows a child terminal only below an agent that has a tab. The program that starts the child does not need one.
- When herdr-core restarts, the rows stay, but the connection ends. Connect again at the next read.
- An answer that never comes also makes rows old. Give each call a limit, and end the rows at the exact time and not at the next read.
- In a unit file of systemd, `%` and `$` have a meaning. Write `%%` and `$$`.
- A row shows its name, and never the title of its terminal. A name has 1 to 32 characters of `a-z 0-9 - _ .`, belongs to one live terminal, and cannot look like an address, for example `t3`.
- herdr-core cannot give a terminal another parent. To move a row, end it and start a new one. The old one keeps its name until herdr-core removed it, which can take more than half a second. Wait for that, or the row gets another name.
- herdr-core lists its terminals by their number, and a new terminal gets the next number. The app keeps that order, and its sidebar does not sort the rows below an agent. No call and no label changes it.
- herdr-core does not say if somebody has a terminal open. Focus reports show most of it: `CSI I` after an open and `CSI O` after a close. But a dialog above a preview also gives `CSI O`. Thus print a question about images (the `a=q` of the kitty graphics protocol). Only a window that shows the terminal answers it, also a window on another machine. `hc attach` in a terminal without images does not answer, but it changes the size of the terminal. A row with a pane has the label `herdr.tab`.
- Ctrl+S stops the output of a terminal, and a program that prints then waits. Turn it off (`-ixon`) in each row, in the tab, and in the program itself if a person runs it in a terminal.
- A pipe can take a part of a text. Keep the rest and send it later, or the end of a long preview never arrives.
- After `kill -9`, the old rows need up to a second to end. A new program waits for them, or a thread has two rows. Give each program its own folder for its pipes.
- `terminal.list` can have terminals of other machines, for example `box/t7`. They are not here.
- A terminal address is not unique. Two Herdr sessions can each have a `t7`. Compare the start time too.
- herdr-core gives the reason `killed` when the person closes a row and also when the agent of the row ends. Look at the agent to know which one it was.
- Herdr drops a link (OSC 8) that a terminal printed before the person opened it. Turn on focus reports (`CSI ? 1004 h`), and print the page again when `CSI I` comes.
- Herdr finds `https://` addresses in plain text, but not `t3code://`. That one needs OSC 8.
- Herdr shows `done` only after `working`. Report both, one after the other.
- `hc wait --children` counts the rows. With `all`, it ends if the only row that works ends and starts again. A report with an `id` does not count, but the sidebar does not show it.
- A program that starts in the background can get an ignored Ctrl+C. Set its handler yourself.
- Herdr ends each process that a command from `exec` leaves on a machine. A program that must stay needs systemd or launchd as its parent.
- Herdr loads a mod again after each file that somebody copies. For a moment, the files can be of two versions. Compare the hashes before you install them.
- A save of any file in the folder of the mod loads the panel again. Keep choices in `setShared`, and not in a file there.
- A link cannot change its target in one step. Make a new link beside it, and then rename it over the old one.
- A name does not show who made a file. Put a mark in each folder that you make, and delete only folders with that mark. People make copies with `.old` at the end, so use a longer end for your own.
- A step can end at any moment. Write the mark first and delete it last. Delete a link before its folder.
- systemd keeps the unit file that it read. After you put an old file back, run `daemon-reload` again.
- launchd has two domains for a person. `gui/<uid>` is there only while the person is logged in at the screen, and `user/<uid>` also over SSH. A property list is for `gui` only, unless `LimitLoadToSessionType` also has `Background`.
- launchd loads `~/Library/LaunchAgents` only at a login at the screen, and only in `gui`. A job in `user` stays until the restart. A login at the screen then gives a second job. Let the new one end the first one.
- `launchctl bootout` can give its answer before the program ended. A `bootstrap` at that time fails with the error 5. Wait until `launchctl print` gives the code 113.
- launchd takes a property list of a program that does not exist, and gives no error. Look at the last exit code.
- launchd has no log for the errors of a job. Give it `StandardErrorPath`, and keep that file small.
- A program that launchd starts has the `PATH` `/usr/bin:/bin:/usr/sbin:/sbin`. Give the full path of Python. The path that Homebrew gives has a version in it and goes away with an update, so use the link in its `bin`.
- A way back must not need space on the disk. Write the copy of the old file before the change, and only rename it after an error.
- T3 Code has no file that names its data directory. A program that runs has its database open, and `/proc/<pid>/fd` shows that on Linux. macOS has no `/proc`. Use `lsof`, `ps` and `pgrep` there.
- The SQLite of macOS cannot open a database in WAL mode for reading only when nobody has it open. Without a `-wal` file, use `immutable=1`.
- Titles are text from other programs. Remove control sequences before a title goes to a terminal.
- `on_size_change` gives pixels of the window. Divide them by `settings().zoom`.
- `cx.open_url` accepts only http and https. A `t3code://threads/<environment>/<thread>` link needs `open` or `xdg-open`.
- Thread ids can have `:` in them. Encode them in links and in file names.
- The T3 Code tables can have gigabytes of payload. Use `indexed by`, so that a missing index is an error and not a slow scan. The expression in the query must be the same as the one in the index.
- T3 Code keeps a cancelled run for a queued message that never started. It is not the newest run.
- Only the desktop app writes `desktop-host-scope`. T3 Code 0.1.17 does not write `desktop-last-started-version`, but an update can leave an old one.
- T3 Code deletes `server-runtime.json` when it stops. A missing file means that it is not running. After a crash the file stays, and another program can get its `pid`. Compare `startedAt` with the start of the process, or look if it has the database open. A process that ended can still be in the list of processes, with the state `Z`.
- The address of a terminal can be `t3`. The key of the T3 group must be a different text.
- A Hermes process can have its `--resume` option inside the source of `python3 -c`. Read the argument list there, and do not search the text, because a prompt can have the same words. The option also keeps its first value after `/new`, so the file in `~/.hermes/terminal-sessions` comes first.
- On macOS without the developer tools, `/usr/bin/python3` opens an install window. Look for another `python3`, and ask `xcode-select -p` where the tools are. Never start that file to find out. After a failure, the panel waits 60 seconds.
- The words `t3 thread start` in a log are not a start. They can be in a prompt, a commit message, a comment or a here-document. Read the command as a shell does.
- An agent that lists threads has their ids in its output too. Compare the time of each thread with the time of the call, and count the starts. Do not try to know what each other command prints: a shell has too many ways. One case stays: a start that fails, in a call that also prints the id of a thread that somebody else created in that same time.
- `t3 thread start --wait` also prints the reply of the thread, which can have ids of other threads. Only the first id that T3 Code writes counts, and none if the output goes to a pipe, a file or a variable.
- A fork or a branch of a session has a copy of the older calls. Claude Code marks a copy with the id of the first session. In Pi and Hermes, a copy is older than its new session. In Codex, each line has the id of its session.
- A wrapper with the name `t3` does not see each start. Agents also use the full path of T3 Code's own file in `~/.t3/runtime`.
- Codex can have one server for all its tabs. Then `HC_TERMINAL_ID` in a command is the terminal that started the server, and not the tab of the session.
- herdr-core 0.1.23 keeps the command that resumes the session of an agent (OSC 7577) in `terminals.json`. Its public calls do not give it, and 0.1.14 does not have it.
- A log can have hundreds of MB. Keep the position, and give each read a limit of time and each line a limit of length. The last line can be incomplete. A new log can have the name of an old one.
- An agent can end while a slow read runs, and another one can take its terminal. Ask for the terminals again after the read, or the answer puts a row below the wrong agent.
- Terminal addresses change when an agent resumes in another tab. Only a session follows the agent.
- Windows does not work. macOS is tested on one Intel Mac over SSH, and not with Apple silicon or with the Herdr app there.

## Done when

- `sh test/run.sh` passes, and `herdr-app check` passes for the panel.
- In the shipped layout, without a mod and without a tab, each active top-level thread that has an agent shows one time below it, but not the older finished ones. With the optional tab, all other threads show below that, with the same limits.
- After a finished thread starts again, it is above the finished ones in less than 15 seconds, or about 70 seconds after the last move below that agent. A preview that is open stays open.
- After a close of the tab, a restart or a crash of herdr-core, and a start before herdr-core, the rows below the agents are there without an action of the person.
- Pi, Claude Code, Codex and Hermes Agent each start a thread without `record.py`, and it shows below that agent. An agent that only lists the thread does not get it.
- With `--no-detect`, only threads with a record have an agent, and the folder `found` is gone.
- A thread with a session moves with its agent after a resume in another tab.
- An open question in a subagent thread shows "Needs you" on the top-level thread.
- A click on the link in a preview opens the thread with the same id in T3 Code, also the second time.
- After Ctrl+S in the tab or in a preview, all rows still change.
- After a remove or `kill -9`, no row is left. A second start says that the first one runs.
- In a clean Herdr with T3 Code on this computer, and also with T3 Code on a connected machine, one click shows the rows, and nobody types a command.
- After two clicks, or a click in two windows, there is one service, one program and no thread with two rows.
- A service from a clone moves into the mod with its options and its environment, and the clone does not change.
- After **Remove…**, no job, no file of the service and no file of the program is left, and the records are there.
- With a wrong directory or a changed table, there are no rows, and the panel says what is wrong.
- With T3 Code and the agents on a remote machine, the rows show below the remote agents.
- The panel opens from the command palette as a dialog and in a pane, and never changes the layout.
