"""Режим слежения: перерыв засчитывается, только когда человек правда отошёл.

Часы и «секунды без мыши и клавиатуры» подставные, поэтому часы работы
проверяются за миллисекунды.
"""

import pytest

from src.timer import Event, Phase, WorkTimer


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Desk:
    """Человек за столом: работает или отошёл."""

    def __init__(self, clock):
        self.clock = clock
        self.last_input = clock.now

    def idle(self):
        return self.clock.now - self.last_input

    def work(self, timer, seconds, step=1.0):
        events = []
        for _ in range(int(seconds / step)):
            self.clock.now += step
            self.last_input = self.clock.now
            events.extend(timer.tick())
        return events

    def leave(self, timer, seconds, step=1.0):
        events = []
        for _ in range(int(seconds / step)):
            self.clock.now += step
            events.extend(timer.tick())
        return events


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def desk(clock):
    return Desk(clock)


@pytest.fixture
def timer(clock, desk):
    # Работа 60 с, глаза каждые 20 с, вода каждые 45 с, повтор просьбы
    # встать каждые 10 с, отошёл — если 5 с без мыши и клавиатуры.
    instance = WorkTimer(
        work_minutes=1, blink_minutes=20 / 60, break_minutes=10 / 60,
        water_minutes=45 / 60, away_minutes=5 / 60, clock=clock, idle=desk.idle,
    )
    instance.start()
    return instance


def test_ignored_break_is_not_counted_and_nags(timer, desk):
    events = desk.work(timer, 60)
    assert Event.BREAK_START in events
    assert timer.phase is Phase.BREAK

    events = desk.work(timer, 25)
    assert events.count(Event.BREAK_NAG) == 2
    assert timer.stats.breaks_taken == 0
    assert "встать" in timer.status


def test_real_break_is_counted_when_he_comes_back(timer, desk):
    desk.work(timer, 60)
    assert desk.leave(timer, 30) == []
    assert timer.away
    assert "Перерыв идёт" in timer.status

    events = desk.work(timer, 1)
    assert events == [Event.BREAK_DONE]
    assert timer.stats.breaks_taken == 1
    assert timer.phase is Phase.WORK
    assert timer.remaining == pytest.approx(timer.work_seconds)


def test_leaving_before_the_reminder_also_counts(timer, desk):
    """Встал сам на 20-й минуте — полчаса начинаются заново, без напоминания."""
    desk.work(timer, 30)
    desk.leave(timer, 10)
    assert desk.work(timer, 1) == [Event.BREAK_DONE]
    assert timer.stats.breaks_taken == 1
    assert Event.BREAK_START not in desk.work(timer, 58)


def test_short_pause_at_the_desk_is_not_a_break(timer, desk):
    desk.work(timer, 30)
    desk.leave(timer, 3)          # задумался, руки не на клавиатуре
    events = desk.work(timer, 30)
    assert Event.BREAK_DONE not in events
    assert Event.BREAK_START in events
    assert timer.stats.breaks_taken == 0


def test_time_away_is_rest_not_work(timer, desk):
    desk.work(timer, 30)
    desk.leave(timer, 40)
    desk.work(timer, 1)
    assert timer.stats.worked_seconds == pytest.approx(30)
    assert timer.stats.rested_seconds == pytest.approx(41)


def test_no_reminders_while_away(timer, desk):
    desk.work(timer, 15)
    assert desk.leave(timer, 120) == []


def test_closed_lid_counts_as_a_break(timer, desk, clock):
    desk.work(timer, 40)
    clock.now += 3600             # ноутбук спал час
    desk.last_input = clock.now   # открыл крышку — мышь снова двигалась
    assert timer.tick() == [Event.BREAK_DONE]
    assert timer.stats.breaks_taken == 1


def test_eyes_and_water_reminders(timer, desk):
    events = desk.work(timer, 50)
    assert events.count(Event.BLINK) == 2
    assert events.count(Event.WATER) == 1


def test_skip_is_counted_separately(timer, desk):
    desk.work(timer, 60)
    timer.skip_break()
    assert timer.phase is Phase.WORK
    assert timer.stats.breaks_skipped == 1
    assert timer.stats.breaks_taken == 0
