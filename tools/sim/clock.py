"""Virtual time: sleeping costs nothing, and threads always run in the same order.

One thread (the owner, which runs the bot loop) drives the clock. Threads started by bot code,
such as the hero ability timers, park in ``sleep`` until the owner's own sleeping reaches
their wake-up time. Only one thread runs at any moment, so a session replays identically.
"""

import heapq
import itertools
import threading
import time as real_time

START = 1_767_225_600  # 2026-01-01 00:00 UTC, so that a run does not depend on the current date
STUCK_AFTER = 120  # real seconds a bot thread may work without sleeping before we give up on it


class _Closed(BaseException):
    """Ends a background thread when the simulation is over."""


class _BotThread:
    """A background thread of the bot. ``parked`` is set while it sleeps and once it has ended."""

    def __init__(self, thread):
        self.thread = thread
        self.go = threading.Event()
        self.parked = threading.Event()

    def wait_until_parked(self):
        if not self.parked.wait(STUCK_AFTER):
            raise RuntimeError(f"Bot thread {self.thread.name} neither slept nor ended within {STUCK_AFTER} s")

    def resume(self):
        self.parked.clear()
        self.go.set()
        self.wait_until_parked()


class VirtualClock:
    """Use as a context manager around the code that shall run in virtual time."""

    def __init__(self, on_advance=None):
        self.now = 0.0
        self.on_advance = on_advance  # called on the owner thread whenever it slept; may raise
        self._owner = threading.get_ident()
        self._queue = []  # (time, order, action)
        self._order = itertools.count()
        self._threads = {}
        self._closing = False

    def sleep(self, seconds):
        me = threading.get_ident()
        wake = self.now + max(0.0, seconds)
        if me == self._owner:
            self._advance(wake)
        elif me in self._threads:
            self._park(self._threads[me], wake)
        # Any other thread is a pool worker the owner is waiting for: no time passes for it

    def call_later(self, seconds, action):
        self._schedule(self.now + max(0.0, seconds), action)

    def _schedule(self, when, action):
        heapq.heappush(self._queue, (when, next(self._order), action))

    def _advance(self, target):
        while self._queue and self._queue[0][0] <= target:
            when, _, action = heapq.heappop(self._queue)
            self.now = max(self.now, when)
            action()
        self.now = max(self.now, target)
        if self.on_advance is not None:
            self.on_advance()

    def _park(self, thread, wake):
        if self._closing:
            raise _Closed
        self._schedule(wake, thread.resume)
        thread.parked.set()
        thread.go.wait()
        thread.go.clear()
        if self._closing:
            raise _Closed

    def _start(self, thread):
        target = getattr(thread, "_target", None)
        if not str(getattr(target, "__module__", "")).startswith("coc_bot"):
            self._real_start(thread)
            return
        bot_thread = _BotThread(thread)
        run = thread.run

        def tracked_run():
            self._threads[threading.get_ident()] = bot_thread
            try:
                run()
            except _Closed:
                pass
            finally:
                del self._threads[threading.get_ident()]
                bot_thread.parked.set()

        thread.run = tracked_run
        self._real_start(thread)
        bot_thread.wait_until_parked()

    def __enter__(self):
        self._real_start = threading.Thread.start
        clock = self
        threading.Thread.start = lambda thread: clock._start(thread)
        return self

    def __exit__(self, *exc_info):
        self._closing = True
        threading.Thread.start = self._real_start
        while self._queue:
            _, _, action = heapq.heappop(self._queue)
            bot_thread = getattr(action, "__self__", None)
            if isinstance(bot_thread, _BotThread):
                action()
                bot_thread.thread.join()


class VirtualTime:
    """Stands in for the ``time`` module inside the bot's modules."""

    def __init__(self, clock):
        self._clock = clock
        self.sleep = clock.sleep

    def time(self):
        return START + self._clock.now

    def perf_counter(self):
        return self._clock.now

    monotonic = perf_counter

    def strftime(self, form, moment=None):
        return real_time.strftime(form, real_time.gmtime(self.time()) if moment is None else moment)

    def __getattr__(self, name):
        return getattr(real_time, name)
