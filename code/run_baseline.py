"""Automated Baseline (LAN) scenario: 1 server + 4 workers, 1000 tasks, no impairment.

Usage: python run_baseline.py [--workers 4] [--tasks 1000] [--seed 42] [--port 9000]
Output goes to runs/baseline_<timestamp>_seed<seed>/
"""
import argparse
import csv
import os
import subprocess
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("--workers", type=int, default=4)
ap.add_argument("--tasks", type=int, default=1000)
ap.add_argument("--seed", type=int, default=42)
ap.add_argument("--port", type=int, default=9000)
args = ap.parse_args()

here = os.path.dirname(os.path.abspath(__file__))
run_dir = os.path.join(here, "runs", "baseline_%s_seed%d" % (time.strftime("%Y%m%d_%H%M%S"), args.seed))
os.makedirs(run_dir, exist_ok=True)
print("Python %s on %s | output: %s" % (sys.version.split()[0], sys.platform, run_dir))

server = subprocess.Popen([sys.executable, os.path.join(here, "server.py"),
                           "--expect", str(args.workers), "--tasks", str(args.tasks),
                           "--seed", str(args.seed), "--port", str(args.port),
                           "--out", run_dir, "--tag", "baseline"])
time.sleep(0.5)
procs = []
for i in range(1, args.workers + 1):
    procs.append(subprocess.Popen([sys.executable, os.path.join(here, "worker.py"),
                                   "--id", str(i), "--port", str(args.port),
                                   "--logs", run_dir, "--tag", "baseline"]))

server.wait()
for p in procs:
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()

with open(os.path.join(run_dir, "summary_baseline.csv")) as f:
    row = next(csv.DictReader(f))
print("\n=== Baseline result ===")
for k, v in row.items():
    print("%-28s %s" % (k, v))
ok = (row["tasks_completed"] == row["tasks_total"]
      and row["duplicate_results_dropped"] == "0" and row["reassigned_task_count"] == "0")
print("\nBASELINE %s" % ("PASS: all tasks done, zero duplicates" if ok else "CHECK: see logs"))
sys.exit(0 if ok else 1)
