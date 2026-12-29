# T3 threads for Herdr

A panel for the [Herdr](https://herdr.dev) desktop app that shows your active T3 Code threads and the status of each one. Threads sit under the Herdr agent that started them, and all other threads sit in a group named T3. The panel docks at the right side of your Herdr window. It needs T3 Code and Python 3.9 or later, on Linux or macOS.

![The T3 threads panel, with threads under two agents and in the T3 group](preview.png)

This project is not affiliated with T3 Code or Herdr.

## Install

1. Open Herdr's command palette and run **Duplicate layout**. Herdr does not add a panel to the layouts that it ships, so the panel needs a copy. If you already use your own layout, skip this step.
2. Copy the mod to Herdr:

   ```sh
   git clone https://source.tanstack.com/house-of-giants/herdr-t3-threads.git
   mkdir -p ~/.config/herdr-app/mods
   cp -R herdr-t3-threads/mods/t3-threads ~/.config/herdr-app/mods/
   ```

The panel docks within a few seconds. Drag its edge to resize it.

Herdr docks a mod only the first time it sees the mod. If you install the mod again and it does not dock, quit Herdr, delete `"t3-threads"` from the list in `~/.config/herdr-app/seen.json`, and start Herdr.

You can also keep the shipped layout and skip step 1. The command palette then has two entries. **T3 threads** opens the panel as a dialog, and **T3 threads in a pane** puts it beside your terminal.

With T3 Code on the same computer and in its default directory, there is nothing to set. To update, pull and copy the folder again. Your settings stay.

## What it shows

| Status | Meaning |
| --- | --- |
| Needs you | The thread, or a subagent below it, waits for an answer, an approval or a secret. |
| Working | The newest run is active. |
| Waiting | The newest run is complete, but a subagent is still open or the thread watches a pull request. |
| Failed | The newest run failed. |
| Done | The newest run is complete. |
| Stopped | The newest run was interrupted, cancelled or rolled back. |
| Unknown | The thread has no run, or T3 Code has a status that this mod does not know. |

If more than one status fits, the first one in the table wins. Click a thread to open it in T3 Code. Click a group to go to its agent. Click the arrow to fold a group. A thread that needs you stays visible in a folded group.

The panel lists top-level threads. It hides archived, deleted, settled and snoozed threads, and threads that another T3 Code delegated to this one. A thread that is done, failed or stopped leaves the list after you open it in T3 Code.

## Settings

Create `~/.config/herdr-app/mods/t3-threads/settings.json`. The panel reads it as soon as you save it. Each setting is optional.

```json
{
  "machine": "build-box",
  "data": "~/.t3",
  "url": "https://t3.example.com"
}
```

- `machine` is the name of the machine that has T3 Code, from `hc machine ls`. Without it, the mod reads this computer.
- `data` is the T3 Code data directory on that machine. The default is `T3CODE_HOME`, or `~/.t3`.
- `url` is the base address of T3 Code in your browser, without a query or a `#`. Without it, a click opens the T3 Code desktop app. If T3 Code runs on this computer without the desktop app, a click opens its local address.

## Put a thread under its agent

T3 Code does not store which program started a thread. An agent must record it, with one command after it starts a thread. Threads without a record stay in the T3 group. The mod does not guess from a title, a folder or a time.

Tell your agent to use this in place of `t3 thread start`, for example in its `AGENTS.md`:

```sh
id="$(t3 thread start . "Fix the login page")"
python3 ~/.config/herdr-app/mods/t3-threads/record.py "$id"
```

`record.py` takes the first of these that it finds in its environment:

1. `HERMES_SESSION_ID`, the session of a [Hermes Agent](https://github.com/NousResearch/hermes-agent).
2. `HC_TERMINAL_ID`, the Herdr terminal. Herdr sets it for each program in its terminals.

A record with a session follows the agent when you resume it in another tab. A record with a terminal is good while that terminal exists. If the agent is closed, or if one session is open in two tabs, its threads go to the T3 group. The same happens to a terminal record when the terminal closes, and to the earlier threads of a Hermes agent after `/new`.

You can also name the source yourself:

```sh
python3 ~/.config/herdr-app/mods/t3-threads/record.py THREAD_ID --terminal t7
python3 ~/.config/herdr-app/mods/t3-threads/record.py THREAD_ID --agent hermes --session SESSION_ID
```

The record is a small JSON file on the machine that has T3 Code. Any program can write one. The name is the thread id with URL encoding, and the content has one of two forms:

```sh
~/.local/state/herdr-t3-threads/THREAD_ID.json

{"terminal": "t7"}
{"agent": "hermes", "session": "SESSION_ID"}
```

The agent must run on the machine that has T3 Code. If that is not this computer, copy `record.py` there.

Sessions work for Hermes Agent only. Other agents can use the terminal. To add sessions for another agent, write `agents/<name>.py` with the same input and output as `agents/hermes.py`, and add the name to `AGENTS` in `model.js`.

## What it runs and reads

While the window is visible, the panel runs `reader.py` every 5 seconds. If you open the panel in more than one place, each one reads for itself, also in a tab behind another. If a Hermes terminal is open, it also runs `agents/hermes.py`. With `machine` set, Herdr runs both on that machine. The source goes there as an argument of `python3 -c`, so the mod copies no file to another machine.

They read these files and write to none of them:

- `userdata/statev2.sqlite` in the T3 Code data directory, in read-only mode. The mod reads thread titles, project names, statuses and times. It does not read messages or login data. While T3 Code is stopped, SQLite can create its two helper files, `-shm` and `-wal`, beside the database. T3 Code makes the same files when it runs.
- `environment-id`, `server-runtime.json` and `desktop-host-scope` in the same directory. A link needs the first two, and the third one tells if you use the desktop app.
- The records in `~/.local/state/herdr-t3-threads`.
- For Hermes only, `~/.hermes/terminal-sessions` and the links between sessions in `~/.hermes/state.db`. Hermes starts a new session id when it compresses a long conversation, and these links connect the two.

A click on a thread opens your browser, or runs `open` or `xdg-open` for the desktop app. The mod sends no telemetry and has no controls that change a thread or an agent. Its only network use is the connection that Herdr has to the machine in your settings.

## Tested versions and limits

- Tested with Herdr 0.1.21, herdr-core 0.1.23 and T3 Code 0.1.15 and 0.1.17, on Linux. It should work on macOS, but nobody has tested it there. It does not work on Windows.
- T3 Code's database is not a public interface. The mod checks the tables on each read. If an update changes them, the panel says that the version is not supported.
- One panel shows one T3 Code.
- If T3 Code stops, the panel keeps the last list and says that T3 Code is not running.

## Uninstall

1. Close each pane that shows the panel.
2. If you duplicated a layout for the panel, switch back to the other layout and delete the copy from `~/.config/herdr-app/layouts/`. To keep the copy, remove the block with `"mod": "t3-threads"` from its file.
3. Delete `~/.config/herdr-app/mods/t3-threads`, `~/.config/herdr-app/data/t3-threads` and `~/.local/state/herdr-t3-threads`. If you copied `record.py` to another machine, delete it and the last directory there too.

If you only delete the mod, Herdr shows its own layout at the next start and tells you which mod is missing.

## Tests

```sh
sh test/run.sh
```

The tests need Python 3.9 or later and Node.js 20 or later. They install nothing.

## License

[Apache-2.0](LICENSE)
