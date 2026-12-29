# T3 threads for Herdr

Run this one time, on the Linux machine that has T3 Code:

```sh
git clone https://source.tanstack.com/house-of-giants/herdr-t3-threads.git ~/herdr-t3-threads
python3 ~/herdr-t3-threads/mods/t3-threads/sidebar.py setup
```

Your active T3 Code threads then show in the list of agents of the [Herdr](https://herdr.dev) desktop app. A thread sits below the Herdr agent that started it. You see which thread needs you without a look at T3 Code.

![Herdr's own sidebar, with T3 Code threads below two agents](preview.png)

It works with the layout that Herdr ships, and it needs no tab. It needs T3 Code, Python 3.9 or later, and systemd. A Mac has no systemd, so [start it yourself there](#without-systemd). There is also an [optional panel](#the-panel-optional) with more detail.

This project is not affiliated with T3 Code or Herdr.

## How it runs

`setup` makes a small service of your user, `herdr-t3-threads.service`. It starts now and after each login, and again if it ends. It waits for Herdr if Herdr is not there yet, and finds it again after a restart or an update. Nothing that you close in Herdr stops it.

If Herdr shows a remote machine and T3 Code is there, run the commands on that machine.

| Command | What it does |
| --- | --- |
| `sidebar.py setup` | Starts the program in the background. Use it again to change an [option](#options). |
| `sidebar.py status` | Says what the program does now, and its last problem. |
| `sidebar.py tab` | Shows the threads that have no agent, below this tab of Herdr. |
| `sidebar.py remove` | Stops the program and removes the service. |

To put threads below the agents that start them, [record the agent](#put-a-thread-below-its-agent).

### Threads without an agent

Herdr shows a row only below an agent that has a tab. A thread without a live agent in Herdr thus has no row. `status` says how many there are. To see them, open a new tab in Herdr and run:

```sh
python3 ~/herdr-t3-threads/mods/t3-threads/sidebar.py tab
```

The tab becomes the agent "T3 threads", and these threads show below it after a few seconds. You can close it at any time. Only its own rows go away. Leave the tab without a name of your own, because its title also tells you when something is wrong. After a restart of the computer, run the command again if you want the tab back.

### Without systemd

On a Mac, or on a Linux machine without systemd, nothing starts the program for you. Run this in a tab of Herdr, and leave the tab open:

```sh
python3 ~/herdr-t3-threads/mods/t3-threads/sidebar.py run
```

It takes the same options as `setup`. Nobody has tested it on a Mac.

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

If more than one status fits, the first one in the table wins. Herdr has fewer states than T3 Code, so click a row to see the exact status. The preview also has the full title, the project, the time since the last change, and a link that opens the thread in T3 Code. Hold Ctrl and click the link, or Cmd on a Mac.

The name of a row comes from the title of the thread, in small letters with hyphens, because Herdr permits no other form. The name stays the same while the thread is active.

The list has top-level threads. It hides archived, deleted, settled and snoozed threads, and threads that another T3 Code delegated to this one. A thread that is done, failed or stopped leaves the list after you open it in T3 Code.

To hide one row, open it and press Ctrl+C. It stays away until its thread changes, or until the program starts again.

If T3 Code stops, or if an update changes its data, all rows go away. `status` and the title of the tab say why. They also say when Herdr cannot show a thread.

### The icon of a row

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

## Options

`setup` has two options. A second `setup` replaces the first one, so give all the options that you want to keep.

- `--data DIRECTORY` is the T3 Code data directory. The default is `T3CODE_HOME`, or `~/.t3`.
- `--url ADDRESS` is the base address of T3 Code in your browser, for example `https://t3.example.com`. Then the link in a preview opens this address. Without it, the link opens the T3 Code desktop app on the computer that shows Herdr. If T3 Code runs without its desktop app, there is a second link to its local address, which works only on the same machine.

## Put a thread below its agent

T3 Code does not store which program started a thread. An agent must record it, with one command after it starts a thread. Threads without a record show only below the [optional tab](#threads-without-an-agent). Nothing guesses from a title, a folder or a time.

Tell your agent to use this in place of `t3 thread start`, for example in its `AGENTS.md`:

```sh
id="$(t3 thread start . "Fix the login page")"
python3 ~/herdr-t3-threads/mods/t3-threads/record.py "$id"
```

`record.py` takes the first of these that it finds in its environment:

1. `HERMES_SESSION_ID`, the session of a [Hermes Agent](https://github.com/NousResearch/hermes-agent).
2. `HC_TERMINAL_ID`, the Herdr terminal. Herdr sets it for each program in its terminals.

A record with a session follows the agent when you resume it in another tab. A record with a terminal is good while that terminal exists. It follows the terminal and not the agent: if you end the agent and start another one in the same terminal, the threads of the first agent show below the second one. If the agent is closed, or if one session is open in two tabs, its threads show only below the optional tab. The same happens to a terminal record when the terminal closes, and to the earlier threads of a Hermes agent after `/new`.

You can also name the source yourself:

```sh
python3 ~/herdr-t3-threads/mods/t3-threads/record.py THREAD_ID --terminal t7
python3 ~/herdr-t3-threads/mods/t3-threads/record.py THREAD_ID --agent hermes --session SESSION_ID
```

The record is a small JSON file on the machine that has T3 Code. Any program can write one. The name is the thread id with URL encoding, and the content has one of two forms:

```sh
~/.local/state/herdr-t3-threads/THREAD_ID.json

{"terminal": "t7", "created": 1764547200000}
{"agent": "hermes", "session": "SESSION_ID"}
```

`created` is the start of the terminal, `created_ms` in the output of `hc get t7 --json`. It is necessary because an address can come back, and two Herdr sessions can have the same address.

The agent must run on the machine that has T3 Code.

Sessions work for Hermes Agent only. Other agents can use the terminal. To add sessions for another agent, write a file with the same function as `hermes.py`, and add it to `AGENTS` in `threads.py`. The panel also needs the file in `SOURCES` in `main.js`, and the agent in `WITH_SESSIONS` in `model.js`.

## The panel (optional)

The panel is a Herdr mod. It shows the full titles and the exact status of all threads in one list, and a click opens a thread directly.

![The panel as a dialog](panel.png)

Install it on the computer that shows Herdr. If T3 Code is on another machine, first get the files on this computer too, with the `git clone` command from the top of this page. Then copy the folder:

```sh
mkdir -p ~/.config/herdr-app/mods
cp -R ~/herdr-t3-threads/mods/t3-threads ~/.config/herdr-app/mods/
```

The command palette then has two entries. **T3 threads** opens the panel as a dialog, and **T3 threads in a pane** puts it beside your terminal. It does not change your layout. To dock it in a personal layout, add `{"id": "t3", "type": "block", "content": {"mod": "t3-threads"}, "size": {"px": 280}}` to the `children` of the first row in the file of that layout.

With T3 Code on the same computer and in its default directory, there is nothing to set. If not, create `~/.config/herdr-app/mods/t3-threads/settings.json`. Each setting is optional:

```json
{
  "machine": "build-box",
  "data": "~/.t3",
  "url": "https://t3.example.com"
}
```

`machine` is the name of the machine that has T3 Code, from `hc machine ls`. `data` and `url` are the same as the options above. The panel reads the file as soon as you save it.

## What it runs and reads

`sidebar.py` reads T3 Code every 5 seconds. It has no tab and no window. Each row is a small terminal of Herdr with two `cat` programs that wait for text and do nothing else. The program lists terminals and starts its own rows. It has no function that ends, renames, labels or types into a terminal. When it ends in any way, also by `kill -9`, its rows end too. An agent gets no notes about the rows below it.

With 50 threads, all of it together used about 35 MB of memory. The rows use GNU `cat`. Ubuntu 26.04 has it under the name `gnucat`, and its own `cat` needs ten times the memory. The programs and herdr-core used less than 1% of one processor core.

`record.py` asks `hc` for the start of a terminal, and writes one file.

The panel starts `python3` every 5 seconds, and only while the window is visible. Each open panel reads for itself. With `machine` set, Herdr runs the program there. The source goes there in the arguments, so no file stays on that machine. The arguments also have the numbers and addresses of your terminals there, and for Hermes the command line.

Both read these files and write to none of them:

- `userdata/statev2.sqlite` in the T3 Code data directory, in read-only mode. This gives thread titles, project names, statuses and times. Messages and login data are not read. While T3 Code is stopped, SQLite can create its two helper files, `-shm` and `-wal`, beside the database. T3 Code makes the same files when it runs.
- `environment-id`, `server-runtime.json` and `desktop-host-scope` in the same directory. A link needs the first two, and the third one tells if you use the desktop app. The process number in the second file tells if T3 Code runs. After a crash another program can have this number, so the program also looks at the start time of that process. If the time does not show that it is T3 Code, it must have the database open.
- The records in `~/.local/state/herdr-t3-threads`.
- For Hermes only, `~/.hermes/terminal-sessions` and the links between sessions in `~/.hermes/state.db`. If you set `HERMES_HOME` for Hermes, set it also when you run `setup`, which keeps it. Hermes starts a new session id when it compresses a long conversation, and these links connect the two.

`sidebar.py` keeps two locks, its status and its pipes in one folder beside the records. If something removes this folder, the program ends, and the service starts it again. `setup` writes one file, `~/.config/systemd/user/herdr-t3-threads.service`, and turns it on with `systemctl --user`. If you run `setup` in a tab of Herdr, that file also has the address of Herdr's socket. Nothing here sends telemetry or has controls that change a thread or an agent. The only network use is a click on a link, and the connection that Herdr has to your machines.

## Limits

- In an agent, `hc wait --children` also counts the threads below that agent. `all` waits until none of them works, and `any` ends when one of them stops. To wait for one helper, use its name: `hc wait NAME`.
- If you give a row its own pane with **keep**, the pane is yours, but the row still follows its thread. It ends when the thread leaves the list or moves to another agent, and when T3 Code or this program stops. When herdr-core stops, Herdr puts a shell in that pane.
- If you press Ctrl+C in the optional tab, an older herdr-core, such as 0.1.14, keeps the tab in the list of agents until you close it.
- One user has one service, for one Herdr session and one T3 Code. If herdr-core has its own socket path or session name, run `setup` in a tab of that Herdr.
- Tested with Herdr 0.1.21, herdr-core 0.1.14 and 0.1.23, and T3 Code 0.1.15 and 0.1.17, on Linux. It does not work on Windows.
- T3 Code's database is not a public interface. The program checks the tables on each read. If an update changes them, it says that the version is not supported.

## Update and uninstall

To update:

```sh
git -C ~/herdr-t3-threads pull
systemctl --user restart herdr-t3-threads
```

If you use the panel, copy its folder again. Your settings stay.

The first version ran in a tab. To change to the service, run `git pull`, then `setup` with your options, then close the old tab. The service waits until the old program ends, so there are never two.

To uninstall:

1. Run `python3 ~/herdr-t3-threads/mods/t3-threads/sidebar.py remove`.
2. Close the tab "T3 threads" and each pane that shows the panel.
3. If you added the panel to a layout, remove its block from the file of that layout.
4. Delete `~/herdr-t3-threads`, `~/.local/state/herdr-t3-threads`, `~/.config/herdr-app/mods/t3-threads` and `~/.config/herdr-app/data/t3-threads`.

## Tests

```sh
sh test/run.sh
```

The tests need Python 3.9 or later and Node.js 20 or later. They install nothing.

## License

[Apache-2.0](LICENSE)
