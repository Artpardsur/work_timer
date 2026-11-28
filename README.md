# Work Timer

A timer for people who forget to stand up and blink at the computer. It counts work intervals, sends you
on a break on time, reminds you about your eyes and water, and keeps a daily history of worked time.
No third-party dependencies: only the Python standard library.

<img src="docs/screenshot.png" alt="Work Timer main window: status, countdown, controls, today's stats and settings" width="420">

The interface is in Russian.

## Features

- **Breaks are detected automatically** (Windows). Two minutes without mouse and keyboard input means you
  left. If you get up before the reminder, the 30 minutes start again; if you do not get up after it, it
  repeats in 5 minutes. A closed laptop lid also counts as a break, and the timer stays silent while you
  are away.
- **Eyes every 20 minutes** (20-20-20 rule) and **water once an hour**.
- **Notifications in the screen corner** that do not take focus, so you can keep typing.
- **Background mode** (`--background`) for autostart: the timer starts by itself, the window is
  minimised, the close button only minimises it. A second copy does not start.
- **Pause** is excluded from worked time.
- **Daily history** of worked time.
- **Two interfaces**: window (`gui_app.py`) and console (`main.py`).
- Optional: marks a task as done in a JSON to-do list when the day has enough breaks.

## Run

Python 3.9+.

```bash
git clone https://github.com/Artpardsur/work_timer.git
cd work_timer

python gui_app.py               # window
python gui_app.py --background  # start working at once, window minimised
python main.py                  # console
```

Autostart on Windows: put a shortcut into the startup folder (`Win+R` → `shell:startup`) with the target

```text
pythonw.exe "<path>\work_timer\gui_app.py" --background
```

and the working folder `<path>\work_timer`.

Console keys: `p` pause/resume, `s` stop/restart, `r` daily report, `h` help, `q` quit.

## Settings

Set in the window and kept between runs. Values can be fractional: `0.5` is thirty seconds, handy for
checking without waiting half an hour.

| Setting | Default |
|---|---|
| Stand up every | 30 min |
| Eyes every | 20 min |
| Water every (0 = off) | 60 min |
| Away if no mouse and keyboard input for | 2 min |
| Repeat "time to stand up" | 5 min |

Only in `settings.json`:

| Key | What it does |
|---|---|
| `plan_file` | path to a JSON to-do list `{"tasks": [{"date", "project", "done", "note"}]}`; empty = off |
| `body_breaks` | how many breaks a day mark that day's task of the "Тело" project as done (default 6) |

Input tracking works only on Windows; on other systems a break simply lasts 5 minutes.
Settings and history are stored in `%LOCALAPPDATA%\WorkTimer\`, so reinstalling does not delete them.

`sounds/blink.wav` is 36.8 seconds long, too long to hear every twenty minutes, so the blink reminder uses
a short system sound by default; the long one is turned on in the settings.

## Structure

```text
work_timer/
├── main.py             console version
├── gui_app.py          window version (tkinter)
├── WorkTimer.spec      PyInstaller build recipe
├── src/
│   ├── timer.py        engine: phases, pause, absences, statistics
│   ├── idle.py         seconds since last input, single-instance guard
│   ├── body.py         marking the task in the to-do list
│   ├── notify.py       reminder sounds and texts
│   └── storage.py      settings and daily totals
├── ui/console_ui.py    console interface
├── tests/
│   ├── test_timer.py         engine on a fake clock
│   ├── test_away.py          absences: break counted, reminders, sleep
│   └── test_body_storage.py  daily totals and the task mark
└── sounds/
```

The engine in `src/timer.py` knows nothing about the window or the console and starts no threads: time
moves forward by calling `tick()`, and the interface decides how often to call it (`root.after` or its
own loop).

## Tests

```bash
pip install pytest
python -m pytest
```

The clock in the tests is fake, so a whole working day runs in milliseconds. 26 tests check pause, phase
boundaries, statistics, that the polling rate does not change the result, and absences from the computer.

## Build an exe

```bash
pip install pyinstaller
pyinstaller WorkTimer.spec
```

Result: `dist/WorkTimer.exe` with the sounds inside.

## Fixed in version 2

- `gui_app.py` created the window but never called `mainloop()`, so the program closed at once.
- The countdown used `time.sleep(1)` in the main thread and froze the window; now it is one thread and
  `root.after`.
- A modal notification stopped the timer until "OK" was pressed; now the message is a strip inside the
  window and the countdown continues.
- Pause did not stop the countdown; now it does, covered by a test.
- The timer logic was written twice, in `src/timer.py` and in `gui_app.py`; now one engine serves both
  interfaces.
- `playsound` did not install everywhere; sound now goes through the built-in `winsound`.
- 30 MB of PyInstaller artefacts were in the repository; `build/` is now in `.gitignore`.

## Plans

- Export history to CSV
- Count walks from phone steps

## License

MIT, see [LICENSE](LICENSE).
