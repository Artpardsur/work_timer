"""Двигатель таймера: считает время и сообщает, когда пора моргнуть или встать.

Здесь нет ни потоков, ни sleep, ни интерфейса. Всё состояние меняется в
:meth:`WorkTimer.tick`, который вызывает интерфейс — консольный из своего цикла,
оконный из ``root.after``. Благодаря этому таймер проверяется тестами с
подставными часами: сорок минут работы прогоняются за миллисекунды.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, List, Optional

# Ноутбук могли закрыть на час. Без ограничения после пробуждения посыпалась бы
# сотня пропущенных напоминаний подряд.
MAX_TICK_SECONDS = 60.0


class Phase(str, Enum):
    """Чем занят таймер прямо сейчас."""

    IDLE = "idle"
    WORK = "work"
    BREAK = "break"


class Event(str, Enum):
    """О чём таймер сообщает интерфейсу."""

    BLINK = "blink"              # пора моргнуть
    WATER = "water"              # пора выпить воды
    BREAK_START = "break_start"  # пора встать и размяться
    BREAK_NAG = "break_nag"      # просили встать, а работа продолжается
    BREAK_END = "break_end"      # перерыв закончился (режим без слежения)
    BREAK_DONE = "break_done"    # вернулся после настоящего перерыва


@dataclass
class Stats:
    """Накопленные за сеанс числа."""

    breaks_taken: int = 0
    breaks_skipped: int = 0
    blink_reminders: int = 0
    water_reminders: int = 0
    pauses_count: int = 0
    worked_seconds: float = 0.0
    rested_seconds: float = 0.0

    def as_dict(self) -> dict:
        return {
            "breaks_taken": self.breaks_taken,
            "breaks_skipped": self.breaks_skipped,
            "blink_reminders": self.blink_reminders,
            "water_reminders": self.water_reminders,
            "pauses_count": self.pauses_count,
            "worked_seconds": round(self.worked_seconds, 1),
            "rested_seconds": round(self.rested_seconds, 1),
        }


@dataclass
class WorkTimer:
    """Чередование работы и перерывов с напоминаниями о моргании.

    Аргументы задаются в минутах и могут быть дробными — 0.5 удобно для
    проверки, не дожидаясь получаса.

    Два режима:

    * ``idle=None`` — перерыв просто отсчитывает ``break_minutes`` и кончается
      сам, даже если человек так и не встал;
    * ``idle`` задан (секунды с последнего нажатия клавиши или движения мыши) —
      перерыв засчитывается, только когда человек правда отошёл на
      ``away_minutes``. Пока он работает дальше, раз в ``break_minutes``
      приходит повторное напоминание. Отошёл сам, без напоминания, — перерыв
      тоже засчитан, и полчаса начинаются заново.
    """

    work_minutes: float = 30.0
    blink_minutes: float = 20.0
    break_minutes: float = 5.0
    water_minutes: float = 0.0
    away_minutes: float = 2.0
    clock: Callable[[], float] = time.monotonic
    idle: Optional[Callable[[], float]] = None

    phase: Phase = field(default=Phase.IDLE, init=False)
    paused: bool = field(default=False, init=False)
    stats: Stats = field(default_factory=Stats, init=False)

    _phase_elapsed: float = field(default=0.0, init=False)
    _blink_elapsed: float = field(default=0.0, init=False)
    _water_elapsed: float = field(default=0.0, init=False)
    _last_tick: float = field(default=0.0, init=False)
    away: bool = field(default=False, init=False)

    # --- управление -----------------------------------------------------

    @property
    def running(self) -> bool:
        return self.phase is not Phase.IDLE

    def start(self) -> None:
        """Начать сеанс с чистого листа."""
        self.phase = Phase.WORK
        self.paused = False
        self.stats = Stats()
        self._phase_elapsed = 0.0
        self._blink_elapsed = 0.0
        self._water_elapsed = 0.0
        self.away = False
        self._last_tick = self.clock()

    def pause(self) -> None:
        if self.running and not self.paused:
            self.paused = True
            self.stats.pauses_count += 1

    def resume(self) -> None:
        if self.running and self.paused:
            self.paused = False
            # Время паузы не должно попасть в отработанное: сдвигаем точку
            # отсчёта, иначе следующий tick засчитает всю паузу как работу.
            self._last_tick = self.clock()

    def toggle_pause(self) -> None:
        if self.paused:
            self.resume()
        else:
            self.pause()

    def stop(self) -> None:
        self.phase = Phase.IDLE
        self.paused = False
        self.away = False
        self._phase_elapsed = 0.0
        self._blink_elapsed = 0.0

    def skip_break(self) -> None:
        """Досрочно вернуться к работе."""
        if self.phase is Phase.BREAK:
            self.stats.breaks_skipped += 1
            self._start_work()

    # --- ход времени -----------------------------------------------------

    def tick(self) -> List[Event]:
        """Продвинуть таймер и вернуть накопившиеся события.

        Вызывать как угодно часто: интервалы считаются по часам, а не по
        числу вызовов, поэтому раз в секунду и раз в 100 мс дадут одно и то же.
        """
        now = self.clock()
        raw = max(0.0, now - self._last_tick)
        delta = min(raw, MAX_TICK_SECONDS)
        self._last_tick = now

        if not self.running or self.paused or raw == 0.0:
            return []

        if self.idle is not None:
            away_events = self._track_away(raw)
            if away_events is not None:
                return away_events

        self._phase_elapsed += delta
        events: List[Event] = []

        if self.phase is Phase.WORK or self.idle is not None:
            # В режиме слежения работа после просьбы встать — тоже работа:
            # глаза и вода нужны не меньше.
            self.stats.worked_seconds += delta
            self._blink_elapsed += delta
            self._water_elapsed += delta

            while self.blink_seconds > 0 and self._blink_elapsed >= self.blink_seconds:
                self._blink_elapsed -= self.blink_seconds
                self.stats.blink_reminders += 1
                events.append(Event.BLINK)

            while self.water_seconds > 0 and self._water_elapsed >= self.water_seconds:
                self._water_elapsed -= self.water_seconds
                self.stats.water_reminders += 1
                events.append(Event.WATER)

        if self.phase is Phase.WORK:
            if self._phase_elapsed >= self.work_seconds:
                self.phase = Phase.BREAK
                self._phase_elapsed = 0.0
                if self.idle is None:
                    self.stats.breaks_taken += 1
                events.append(Event.BREAK_START)
        elif self.idle is None:
            self.stats.rested_seconds += delta
            if self._phase_elapsed >= self.break_seconds:
                self._start_work()
                events.append(Event.BREAK_END)
        elif self._phase_elapsed >= self.break_seconds:
            self._phase_elapsed = 0.0
            events.append(Event.BREAK_NAG)

        return events

    def _track_away(self, raw: float) -> Optional[List[Event]]:
        """Отошёл ли человек. None — он за компьютером, считаем как обычно."""
        away_seconds = self.away_minutes * 60
        if raw >= away_seconds:
            # Крышку закрывали или компьютер спал: это тоже перерыв.
            self.stats.rested_seconds += raw
            return self._came_back()

        idle = max(0.0, float(self.idle()))
        if idle >= away_seconds:
            if not self.away:
                # Последние idle секунд он уже не работал. Всё, кроме этого
                # тика, успело попасть в работу — вернуть это в отдых.
                self.away = True
                taken_back = min(max(0.0, idle - raw), self.stats.worked_seconds)
                self.stats.worked_seconds -= taken_back
                self.stats.rested_seconds += taken_back + raw
            else:
                self.stats.rested_seconds += min(raw, MAX_TICK_SECONDS)
            return []

        if self.away:
            self.stats.rested_seconds += min(raw, MAX_TICK_SECONDS)
            return self._came_back()
        return None

    def _came_back(self) -> List[Event]:
        self.away = False
        self.stats.breaks_taken += 1
        self._start_work()
        return [Event.BREAK_DONE]

    def _start_work(self) -> None:
        self.phase = Phase.WORK
        self._phase_elapsed = 0.0
        self._blink_elapsed = 0.0

    # --- то, что показывает интерфейс -------------------------------------

    @property
    def work_seconds(self) -> float:
        return self.work_minutes * 60

    @property
    def blink_seconds(self) -> float:
        return self.blink_minutes * 60

    @property
    def break_seconds(self) -> float:
        return self.break_minutes * 60

    @property
    def water_seconds(self) -> float:
        return self.water_minutes * 60

    @property
    def remaining(self) -> float:
        """Сколько секунд осталось до конца текущей фазы."""
        if not self.running:
            return 0.0
        total = self.work_seconds if self.phase is Phase.WORK else self.break_seconds
        return max(0.0, total - self._phase_elapsed)

    @property
    def status(self) -> str:
        if not self.running:
            return "⏹ Остановлен"
        if self.paused:
            return "⏸ На паузе"
        if self.away:
            return "🚶 Перерыв идёт"
        if self.phase is Phase.BREAK and self.idle is not None:
            return "🧍 Пора встать"
        if self.phase is Phase.BREAK:
            return "🧘 Перерыв"
        return "▶ Работа"

    def format_remaining(self) -> str:
        seconds = int(self.remaining)
        return f"{seconds // 60:02d}:{seconds % 60:02d}"

    def format_worked(self) -> str:
        seconds = int(self.stats.worked_seconds)
        return f"{seconds // 3600}ч {(seconds % 3600) // 60:02d}м"
