"""pcap helpers for RJDAP: a minimal pcap writer (used by netem_proxy.py), a pcap
reader that also understands tcpdump captures from the Linux `lo` interface, and an
RJDAP decoder.

CLI:  python pcap_tools.py decode capture.pcap [--task N] [--worker W] [--limit K]
"""
import argparse
import socket
import struct
import sys
import time

from common import (HEADER_LEN, TYPE_NAMES, FLAG_JOIN_OK, FLAG_DONE, FLAG_RETX,
                    DISPATCH_FMT, RESULT_FMT, unpack_msg)

PCAP_MAGIC = 0xA1B2C3D4


def _csum(data):
    if len(data) % 2:
        data += b"\x00"
    s = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return (~s) & 0xFFFF


class PcapWriter:
    """Writes Ethernet/IPv4/UDP frames (linktype 1) around raw UDP payloads."""

    def __init__(self, path):
        self.f = open(path, "wb")
        self.f.write(struct.pack("<IHHiIII", PCAP_MAGIC, 2, 4, 0, 0, 65535, 1))
        self.ident = 0

    def write(self, ts, src_ip, src_port, dst_ip, dst_port, payload):
        udp_len = 8 + len(payload)
        src = socket.inet_aton(src_ip)
        dst = socket.inet_aton(dst_ip)
        pseudo = src + dst + struct.pack("!BBH", 0, 17, udp_len)
        udp_nocs = struct.pack("!HHHH", src_port, dst_port, udp_len, 0)
        cs = _csum(pseudo + udp_nocs + payload) or 0xFFFF
        udp = struct.pack("!HHHH", src_port, dst_port, udp_len, cs)
        self.ident = (self.ident + 1) & 0xFFFF
        ip_nocs = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + udp_len, self.ident,
                              0x4000, 64, 17, 0, src, dst)
        ip = ip_nocs[:10] + struct.pack("!H", _csum(ip_nocs)) + ip_nocs[12:]
        eth = b"\x02\x00\x00\x00\x00\x01" + b"\x02\x00\x00\x00\x00\x02" + b"\x08\x00"
        frame = eth + ip + udp + payload
        sec = int(ts)
        usec = int((ts - sec) * 1e6)
        self.f.write(struct.pack("<IIII", sec, usec, len(frame), len(frame)) + frame)

    def close(self):
        self.f.close()


def read_pcap(path):
    """Yield (ts, src_ip, src_port, dst_ip, dst_port, udp_payload) for every UDP/IPv4 packet."""
    with open(path, "rb") as f:
        gh = f.read(24)
        magic = struct.unpack("<I", gh[:4])[0]
        if magic == 0xA1B2C3D4:
            end = "<"
        elif magic == 0xD4C3B2A1:
            end = ">"
        else:
            raise ValueError("not a classic pcap file (pcapng is not supported; "
                             "capture with: tcpdump -i lo -w file.pcap)")
        linktype = struct.unpack(end + "I", gh[20:24])[0]
        while True:
            ph = f.read(16)
            if len(ph) < 16:
                return
            sec, usec, caplen, _ = struct.unpack(end + "IIII", ph)
            frame = f.read(caplen)
            if linktype == 1:
                off = 14
                if frame[12:14] != b"\x08\x00":
                    continue
            elif linktype == 113:           # Linux cooked capture
                off = 16
            elif linktype in (0, 108):      # BSD loopback / null
                off = 4
            elif linktype == 101:           # raw IP
                off = 0
            else:
                continue
            ip = frame[off:]
            if len(ip) < 28 or (ip[0] >> 4) != 4 or ip[9] != 17:
                continue
            ihl = (ip[0] & 0x0F) * 4
            sport, dport, ulen, _ = struct.unpack("!HHHH", ip[ihl:ihl + 8])
            payload = ip[ihl + 8: ihl + ulen]
            yield (sec + usec / 1e6, socket.inet_ntoa(ip[12:16]), sport,
                   socket.inet_ntoa(ip[16:20]), dport, payload)


def describe(payload):
    """Human-readable decode of one RJDAP datagram."""
    msg = unpack_msg(payload)
    if msg is None:
        return None, "INVALID/CORRUPT (%d B)" % len(payload)
    name = TYPE_NAMES.get(msg["type"], "?")
    fl = []
    if msg["flags"] & FLAG_JOIN_OK:
        fl.append("JOIN_OK")
    if msg["flags"] & FLAG_DONE:
        fl.append("DONE")
    if msg["flags"] & FLAG_RETX:
        fl.append("RETX")
    extra = ""
    if msg["type"] == 2 and len(msg["payload"]) >= 17:
        seed, start, count, bits = struct.unpack(DISPATCH_FMT, msg["payload"][:17])
        extra = " seed=%d start=%d count=%d bits=%d" % (seed, start, count, bits)
    elif msg["type"] == 3 and len(msg["payload"]) >= 13:
        found, nonce, hashes = struct.unpack(RESULT_FMT, msg["payload"][:13])
        extra = " found=%d nonce=%d hashes=%d" % (found, nonce, hashes)
    line = "%-13s worker=%d task=%d attempt=%d flags=[%s] len=%d%s" % (
        name, msg["worker_id"], msg["task_id"], msg["attempt"], ",".join(fl),
        len(payload), extra)
    return msg, line


def main():
    ap = argparse.ArgumentParser(description="RJDAP pcap tools")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("decode", help="print the RJDAP packets of a pcap")
    d.add_argument("pcap")
    d.add_argument("--task", type=int, default=None, help="only packets of this Task_ID")
    d.add_argument("--worker", type=int, default=None, help="only packets of this Worker_ID")
    d.add_argument("--limit", type=int, default=0)
    d.add_argument("--no-heartbeat", action="store_true")
    a = ap.parse_args()
    t0 = None
    shown = 0
    for ts, sip, sp, dip, dp, payload in read_pcap(a.pcap):
        msg, line = describe(payload)
        if t0 is None:
            t0 = ts
        if msg is not None:
            if a.task is not None and msg["task_id"] != a.task:
                continue
            if a.worker is not None and msg["worker_id"] != a.worker:
                continue
            if a.no_heartbeat and msg["type"] == 1:
                continue
        elif a.task is not None or a.worker is not None:
            continue
        print("%10.3f ms  %s:%d -> %s:%d  %s" % ((ts - t0) * 1000, sip, sp, dip, dp, line))
        shown += 1
        if a.limit and shown >= a.limit:
            break


if __name__ == "__main__":
    main()
