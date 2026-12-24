"""demo.py - one-command live demo for the presentation video.

  python3 demo.py                     # 200 tasks, 10 % loss: watch loss recovery, then see it in the pcap
  python3 demo.py --scenario worker_crash
  python3 demo.py --scenario delayed_acks --tasks 40

It runs the hub, 4 workers and the impairment proxy, prints the key numbers and then prints two annotated
traces extracted from the capture (a lost ACK and a reassignment) - the 'pcap excerpt that illustrates
retransmission or recovery' required for the video.
"""
import argparse
import json
import os
import sys
import time

import run_experiments as rx
import pcap_excerpt as px
from aggregate import collect_run, check

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="severe_loss", choices=["baseline", "worker_crash", "severe_loss", "delayed_acks", "robustness"])
    ap.add_argument("--tasks", type=int, default=200)
    ap.add_argument("--out", default=os.path.join(HERE, "..", "results", "demo"))
    a = ap.parse_args()
    sc = rx.build_scenarios()[a.scenario]
    args = argparse.Namespace(seed=42, port=9000, proxy_port=9100, tasks=a.tasks, workers=4, max_runtime=120.0, iface="lo")
    print("=== RJDAP demo: %s ===" % sc["desc"])
    t0 = time.time()
    run_dir = rx.run_one(a.scenario, sc, 1, args, "proxy", os.path.abspath(a.out))
    m = collect_run(run_dir)
    json.dump(m, open(os.path.join(run_dir, "metrics.json"), "w"), indent=1)
    print("\nfinished in %.1f s wall" % (time.time() - t0))
    print("tasks completed        : %d / %d" % (m["tasks_completed"], m["tasks_total"]))
    print("completion time        : %.2f s" % m["total_completion_time_s"])
    print("reassigned tasks       : %d" % m["reassigned_task_count"])
    print("duplicate results drop : %d   (never counted twice: %s)" % (m["duplicate_results_dropped"], bool(m["tasks_counted_once"])))
    print("timeouts / retransmits : %d / %d" % (m["timeouts"], m["result_retransmissions"]))
    print("\nrun directory:", run_dir)
    for kind in ("lost_ack", "reassign"):
        t = px.find_task(run_dir, kind)
        if t is not None:
            print("\n--- annotated trace (%s) ---" % kind)
            ev = px.timeline(run_dir, t)
            t_first = ev[0][0]
            print("Task %d" % t)
            for ts, src, txt in ev:
                print("%9.3f ms  [%s] %s" % ((ts - t_first) * 1000, src, txt))


if __name__ == "__main__":
    main()
