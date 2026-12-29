# T3 threads

A narrow panel at the right side of the Herdr window lists the active threads of T3 Code. Each Herdr agent that started threads has a group with its icon, its space and its tab, and its threads sit below it. All other threads sit in a last group named T3. Each row has a status mark, the title and the status in words, so the person sees which thread needs them without a look at T3 Code.

![T3 threads](preview.png)

## What you see

The panel is 280px wide and has the `chrome` color, so it looks like Herdr's own sidebar. Text is 13px. Top to bottom:

- **Heading.** 34px high, 11px below the top edge, 16px from the sides. "T3 threads" in 11.5px `muted`, then the number of threads in `dim`. With T3 Code on another machine, "on <machine>" follows in `dim`. At the right, "1 needs you" in `blocked`, only when a thread needs the person.
- **Warning**, only when there is one. A `raised` box with 7px corners, a 6px dot in `working` and 11.5px `muted` text.
- **Groups**, 6px apart, 8px from the sides, in a list that scrolls. A group row is 28px high: an 11px chevron in `dim` with a 19px click area, the 14px icon of the agent, the space in `foreground`, "· tab" in `dim`, and the number of threads at the right. The T3 group has no icon.
- **Threads**, 26px high, 27px from the left. A 14px slot for the mark, the title on one line, and the status in 11px `dim` at the right. The marks are below the icon of the agent, and the titles are below its name.

The marks:

| Status | Mark | Color |
| --- | --- | --- |
| Needs you | 7px dot, and an 18px chip with the words in place of the status | `blocked`, chip background `blocked` + `26` |
| Working | 12px ring that turns once in 900ms | `working` |
| In review | 10px circle, half full | `working` |
| Failed | 10px cross | `ansi1` |
| Done | 7px dot | `done` |
| Stopped | 8px square with round corners | `dim` |
| Unknown | "?" | `unknown` |

The title of a thread that needs the person is `foreground` with medium weight. All other titles are `muted`. Below 210px at a zoom of 1, the status words go away, the chip shows "!", and the space gets at most 48px so that the tab name still shows.

When there is no list, the panel has a 13px title and a 12px `muted` text: T3 Code not found, no active threads, T3 Code version not supported, cannot reach the machine, Python 3 not found, cannot read T3 Code, or an error in the settings.

## How it behaves

- Each open panel reads T3 Code when it starts and then every 5 seconds, only while the window is visible. It draws again only after a change.
- A click on a thread opens it in T3 Code. A click on a group goes to the agent's pane. A click on the T3 group folds it. The chevron folds each group, and folds stay after a restart.
- A folded group still shows its threads that need the person. These threads are also first in their group. Then the thread with the newest run comes first.
- Hover gives a row the `hover` color and a tooltip with the full title, the project and the status.
- The first status that fits wins: needs you, working, in review, failed, done, stopped. A request in a subagent thread counts for the top-level thread.
- A done, failed or stopped thread goes away after the person opened it in T3 Code.
- If a read fails, the last list stays. After 12 seconds, the list gets 70% opacity, and a warning above it gives the reason and the age.
- If the T3 Code server is not running, a warning says that statuses can be out of date.
- The status of the Herdr agent itself does not show here. Herdr's own agents list has it.

## Built from

One mod, `t3-threads`, that docks with `"place": "right"`. It has no props. `mod.json` also has two command palette entries, `mod.open` for a dialog and `pane.split` for a pane.

- `main.js` draws the panel and runs the programs. It uses `agents`, `terminals`, `spaces`, `theme`, `window`, `settings`, `exec`, `readTextFile`, `appHome`, `notify`, `checking` and the command `pane.focus`.
- `model.js` has the settings, the matching, the links and the texts, without any Herdr call.
- `reader.py` reads the T3 Code database in read-only mode and prints one JSON line.
- `agents/hermes.py` finds the Hermes session of each terminal.
- `record.py` is the command that an agent runs after `t3 thread start`.
- Six SVG icons: two chevrons, a ring, a half circle, a cross and a square.

`exec("python3", ["-I", "-c", source, input], { on: machine })` runs the two reading programs. Thus they also run on another machine without a copy.

A group comes from a record file, `~/.local/state/herdr-t3-threads/<thread id>.json`, with a terminal or with an agent session. A terminal matches only if it is older than the record. A session matches only if exactly one terminal has it. If the terminal is a helper, its `parent` leads to the agent that Herdr lists.

## Watch out

- Herdr does not dock a new mod in a layout that it ships. The person duplicates the layout first, or uses the command palette.
- `on_size_change` gives pixels of the window. Divide them by `settings().zoom`.
- `cx.open_url` accepts only http and https. A `t3code://threads/<environment>/<thread>` link needs `open` or `xdg-open`.
- Thread ids can have `:` in them. Encode them in links and in file names.
- The T3 Code tables can have gigabytes of payload. Use `indexed by`, so that a missing index is an error and not a slow scan. The expression in the query must be the same as the one in the index.
- T3 Code keeps a cancelled run for a queued message that never started. It is not the newest run.
- Only the desktop app writes `desktop-host-scope`. T3 Code 0.1.17 does not write `desktop-last-started-version`, but an update can leave an old one.
- T3 Code deletes `server-runtime.json` when it stops. A missing file means that it is not running.
- The address of a terminal can be `t3`. The key of the T3 group must be a different text.
- A Hermes process can have its `--resume` option inside the source of `python3 -c`. Read the argument list there, and do not search the text, because a prompt can have the same words. The option also keeps its first value after `/new`, so the file in `~/.hermes/terminal-sessions` comes first.
- On macOS without the developer tools, each start of `python3` can open an install dialog. After this failure, the panel waits 60 seconds.
- Terminal addresses change when an agent resumes in another tab. Only a session record follows the agent.
- Windows does not work. macOS is not tested.

## Done when

- `herdr-app check` passes, and `sh test/run.sh` passes.
- Each active top-level thread shows one time, under its agent or in T3.
- A thread with a session record moves with its agent after a resume in another tab.
- An open question in a subagent thread shows "Needs you" on the top-level thread, also in a folded group.
- A click opens the thread with the same id in T3 Code.
- With a wrong `data`, a wrong `machine` or a changed table, the panel says what is wrong and never shows an empty list.
- With `machine` set, the panel shows the threads of that machine and leaves no program file there.
- After you delete the folder and restart, Herdr shows its own layout.
