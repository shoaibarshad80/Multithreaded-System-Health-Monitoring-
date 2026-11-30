"""Viva demonstration: WHY threads need a mutex (threading.Lock).

Four threads each increment a shared counter 100,000 times.

- WITHOUT a lock:  read -> modify -> write is not atomic. Threads overwrite
  each other's writes and the final count is wrong (a classic race
  condition / lost update).
- WITH a Lock:     mutual exclusion makes the whole sequence atomic, so the
  result is exact.

Note: CPython's GIL usually hands control back to the SAME thread, so on
today's interpreters a one-line increment may not visibly race. That is why
each read and write is separated by a tiny pause - this widens the race
window, exactly like a slower real-world update (file write, database
commit) would, and the race becomes obvious.

Run:  python tests/race_demo.py
"""

import sys
import threading

INCREMENTS = 100_000
THREADS = 4


def unsafe_worker(counter, n):
    for _ in range(n):
        old = counter["value"]      # 1. read the shared value
        x = 0
        while x < 40:               # 2. widen the race window: another thread
            x += 1                  #    can read the SAME old value here
        counter["value"] = old + 1  # 3. write back -> other threads' work lost


def safe_worker(counter, n, lock):
    for _ in range(n):
        with lock:                  # mutual exclusion: one thread at a time
            counter["value"] += 1


def run(worker, use_lock):
    counter = {"value": 0}
    lock = threading.Lock()
    # Force very frequent thread switches so the race reliably shows up.
    sys.setswitchinterval(1e-6)
    threads = []
    for _ in range(THREADS):
        if use_lock:
            t = threading.Thread(target=worker,
                                 args=(counter, INCREMENTS, lock))
        else:
            t = threading.Thread(target=worker, args=(counter, INCREMENTS))
        threads.append(t)
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    sys.setswitchinterval(0.005)    # restore the default interval
    return THREADS * INCREMENTS, counter["value"]


def main():
    print(f"{THREADS} threads increment a shared counter "
          f"{INCREMENTS:,} times each.\n")

    expected, got = run(unsafe_worker, use_lock=False)
    lost = expected - got
    print(f"WITHOUT lock : expected {expected:,}   got {got:,}   "
          f"lost updates: {lost:,}")
    print("  -> race condition! threads overwrote each other's writes.\n")

    expected, got = run(safe_worker, use_lock=True)
    lost = expected - got
    print(f"WITH mutex   : expected {expected:,}   got {got:,}   "
          f"lost updates: {lost:,}")
    print("  -> threading.Lock gave mutual exclusion: exact result every run.")


if __name__ == "__main__":
    main()
