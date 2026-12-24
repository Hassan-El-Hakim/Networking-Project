"""RJDAP v1 compute node (worker) - Phase 2.

Phase 2 additions over the Phase 1 prototype
  * computing no longer waits for ACKs (head-of-line blocking removed; --stop-and-wait
    restores the Phase 1 behaviour for the ablation experiment)
  * adaptive result-retransmission timer (RFC 6298 estimator fed by ACK round trips,
    Karn-safe: retransmitted results never produce RTT samples)
  * HEARTBEATs come from a dedicated thread, so liveness is reported even during long computations
  * strictly one task at a time: a newer dispatch supersedes a task that has not started yet
  * bounded retries with exponential back-off -> no endless retransmission when ACKs
    are heavily delayed or lost; the hub will reassign the task if the worker gives up
  * EXEC / RETX / GAVE_UP / DUP_DISPATCH events in the packet log (used to compute
    duplicate_executions and result_retransmissions in the experiments)
  * richer per-worker summary (idle time, retransmissions, duplicate dispatches)

Example: python worker.py --id 1 --server 127.0.0.1 --port 9000
"""
import argparse
import csv
import hashlib
import os
import socket
import struct
import threading
import time
from collections import deque

from common import *


def compute(seed, start, count, bits):
    """Find the first n in [start, start+count) whose hash has `bits` leading zero bits."""
    for n in range(start, start + count):
        digest = hashlib.sha256(("%d:%d" % (seed, n)).encode()).digest()
        if int.from_bytes(digest[:4], "big") >> (32 - bits) == 0:
            return 1, n, n - start + 1
    return 0, 0, count


def main():
    ap = argparse.ArgumentParser(description="RJDAP v1 worker")
    ap.add_argument("--id", type=int, required=True)
    ap.add_argument("--server", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--compute-delay", type=float, default=0.0, help="extra ms per task")
    ap.add_argument("--max-tries", type=int, default=20,
                    help="transmissions of one result before giving up (hub reassigns)")
    ap.add_argument("--stop-and-wait", action="store_true",
                    help="Phase 1 behaviour: do not start a task while a result is unacknowledged")
    ap.add_argument("--heartbeat-interval", type=float, default=1.0,
                    help="seconds between HEARTBEATs (sent by a dedicated thread)")
    ap.add_argument("--silent-exit", type=float, default=10.0,
                    help="exit if the hub is silent for this many seconds")
    ap.add_argument("--logs", default="logs")
    ap.add_argument("--tag", default="run")
    args = ap.parse_args()

    log = PacketLog(os.path.join(args.logs, "worker%d_%s_packets.csv" % (args.id, args.tag)))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(0.02)
    server = (args.server, args.port)
    wid = args.id

    def send(msg_type, tid, attempt, payload=b"", flags=0):
        pkt = pack_msg(msg_type, wid, tid, attempt, payload, flags)
        try:
            sock.sendto(pkt, server)
        except OSError:
            pass
        log.log("TX", TYPE_NAMES[msg_type], wid, tid, attempt, len(pkt))

    def receive():
        try:
            data, _addr = sock.recvfrom(2048)
        except (socket.timeout, ConnectionResetError, BlockingIOError):
            return None
        msg = unpack_msg(data)
        if msg is None:
            log.log("RX", "BAD", wid, -1, 0, len(data), "invalid/corrupt")
            return {}                      # falsy: "a datagram arrived but it was invalid"
        else:
            log.log("RX", TYPE_NAMES.get(msg["type"], "?"), wid, msg["task_id"],
                    msg["attempt"], len(data))
        return msg

    # ---- join ----
    joined = False
    last_join = 0.0
    t_join_start = time.time()
    while not joined:
        if time.time() - last_join > 0.5:
            send(WORKER_JOIN, 0, 0)
            last_join = time.time()
        msg = receive()
        if msg and msg["type"] == HEARTBEAT and msg["flags"] & FLAG_JOIN_OK:
            joined = True
        elif time.time() - t_join_start > 60:
            print("[worker %d] could not join, exiting" % wid)
            log.close()
            return
    print("[worker %d] joined" % wid)

    # ---- main loop ----
    inbox = deque()        # (task_id, attempt, payload) waiting to be computed
    queued = set()
    cache = {}             # task_id -> result payload (never recompute a task)
    unacked = {}           # task_id -> dict(attempt, last, rto, tries) waiting for ACK_RESULT
    est = RtoEstimator(0.2, 0.1, 1.0)     # result-retransmission timer (floor 100 ms < hub's 200 ms)
    stats = {"executions": 0, "retx": 0, "gave_up": 0, "dup_dispatch": 0,
             "max_tries": 1, "bad_dispatch": 0, "stale_dropped": 0, "hub_hb": 0}
    compute_time = 0.0
    t_start = time.time()
    last_rx = time.time()
    done = False
    stop_hb = threading.Event()

    def heartbeat_loop():
        """Dedicated thread: the worker announces it is alive every interval, no matter what the
        main thread is doing (long computation, retransmissions, waiting)."""
        while not stop_hb.wait(args.heartbeat_interval):
            send(HEARTBEAT, 0, 0)

    hb_thread = threading.Thread(target=heartbeat_loop, name="heartbeat", daemon=True)
    send(HEARTBEAT, 0, 0)
    hb_thread.start()

    def send_result(tid, attempt, tries=1):
        send(TASK_RESULT, tid, attempt, cache[tid], flags=FLAG_RETX if tries > 1 else 0)
        unacked[tid] = {"attempt": attempt, "last": time.time(),
                        "rto": est.rto, "tries": tries}

    def handle(msg):
        nonlocal done, last_rx
        last_rx = time.time()
        if msg["type"] == HEARTBEAT and msg["flags"] & FLAG_DONE:
            done = True
        elif msg["type"] == HEARTBEAT:
            stats["hub_hb"] += 1                      # hub liveness beacon
        elif msg["type"] == ACK_RESULT:
            u = unacked.pop(msg["task_id"], None)
            if u and u["tries"] == 1 and msg["attempt"] == u["attempt"]:
                est.sample(time.time() - u["last"])     # Karn: first transmission only
        elif msg["type"] == TASK_DISPATCH:
            tid = msg["task_id"]
            if len(msg["payload"]) < DISPATCH_LEN:
                stats["bad_dispatch"] += 1
            elif tid in cache:
                stats["dup_dispatch"] += 1
                log.log("EVT", "DUP_DISPATCH", wid, tid, msg["attempt"], 0,
                        "cached result re-sent, no recompute")
                if tid not in unacked:
                    send_result(tid, msg["attempt"], tries=2)   # re-send, no recompute
            elif tid not in queued:
                # ONE task at a time: a newer dispatch supersedes any task still waiting.
                # (The hub only sends a new task after it has already timed out and requeued
                # the old one, so dropping the stale one is safe and avoids wasted work.)
                while inbox:
                    old = inbox.popleft()
                    queued.discard(old[0])
                    stats["stale_dropped"] += 1
                    log.log("EVT", "STALE_DROPPED", wid, old[0], old[1], 0, "superseded by task %d" % tid)
                inbox.append((tid, msg["attempt"], msg["payload"]))
                queued.add(tid)


    while not done:
        msg = receive()
        if msg:
            handle(msg)
        # Drain every datagram already waiting in the socket BEFORE choosing what to compute,
        # so a burst of dispatches (e.g. after a long computation) is seen as a whole and the
        # one-task-at-a-time rule can drop the superseded ones.
        sock.settimeout(0.0)
        try:
            for _ in range(256):
                m2 = receive()
                if m2 is None:
                    break
                if m2:
                    handle(m2)
        finally:
            sock.settimeout(0.02)

        now = time.time()
        for tid in list(unacked.keys()):
            u = unacked[tid]
            if now - u["last"] > u["rto"]:
                if u["tries"] >= args.max_tries:
                    del unacked[tid]          # give up; hub will reassign
                    stats["gave_up"] += 1
                    log.log("EVT", "GAVE_UP", wid, tid, u["attempt"], 0,
                            "after %d transmissions" % u["tries"])
                else:
                    u["tries"] += 1
                    send(TASK_RESULT, tid, u["attempt"], cache[tid], flags=FLAG_RETX)
                    stats["retx"] += 1
                    stats["max_tries"] = max(stats["max_tries"], u["tries"])
                    log.log("EVT", "RETX", wid, tid, u["attempt"], 0, "try %d" % u["tries"])
                    u["last"] = now
                    est.backoff()                  # persists until next clean ACK sample
                    u["rto"] = min(est.hi, max(est.rto, u["rto"] * 1.5))

        if inbox and (not unacked or not args.stop_and_wait):   # compute never waits for ACKs (default)
            tid, attempt, payload = inbox.popleft()
            queued.discard(tid)
            seed, start, count, bits = struct.unpack(DISPATCH_FMT, payload[:DISPATCH_LEN])
            c0 = time.time()
            found, nonce, hashes = compute(seed, start, count, bits)
            if args.compute_delay > 0:
                time.sleep(args.compute_delay / 1000.0)
            dt = time.time() - c0
            compute_time += dt
            stats["executions"] += 1
            log.log("EVT", "EXEC", wid, tid, attempt, 0, "%.3f ms" % (dt * 1000))
            cache[tid] = struct.pack(RESULT_FMT, found, nonce, hashes)
            send_result(tid, attempt)

        if time.time() - last_rx > args.silent_exit:
            print("[worker %d] server silent for %.0f s, exiting" % (wid, args.silent_exit))
            break

    stop_hb.set()
    hb_thread.join(timeout=2)
    total = time.time() - t_start
    idle_ms = (total - compute_time) * 1000
    with open(os.path.join(args.logs, "worker%d_%s_summary.csv" % (wid, args.tag)),
              "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["worker_id", "tasks_executed", "compute_time_ms", "worker_idle_time_ms",
                     "result_retransmissions", "max_transmissions_per_result", "gave_up",
                     "duplicate_dispatches_received", "final_result_rto_ms",
                     "stale_tasks_dropped", "hub_heartbeats_received"])
        wr.writerow([wid, stats["executions"], "%.1f" % (compute_time * 1000), "%.1f" % idle_ms,
                     stats["retx"], stats["max_tries"], stats["gave_up"],
                     stats["dup_dispatch"], "%.1f" % (est.rto * 1000),
                     stats["stale_dropped"], stats["hub_hb"]])
    log.close()
    print("[worker %d] finished: executed=%d compute=%.0f ms idle=%.0f ms retx=%d"
          % (wid, stats["executions"], compute_time * 1000, idle_ms, stats["retx"]))


if __name__ == "__main__":
    main()
