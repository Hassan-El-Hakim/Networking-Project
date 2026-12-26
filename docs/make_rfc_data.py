"""Builds rfc_data.json (the numbers quoted in the Mini-RFC and report) from results/."""
import csv, glob, json, os, statistics as st

R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results")
rows = list(csv.DictReader(open(os.path.join(R, "all_runs.csv"))))
KEYS = ["total_completion_time_s", "reassigned_task_count", "duplicate_results_dropped",
        "worker_idle_time_ms_mean", "duplicate_executions", "timeouts", "result_retransmissions",
        "bad_packets", "max_transmissions_per_result", "redispatch_events", "dispatches_total",
        "corrupt_in_capture"]
EXTRA = ["kill_to_first_timeout_ms", "kill_to_declared_dead_s", "tasks_done_by_killed_worker",
         "tasks_moved_off_killed_worker", "total_completion_time_s"]


def mmm(v):
    v = [float(x) for x in v if x not in ("", None)]
    return [min(v), st.median(v), max(v)] if v else None


out = {}
for sc in dict.fromkeys(r["scenario"] for r in rows):
    out[sc] = {k: mmm([r.get(k) for r in rows if r["scenario"] == sc]) for k in KEYS}
for name, sc in (("crash_extra", "worker_crash"), ("dead_extra", "worker_crash_dead")):
    out[name] = {k: mmm([r.get(k) for r in rows if r["scenario"] == sc]) for k in EXTRA}
    out[name] = {k: v for k, v in out[name].items() if v}

# Worker-seconds the hub spent waiting in severe_loss: on timeouts, and on results that were
# repaired by a worker retransmission (> 50 ms) before the hub timer fired.
to, rep = [], []
for d in glob.glob(os.path.join(R, "raw", "severe_loss", "rep*")):
    pend, a, b = {}, [], []
    for r in csv.DictReader(open(os.path.join(d, "server_severe_loss_packets.csv"))):
        k, t = (r["task_id"], r["worker_id"]), float(r["timestamp"])
        if r["direction"] == "TX" and r["type"] == "TASK_DISPATCH":
            pend[k] = t
        elif r["type"] == "TIMEOUT" and k in pend:
            a.append(t - pend.pop(k))
        elif r["direction"] == "RX" and r["type"] == "TASK_RESULT" and k in pend:
            w = t - pend.pop(k)
            if w > 0.05:
                b.append(w)
    to.append(sum(a))
    rep.append(sum(b))
out["stall"] = {"timeout_s": st.median(to), "repair_s": st.median(rep)}


def split(sc):
    n = {w: [] for w in range(1, 5)}
    for d in glob.glob(os.path.join(R, "raw", sc, "rep*")):
        ids = [int(r["worker_id"]) for r in csv.DictReader(open(os.path.join(d, "tasks_%s.csv" % sc)))]
        for w in n:
            n[w].append(ids.count(w))
    return n


def final_rto(sc):
    return mmm([next(csv.DictReader(open(f)))["final_result_rto_ms"]
                for f in glob.glob(os.path.join(R, "raw", sc, "rep*", "worker*_summary.csv"))])


out["split"] = {sc: split(sc) for sc in ("baseline", "delayed_acks", "worker_crash", "severe_loss")}
out["final_rto"] = {sc: final_rto(sc) for sc in ("baseline", "delayed_acks")}
out["n_runs"] = len(rows)
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "rfc_data.json"), "w"), indent=1)
print("rfc_data.json written from %d runs" % len(rows))
