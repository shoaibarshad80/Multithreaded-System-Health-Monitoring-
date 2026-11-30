"""Accuracy check: prove the tool gives CORRECT results, not just that it runs.

Part 1 - Cross-check readings against independent ground truth:
         /proc/meminfo (same source as `free -h`) and the `ps` command.
Part 2 - Load test: spawn 3 busy-loop worker processes and verify the tool
         sees CPU usage rise and correctly identifies them as top consumers.
"""
import subprocess
import sys
import time

sys.path.insert(0, ".")

from config import Config
from core.data_store import DataStore
from monitoring.cpu_monitor import CpuMonitorThread
from monitoring.memory_monitor import MemoryMonitorThread
from monitoring.process_monitor import ProcessMonitorThread


def ground_truth_meminfo():
    """Read /proc/meminfo directly (what the `free` command uses)."""
    info = {}
    with open("/proc/meminfo") as f:
        for line in f:
            parts = line.split(":")
            if len(parts) == 2:
                info[parts[0]] = int(parts[1].strip().split()[0])  # kB
    total = info["MemTotal"]
    avail = info["MemAvailable"]
    return total / 1024 ** 2, (total - avail) / total * 100.0  # kB -> GB, pct


def ground_truth_ps_count():
    """Count processes the way the `ps` command does."""
    out = subprocess.check_output(["ps", "-e", "-o", "pid="]).decode()
    return len({int(p) for p in out.split()})


def spawn_load(n_workers=3):
    """Spawn busy-loop workers so the CPU really has something to measure."""
    procs = []
    for _ in range(n_workers):
        procs.append(subprocess.Popen(
            [sys.executable, "-c", "x = 0\nwhile True: x += 1"]))
    return procs


def main():
    print("=" * 64)
    print("ACCURACY CHECK - tool vs independent ground truth")
    print("=" * 64)
    failures = 0

    store = DataStore()
    cfg = Config()
    threads = [CpuMonitorThread(store, cfg),
               MemoryMonitorThread(store, cfg),
               ProcessMonitorThread(store, cfg)]
    for t in threads:
        t.start()

    workers = spawn_load(3)
    print(f"\nSpawned 3 busy-loop workers (PIDs {', '.join(str(w.pid) for w in workers)})")
    time.sleep(4.0)  # let threads sample a few cycles under load

    snap = store.get_snapshot()

    # ---- [1] CPU rises under load -----------------------------------
    cpu_pct = snap["cpu"]["overall"]
    print(f"\n[1] CPU under load:  our tool reads {cpu_pct:.1f}%")
    cpu_ok = cpu_pct > 20.0
    print("    verdict: PASS - correctly detects the load" if cpu_ok
          else "    verdict: FAIL - CPU should be well above 20% with 3 workers")
    failures += 0 if cpu_ok else 1

    # ---- [2] Top consumer is one of our workers ---------------------
    top = snap["top_cpu"]
    top_pid = top["pid"] if top else None
    top_name = top["name"] if top else "?"
    worker_pids = {w.pid for w in workers}
    print(f"\n[2] Top CPU consumer: PID {top_pid} ({top_name})")
    top_ok = top_pid in worker_pids
    print("    verdict: PASS - it is one of our spawned workers" if top_ok
          else "    verdict: FAIL - expected one of the busy-loop workers")
    failures += 0 if top_ok else 1

    # ---- [3] Memory matches /proc/meminfo ---------------------------
    mem = snap["memory"]
    our_total = mem["total"] / 1024 ** 3
    our_pct = mem["percent"]
    gt_total, gt_pct = ground_truth_meminfo()
    diff = abs(our_pct - gt_pct)
    print(f"\n[3] Memory vs /proc/meminfo (source of `free -h`):")
    print(f"    our tool: {our_total:.2f} GB total, {our_pct:.1f}% used")
    print(f"    ground:   {gt_total:.2f} GB total, {gt_pct:.1f}% used")
    mem_ok = abs(our_total - gt_total) < 0.2 and diff < 3.0
    print(f"    verdict: {'PASS - MATCH (diff %.2f pct-points)' % diff if mem_ok else 'FAIL - MISMATCH'}")
    failures += 0 if mem_ok else 1

    # ---- [4] Process count consistent with `ps -e` ------------------
    our_count = len(snap["processes"])
    gt_count = ground_truth_ps_count()
    print(f"\n[4] Process table vs `ps -e`:")
    print(f"    our tool: {our_count} processes")
    print(f"    ground:   {gt_count} processes (ps also counts kernel threads)")
    proc_ok = 0 < our_count <= gt_count
    print(f"    verdict: {'PASS - consistent' if proc_ok else 'FAIL - MISMATCH'}")
    failures += 0 if proc_ok else 1

    # ---- [5] Sorting correctness (spot check) ----------------------
    cpus = [p["cpu_percent"] for p in snap["processes"]]
    sorted_ok = all(cpus[i] >= cpus[i + 1] for i in range(len(cpus) - 1))
    print(f"\n[5] Process table sorted by CPU% descending:")
    print(f"    verdict: {'PASS' if sorted_ok else 'FAIL - order is broken'}")
    failures += 0 if sorted_ok else 1

    # ---- cleanup ----------------------------------------------------
    for w in workers:
        w.kill()
    for t in threads:
        t.stop()
    for t in threads:
        t.join(timeout=3)

    print("\n" + "=" * 64)
    if failures == 0:
        print("RESULT: 5/5 accuracy checks PASSED")
        print("        -> the tool gives CORRECT results (verified against")
        print("           /proc/meminfo, `ps`, and real spawned load)")
    else:
        print(f"RESULT: {failures} check(s) FAILED - do not submit yet")
    print("=" * 64)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
