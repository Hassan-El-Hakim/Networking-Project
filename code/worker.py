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


def compute(seed, start, count, bits): #the worker tests numbers one by one until it finds a lucky one.
    """Find the first n in [start, start+count) whose hash has `bits` leading zero bits."""
    for n in range(start, start + count):
        digest = hashlib.sha256(("%d:%d" % (seed, n)).encode()).digest()
        #Make the fingerprint. For number 4,000 this builds the text "42:4000", turns it into bytes with .encode(), and scrambles it with SHA-256 into 32 bytes.
        if int.from_bytes(digest[:4], "big") >> (32 - bits) == 0:
        #digest[:4] takes the first 4 bytes, which is 32 bits.
        #int.from_bytes(..., "big") reads them as one number.
        #>> (32 - bits) shifts right by 20, leaving only the first 12 bits.
        #== 0 asks whether those 12 bits are all zero.
            return 1, n, n - start + 1
        #report three things: found (1), which number, and how many you tested.
    return 0, 0, count
    #not found (0), no number (0), and all 2,000 tested.


def main():
    ap = argparse.ArgumentParser(description="RJDAP v1 worker")
    ap.add_argument("--id", type=int, required=True)
    ap.add_argument("--server", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--compute-delay", type=float, default=0.0, help="extra ms per task")
    ap.add_argument("--max-tries", type=int, default=20,
                    help="transmissions of one result before giving up (hub reassigns)")
    ap.add_argument("--result-rto", type=float, default=0.2,
                    help="starting result timeout in seconds")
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
    bad = {"packets": 0}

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
            bad["packets"] += 1
            log.log("RX", "BAD", wid, -1, 0, len(data), "invalid/corrupt")
            return {}                      # falsy: "a datagram arrived but it was invalid"
        else:
            log.log("RX", TYPE_NAMES.get(msg["type"], "?"), wid, msg["task_id"],
                    msg["attempt"], len(data))
        return msg

    # ---- join ----
    #the worker keeps saying "I'm here" until the server answers
    joined = False
    last_join = 0.0
    t_join_start = time.time()
    while not joined:
        if time.time() - last_join > 0.5:
            send(WORKER_JOIN, 0, 0)
            #The two zeros are the task ID and attempt number, since there's no task yet.
            last_join = time.time()
        msg = receive()
        if msg and msg["type"] == HEARTBEAT and msg["flags"] & FLAG_JOIN_OK:
            joined = True
        elif time.time() - t_join_start > 60:
            print("[worker %d] could not join, exiting" % wid)
            log.close()
            return
        #After 60 seconds without success, give up: print why, close the log file and end the program.
    print("[worker %d] joined" % wid)

    # ---- main loop ----
    inbox = deque()        # (task_id, attempt, payload) waiting to be computed
    queued = set()
    cache = {}             # task_id -> result payload (never recompute a task)
    unacked = {}           # task_id -> dict(attempt, last, rto, tries) waiting for ACK_RESULT
    est = RtoEstimator(args.result_rto, 0.1, 1.0)    #how much time to wait for the server to catch the answer before sending it again
    #0.2 (init): the first wait is 200 ms, before anything has been measured.
    #0.1 (lo): never wait less than 100 ms.
    #1.0 (hi): never wait more than 1 second.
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
    #each valid message from the server comes here, and it decides what to do with it.
    def handle(msg):
        nonlocal done, last_rx
        #nonlocal lets this inner function change two variables that belong to main
        last_rx = time.time()
        #last_rx records when you last heard from the server, so the worker can quit if it stays silent for too long
        if msg["type"] == HEARTBEAT and msg["flags"] & FLAG_DONE:
            done = True
        elif msg["type"] == HEARTBEAT:
            stats["hub_hb"] += 1                      # hub liveness beacon
        elif msg["type"] == ACK_RESULT:
            u = unacked.pop(msg["task_id"], None)
            #After a resend you can't tell which copy was confirmed, so that time is ignored (Karn's rule).
            if u and u["tries"] == 1 and msg["attempt"] == u["attempt"]:
                est.sample(time.time() - u["last"])

        elif msg["type"] == TASK_DISPATCH:
            tid = msg["task_id"]
            if len(msg["payload"]) < DISPATCH_LEN:
                stats["bad_dispatch"] += 1
            #If the job sheet is shorter than 17 bytes, it's incomplete, so count it and ignore it.
            elif tid in cache:
                stats["dup_dispatch"] += 1 #don't redo it
                log.log("EVT", "DUP_DISPATCH", wid, tid, msg["attempt"], 0,
                        "cached result re-sent, no recompute")
                if tid not in unacked:
                    send_result(tid, msg["attempt"], tries=2)   # re-send, no recompute
                    #If the answer is still awaiting confirmation, the resend timer will handle it.
            elif tid not in queued:
                #It's a new job. First throw out any job still waiting to be started, because the server has moved on from it.
                while inbox:
                    old = inbox.popleft()
                    queued.discard(old[0])
                    stats["stale_dropped"] += 1
                    log.log("EVT", "STALE_DROPPED", wid, old[0], old[1], 0, "superseded by task %d" % tid)
                inbox.append((tid, msg["attempt"], msg["payload"]))
                queued.add(tid)

    while not done:  # until the server says all jobs are finished
        msg = receive()  # wait up to 0.02 s for a message
        if msg:  # skip None (nothing) and {} (damaged)
            handle(msg)  # sort it
        sock.settimeout(0.0)  # stop waiting: only take what's already there
        try:
            for _ in range(256):  # at most 256, so this can't run forever
                m2 = receive()
                if m2 is None:  # nothing left
                    break
                if m2:  # skip damaged ones
                    handle(m2)
        finally:  # runs even if an error occurs
            sock.settimeout(0.02)  # go back to the short wait

        now = time.time()
        for tid in list(unacked.keys()):  # a copy, because entries may be deleted
            u = unacked[tid]
            if now - u["last"] > u["rto"]:  # waited too long for the ACK
                if u["tries"] >= args.max_tries:
                    del unacked[tid]  # give up
                    stats["gave_up"] += 1  # count it, then log it
                    log.log("EVT", "GAVE_UP", wid, tid, u["attempt"], 0,
                            "after %d transmissions" % u["tries"])
                else:
                    u["tries"] += 1
                    send(TASK_RESULT, tid, u["attempt"], cache[tid], flags=FLAG_RETX)
                    # resend the saved answer, marked as a resend
                    stats["retx"] += 1
                    stats["max_tries"] = max(stats["max_tries"], u["tries"])
                    log.log("EVT", "RETX", wid, tid, u["attempt"], 0, "try %d" % u["tries"])
                    u["last"] = now  # restart this answer's timer
                    est.backoff()  # be more patient from now on
                    u["rto"] = min(est.hi, max(est.rto, u["rto"] * 1.5))
                    # wait longer, up to a maximum

         #If there's a job in the tray, take it out.
        if inbox and (not unacked or not args.stop_and_wait):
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
            #Too much silence, so leave the loop.
            print("[worker %d] server silent for %.0f s, exiting" % (wid, args.silent_exit))
            break

    stop_hb.set()
    hb_thread.join(timeout=2)
    #Stop sending your regular "I'm alive" notes.
    total = time.time() - t_start
    idle_ms = (total - compute_time) * 1000
    with open(os.path.join(args.logs, "worker%d_%s_summary.csv" % (wid, args.tag)),
              "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["worker_id", "tasks_executed", "compute_time_ms", "worker_idle_time_ms",
                     "result_retransmissions", "max_transmissions_per_result", "gave_up",
                     "duplicate_dispatches_received", "final_result_rto_ms",
                     "stale_tasks_dropped", "hub_heartbeats_received", "invalid_datagrams"])
        wr.writerow([wid, stats["executions"], "%.1f" % (compute_time * 1000), "%.1f" % idle_ms,
                     stats["retx"], stats["max_tries"], stats["gave_up"],
                     stats["dup_dispatch"], "%.1f" % (est.rto * 1000),
                     stats["stale_dropped"], stats["hub_hb"], bad["packets"]])
    log.close()
    print("[worker %d] finished: executed=%d compute=%.0f ms idle=%.0f ms retx=%d"
          % (wid, stats["executions"], compute_time * 1000, idle_ms, stats["retx"]))


if __name__ == "__main__":
    main()
