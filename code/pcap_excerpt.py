"""pcap_excerpt.py - print an annotated, time-ordered trace of ONE task from a run directory.

Merges three sources so that recovery behaviour is visible even though a pcap never contains
packets that netem dropped:
    * capture_<tag>.pcap   delivered datagrams (what tcpdump shows),
    * proxy_<tag>.csv      datagrams dropped / corrupted / duplicated by the proxy backend,
    * server_<tag>_packets.csv   hub events (TIMEOUT, REDISPATCH, DUPLICATE_DROPPED).

  python pcap_excerpt.py --run ../results/raw/severe_loss/rep1_* --auto lost_ack
  python pcap_excerpt.py --run <run_dir> --task 406
"""
import argparse
import csv
import glob
import os
import sys

from pcap_tools import read_pcap, describe


def load(run):
    info_tag = os.path.basename(os.path.dirname(os.path.abspath(run)))
    return info_tag


def timeline(run, task):
    tag = load(run)
    ev = []   # (epoch, source, text)
    pc = os.path.join(run, "capture_%s.pcap" % tag)
    if os.path.exists(pc):
        for ts, sip, sp, dip, dp, payload in read_pcap(pc):
            msg, line = describe(payload)
            if msg is not None and msg["task_id"] == task and msg["type"] in (2, 3, 4):
                d = "W->H" if dip.endswith(".1") and dp != sp and sip != "10.0.0.1" else "H->W"
                ev.append((ts, "pcap ", "%s  %s" % (d, line)))
    pr = os.path.join(run, "proxy_%s.csv" % tag)
    if os.path.exists(pr):
        with open(pr) as f:
            for r in csv.DictReader(f):
                if int(r["task_id"]) == task and r["type"] in ("TASK_DISPATCH", "TASK_RESULT", "ACK_RESULT") \
                        and r["action"] in ("DROP", "CORRUPT", "DUP"):
                    d = "W->H" if r["direction"] == "up" else "H->W"
                    ev.append((float(r["t_in"]), "netem", "%s  %-13s worker=%s  ** %s **" % (
                        d, r["type"], r["worker_id"], {"DROP": "DROPPED by netem",
                        "CORRUPT": "CORRUPTED by netem", "DUP": "DUPLICATED by netem"}[r["action"]])))
    sv = os.path.join(run, "server_%s_packets.csv" % tag)
    with open(sv) as f:
        for r in csv.DictReader(f):
            if r["direction"] == "EVT" and int(r["task_id"]) == task:
                ev.append((float(r["timestamp"]), "hub  ", "EVENT %s worker=%s attempt=%s %s" % (
                    r["type"], r["worker_id"], r["attempt"], r["note"])))
    wd = glob.glob(os.path.join(run, "worker*_%s_packets.csv" % tag))
    for p in wd:
        with open(p) as f:
            for r in csv.DictReader(f):
                if r["direction"] == "EVT" and int(r["task_id"]) == task and r["type"] in ("EXEC", "RETX"):
                    ev.append((float(r["timestamp"]), "wkr  ", "EVENT %s worker=%s attempt=%s %s" % (
                        r["type"], r["worker_id"], r["attempt"], r["note"])))
    ev.sort()
    return ev


def find_task(run, kind):
    tag = load(run)
    if kind == "reassign":
        with open(os.path.join(run, "tasks_%s.csv" % tag)) as f:
            for r in csv.DictReader(f):
                if int(r["redispatches"]) >= 1 and len(set(r["workers_tried"].split(">"))) > 1:
                    return int(r["task_id"])
    elif kind == "lost_ack":
        # a task whose result was retransmitted by a worker AND dropped duplicate at the hub
        dup = set()
        with open(os.path.join(run, "server_%s_packets.csv" % tag)) as f:
            for r in csv.DictReader(f):
                if r["type"] == "DUPLICATE_DROPPED":
                    dup.add(int(r["task_id"]))
        prx = os.path.join(run, "proxy_%s.csv" % tag)
        acks = set()
        if os.path.exists(prx):
            with open(prx) as f:
                for r in csv.DictReader(f):
                    if r["type"] == "ACK_RESULT" and r["action"] == "DROP":
                        acks.add(int(r["task_id"]))
        both = sorted(dup & acks) or sorted(dup)
        if both:
            return both[0]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--task", type=int)
    ap.add_argument("--auto", choices=["lost_ack", "reassign"])
    a = ap.parse_args()
    run = a.run
    task = a.task if a.task is not None else find_task(run, a.auto or "reassign")
    if task is None:
        sys.exit("no matching task found")
    ev = timeline(run, task)
    t0 = ev[0][0]
    print("Task %d in %s" % (task, os.path.basename(os.path.abspath(run))))
    for t, src, txt in ev:
        print("%9.3f ms  [%s] %s" % ((t - t0) * 1000, src, txt))


if __name__ == "__main__":
    main()
