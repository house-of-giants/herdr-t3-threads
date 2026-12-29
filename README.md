# T3 threads for Herdr

Your active T3 Code threads, in the list of agents of the [Herdr](https://herdr.dev) desktop app. A thread sits below the Herdr agent that started it. All other threads sit below one agent named "T3 threads". You see which thread needs you without a look at T3 Code.

![Herdr's own sidebar, with T3 Code threads below two agents and below T3 threads](preview.png)

It works with the layout that Herdr ships. There is no mod to install and nothing to set. It needs T3 Code and Python 3.9 or later, on Linux or macOS. There is also an [optional panel](#the-panel-optional) with more detail.

This project is not affiliated with T3 Code or Herdr.

## Start

Do this on the machine that has T3 Code. If that is a remote machine that Herdr shows, use a tab on that machine.

1. Get the files:

   ```sh
   git clone https://source.tanstack.com/house-of-giants/herdr-t3-threads.git ~/herdr-t3-threads
   ```

2. Open a new tab in Herdr and run:

   ```sh
   python3 ~/herdr-t3-threads/mods/t3-threads/sidebar.py
   ```

The tab becomes the agent "T3 threads", and the threads show below it. Leave the tab without a name of your own, because its title also tells you when something is wrong. To stop, close the tab or press Ctrl+C. All rows then go away. If Herdr still has rows of an earlier start, the title is "Waiting for old rows" until they are gone.

After a restart of the computer, Herdr opens the tab again with a shell in it. Run the same command there. A restart of Herdr itself changes nothing.

To put threads below the agents that start them, [record the agent](#put-a-thread-below-its-agent).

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

To hide one row, open it and press Ctrl+C. It stays away until its thread changes, or until you start the program again.

If T3 Code stops, or if an update changes its data, all rows go away and the title of the tab says why. The title also says when Herdr cannot show a thread.

## Options

- `--data DIRECTORY` is the T3 Code data directory. The default is `T3CODE_HOME`, or `~/.t3`.
- `--url ADDRESS` is the base address of T3 Code in your browser, for example `https://t3.example.com`. Then the link in a preview opens this address. Without it, the link opens the T3 Code desktop app on the computer that shows Herdr. If T3 Code runs without its desktop app, there is a second link to its local address, which works only on the same machine.

## Put a thread below its agent

T3 Code does not store which program started a thread. An agent must record it, with one command after it starts a thread. Threads without a record stay below "T3 threads". Nothing guesses from a title, a folder or a time.

Tell your agent to use this in place of `t3 thread start`, for example in its `AGENTS.md`:

```sh
id="$(t3 thread start . "Fix the login page")"
python3 ~/herdr-t3-threads/mods/t3-threads/record.py "$id"
```

`record.py` takes the first of these that it finds in its environment:

1. `HERMES_SESSION_ID`, the session of a [Hermes Agent](https://github.com/NousResearch/hermes-agent).
2. `HC_TERMINAL_ID`, the Herdr terminal. Herdr sets it for each program in its terminals.

A record with a session follows the agent when you resume it in another tab. A record with a terminal is good while that terminal exists. It follows the terminal and not the agent: if you end the agent and start another one in the same terminal, the threads of the first agent show below the second one. If the agent is closed, or if one session is open in two tabs, its threads go below "T3 threads". The same happens to a terminal record when the terminal closes, and to the earlier threads of a Hermes agent after `/new`.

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

Install it on the computer that shows Herdr. If T3 Code is on another machine, first get the files on this computer too, with the `git clone` command from [Start](#start). Then copy the folder:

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

`sidebar.py` reads T3 Code every 5 seconds. Each row is a small terminal of Herdr with two `cat` programs that wait for text and do nothing else. The program lists terminals and starts its own rows. It has no function that ends, renames, labels or types into a terminal. When it ends in any way, also by `kill -9`, its rows end too. An agent gets no notes about the rows below it.

With 50 threads, all of it together used about 35 MB of memory with GNU `cat`, and about 160 MB on Ubuntu 26.04, where `cat` is a larger program. The programs and herdr-core used less than 1% of one processor core.

`record.py` asks `hc` for the start of a terminal, and writes one file.

The panel starts `python3` every 5 seconds, and only while the window is visible. Each open panel reads for itself. With `machine` set, Herdr runs the program there. The source goes there in the arguments, so no file stays on that machine. The arguments also have the numbers and addresses of your terminals there, and for Hermes the command line.

Both read these files and write to none of them:

- `userdata/statev2.sqlite` in the T3 Code data directory, in read-only mode. This gives thread titles, project names, statuses and times. Messages and login data are not read. While T3 Code is stopped, SQLite can create its two helper files, `-shm` and `-wal`, beside the database. T3 Code makes the same files when it runs.
- `environment-id`, `server-runtime.json` and `desktop-host-scope` in the same directory. A link needs the first two, and the third one tells if you use the desktop app. The process number in the second file tells if T3 Code runs. After a crash another program can have this number, so the program also looks at the start time of that process. If the time does not show that it is T3 Code, it must have the database open.
- The records in `~/.local/state/herdr-t3-threads`.
- For Hermes only, `~/.hermes/terminal-sessions` and the links between sessions in `~/.hermes/state.db`. If you set `HERMES_HOME` for Hermes, set it also in the tab of `sidebar.py`. Hermes starts a new session id when it compresses a long conversation, and these links connect the two.

`sidebar.py` keeps a lock and its pipes in one folder beside the records. If something removes this folder, the program ends. Nothing here sends telemetry or has controls that change a thread or an agent. The only network use is a click on a link, and the connection that Herdr has to your machines.

## Limits

- In an agent, `hc wait --children` also counts the threads below that agent. `all` waits until none of them works, and `any` ends when one of them stops. To wait for one helper, use its name: `hc wait NAME`.
- If you give a row its own pane with **keep**, the pane is yours, but the row still follows its thread. It ends when the thread leaves the list or moves to another agent, and when T3 Code or this program stops. When herdr-core stops, Herdr puts a shell in that pane.
- After you stop the program, an older herdr-core, such as 0.1.14, keeps its tab in the list of agents until you close the tab. After `kill -9`, the text of the program also stays in the tab.
- One Herdr session shows one T3 Code.
- Tested with Herdr 0.1.21, herdr-core 0.1.14 and 0.1.23, and T3 Code 0.1.15 and 0.1.17, on Linux. It should work on macOS, but nobody has tested it there. It does not work on Windows.
- T3 Code's database is not a public interface. The program checks the tables on each read. If an update changes them, it says that the version is not supported.

## Update and uninstall

To update, run `git pull` in `~/herdr-t3-threads`, stop the program in its tab, and start it again. If you use the panel, copy its folder again. Your settings stay.

To uninstall:

1. Close the tab "T3 threads" and each pane that shows the panel.
2. If you added the panel to a layout, remove its block from the file of that layout.
3. Delete `~/herdr-t3-threads`, `~/.local/state/herdr-t3-threads`, `~/.config/herdr-app/mods/t3-threads` and `~/.config/herdr-app/data/t3-threads`.

## Tests

```sh
sh test/run.sh
```

The tests need Python 3.9 or later and Node.js 20 or later. They install nothing.

## License

[Apache-2.0](LICENSE)
