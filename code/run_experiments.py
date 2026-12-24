"""run_experiments.py - reproducible RJDAP experiment runner (Phase 2).

Runs every required test scenario (Baseline, Worker Crash, Severe Loss, Delayed ACKs) plus
two extras (loss sweep for the Loss-vs-Reassignment plot, robustness = duplication+corruption),
repeats each one N times (default 5) and stores raw outputs per run in

    <out>/<scenario>/rep<k>_seed<S>_<YYYYmmdd-HHMMSS>/
        server_*_packets.csv, worker*_packets.csv, tasks_*.csv, summary_*.csv, progress_*.csv,
        capture_*.pcap, proxy_*.csv (proxy backend), run_info.json, events.csv, *.out

IMPAIRMENT BACKENDS (--impair)
  tc     real Linux `tc qdisc ... netem` on --iface (default lo) + tcpdump pcap. Needs root.
         This is the backend the course TAs use. Loss is applied in both directions; the
         Delayed-ACK scenario delays only packets leaving the hub (u32 filter on sport).
  proxy  netem_proxy.py, a user-space equivalent with the same parameters, per direction,
         plus its own pcap. Works everywhere (Windows, WSL, containers, no root).
  none   no impairment, no proxy (direct loopback).
  auto   tc if running as root on Linux with `tc` installed, otherwise proxy.

Usage examples
  sudo python3 run_experiments.py --impair tc                  # full graded run
  python3 run_experiments.py --impair proxy --reps 5           # same, no root needed
  python3 run_experiments.py --scenarios baseline --reps 1     # quick check
  python3 run_experiments.py --list                            # show scenarios + tc commands
"""
import argparse
import csv
import json
import os
import platform
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

SWEEP = [0, 2, 5, 10, 15, 20]
RTO_SWEEP = [100, 200, 400, 800]


def build_scenarios():
    sc = {
        "baseline": dict(desc="Baseline (LAN): no impairment", up={}, down={}),
        "worker_crash": dict(desc="Worker Crash: hard-kill worker 1 mid-run (SIGKILL)",
                             up={}, down={}, kill_worker=1, kill_at=0.4),
        "severe_loss": dict(desc="Severe Loss: netem loss 10% (both directions)",
                            up={"loss": 10}, down={"loss": 10}),
        "delayed_acks": dict(desc="Delayed ACKs: netem delay 150ms on hub outbound",
                             up={}, down={"delay": 150}),
        "worker_crash_dead": dict(desc="Worker Crash (long): worker 1 killed at 20%, run lasts > 3 s so the hub declares it DEAD",
                                  up={}, down={}, kill_worker=1, kill_at=0.2, worker_args=["--compute-delay", "20"]),
        "robustness": dict(desc="Extra: loss 5% + duplicate 5% + corrupt 2% (both directions)",
                           up={"loss": 5, "dup": 5, "corrupt": 2},
                           down={"loss": 5, "dup": 5, "corrupt": 2}),
        "baseline_direct": dict(desc="Reference: baseline on direct loopback (no proxy/tc)",
                                up={}, down={}, force_backend="none"),
    }
    sc["severe_loss_sw"] = dict(desc="Ablation: severe loss with Phase-1 stop-and-wait workers",
                                up={"loss": 10}, down={"loss": 10}, worker_args=["--stop-and-wait"])
    for ms in RTO_SWEEP:
        sc["rto_%03dms" % ms] = dict(desc="Timeout study: 10%% loss, hub min-RTO %d ms" % ms,
                                     up={"loss": 10}, down={"loss": 10}, min_rto=ms / 1000.0)
    for p in SWEEP:
        sc["sweep_loss_%02d" % p] = dict(desc="Loss sweep: netem loss %d%%" % p,
                                         up={"loss": p} if p else {}, down={"loss": p} if p else {})
    return sc


REQUIRED = ["baseline", "worker_crash", "severe_loss", "delayed_acks"]


def netem_args(c):
    a = []
    if c.get("delay"):
        a += ["delay", "%gms" % c["delay"]] + (["%gms" % c["jitter"]] if c.get("jitter") else [])
    if c.get("loss"):
        a += ["loss", "%g%%" % c["loss"]]
    if c.get("dup"):
        a += ["duplicate", "%g%%" % c["dup"]]
    if c.get("corrupt"):
        a += ["corrupt", "%g%%" % c["corrupt"]]
    return a


def tc_commands(sc, iface, server_port):
    """Return (apply_cmds, cleanup_cmds) as lists of argv lists."""
    up, down = sc["up"], sc["down"]
    clean = [["tc", "qdisc", "del", "dev", iface, "root"]]
    if not up and not down:
        return [], []
    if up == down:
        return [["tc", "qdisc", "add", "dev", iface, "root", "netem"] + netem_args(down)], clean
    if not up:      # hub-outbound only: classify by UDP source port = hub port
        return [
            ["tc", "qdisc", "add", "dev", iface, "root", "handle", "1:", "prio"],
            ["tc", "qdisc", "add", "dev", iface, "parent", "1:3", "handle", "30:", "netem"]
            + netem_args(down),
            ["tc", "filter", "add", "dev", iface, "protocol", "ip", "parent", "1:0", "prio", "3",
             "u32", "match", "ip", "sport", str(server_port), "0xffff", "flowid", "1:3"],
        ], clean
    raise ValueError("unsupported asymmetric configuration for tc")


def proxy_args(sc):
    a = []
    for d in ("up", "down"):
        for k, v in sc[d].items():
            a += ["--%s-%s" % (d, k), str(v)]
    return a


def resolve_backend(requested):
    can_tc = (sys.platform.startswith("linux") and shutil.which("tc")
              and hasattr(os, "geteuid") and os.geteuid() == 0)
    if requested == "auto":
        return "tc" if can_tc else "proxy"
    if requested == "tc" and not can_tc:
        sys.exit("--impair tc needs Linux, root and the `tc` binary (iproute2). "
                 "Use --impair proxy, or run with sudo on Linux.")
    return requested


class LogTail:
    """Incrementally reads new lines appended to a CSV log."""

    def __init__(self, path):
        self.path, self.pos, self.buf = path, 0, ""

    def lines(self):
        try:
            with open(self.path, "r") as f:
                f.seek(self.pos)
                chunk = f.read()
                self.pos = f.tell()
        except FileNotFoundError:
            return []
        self.buf += chunk
        parts = self.buf.split("\n")
        self.buf = parts.pop()
        return parts


def run_one(name, sc, rep, args, backend, out_root):
    seed = args.seed
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_dir = os.path.join(out_root, name, "rep%d_seed%d_%s" % (rep, seed, stamp))
    os.makedirs(run_dir, exist_ok=True)
    tag = name
    sport, pport = args.port, args.proxy_port
    if sc.get("force_backend"):
        backend = sc["force_backend"]
    impaired = bool(sc["up"] or sc["down"])
    use_proxy = backend == "proxy"
    worker_port = pport if use_proxy else sport
    py = sys.executable
    procs, files = {}, []
    events = []
    info = {"scenario": name, "description": sc["desc"], "rep": rep, "seed": seed,
            "backend": backend, "impair_up": sc["up"], "impair_down": sc["down"],
            "tasks": args.tasks, "workers": args.workers, "python": sys.version.split()[0],
            "platform": platform.platform(), "start": stamp, "cpu_count": os.cpu_count()}

    def popen(label, cmd):
        f = open(os.path.join(run_dir, label + ".out"), "w")
        files.append(f)
        procs[label] = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=HERE)
        return procs[label]

    tc_cleanup = []
    t_launch = None
    stop_file = os.path.join(run_dir, "proxy.stop")
    try:
        # ---- network impairment ----
        if backend == "tc":
            apply_cmds, tc_cleanup = tc_commands(sc, args.iface, sport)
            subprocess.run(["tc", "qdisc", "del", "dev", args.iface, "root"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            info["tc_commands"] = [" ".join(c) for c in apply_cmds]
            for c in apply_cmds:
                events.append((time.time(), "tc", " ".join(c)))
                subprocess.run(c, check=True)
            if shutil.which("tcpdump"):
                popen("tcpdump", ["tcpdump", "-i", args.iface, "-U", "-n", "-w",
                                  os.path.join(run_dir, "capture_%s.pcap" % tag),
                                  "udp", "and", "port", str(sport)])
                time.sleep(0.5)
            else:
                events.append((time.time(), "warn", "tcpdump not found - no pcap for this run"))
        elif use_proxy:
            cmd = [py, "netem_proxy.py", "--listen-port", str(pport), "--server-port", str(sport),
                   "--seed", str(1000 + rep), "--pcap", os.path.join(run_dir, "capture_%s.pcap" % tag),
                   "--log", os.path.join(run_dir, "proxy_%s.csv" % tag),
                   "--stats", os.path.join(run_dir, "proxy_%s_stats.json" % tag),
                   "--stop-file", stop_file] + proxy_args(sc)
            info["proxy_command"] = " ".join(cmd)
            popen("proxy", cmd)
            time.sleep(0.4)
            if shutil.which("tcpdump") and hasattr(os, "geteuid") and os.geteuid() == 0:
                # supplementary REAL capture of both legs (worker<->proxy and proxy<->hub) on lo
                popen("tcpdump", ["tcpdump", "-i", "lo", "-U", "-n", "-w",
                                  os.path.join(run_dir, "capture_lo_%s.pcap" % tag), "udp", "and",
                                  "(", "port", str(sport), "or", "port", str(pport), ")"])
                time.sleep(0.4)

        # ---- hub + workers ----
        popen("server", [py, "server.py", "--expect", str(args.workers), "--tasks", str(args.tasks),
                         "--seed", str(seed), "--port", str(sport), "--out", run_dir, "--tag", tag,
                         "--max-runtime", str(args.max_runtime)]
              + (["--min-rto", str(sc["min_rto"])] if sc.get("min_rto") else []))
        time.sleep(0.5)
        t_launch = time.time()
        for i in range(1, args.workers + 1):
            popen("worker%d" % i, [py, "worker.py", "--id", str(i), "--port", str(worker_port),
                                   "--logs", run_dir, "--tag", tag] + sc.get("worker_args", []))

        # ---- fault injection: hard kill ----
        killed = False
        if sc.get("kill_worker"):
            kw = sc["kill_worker"]
            tail = LogTail(os.path.join(run_dir, "server_%s_packets.csv" % tag))
            acks, armed = 0, False
            thresh = int(sc["kill_at"] * args.tasks)
            while procs["server"].poll() is None and not killed:
                for ln in tail.lines():
                    if ",TX,ACK_RESULT," in ln:
                        acks += 1
                        armed = armed or acks >= thresh
                    elif armed and ",TX,TASK_DISPATCH,%d," % kw in ln:
                        procs["worker%d" % kw].kill()          # SIGKILL / TerminateProcess
                        events.append((time.time(), "kill", "worker %d hard-killed after %d acks, "
                                       "right after a TASK_DISPATCH to it" % (kw, acks)))
                        info["killed_worker"] = kw
                        info["kill_epoch"] = time.time()
                        killed = True
                        break
                time.sleep(0.0005)
            if not killed:
                events.append((time.time(), "warn", "server finished before the kill trigger fired"))

        # ---- wait for completion ----
        try:
            procs["server"].wait(timeout=args.max_runtime + 60)
        except subprocess.TimeoutExpired:
            procs["server"].kill()
            events.append((time.time(), "warn", "server wall-clock timeout"))
        codes = {}
        for i in range(1, args.workers + 1):
            p = procs["worker%d" % i]
            try:
                p.wait(timeout=15)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                events.append((time.time(), "warn", "worker %d had to be killed at teardown" % i))
            codes[i] = p.returncode
        info["worker_exit_codes"] = codes
        info["server_exit_code"] = procs["server"].returncode
    finally:
        for lbl, p in procs.items():
            if lbl in ("proxy", "tcpdump"):
                continue
            if p.poll() is None:
                p.kill()
        if "proxy" in procs:
            open(stop_file, "w").close()
            try:
                procs["proxy"].wait(timeout=10)
            except subprocess.TimeoutExpired:
                procs["proxy"].kill()
        if "tcpdump" in procs:
            time.sleep(0.3)
            procs["tcpdump"].terminate()
            try:
                procs["tcpdump"].wait(timeout=5)
            except subprocess.TimeoutExpired:
                procs["tcpdump"].kill()
        for c in tc_cleanup:
            subprocess.run(c, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for f in files:
            f.close()
        if os.path.exists(stop_file):
            os.remove(stop_file)
        info["wall_s"] = round(time.time() - t_launch, 2) if t_launch else None
        with open(os.path.join(run_dir, "run_info.json"), "w") as f:
            json.dump(info, f, indent=1)
        with open(os.path.join(run_dir, "events.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["epoch", "kind", "detail"])
            for e in events:
                w.writerow(["%.6f" % e[0], e[1], e[2]])
    return run_dir


def main():
    ap = argparse.ArgumentParser(description="RJDAP experiment runner")
    ap.add_argument("--scenarios", default=",".join(REQUIRED),
                    help="comma list, or 'required', 'sweep' (loss sweep), 'rto' (timeout study), 'all'. Default: the 4 required")
    ap.add_argument("--reps", type=int, default=5, help="repetitions per scenario (>=5 required)")
    ap.add_argument("--impair", default="auto", choices=["auto", "tc", "proxy", "none"])
    ap.add_argument("--iface", default="lo", help="interface for --impair tc")
    ap.add_argument("--tasks", type=int, default=1000)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=42, help="task-set seed (same for all reps)")
    ap.add_argument("--port", type=int, default=9000, help="hub UDP port")
    ap.add_argument("--proxy-port", type=int, default=9100)
    ap.add_argument("--max-runtime", type=float, default=240.0)
    ap.add_argument("--out", default=os.path.join(HERE, "..", "results", "raw"))
    ap.add_argument("--list", action="store_true", help="print scenarios and tc commands, then exit")
    args = ap.parse_args()

    scen = build_scenarios()
    names = args.scenarios
    if names == "required":
        names = ",".join(REQUIRED)
    elif names == "sweep":
        names = ",".join(k for k in scen if k.startswith("sweep_"))
    elif names == "rto":
        names = ",".join(k for k in scen if k.startswith("rto_"))
    elif names == "all":
        names = ",".join(scen)
    names = [n.strip() for n in names.split(",") if n.strip()]
    for n in names:
        if n not in scen:
            sys.exit("unknown scenario %r; choose from %s" % (n, ", ".join(scen)))

    if args.list:
        for n, s in scen.items():
            print("%-16s %s" % (n, s["desc"]))
            try:
                for c in tc_commands(s, args.iface, args.port)[0]:
                    print("    sudo " + " ".join(c))
            except ValueError:
                pass
            if s["up"] or s["down"]:
                print("    proxy: python netem_proxy.py " + " ".join(proxy_args(s)))
        return

    backend = resolve_backend(args.impair)
    out_root = os.path.abspath(args.out)
    os.makedirs(out_root, exist_ok=True)
    print("backend=%s  reps=%d  scenarios=%s  out=%s" % (backend, args.reps, names, out_root))
    for n in names:
        for rep in range(1, args.reps + 1):
            t0 = time.time()
            d = run_one(n, scen[n], rep, args, backend, out_root)
            try:
                from aggregate import collect_run
                m = collect_run(d)
                with open(os.path.join(d, "metrics.json"), "w") as f:
                    json.dump(m, f, indent=1)
                print("%-16s rep%d  %5.1fs wall | completed %s/%s in %ss | reassigned=%s dup_dropped=%s "
                      "timeouts=%s dup_exec=%s" % (n, rep, time.time() - t0, m["tasks_completed"],
                      m["tasks_total"], m["total_completion_time_s"], m["reassigned_task_count"],
                      m["duplicate_results_dropped"], m["timeouts"], m["duplicate_executions"]))
            except Exception as e:      # keep going; aggregate.py can be re-run later
                print("%-16s rep%d  finished (metrics failed: %r)" % (n, rep, e))


if __name__ == "__main__":
    main()
