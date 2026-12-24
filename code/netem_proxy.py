"""netem_proxy.py - user-space UDP impairment proxy (software stand-in for `tc netem`).

WHY: the graded Linux testbed uses `tc qdisc ... netem` (see run_experiments.py --impair tc
and netem_apply.sh).  On machines where tc/root is unavailable (Windows, restricted VMs,
CI containers) this proxy provides the same impairments - loss, delay, jitter, duplication,
corruption, independently per direction - so every scenario stays reproducible.

TOPOLOGY
    workers --UDP--> [proxy :LISTEN] --UDP--> hub (server)
    * "up"   = worker -> hub        "down" = hub -> worker  (down == "server outbound")
    * each worker gets its own upstream socket, so the hub sees distinct sources.
    * every datagram that is DELIVERED is written to a pcap (what tcpdump would see on the
      egress interface after netem); every decision (FWD/DROP/DUP/CORRUPT) goes to a CSV.

Delay/jitter model = netem's default: delay +/- uniform(jitter); jitter may reorder packets.
Randomness is seeded (--seed) so the per-direction drop/corrupt decisions are reproducible
(packet timing still depends on the OS scheduler).

Example (10 % loss both ways, 150 ms hub->worker delay):
    python netem_proxy.py --listen-port 9100 --server-port 9000 --up-loss 10 --down-loss 10 \
           --down-delay 150 --pcap run.pcap --log proxy.csv --stop-file stop.flag
"""
import argparse
import csv
import heapq
import json
import os
import random
import selectors
import signal
import socket
import struct
import sys
import time

from pcap_tools import PcapWriter

TYPE_NAMES = {0: "WORKER_JOIN", 1: "HEARTBEAT", 2: "TASK_DISPATCH", 3: "TASK_RESULT",
              4: "ACK_RESULT"}


def peek(data):
    """(type name, worker_id, task_id) from a raw datagram, without validating it."""
    if len(data) < 13:
        return "?", -1, -1
    return (TYPE_NAMES.get(data[0] & 0x0F, "?"), struct.unpack("!H", data[2:4])[0],
            struct.unpack("!I", data[4:8])[0])


def main():
    ap = argparse.ArgumentParser(description="UDP impairment proxy (software netem)")
    ap.add_argument("--listen-host", default="127.0.0.1")
    ap.add_argument("--listen-port", type=int, default=9100)
    ap.add_argument("--server-host", default="127.0.0.1")
    ap.add_argument("--server-port", type=int, default=9000)
    ap.add_argument("--seed", type=int, default=1)
    for d in ("up", "down"):
        ap.add_argument("--%s-loss" % d, type=float, default=0.0, help="%% of packets dropped")
        ap.add_argument("--%s-delay" % d, type=float, default=0.0, help="ms")
        ap.add_argument("--%s-jitter" % d, type=float, default=0.0, help="ms (uniform +/-)")
        ap.add_argument("--%s-dup" % d, type=float, default=0.0, help="%% duplicated")
        ap.add_argument("--%s-corrupt" % d, type=float, default=0.0, help="%% with one bit flipped")
    ap.add_argument("--pcap", default=None)
    ap.add_argument("--log", default=None)
    ap.add_argument("--stats", default=None, help="write a JSON summary on exit")
    ap.add_argument("--stop-file", default=None, help="exit when this file appears")
    args = ap.parse_args()

    cfg = {d: {k: getattr(args, "%s_%s" % (d, k)) for k in ("loss", "delay", "jitter", "dup", "corrupt")}
           for d in ("up", "down")}
    rng = {d: random.Random("%s/%s" % (args.seed, d)) for d in ("up", "down")}

    front = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    front.bind((args.listen_host, args.listen_port))
    front.setblocking(False)
    server_addr = (args.server_host, args.server_port)

    pcap = PcapWriter(args.pcap) if args.pcap else None
    logf = open(args.log, "w", newline="") if args.log else None
    logw = csv.writer(logf) if logf else None
    if logw:
        logw.writerow(["t_in", "direction", "action", "bytes", "delay_ms", "type",
                       "worker_id", "task_id"])

    sel = selectors.DefaultSelector()
    sel.register(front, selectors.EVENT_READ, "front")
    clients = {}     # client addr -> (upstream socket, virtual ip index)
    by_sock = {}     # upstream socket -> client addr
    heap = []
    seq = 0
    stats = {d: {"rx": 0, "dropped": 0, "delivered": 0, "duplicated": 0, "corrupted": 0}
             for d in ("up", "down")}
    running = True

    def stop(*_):
        nonlocal running
        running = False
    for sg in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if sg is not None:
            try:
                signal.signal(sg, stop)
            except (ValueError, OSError):
                pass

    def vip(idx):
        return "10.0.0.%d" % (10 + idx)

    def log(now, d, action, size, delay_ms, data):
        if logw:
            t, w, k = peek(data)
            logw.writerow(["%.6f" % now, d, action, size, "%.2f" % delay_ms, t, w, k])

    def handle(d, data, out_sock, dest, client_addr, now):
        nonlocal seq
        c, r, st = cfg[d], rng[d], stats[d]
        st["rx"] += 1
        if c["loss"] > 0 and r.random() * 100 < c["loss"]:
            st["dropped"] += 1
            log(now, d, "DROP", len(data), 0, data)
            return
        copies = 2 if (c["dup"] > 0 and r.random() * 100 < c["dup"]) else 1
        if copies == 2:
            st["duplicated"] += 1
        for i in range(copies):
            payload = data
            action = "FWD" if i == 0 else "DUP"
            if c["corrupt"] > 0 and r.random() * 100 < c["corrupt"]:
                b = bytearray(payload)
                pos = r.randrange(len(b))
                b[pos] ^= 1 << r.randrange(8)
                payload = bytes(b)
                st["corrupted"] += 1
                action = "CORRUPT"
            delay = c["delay"] + (r.uniform(-c["jitter"], c["jitter"]) if c["jitter"] else 0.0)
            delay = max(0.0, delay)
            seq += 1
            heapq.heappush(heap, (now + delay / 1000.0, seq, d, out_sock, dest,
                                  client_addr, payload, now, action))

    def flush(now):
        while heap and heap[0][0] <= now:
            due, _s, d, out_sock, dest, client_addr, payload, t_in, action = heapq.heappop(heap)
            try:
                out_sock.sendto(payload, dest)
            except OSError:
                continue
            stats[d]["delivered"] += 1
            ts = time.time()
            if pcap:
                idx = clients[client_addr][1]
                if d == "up":
                    pcap.write(ts, vip(idx), client_addr[1], "10.0.0.1", args.server_port, payload)
                else:
                    pcap.write(ts, "10.0.0.1", args.server_port, vip(idx), client_addr[1], payload)
            log(t_in, d, action, len(payload), (ts - t_in) * 1000, payload)

    def drain(sock, now):
        for _ in range(256):
            try:
                data, addr = sock.recvfrom(2048)
            except BlockingIOError:
                return
            except (ConnectionResetError, OSError):
                continue
            if sock is front:
                if addr not in clients:
                    up = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    up.bind(("127.0.0.1", 0))
                    up.setblocking(False)
                    clients[addr] = (up, len(clients) + 1)
                    by_sock[up] = addr
                    sel.register(up, selectors.EVENT_READ, "up")
                handle("up", data, clients[addr][0], server_addr, addr, now)
            else:
                caddr = by_sock[sock]
                handle("down", data, front, caddr, caddr, now)

    print("[proxy] %s:%d -> %s:%d  up=%s down=%s" % (args.listen_host, args.listen_port,
          args.server_host, args.server_port, cfg["up"], cfg["down"]), flush=True)
    last_flush = time.time()
    while running:
        now = time.time()
        nxt = (heap[0][0] - now) if heap else 0.05
        for key, _ev in sel.select(max(0.0, min(nxt, 0.05))):
            drain(key.fileobj, time.time())
        flush(time.time())
        if args.stop_file and os.path.exists(args.stop_file):
            break
        if logf and time.time() - last_flush > 1.0:
            logf.flush()
            last_flush = time.time()
    flush(float("inf"))
    if pcap:
        pcap.close()
    if logf:
        logf.close()
    if args.stats:
        with open(args.stats, "w") as f:
            json.dump({"config": cfg, "seed": args.seed, "stats": stats}, f, indent=1)
    print("[proxy] stats:", json.dumps(stats), flush=True)


if __name__ == "__main__":
    main()
