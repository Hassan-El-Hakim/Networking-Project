"""RJDAP v1 command hub (server).

Example: python server.py --expect 4 --tasks 1000 --out results --tag baseline
"""
import argparse
import csv
import os
import socket
import struct
import time
from collections import deque

from common import *


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def main():
    ap = argparse.ArgumentParser(description="RJDAP v1 command hub")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--tasks", type=int, default=1000)
    ap.add_argument("--count", type=int, default=2000, help="hashes per task")
    ap.add_argument("--bits", type=int, default=12, help="leading zero bits = hit")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--expect", type=int, default=4, help="workers to wait for")
    ap.add_argument("--min-rto", type=float, default=0.2, help="initial/min timeout (s)")
    ap.add_argument("--max-rto", type=float, default=2.0)
    ap.add_argument("--dead-after", type=float, default=3.0)
    ap.add_argument("--join-wait", type=float, default=60.0)
    ap.add_argument("--out", default="results")
    ap.add_argument("--tag", default="run")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    log = PacketLog(os.path.join(args.out, "server_%s_packets.csv" % args.tag))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.host, args.port))
    sock.settimeout(0.01)

    workers = {}              # worker_id -> state dict
    queue = deque(range(args.tasks))
    attempts = [0] * args.tasks
    completed = {}            # task_id -> (worker_id, ANSWERED attempt, found, nonce)
    history = [[] for _ in range(args.tasks)]   # task_id -> worker ids, one per dispatch
    pending = {}              # (task_id, worker_id) -> (sent_time, attempt)
    stats = {"duplicates": 0, "timeouts": 0, "bad_packets": 0,
             "rtt_used": 0, "rtt_skipped": 0}
    start_time = None
    boot = time.time()

    def send(msg_type, wid, tid, attempt, addr, payload=b"", flags=0):
        pkt = pack_msg(msg_type, wid, tid, attempt, payload, flags)
        try:
            sock.sendto(pkt, addr)
        except OSError:
            pass
        log.log("TX", TYPE_NAMES[msg_type], wid, tid, attempt, len(pkt))

    def next_task():
        while queue:
            t = queue.popleft()
            if t not in completed:
                return t
        return None

    def dispatch(wid, t):
        w = workers[wid]
        attempts[t] += 1
        history[t].append(wid)
        payload = struct.pack(DISPATCH_FMT, args.seed, t * args.count,
                              args.count, args.bits)
        send(TASK_DISPATCH, wid, t, attempts[t], w["addr"], payload)
        pending[(t, wid)] = (time.time(), attempts[t])
        w["busy"] = t
        if attempts[t] > 1:
            log.log("EVT", "REDISPATCH", wid, t, attempts[t], 0,
                    "dispatch #%d, earlier workers=%s" % (
                        attempts[t], ">".join(map(str, history[t][:-1]))))

    def update_rto(w, rtt):
        if w["srtt"] is None:
            w["srtt"], w["rttvar"] = rtt, rtt / 2
        else:
            w["rttvar"] = 0.75 * w["rttvar"] + 0.25 * abs(w["srtt"] - rtt)
            w["srtt"] = 0.875 * w["srtt"] + 0.125 * rtt
        w["rto"] = clamp(w["srtt"] + 4 * w["rttvar"], args.min_rto, args.max_rto)

    print("[server] listening on %s:%d, waiting for %d workers"
          % (args.host, args.port, args.expect))

    while len(completed) < args.tasks:
        now = time.time()
        if start_time is None and now - boot > args.join_wait:
            print("[server] not enough workers joined, aborting")
            return

        try:
            data, addr = sock.recvfrom(2048)
            msg = unpack_msg(data)
            if msg is None:
                stats["bad_packets"] += 1
                log.log("RX", "BAD", -1, -1, 0, len(data), "invalid/corrupt")
            else:
                mt, wid, tid = msg["type"], msg["worker_id"], msg["task_id"]
                log.log("RX", TYPE_NAMES.get(mt, "?"), wid, tid, msg["attempt"], len(data))
                if mt == WORKER_JOIN:
                    if wid not in workers:
                        workers[wid] = {"addr": addr, "last_seen": now, "alive": True,
                                        "busy": None, "srtt": None, "rttvar": None,
                                        "rto": args.min_rto}
                        print("[server] worker %d joined from %s:%d" % (wid, addr[0], addr[1]))
                    else:
                        workers[wid]["addr"] = addr
                        workers[wid]["last_seen"] = now
                        workers[wid]["alive"] = True
                    send(HEARTBEAT, wid, 0, 0, addr, flags=FLAG_JOIN_OK)
                elif wid in workers:
                    w = workers[wid]
                    w["last_seen"] = now
                    w["alive"] = True
                    if mt == TASK_RESULT:
                        found, nonce, _hashes = struct.unpack(RESULT_FMT, msg["payload"][:13])
                        send(ACK_RESULT, wid, tid, msg["attempt"], w["addr"])
                        if tid in completed:
                            stats["duplicates"] += 1
                            log.log("EVT", "DUPLICATE_DROPPED", wid, tid, msg["attempt"], 0)
                        elif 0 <= tid < args.tasks:
                            completed[tid] = (wid, msg["attempt"], found, nonce)
                        sample = pending.pop((tid, wid), None)
                        if sample:
                            # Karn's rule: use the RTT only if it is unambiguous, i.e.
                            #  - this worker was sent this task exactly once,
                            #  - the reply echoes that dispatch's attempt number,
                            #  - the worker did not flag it as a retransmitted result.
                            clean = (0 <= tid < args.tasks
                                     and history[tid].count(wid) == 1
                                     and msg["attempt"] == sample[1]
                                     and not (msg["flags"] & FLAG_RETX))
                            if clean:
                                update_rto(w, now - sample[0])
                                stats["rtt_used"] += 1
                            else:
                                stats["rtt_skipped"] += 1
                        if w["busy"] == tid:
                            w["busy"] = None
        except socket.timeout:
            pass
        except ConnectionResetError:
            pass

        now = time.time()
        for key in list(pending.keys()):
            tid, wid = key
            sent, att = pending[key]
            w = workers[wid]
            if now - sent > w["rto"]:
                del pending[key]
                if w["busy"] == tid:
                    w["busy"] = None
                w["rto"] = min(args.max_rto, w["rto"] * 2)
                stats["timeouts"] += 1
                log.log("EVT", "TIMEOUT", wid, tid, att, 0, "rto_now=%.3f" % w["rto"])
                if tid not in completed:
                    queue.appendleft(tid)

        for w in workers.values():
            if w["alive"] and now - w["last_seen"] > args.dead_after:
                w["alive"] = False

        if len(workers) >= args.expect:
            for wid, w in workers.items():
                if w["alive"] and w["busy"] is None:
                    t = next_task()
                    if t is None:
                        break
                    if start_time is None:
                        start_time = time.time()
                    dispatch(wid, t)

    total = time.time() - start_time
    for _ in range(10):   # tell workers to stop (repeated in case of loss)
        for wid, w in workers.items():
            send(HEARTBEAT, wid, 0, 0, w["addr"], flags=FLAG_DONE)
        time.sleep(0.05)

    redisp = [max(0, attempts[t] - 1) for t in range(args.tasks)]   # per-task re-dispatches
    reassigned_tasks = sum(1 for t in range(args.tasks) if len(set(history[t])) > 1)
    with open(os.path.join(args.out, "tasks_%s.csv" % args.tag), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["task_id", "worker_id", "answered_attempt", "total_dispatches",
                     "redispatches", "workers_tried", "found", "nonce"])
        for t in sorted(completed):
            wid_, ans_att, found, nonce = completed[t]
            wr.writerow([t, wid_, ans_att, attempts[t], redisp[t],
                         ">".join(map(str, history[t])), found, nonce])
    hist = {}
    for r in redisp:
        hist[r] = hist.get(r, 0) + 1
    with open(os.path.join(args.out, "redispatch_histogram_%s.csv" % args.tag), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["redispatches", "task_count"])
        for r in range(max(redisp) + 1):
            wr.writerow([r, hist.get(r, 0)])
    with open(os.path.join(args.out, "summary_%s.csv" % args.tag), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["tasks_total", "tasks_completed", "total_completion_time_s",
                     "reassigned_task_count", "redispatch_events", "max_redispatches_per_task",
                     "duplicate_results_dropped", "timeouts", "bad_packets",
                     "rtt_samples_used", "rtt_samples_skipped"])
        wr.writerow([args.tasks, len(completed), "%.3f" % total, reassigned_tasks,
                     sum(redisp), max(redisp), stats["duplicates"], stats["timeouts"],
                     stats["bad_packets"], stats["rtt_used"], stats["rtt_skipped"]])
    log.close()
    print("[server] done: %d/%d tasks in %.3f s | reassigned_tasks=%d redispatch_events=%d "
          "max_per_task=%d duplicates_dropped=%d"
          % (len(completed), args.tasks, total, reassigned_tasks, sum(redisp),
             max(redisp), stats["duplicates"]))


if __name__ == "__main__":
    main()
