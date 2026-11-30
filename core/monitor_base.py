"""Base class for every background (worker) thread.

OS concepts demonstrated here:
- Multithreading: each monitor subclass runs concurrently on its own thread.
- Clean termination: threading.Event is used as a stop signal so threads end
  gracefully instead of being killed abruptly.
"""

import logging
import threading
import time


class StoppableThread(threading.Thread):
    """A daemon thread that runs ``run_loop()`` every ``interval`` seconds.

    Subclasses only implement :meth:`run_loop` (and optionally
    :meth:`on_start`). The base class handles errors, timing and shutdown so
    one failing monitor can never crash the whole application.
    """

    def __init__(self, name: str, interval: float):
        super().__init__(name=name, daemon=True)
        self.interval = max(0.2, float(interval))
        self._stop_event = threading.Event()
        self.consecutive_errors = 0
        self.last_tick = None
        self.logger = logging.getLogger(name)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def stop(self) -> None:
        """Ask the thread to finish its current loop and exit."""
        self._stop_event.set()

    @property
    def stop_requested(self) -> bool:
        return self._stop_event.is_set()

    # ------------------------------------------------------------------
    # Hooks for subclasses
    # ------------------------------------------------------------------
    def on_start(self) -> None:
        """Called once before the loop starts (e.g. to prime counters)."""

    def run_loop(self) -> None:
        """One unit of work. Implement this in the subclass."""
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Thread body
    # ------------------------------------------------------------------
    def run(self) -> None:
        self.logger.info("thread started (interval %.1fs)", self.interval)
        try:
            self.on_start()
        except Exception:
            self.logger.exception("on_start() failed - continuing anyway")

        while not self._stop_event.is_set():
            started = time.monotonic()
            try:
                self.run_loop()
                self.consecutive_errors = 0
                self.last_tick = time.time()
            except Exception:
                # Never let a transient psutil/OS error kill the thread.
                self.consecutive_errors += 1
                self.logger.exception(
                    "error in run_loop (consecutive=%d)", self.consecutive_errors)

            # Sleep the remaining time, but wake up quickly when stop() is
            # called - Event.wait() returns immediately once the event is set.
            remaining = self.interval - (time.monotonic() - started)
            if remaining > 0:
                self._stop_event.wait(remaining)

        self.logger.info("thread stopped cleanly")
