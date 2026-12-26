"""aggregate.py - turn raw run directories into metrics, summaries and an acceptance report.

  python aggregate.py [--raw ../results/raw] [--out ../results]

Writes
  all_runs.csv            one row per run, every metric
  scenario_summary.csv    scenario x metric -> n, min, median, max  (min/median/max over repeats)
  acceptance_report.txt   PASS/FAIL per run against the project's acceptance criteria
"""
import argparse
import csv
import glob
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


from common import unpack_msg
from pcap_tools import read_pcap


def read_rows(path):
    try:
        with open(path, newline="") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


def collect_run(run_dir):
    """Compute all metrics of one run directory (works on partial / crashed runs)."""
    info = json.load(open(os.path.join(run_dir, "run_info.json")))
    tag = info["scenario"]
    nworkers = info["workers"]
    summ = read_rows(os.path.join(run_dir, "summary_%s.csv" % tag))
    s = summ[0] if summ else {}
    tasks = read_rows(os.path.join(run_dir, "tasks_%s.csv" % tag))
    m = {"scenario": tag, "rep": info["rep"], "seed": info["seed"], "backend": info["backend"],
         "run_dir": os.path.basename(run_dir)}
    num = lambda k, d=0: float(s[k]) if s.get(k) not in (None, "") else d
    m["tasks_total"] = int(num("tasks_total", info["tasks"]))
    m["tasks_completed"] = int(num("tasks_completed"))
    m["completion_pct"] = round(100.0 * m["tasks_completed"] / max(1, m["tasks_total"]), 2)
    m["total_completion_time_s"] = num("total_completion_time_s")
    for k in ("reassigned_task_count", "redispatch_events", "max_redispatches_per_task",
              "duplicate_results_dropped", "timeouts", "bad_packets", "bad_results",
              "workers_probation_events", "workers_dead_events", "workers_revived_events",
              "dispatches_total", "results_received", "bytes_tx", "bytes_rx"):
        m[k] = int(num(k))
    m["aborted"] = s.get("aborted", "") if s else "no summary"
    ids = [r["task_id"] for r in tasks]
    m["tasks_counted_once"] = int(len(ids) == len(set(ids)) == m["tasks_completed"] and bool(ids))

    # ---- worker side ----
    execs, retx, maxtry, gave_up, idle, dupdisp = [], 0, 1, 0, [], 0
    for i in range(1, nworkers + 1):
        for r in read_rows(os.path.join(run_dir, "worker%d_%s_packets.csv" % (i, tag))):
            if r["direction"] == "EVT":
                if r["type"] == "EXEC":
                    execs.append(int(r["task_id"]))
                elif r["type"] == "RETX":
                    retx += 1
                    maxtry = max(maxtry, int(r["note"].split()[-1]))
                elif r["type"] == "GAVE_UP":
                    gave_up += 1
                elif r["type"] == "DUP_DISPATCH":
                    dupdisp += 1
        ws = read_rows(os.path.join(run_dir, "worker%d_%s_summary.csv" % (i, tag)))
        if ws:
            idle.append(float(ws[0]["worker_idle_time_ms"]))
    m["executions_total"] = len(execs)
    m["unique_tasks_executed"] = len(set(execs))
    m["duplicate_executions"] = len(execs) - len(set(execs))
    m["result_retransmissions"] = retx
    m["max_transmissions_per_result"] = maxtry
    m["gave_up"] = gave_up
    m["duplicate_dispatches_received"] = dupdisp
    m["worker_summaries"] = len(idle)
    m["worker_idle_time_ms_mean"] = round(statistics.mean(idle), 1) if idle else ""
    m["worker_idle_time_ms_max"] = round(max(idle), 1) if idle else ""
    codes = info.get("worker_exit_codes", {})
    m["workers_clean_exit"] = sum(1 for v in codes.values() if v == 0)

    # ---- crash metrics ----
    kw = info.get("killed_worker")
    m["killed_worker"] = kw or ""
    if kw:
        m["tasks_done_by_killed_worker"] = sum(1 for r in tasks if int(r["worker_id"]) == kw)
        m["tasks_moved_off_killed_worker"] = sum(
            1 for r in tasks if r["workers_tried"].split(">")[0] == str(kw)
            and int(r["worker_id"]) != kw)
        det = dead = ""
        for r in read_rows(os.path.join(run_dir, "server_%s_packets.csv" % tag)):
            if r["direction"] == "EVT" and int(r["worker_id"]) == kw:
                t = float(r["timestamp"]) - info["kill_epoch"]
                if t < 0:
                    continue
                if r["type"] == "TIMEOUT" and det == "":
                    det = round(t * 1000, 1)
                if r["type"] == "WORKER_DEAD" and dead == "":
                    dead = round(t, 2)
        m["kill_to_first_timeout_ms"] = det
        m["kill_to_declared_dead_s"] = dead
    # ---- proxy side ----
    pst = os.path.join(run_dir, "proxy_%s_stats.json" % tag)
    if os.path.exists(pst):
        st = json.load(open(pst))["stats"]
        for d in ("up", "down"):
            m["proxy_%s_dropped" % d] = st[d]["dropped"]
            m["proxy_%s_rx" % d] = st[d]["rx"]
            m["proxy_%s_corrupted" % d] = st[d]["corrupted"]
            m["proxy_%s_duplicated" % d] = st[d]["duplicated"]
    cap = os.path.join(run_dir, "capture_%s.pcap" % tag)
    m["pcap"] = int(os.path.exists(cap))
    # Datagrams on the wire that fail RJDAP validation.  With real netem the kernel's UDP
    # checksum drops them before the application, so bad_packets alone cannot see them.
    m["corrupt_in_capture"] = sum(1 for p in read_pcap(cap) if unpack_msg(p[5]) is None) if m["pcap"] else ""
    return m


def check(m):
    """Acceptance criteria from the project description. Returns list of (ok, text)."""
    sc = m["scenario"]
    r = []
    full = m["tasks_completed"] == m["tasks_total"]
    r.append((full, "all %d tasks completed (%d)" % (m["tasks_total"], m["tasks_completed"])))
    r.append((bool(m["tasks_counted_once"]), "every task result registered exactly once"))
    if sc in ("baseline", "baseline_direct"):
        r.append((m["duplicate_executions"] == 0, "zero duplicate executions (%d)" % m["duplicate_executions"]))
        r.append((m["duplicate_results_dropped"] == 0 and m["reassigned_task_count"] == 0,
                  "no duplicates dropped / no reassignment"))
    elif sc == "worker_crash":
        r.append((m["killed_worker"] != "", "worker 1 hard-killed mid-run"))
        r.append((m["tasks_moved_off_killed_worker"] >= 1 if m["killed_worker"] else False,
                  "pending task(s) reassigned to workers 2/3/4 (%s)" % m.get("tasks_moved_off_killed_worker")))
        r.append((m.get("kill_to_first_timeout_ms", "") != "",
                  "hub detected the timeout (%s ms after kill)" % m.get("kill_to_first_timeout_ms")))
    elif sc == "worker_crash_dead":
        r.append((m["killed_worker"] != "", "worker 1 hard-killed mid-run"))
        r.append((m["tasks_moved_off_killed_worker"] >= 1 if m["killed_worker"] else False,
                  "pending task(s) reassigned (%s)" % m.get("tasks_moved_off_killed_worker")))
        d = m.get("kill_to_declared_dead_s", "")
        r.append((d != "" and 2.5 <= float(d) <= 4.5, "hub declared worker 1 DEAD %s s after the kill (expected 3-4 s)" % d))
    elif sc == "severe_loss" or sc.startswith("sweep_loss_1") or sc.startswith("sweep_loss_2"):
        if sc == "severe_loss":
            r.append((m["duplicate_results_dropped"] >= 1,
                      "duplicate-suppression triggered (%d dropped, none counted twice)" % m["duplicate_results_dropped"]))
    elif sc == "delayed_acks":
        r.append((m["gave_up"] == 0, "no worker gave up retransmitting"))
        r.append((m["max_transmissions_per_result"] <= 5,
                  "retransmissions bounded (max %d transmissions of one result)" % m["max_transmissions_per_result"]))
        r.append((m["workers_clean_exit"] == m["worker_summaries"] and m["worker_summaries"] >= 4,
                  "all workers exited cleanly (%d summaries)" % m["worker_summaries"]))
    elif sc == "robustness":
        seen = m["corrupt_in_capture"] or 0
        r.append((seen > 0 or m["bad_packets"] > 0,
                  "corruption injected and rejected (%d invalid datagrams in capture, %d reached the hub)"
                  % (seen, m["bad_packets"])))
    return r


def median_range(vals):
    vals = [float(v) for v in vals if v not in ("", None)]
    if not vals:
        return None
    return len(vals), min(vals), statistics.median(vals), max(vals)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "..", "results", "raw"))
    ap.add_argument("--out", default=os.path.join(HERE, "..", "results"))
    ap.add_argument("--backend", choices=["tc", "proxy"], help="use only runs from this backend")
    a = ap.parse_args()
    runs = []
    for d in sorted(glob.glob(os.path.join(a.raw, "*", "rep*"))):
        if os.path.exists(os.path.join(d, "run_info.json")):
            m = collect_run(d)
            if a.backend and m["backend"] not in (a.backend, "none"):   # "none" = baseline_direct
                continue
            json.dump(m, open(os.path.join(d, "metrics.json"), "w"), indent=1)
            runs.append(m)
    if not runs:
        sys.exit("no runs found under %s" % a.raw)
    if {"tc", "proxy"} <= {m["backend"] for m in runs}:
        sys.exit("tc and proxy runs are mixed: choose one with --backend tc or --backend proxy")
    os.makedirs(a.out, exist_ok=True)
    cols = []
    for m in runs:
        for k in m:
            if k not in cols:
                cols.append(k)
    with open(os.path.join(a.out, "all_runs.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(runs)

    metrics = ["total_completion_time_s", "reassigned_task_count", "redispatch_events",
               "duplicate_results_dropped", "timeouts", "worker_idle_time_ms_mean",
               "duplicate_executions", "result_retransmissions", "bad_packets", "dispatches_total",
               "corrupt_in_capture"]
    scen = []
    for m in runs:
        if m["scenario"] not in scen:
            scen.append(m["scenario"])
    with open(os.path.join(a.out, "scenario_summary.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "backend", "metric", "n", "min", "median", "max"])
        for sc in scen:
            rs = [m for m in runs if m["scenario"] == sc]
            for k in metrics:
                mr = median_range([m.get(k, "") for m in rs])
                if mr:
                    w.writerow([sc, rs[0]["backend"], k, mr[0], "%.3f" % mr[1], "%.3f" % mr[2], "%.3f" % mr[3]])

    lines, npass, ntot = [], 0, 0
    for sc in scen:
        rs = [m for m in runs if m["scenario"] == sc]
        lines.append("== %s  (backend=%s, %d runs) ==" % (sc, rs[0]["backend"], len(rs)))
        for m in rs:
            res = check(m)
            ok = all(x[0] for x in res)
            npass += ok
            ntot += 1
            lines.append("  rep%d  %s   time=%.3fs  reassigned=%d  dup_dropped=%d  timeouts=%d  dup_exec=%d"
                         % (m["rep"], "PASS" if ok else "FAIL", m["total_completion_time_s"],
                            m["reassigned_task_count"], m["duplicate_results_dropped"],
                            m["timeouts"], m["duplicate_executions"]))
            for good, txt in res:
                if not good:
                    lines.append("        FAILED CHECK: " + txt)
        if sc in ("baseline", "worker_crash", "severe_loss", "delayed_acks", "robustness", "baseline_direct"):
            for txt in [x[1] for x in check(rs[0])]:
                lines.append("        criterion: " + txt)
    lines.append("")
    lines.append("TOTAL: %d / %d runs passed their acceptance criteria" % (npass, ntot))
    open(os.path.join(a.out, "acceptance_report.txt"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()