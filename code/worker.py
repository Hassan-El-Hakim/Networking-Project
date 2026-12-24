"""RJDAP v1 compute node (worker).

Example: python worker.py --id 1 --server 127.0.0.1 --port 9000
"""
import argparse
import csv
import hashlib
import os
import socket
import struct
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
        except (socket.timeout, ConnectionResetError):
            return None
        msg = unpack_msg(data)
        if msg is None:
            log.log("RX", "BAD", wid, -1, 0, len(data), "invalid/corrupt")
        else:
            log.log("RX", TYPE_NAMES.get(msg["type"], "?"), wid, msg["task_id"],
                    msg["attempt"], len(data))
        return msg

    # ---- join ----
    joined = False
    last_join = 0.0
    while not joined:
        if time.time() - last_join > 0.5:
            send(WORKER_JOIN, 0, 0)
            last_join = time.time()
        msg = receive()
        if msg and msg["type"] == HEARTBEAT and msg["flags"] & FLAG_JOIN_OK:
            joined = True
    print("[worker %d] joined" % wid)

    # ---- main loop ----
    inbox = deque()        # (task_id, attempt, payload) waiting to be computed
    queued = set()
    cache = {}             # task_id -> result payload (never recompute a task)
    unacked = {}           # task_id -> dict(pkt info) waiting for ACK_RESULT
    executions = 0
    compute_time = 0.0
    t_start = time.time()
    last_hb = 0.0
    last_rx = time.time()
    done = False

    def send_result(tid, attempt, tries=1, retx=False):
        send(TASK_RESULT, tid, attempt, cache[tid],
             flags=FLAG_RETX if retx else 0)
        unacked[tid] = {"attempt": attempt, "last": time.time(),
                        "rto": 0.2, "tries": tries}

    while not done:
        now = time.time()
        if now - last_hb >= 1.0:
            send(HEARTBEAT, 0, 0)
            last_hb = now

        msg = receive()
        if msg:
            last_rx = time.time()
            if msg["type"] == HEARTBEAT and msg["flags"] & FLAG_DONE:
                done = True
            elif msg["type"] == ACK_RESULT:
                unacked.pop(msg["task_id"], None)
            elif msg["type"] == TASK_DISPATCH:
                tid = msg["task_id"]
                if tid in cache:
                    if tid not in unacked:
                        send_result(tid, msg["attempt"], retx=True)   # re-send, no recompute
                elif tid not in queued:
                    inbox.append((tid, msg["attempt"], msg["payload"]))
                    queued.add(tid)

        now = time.time()
        for tid in list(unacked.keys()):
            u = unacked[tid]
            if now - u["last"] > u["rto"]:
                if u["tries"] >= 20:
                    del unacked[tid]          # give up; server will reassign
                else:
                    send(TASK_RESULT, tid, u["attempt"], cache[tid], flags=FLAG_RETX)
                    u["last"] = now
                    u["tries"] += 1
                    u["rto"] = min(1.0, u["rto"] * 1.5)

        if inbox and not unacked:             # stop-and-wait per worker
            tid, attempt, payload = inbox.popleft()
            queued.discard(tid)
            seed, start, count, bits = struct.unpack(DISPATCH_FMT, payload[:17])
            c0 = time.time()
            found, nonce, hashes = compute(seed, start, count, bits)
            if args.compute_delay > 0:
                time.sleep(args.compute_delay / 1000.0)
            compute_time += time.time() - c0
            executions += 1
            cache[tid] = struct.pack(RESULT_FMT, found, nonce, hashes)
            send_result(tid, attempt)

        if time.time() - last_rx > 10:
            print("[worker %d] server silent for 10 s, exiting" % wid)
            break

    total = time.time() - t_start
    idle_ms = (total - compute_time) * 1000
    with open(os.path.join(args.logs, "worker%d_%s_summary.csv" % (wid, args.tag)),
              "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["worker_id", "tasks_executed", "compute_time_ms", "worker_idle_time_ms"])
        wr.writerow([wid, executions, "%.1f" % (compute_time * 1000), "%.1f" % idle_ms])
    log.close()
    print("[worker %d] finished: executed=%d compute=%.0f ms idle=%.0f ms"
          % (wid, executions, compute_time * 1000, idle_ms))


if __name__ == "__main__":
    main()
