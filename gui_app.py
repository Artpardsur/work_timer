"""Work Timer — оконная версия.

Весь отсчёт идёт через ``root.after``: один поток, никаких sleep внутри
обработчиков. Прежняя версия крутила ``while ... time.sleep(1)`` прямо в
главном потоке, и окно намертво замирало после первого же перерыва.

``--background`` — режим автозапуска: таймер стартует сам, окно свёрнуто,
напоминания приходят маленькой подсказкой в углу экрана, которая не
перехватывает ввод. Перерыв засчитывается, когда человек правда отошёл от
компьютера, — нажимать ничего не нужно.
"""

from __future__ import annotations

import argparse
import sys
import tkinter as tk
from datetime import date, datetime
from tkinter import messagebox, ttk

from src import body, idle, notify, storage
from src.timer import Event, Phase, WorkTimer

TICK_MS = 200
FLUSH_MS = 5 * 60 * 1000  # раз в 5 минут дописывать отработанное в итоги дня

COLORS = {
    "bg": "#f4f6f8",
    "header": "#2c3e50",
    "text": "#2c3e50",
    "muted": "#7f8c8d",
    "work": "#27ae60",
    "break": "#e67e22",
    "paused": "#f39c12",
    "stopped": "#95a5a6",
    "danger": "#e74c3c",
    "accent": "#3498db",
}

# Сколько секунд висит подсказка. None — пока не отойдёт (но не дольше минуты).
TOAST_SECONDS = {"blink": 20, "water": 8, "break_start": None, "break_nag": None,
                 "break_end": 6, "break_done": 6}
TOAST_COLORS = {"blink": "#fcf8e3", "water": "#d9edf7", "break_start": "#f9e0c9",
                "break_nag": "#f5c6a5", "break_end": "#dff0d8", "break_done": "#dff0d8"}
SILENT = {"break_done"}  # вернулся — пищать незачем

SETTING_ROWS = (
    ("work_minutes", "Вставать каждые"),
    ("blink_minutes", "Глаза каждые"),
    ("water_minutes", "Вода каждые (0 — нет)"),
    ("away_minutes", "Отошёл, если без мыши"),
    ("break_minutes", "Повтор «пора встать»"),
)


class Toast:
    """Подсказка в правом нижнем углу: поверх окон, без перехвата клавиатуры."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.window: tk.Toplevel | None = None
        self.label: tk.Label | None = None
        self._job = None
        self._left = 0
        self._text = ""
        self._show_left = False

    def show(self, title: str, text: str, colour: str, seconds: int | None) -> None:
        self.hide()
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=colour, highlightthickness=1, highlightbackground="#95a5a6")
        tk.Label(win, text=title, font=("Segoe UI", 12, "bold"), bg=colour,
                 fg=COLORS["text"], anchor="w").pack(fill="x", padx=14, pady=(10, 0))
        self.label = tk.Label(win, text=text, font=("Segoe UI", 10), bg=colour,
                              fg=COLORS["text"], wraplength=300, justify="left", anchor="w")
        self.label.pack(fill="x", padx=14, pady=(2, 10))
        for widget in (win, *win.winfo_children()):
            widget.bind("<Button-1>", lambda _e: self.hide())  # щелчок — убрать

        win.update_idletasks()
        width, height = 340, win.winfo_reqheight()
        x = win.winfo_screenwidth() - width - 16
        y = win.winfo_screenheight() - height - 60  # над панелью задач
        win.geometry(f"{width}x{height}+{x}+{y}")
        _no_activate(win)
        win.deiconify()
        self.window = win

        self._text = text
        self._left = seconds if seconds is not None else 60
        self._show_left = seconds is not None and seconds >= 15
        self._step()

    def _step(self) -> None:
        if self.window is None:
            return
        if self._left <= 0:
            self.hide()
            return
        if self._show_left and self.label is not None:
            self.label.config(text=f"{self._text}  ({self._left} с)")
        self._left -= 1
        self._job = self.root.after(1000, self._step)

    def hide(self) -> None:
        if self._job is not None:
            self.root.after_cancel(self._job)
            self._job = None
        if self.window is not None:
            self.window.destroy()
            self.window = None


def _no_activate(win: tk.Toplevel) -> None:
    """Окно не забирает фокус: печатаешь дальше, пока подсказка висит."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        GWL_EXSTYLE = -20
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_TOOLWINDOW = 0x00000080  # без кнопки на панели задач
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    except (OSError, AttributeError):
        pass


def _minimize_quietly(root: tk.Tk) -> None:
    """Кнопка на панели задач без перехвата фокуса (SW_SHOWMINNOACTIVE)."""
    if sys.platform != "win32":
        root.iconify()
        return
    try:
        import ctypes

        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        ctypes.windll.user32.ShowWindow(hwnd, 7)
        root.wm_state("iconic")
    except (OSError, AttributeError, tk.TclError):
        root.iconify()


class WorkTimerApp:
    """Главное окно."""

    def __init__(self, background: bool = False) -> None:
        self.settings = storage.load_settings()
        self.timer = WorkTimer(
            work_minutes=float(self.settings["work_minutes"]),
            blink_minutes=float(self.settings["blink_minutes"]),
            break_minutes=float(self.settings["break_minutes"]),
            water_minutes=float(self.settings["water_minutes"]),
            away_minutes=float(self.settings["away_minutes"]),
            idle=idle.idle_source(),
        )
        self.started_at: datetime | None = None
        self._flushed_worked = 0.0
        self._today: dict = {}
        self._ticks = 0

        self.root = tk.Tk()
        if background:
            # Не показывать окно ни на миг: иначе оно забирает фокус у того,
            # что человек уже открыл.
            self.root.withdraw()
        self.root.title("Work Timer — забота о здоровье")
        self.root.geometry("560x800")
        self.root.minsize(520, 700)
        self.root.configure(bg=COLORS["bg"])
        self.toast = Toast(self.root)

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        if background:
            self.start()
            self.root.after(100, _minimize_quietly, self.root)
        self._tick()
        self.root.after(FLUSH_MS, self._periodic_flush)

    # ================================================================
    # Интерфейс
    # ================================================================

    def _build_ui(self) -> None:
        header = tk.Frame(self.root, bg=COLORS["header"], height=86)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(
            header, text="🧘  WORK TIMER", font=("Segoe UI", 22, "bold"),
            bg=COLORS["header"], fg="white",
        ).pack(pady=(16, 0))
        tk.Label(
            header, text="встать, глаза, вода — перерыв засчитывается сам",
            font=("Segoe UI", 9), bg=COLORS["header"], fg="#bdc3c7",
        ).pack()

        frame = tk.Frame(self.root, bg=COLORS["bg"], padx=22, pady=16)
        frame.pack(fill="both", expand=True)

        self.status_label = tk.Label(
            frame, text="⏹ Остановлен", font=("Segoe UI", 16, "bold"),
            bg=COLORS["bg"], fg=COLORS["stopped"],
        )
        self.status_label.pack()

        self.countdown_label = tk.Label(
            frame, text="--:--", font=("Segoe UI", 46, "bold"),
            bg=COLORS["bg"], fg=COLORS["text"],
        )
        self.countdown_label.pack(pady=(2, 0))

        self.progress = ttk.Progressbar(frame, mode="determinate", maximum=1000)
        self.progress.pack(fill="x", pady=(6, 10))

        # Сообщение вместо модального окна: раньше messagebox замораживал
        # отсчёт до тех пор, пока пользователь не нажмёт «ОК».
        self.banner = tk.Label(
            frame, text="Нажмите «Старт», и таймер начнёт следить за временем",
            font=("Segoe UI", 11), bg="#dff0d8", fg="#2c3e50",
            wraplength=470, justify="center", padx=10, pady=10,
        )
        self.banner.pack(fill="x")

        self._build_buttons(frame)
        self._build_stats(frame)
        self._build_settings(frame)

    def _build_buttons(self, parent: tk.Widget) -> None:
        row = tk.Frame(parent, bg=COLORS["bg"])
        row.pack(pady=14)

        self.start_button = self._button(row, "▶ Старт", COLORS["work"], self.start)
        self.start_button.grid(row=0, column=0, padx=4)
        self.pause_button = self._button(row, "⏸ Пауза", COLORS["paused"], self.toggle_pause)
        self.pause_button.grid(row=0, column=1, padx=4)
        self.stop_button = self._button(row, "⏹ Стоп", COLORS["danger"], self.stop)
        self.stop_button.grid(row=0, column=2, padx=4)
        self.skip_button = self._button(row, "⏭ Пропустить", COLORS["accent"], self.skip_break)
        self.skip_button.grid(row=0, column=3, padx=4)

        self.pause_button.config(state="disabled")
        self.stop_button.config(state="disabled")
        self.skip_button.config(state="disabled")

    def _button(self, parent: tk.Widget, text: str, colour: str, command) -> tk.Button:
        return tk.Button(
            parent, text=text, command=command, font=("Segoe UI", 11),
            bg=colour, fg="white", activebackground=colour, activeforeground="white",
            bd=0, relief="flat", padx=14, pady=8, cursor="hand2",
            disabledforeground="#ecf0f1",
        )

    def _build_stats(self, parent: tk.Widget) -> None:
        frame = tk.LabelFrame(
            parent, text=" 📊 Сегодня ", font=("Segoe UI", 11, "bold"),
            bg=COLORS["bg"], fg=COLORS["text"], padx=14, pady=10, bd=1, relief="solid",
        )
        frame.pack(fill="x")
        self.stats_label = tk.Label(
            frame, text="", font=("Consolas", 10), bg=COLORS["bg"],
            fg=COLORS["text"], justify="left", anchor="w",
        )
        self.stats_label.pack(fill="x")

        self.history_label = tk.Label(
            frame, text="", font=("Consolas", 9), bg=COLORS["bg"],
            fg=COLORS["muted"], justify="left", anchor="w",
        )
        self.history_label.pack(fill="x", pady=(8, 0))
        self._refresh_history()

    def _build_settings(self, parent: tk.Widget) -> None:
        frame = tk.LabelFrame(
            parent, text=" ⚙️ Настройки ", font=("Segoe UI", 11, "bold"),
            bg=COLORS["bg"], fg=COLORS["text"], padx=14, pady=10, bd=1, relief="solid",
        )
        frame.pack(fill="x", pady=(12, 0))

        self.vars = {}
        for index, (key, caption) in enumerate(SETTING_ROWS):
            tk.Label(frame, text=caption, bg=COLORS["bg"], fg=COLORS["text"],
                     font=("Segoe UI", 10)).grid(row=index, column=0, sticky="w", pady=3)
            variable = tk.StringVar(value=f"{float(self.settings[key]):g}")
            self.vars[key] = variable
            tk.Spinbox(
                frame, textvariable=variable, from_=0, to=240, increment=1,
                width=7, font=("Segoe UI", 10), justify="center",
            ).grid(row=index, column=1, padx=8)
            tk.Label(frame, text="минут", bg=COLORS["bg"], fg=COLORS["muted"],
                     font=("Segoe UI", 9)).grid(row=index, column=2, sticky="w")

        last = len(SETTING_ROWS)
        self.sound_var = tk.BooleanVar(value=bool(self.settings["sound"]))
        tk.Checkbutton(
            frame, text="Звук напоминаний", variable=self.sound_var,
            bg=COLORS["bg"], fg=COLORS["text"], activebackground=COLORS["bg"],
            font=("Segoe UI", 10), selectcolor="white",
        ).grid(row=last, column=0, sticky="w", pady=(8, 0))

        self.long_blink_var = tk.BooleanVar(value=bool(self.settings["long_blink_sound"]))
        tk.Checkbutton(
            frame, text="Длинный звук для глаз (36 с)", variable=self.long_blink_var,
            bg=COLORS["bg"], fg=COLORS["muted"], activebackground=COLORS["bg"],
            font=("Segoe UI", 9), selectcolor="white",
        ).grid(row=last + 1, column=0, sticky="w")

        tk.Button(
            frame, text="Сохранить", command=self.save_settings, font=("Segoe UI", 10),
            bg=COLORS["accent"], fg="white", bd=0, relief="flat", padx=16, pady=5,
            cursor="hand2",
        ).grid(row=last, column=1, rowspan=2, padx=8)

        tk.Button(
            frame, text="Выход", command=self.quit, font=("Segoe UI", 10),
            bg=COLORS["stopped"], fg="white", bd=0, relief="flat", padx=16, pady=5,
            cursor="hand2",
        ).grid(row=last, column=2, rowspan=2, padx=8)

        tk.Label(
            frame, text="Крестик сворачивает окно, таймер работает дальше. "
                        "Закрыть совсем — «Выход».",
            bg=COLORS["bg"], fg=COLORS["muted"], font=("Segoe UI", 8),
            wraplength=470, justify="left",
        ).grid(row=last + 2, column=0, columnspan=3, sticky="w", pady=(6, 0))

    # ================================================================
    # Действия
    # ================================================================

    def start(self) -> None:
        self.timer.start()
        self.started_at = datetime.now()
        self._flushed_worked = 0.0
        how = ("Отойдёшь на 2 минуты — перерыв засчитается сам."
               if self.timer.idle is not None else "")
        self.show_banner(f"Поехали. Встать через {self.timer.work_minutes:g} мин. {how}",
                         "#dff0d8")
        self._refresh_buttons()

    def toggle_pause(self) -> None:
        self.timer.toggle_pause()
        self._refresh_buttons()

    def stop(self) -> None:
        self._finish_session()
        self.timer.stop()
        self.show_banner("Сеанс записан в историю.", "#eaeded")
        self._refresh_buttons()

    def skip_break(self) -> None:
        self.timer.skip_break()
        self.toast.hide()
        self._refresh_buttons()

    def save_settings(self) -> None:
        try:
            values = {key: float(var.get().replace(",", ".")) for key, var in self.vars.items()}
        except ValueError:
            messagebox.showerror("Ошибка", "Интервалы задаются числом, например 30 или 0.5")
            return
        if any(value < 0 for value in values.values()) or any(
            values[key] <= 0 for key in ("work_minutes", "away_minutes", "break_minutes")
        ):
            messagebox.showerror("Ошибка", "Интервалы должны быть больше нуля "
                                            "(глаза и воду можно выключить нулём)")
            return

        self.settings.update(values)
        self.settings["sound"] = self.sound_var.get()
        self.settings["long_blink_sound"] = self.long_blink_var.get()
        storage.save_settings(self.settings)

        for key, value in values.items():
            setattr(self.timer, key, value)
        self.show_banner("Настройки сохранены и уже действуют.", "#d9edf7")

    # ================================================================
    # Ход времени
    # ================================================================

    def _tick(self) -> None:
        for event in self.timer.tick():
            self._handle_event(event)
        if self.timer.away and self.toast.window is not None:
            self.toast.hide()  # отошёл — подсказка «встань» больше не нужна
        self._refresh_display()
        self.root.after(TICK_MS, self._tick)

    def _handle_event(self, event: Event) -> None:
        key = event.value
        title, text = notify.message(key)
        if event is Event.BREAK_DONE:
            text = self._count_real_break()
        colour = TOAST_COLORS.get(key, "#eaeded")
        self.show_banner(f"{title} — {text}", colour)
        self.toast.show(title, text, colour, TOAST_SECONDS.get(key, 8))
        if self.sound_var.get() and key not in SILENT:
            notify.play(key, use_long_blink=self.long_blink_var.get())
        if event in (Event.BREAK_START, Event.BREAK_DONE):
            self._refresh_buttons()

    def _count_real_break(self) -> str:
        """Записать перерыв в итоги дня и, если набралось, отметить «Тело»."""
        done = self._flush(breaks=1)["breaks_taken"]
        goal = int(self.settings.get("body_breaks", 0) or 0)
        line = f"Сегодня перерывов: {done}"
        if not goal:
            return line + "."
        line += f" из {goal}."
        if done >= goal and body.mark_body_done(
            self.settings.get("plan_file", ""), date.today(), done
        ):
            line += " Дело «Тело» отмечено ✅"
        return line

    def _flush(self, breaks: int = 0) -> dict:
        worked = self.timer.stats.worked_seconds - self._flushed_worked
        self._flushed_worked = self.timer.stats.worked_seconds
        self._today = storage.add_to_day(date.today().isoformat(), max(0.0, worked), breaks)
        return self._today

    def _periodic_flush(self) -> None:
        if self.timer.running:
            self._flush()
        self.root.after(FLUSH_MS, self._periodic_flush)

    def _refresh_display(self) -> None:
        timer = self.timer
        self.status_label.config(text=timer.status, fg=self._status_colour())

        if timer.running and not timer.away:
            self.countdown_label.config(text=timer.format_remaining())
            total = timer.work_seconds if timer.phase is Phase.WORK else timer.break_seconds
            done = 1000 * (1 - timer.remaining / total) if total else 0
            self.progress["value"] = max(0, min(1000, done))
        else:
            self.countdown_label.config(text="--:--")
            self.progress["value"] = 0

        # Итоги дня читаем из файла раз в 5 секунд, а не 5 раз в секунду:
        # в полночь начнётся новый день, и счётчик сам сбросится.
        if self._ticks % 25 == 0:
            self._today = storage.load_days().get(date.today().isoformat(), {})
        self._ticks += 1

        unsaved = max(0.0, timer.stats.worked_seconds - self._flushed_worked)
        seconds = int(float(self._today.get("worked_seconds", 0)) + unsaved)
        stats = timer.stats
        self.stats_label.config(
            text=(
                f"За компьютером  {seconds // 3600}ч {(seconds % 3600) // 60:02d}м\n"
                f"Перерывов       {self._today.get('breaks_taken', 0)}"
                f" (цель {self.settings.get('body_breaks', 0)})\n"
                f"Пропущено       {stats.breaks_skipped}\n"
                f"Глаза / вода    {stats.blink_reminders} / {stats.water_reminders}"
            )
        )

    def _status_colour(self) -> str:
        if not self.timer.running:
            return COLORS["stopped"]
        if self.timer.paused:
            return COLORS["paused"]
        if self.timer.phase is Phase.BREAK and not self.timer.away:
            return COLORS["break"]
        return COLORS["work"]

    def _refresh_buttons(self) -> None:
        running = self.timer.running
        self.start_button.config(state="disabled" if running else "normal")
        self.pause_button.config(
            state="normal" if running else "disabled",
            text="▶ Продолжить" if self.timer.paused else "⏸ Пауза",
        )
        self.stop_button.config(state="normal" if running else "disabled")
        self.skip_button.config(
            state="normal" if self.timer.phase is Phase.BREAK else "disabled"
        )
        self._refresh_history()

    def _refresh_history(self) -> None:
        rows = storage.daily_report(limit=4)
        if not rows:
            self.history_label.config(text="История появится после первого перерыва")
            return
        lines = []
        for row in rows:
            seconds = int(row["worked_seconds"])
            lines.append(
                f"{row['date']}   {seconds // 3600}ч {(seconds % 3600) // 60:02d}м"
                f"   перерывов: {row['breaks_taken']}"
            )
        self.history_label.config(text="По дням:\n" + "\n".join(lines))

    def show_banner(self, text: str, colour: str) -> None:
        self.banner.config(text=text, bg=colour)

    # ================================================================

    def _finish_session(self) -> None:
        if self.timer.running and self.started_at is not None:
            self._flush()
            storage.append_session(
                self.timer.stats.as_dict(), self.started_at, datetime.now()
            )
        self.started_at = None

    def on_close(self) -> None:
        # Крестик только сворачивает: таймер для того и запущен, чтобы
        # работать весь день. Закрыть совсем — кнопка «Выход».
        if self.timer.running:
            self.root.iconify()
            return
        self.quit()

    def quit(self) -> None:
        self._finish_session()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Work Timer")
    parser.add_argument("--background", action="store_true",
                        help="автозапуск: таймер стартует сам, окно свёрнуто")
    args = parser.parse_args(argv)
    if idle.already_running():
        return 0  # таймер уже работает — вторая копия не нужна
    WorkTimerApp(background=args.background).run()
    return 0


if __name__ == "__main__":
    # Раньше здесь создавался объект окна без вызова run(): программа
    # запускалась и тут же закрывалась, не показав ничего.
    raise SystemExit(main())
