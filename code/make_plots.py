"""make_plots.py - reproduce every plot in the report from the raw CSVs (matplotlib + stdlib).

  python make_plots.py [--raw ../results/raw] [--results ../results]

Reads  results/all_runs.csv (written by aggregate.py) and run directories under results/raw.
Writes results/plots/*.png.  Every bar/point shows the MEDIAN of the repeats; whiskers/bands
show min..max (the project asks for min/median/max over >= 5 runs).
"""
import argparse
import csv
import glob
import json
import os
import statistics
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker

HERE = os.path.dirname(os.path.abspath(__file__))
plt.rcParams.update({"figure.dpi": 130, "font.size": 9, "axes.grid": True, "grid.alpha": 0.3,
                     "axes.spines.top": False, "axes.spines.right": False})
C = {"blue": "#1f5fa8", "orange": "#d9741a", "green": "#2a8f5b", "red": "#c0392b", "grey": "#666666"}


def load_runs(path):
    with open(path) as f:
        rows = list(csv.DictReader(f))
    return rows


def vals(rows, scen, key):
    out = []
    for r in rows:
        if r["scenario"] == scen and r.get(key, "") != "":
            out.append(float(r[key]))
    return out


def stat(v):
    return (min(v), statistics.median(v), max(v)) if v else (None, None, None)


def errbar(ax, x, v, color, **kw):
    lo, md, hi = stat(v)
    if md is None:
        return
    ax.errorbar([x], [md], yerr=[[md - lo], [hi - md]], fmt="o", color=color, capsize=4, **kw)


def fig_required(rows, out):
    scs = [("baseline", "Baseline\n(LAN)"), ("worker_crash", "Worker\ncrash"),
           ("severe_loss", "Severe loss\n(10 %)"), ("delayed_acks", "Delayed ACKs\n(150 ms)")]
    scs = [s for s in scs if vals(rows, s[0], "total_completion_time_s")]
    fig, axes = plt.subplots(1, 4, figsize=(11, 3.3))
    spec = [("total_completion_time_s", "Completion time of 1,000 tasks (s)", True),
            ("reassigned_task_count", "reassigned_task_count", False),
            ("duplicate_results_dropped", "duplicate_results_dropped", False),
            ("worker_idle_time_ms_mean", "worker_idle_time_ms (mean/worker)", True)]
    for ax, (k, title, log) in zip(axes, spec):
        for i, (s, lab) in enumerate(scs):
            v = vals(rows, s, k)
            ax.scatter([i] * len(v), v, s=14, color=C["grey"], alpha=0.5, zorder=2)
            errbar(ax, i, v, C["blue"], zorder=3)
        ax.set_xticks(range(len(scs)))
        ax.set_xticklabels([l for _, l in scs], fontsize=7)
        ax.set_title(title, fontsize=8)
        if log:
            ax.set_yscale("log")
            ax.yaxis.set_major_formatter(matplotlib.ticker.ScalarFormatter())
            ax.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
        else:
            ax.set_ylim(bottom=0)
    fig.suptitle("Required scenarios - median (blue) with min..max whiskers, grey = individual runs", fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig1_required_scenarios.png"))
    plt.close(fig)


def fig_loss(rows, out):
    levels = sorted(int(r["scenario"].split("_")[-1]) for r in rows if r["scenario"].startswith("sweep_loss_"))
    levels = sorted(set(levels))
    if not levels:
        return
    spec = [("total_completion_time_s", "Completion time (s)", "fig2_loss_vs_completion_time.png"),
            ("reassigned_task_count", "reassigned_task_count", "fig3_loss_vs_reassignments.png"),
            ("duplicate_results_dropped", "duplicate_results_dropped", "fig4_loss_vs_duplicates_dropped.png"),
            ("duplicate_executions", "duplicate executions (tasks computed twice)", "fig5_loss_vs_duplicate_executions.png")]
    for k, ylab, fn in spec:
        fig, ax = plt.subplots(figsize=(4.6, 3.2))
        xs, mds, los, his = [], [], [], []
        for p in levels:
            v = vals(rows, "sweep_loss_%02d" % p, k)
            if v:
                lo, md, hi = stat(v)
                xs.append(p); mds.append(md); los.append(lo); his.append(hi)
                ax.scatter([p] * len(v), v, s=10, color=C["grey"], alpha=0.5)
        ax.plot(xs, mds, "-o", color=C["blue"], label="median")
        ax.fill_between(xs, los, his, color=C["blue"], alpha=0.18, label="min..max")
        ax.set_xlabel("netem packet loss (%, both directions)")
        ax.set_ylabel(ylab)
        ax.set_ylim(bottom=0)
        ax.legend(fontsize=7)
        fig.tight_layout()
        fig.savefig(os.path.join(out, fn))
        plt.close(fig)


def fig_rto(rows, out):
    names = sorted([r["scenario"] for r in rows if r["scenario"].startswith("rto_")])
    names = sorted(set(names), key=lambda s: int(s[4:-2]))
    if not names:
        return
    xs = [int(n[4:-2]) for n in names]
    spec = [("total_completion_time_s", "Completion time (s)"), ("timeouts", "hub timeouts"),
            ("duplicate_executions", "duplicate executions")]
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.1))
    for ax, (k, lab) in zip(axes, spec):
        for x, n in zip(xs, names):
            v = vals(rows, n, k)
            ax.scatter([x] * len(v), v, s=10, color=C["grey"], alpha=0.5)
        mds = [stat(vals(rows, n, k))[1] for n in names]
        los = [stat(vals(rows, n, k))[0] for n in names]
        his = [stat(vals(rows, n, k))[2] for n in names]
        ax.plot(xs, mds, "-o", color=C["orange"])
        ax.fill_between(xs, los, his, color=C["orange"], alpha=0.18)
        ax.set_xscale("log")
        ax.set_xticks(xs)
        ax.set_xticklabels([str(x) for x in xs])
        ax.set_xlabel("hub minimum RTO (ms)")
        ax.set_ylabel(lab)
        ax.set_ylim(bottom=0)
    fig.suptitle("Timeout study at 10 % loss: a short RTO recovers faster but causes more redundant work", fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig6_rto_study.png"))
    plt.close(fig)


def fig_ablation(rows, out):
    a, b = "severe_loss", "severe_loss_sw"
    if not vals(rows, b, "total_completion_time_s"):
        return
    spec = [("total_completion_time_s", "Completion time (s)"), ("duplicate_executions", "duplicate executions"),
            ("duplicate_results_dropped", "duplicate_results_dropped")]
    fig, axes = plt.subplots(1, 3, figsize=(9, 3))
    for ax, (k, lab) in zip(axes, spec):
        for i, (s, name, col) in enumerate([(b, "Phase 1:\nstop-and-wait", C["red"]),
                                            (a, "Phase 2:\nnon-blocking", C["green"])]):
            v = vals(rows, s, k)
            ax.scatter([i] * len(v), v, s=12, color=C["grey"], alpha=0.5)
            errbar(ax, i, v, col)
        ax.set_xticks([0, 1]); ax.set_xticklabels(["Phase 1:\nstop-and-wait", "Phase 2:\nnon-blocking"], fontsize=8)
        ax.set_xlim(-0.5, 1.5)
        ax.set_ylim(bottom=0)
        ax.set_title(lab, fontsize=8)
    fig.suptitle("Ablation at 10 % loss: removing head-of-line blocking at the worker", fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig7_ablation_blocking.png"))
    plt.close(fig)


def fig_crash(raw, out, scen="worker_crash", fname="fig8_crash_timeline.png"):
    runs = sorted(glob.glob(os.path.join(raw, scen, "rep*")))
    if not runs:
        return
    run = runs[0]
    info = json.load(open(os.path.join(run, "run_info.json")))
    prog = list(csv.DictReader(open(os.path.join(run, "progress_%s.csv" % scen))))
    first = None
    for r in csv.DictReader(open(os.path.join(run, "server_%s_packets.csv" % scen))):
        if r["type"] == "TASK_DISPATCH" and r["direction"] == "TX":
            first = float(r["timestamp"]); break
    t_kill = info.get("kill_epoch", None)
    t_kill = (t_kill - first) if (t_kill and first) else None
    fig, ax = plt.subplots(figsize=(6.4, 3.4))
    cols = {1: C["red"], 2: C["blue"], 3: C["green"], 4: C["orange"]}
    for w in (1, 2, 3, 4):
        ts = [float(r["t_s"]) for r in prog if int(r["worker_id"]) == w]
        ax.step(ts, range(1, len(ts) + 1), where="post", color=cols[w], label="worker %d" % w)
    ts_all = sorted(float(r["t_s"]) for r in prog)
    ax.step(ts_all, range(1, len(ts_all) + 1), where="post", color="black", lw=1.6, label="total")
    if t_kill is not None:
        ax.axvline(t_kill, color=C["red"], ls="--")
        ax.annotate("worker 1 hard-killed", (t_kill, 0.9 * max(len(ts_all), 1)), rotation=90, va="top", ha="right", fontsize=8, color=C["red"])
    ax.set_xlabel("time since first dispatch (s)")
    ax.set_ylabel("results registered at hub (cumulative)")
    ax.legend(fontsize=7, loc="upper left")
    ax.set_title("%s (%s): the other workers absorb the load; no task lost" % (scen, os.path.basename(run).split("_")[0]), fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(out, fname))
    plt.close(fig)


def fig_hist(raw, out):
    hist = {}
    n = 0
    for d in glob.glob(os.path.join(raw, "severe_loss", "rep*")):
        p = os.path.join(d, "redispatch_histogram_severe_loss.csv")
        if os.path.exists(p):
            n += 1
            for r in csv.DictReader(open(p)):
                hist[int(r["redispatches"])] = hist.get(int(r["redispatches"]), 0) + int(r["task_count"])
    if not hist:
        return
    ks = sorted(hist)
    fig, ax = plt.subplots(figsize=(4.6, 3.1))
    ax.bar(ks, [hist[k] / n for k in ks], color=C["blue"])
    ax.set_yscale("log")
    ax.set_xlabel("re-dispatches of a task")
    ax.set_ylabel("tasks (mean per run, log)")
    ax.set_xticks(ks)
    ax.set_title("Re-dispatches per task at 10 %% loss (%d runs)" % n, fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig9_redispatch_histogram.png"))
    plt.close(fig)


def fig_slowdown(rows, out):
    base = vals(rows, "baseline", "total_completion_time_s")
    if not base:
        return
    b = statistics.median(base)
    names = [("baseline", "Baseline"), ("worker_crash", "Worker crash"), ("robustness", "Robustness\n(5% loss+dup+corrupt)"),
             ("severe_loss", "Severe loss\n(10%)"), ("delayed_acks", "Delayed ACKs\n(150 ms)")]
    fig, ax = plt.subplots(figsize=(6.2, 3.2))
    for i, (s_, lab) in enumerate(names):
        v = [x / b for x in vals(rows, s_, "total_completion_time_s")]
        if not v:
            continue
        lo, md, hi = stat(v)
        ax.bar(i, md, color=C["blue"], alpha=0.75)
        ax.errorbar([i], [md], yerr=[[md - lo], [hi - md]], color="black", capsize=4)
        ax.text(i, hi * 1.05, "%.1fx" % md, ha="center", fontsize=8)
    ax.set_xticks(range(len(names)))
    ax.set_xticklabels([n[1] for n in names], fontsize=7)
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(matplotlib.ticker.ScalarFormatter())
    ax.set_ylabel("completion time / baseline median")
    ax.set_title("Slowdown relative to the baseline (median, min..max)", fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig10_slowdown_vs_baseline.png"))
    plt.close(fig)


def fig_overhead(rows, out):
    levels = sorted(set(int(r["scenario"].split("_")[-1]) for r in rows if r["scenario"].startswith("sweep_loss_")))
    if not levels:
        return
    fig, ax = plt.subplots(figsize=(5.2, 3.2))
    series = [("extra dispatches (dispatches_total - tasks)", "dispatches_total", -1000, C["blue"]),
              ("result retransmissions", "result_retransmissions", 0, C["orange"]),
              ("duplicate results dropped", "duplicate_results_dropped", 0, C["green"]),
              ("duplicate executions", "duplicate_executions", 0, C["red"])]
    for lab, k, off, col in series:
        md = [statistics.median(vals(rows, "sweep_loss_%02d" % p, k)) + off for p in levels]
        ax.plot(levels, md, "-o", color=col, label=lab, ms=4)
    ax.set_xlabel("netem packet loss (%, both directions)")
    ax.set_ylabel("events per 1,000 tasks (median of 5)")
    ax.legend(fontsize=6.5)
    ax.set_title("Protocol overhead caused by loss", fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig11_overhead_vs_loss.png"))
    plt.close(fig)


def fig_share(raw, out):
    scs = [("baseline", "Baseline"), ("worker_crash", "Worker crash"), ("severe_loss", "Severe loss"), ("delayed_acks", "Delayed ACKs")]
    data = {}
    for sc, _ in scs:
        per = []
        for d in glob.glob(os.path.join(raw, sc, "rep*")):
            cnt = {1: 0, 2: 0, 3: 0, 4: 0}
            with open(os.path.join(d, "tasks_%s.csv" % sc)) as f:
                for r in csv.DictReader(f):
                    cnt[int(r["worker_id"])] += 1
            per.append(cnt)
        data[sc] = per
    if not data["baseline"]:
        return
    fig, ax = plt.subplots(figsize=(6.2, 3.0))
    cols = {1: C["red"], 2: C["blue"], 3: C["green"], 4: C["orange"]}
    for j, w in enumerate((1, 2, 3, 4)):
        for i, (sc, lab) in enumerate(scs):
            v = [p[w] for p in data[sc]]
            md = statistics.median(v)
            ax.bar(i + (j - 1.5) * 0.19, md, 0.18, color=cols[w], label="worker %d" % w if i == 0 else None)
            ax.errorbar([i + (j - 1.5) * 0.19], [md], yerr=[[md - min(v)], [max(v) - md]], color="black", capsize=2, lw=0.8)
    ax.set_xticks(range(len(scs)))
    ax.set_xticklabels([l for _, l in scs])
    ax.set_ylabel("tasks whose result was registered")
    ax.legend(fontsize=7, ncol=4, loc="upper center")
    ax.set_ylim(0, 340)
    ax.set_title("Tasks completed per worker (median, min..max of 5 runs)", fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig12_tasks_per_worker.png"))
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "..", "results", "raw"))
    ap.add_argument("--results", default=os.path.join(HERE, "..", "results"))
    a = ap.parse_args()
    csv_path = os.path.join(a.results, "all_runs.csv")
    if not os.path.exists(csv_path):
        sys.exit("run aggregate.py first (all_runs.csv missing)")
    rows = load_runs(csv_path)
    out = os.path.join(a.results, "plots")
    os.makedirs(out, exist_ok=True)
    fig_required(rows, out)
    fig_loss(rows, out)
    fig_rto(rows, out)
    fig_ablation(rows, out)
    fig_crash(a.raw, out)
    fig_crash(a.raw, out, "worker_crash_dead", "fig8b_crash_dead_timeline.png")
    fig_slowdown(rows, out)
    fig_overhead(rows, out)
    fig_share(a.raw, out)
    fig_hist(a.raw, out)
    print("plots written to", os.path.abspath(out))


if __name__ == "__main__":
    main()
