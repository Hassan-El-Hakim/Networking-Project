"""Shared helpers for RJDAP v1 (Reliable Job Dispatch & Aggregation Protocol).
Phase 2: wire format unchanged; added RtoEstimator (shared by hub and workers).

Header layout (13 bytes, network byte order, struct format "!BBHIBHH"):
  byte 0      : Version (high 4 bits) | MsgType (low 4 bits)
  byte 1      : Flags
  bytes 2-3   : Worker_ID
  bytes 4-7   : Task_ID
  byte 8      : Attempt_Num
  bytes 9-10  : Payload_Length
  bytes 11-12 : Payload_Checksum (folded CRC-32 over header + payload)
"""
import csv
import threading
import os
import struct
import time
import zlib

VERSION = 1
HEADER_FMT = "!BBHIBHH"
HEADER_LEN = struct.calcsize(HEADER_FMT)   # 13
MAX_DATAGRAM = 512                          # whole UDP payload limit
MAX_PAYLOAD = MAX_DATAGRAM - HEADER_LEN

WORKER_JOIN = 0
HEARTBEAT = 1
TASK_DISPATCH = 2
TASK_RESULT = 3
ACK_RESULT = 4
TYPE_NAMES = {0: "WORKER_JOIN", 1: "HEARTBEAT", 2: "TASK_DISPATCH",
              3: "TASK_RESULT", 4: "ACK_RESULT"}

FLAG_JOIN_OK = 0x01   # server -> worker: join accepted
FLAG_DONE = 0x02      # server -> worker: queue finished, stop
FLAG_RETX = 0x04      # worker -> server: this TASK_RESULT is a retransmission
                      # (server must not use it as an RTT sample, Karn's rule)

DISPATCH_FMT = "!IQIB"   # seed, start, count, difficulty_bits   (17 bytes)
RESULT_FMT = "!BQI"      # found, nonce, hashes_done             (13 bytes)


RESULT_LEN = struct.calcsize(RESULT_FMT)     # 13
DISPATCH_LEN = struct.calcsize(DISPATCH_FMT) # 17


class RtoEstimator:
    """RFC 6298-style retransmission timer with Karn-safe sampling.

    RTO = SRTT + max(G, 4*RTTVAR), clamped to [lo, hi]; doubled on every timeout
    (exponential back-off, persists until the next unambiguous sample) and recomputed
    from that sample.  G is the clock granularity (RFC 6298 section 2).
    """

    def __init__(self, init, lo, hi, gran=0.02):
        self.srtt = None
        self.rttvar = None
        self.lo, self.hi, self.gran = lo, hi, gran
        self.rto = max(lo, min(hi, init))

    def sample(self, rtt):
        if self.srtt is None:
            self.srtt, self.rttvar = rtt, rtt / 2
        else:
            self.rttvar = 0.75 * self.rttvar + 0.25 * abs(self.srtt - rtt)
            self.srtt = 0.875 * self.srtt + 0.125 * rtt
        self.rto = max(self.lo, min(self.hi, self.srtt + max(self.gran, 4 * self.rttvar)))

    def backoff(self):
        self.rto = min(self.hi, self.rto * 2)


def checksum(data):
    """16-bit folded CRC-32."""
    crc = zlib.crc32(data) & 0xFFFFFFFF
    return (crc ^ (crc >> 16)) & 0xFFFF


def pack_msg(msg_type, worker_id, task_id, attempt, payload=b"", flags=0):
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too large")
    ver_type = (VERSION << 4) | msg_type
    head = struct.pack(HEADER_FMT, ver_type, flags, worker_id, task_id,
                       min(attempt, 255), len(payload), 0)
    cs = checksum(head + payload)
    return head[:-2] + struct.pack("!H", cs) + payload


def unpack_msg(data):
    """Return a dict, or None if the datagram is invalid or corrupted."""
    if len(data) < HEADER_LEN or len(data) > MAX_DATAGRAM:
        return None
    ver_type, flags, worker_id, task_id, attempt, plen, cs = struct.unpack(
        HEADER_FMT, data[:HEADER_LEN])
    if (ver_type >> 4) != VERSION or plen != len(data) - HEADER_LEN:
        return None
    zeroed = data[:HEADER_LEN - 2] + b"\x00\x00" + data[HEADER_LEN:]
    if checksum(zeroed) != cs:
        return None
    return {"type": ver_type & 0x0F, "flags": flags, "worker_id": worker_id,
            "task_id": task_id, "attempt": attempt, "payload": data[HEADER_LEN:]}


class PacketLog:
    """CSV log of every packet sent/received plus notable events."""

    def __init__(self, path):
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        self._lock = threading.Lock()       # worker logs from 2 threads
        self.file = open(path, "w", newline="")
        self.writer = csv.writer(self.file)
        self.writer.writerow(["timestamp", "direction", "type", "worker_id",
                              "task_id", "attempt", "bytes", "note"])

    def log(self, direction, name, worker_id, task_id, attempt, size, note=""):
        with self._lock:
            self.writer.writerow([f"{time.time():.6f}", direction, name, worker_id,
                                  task_id, attempt, size, note])
            self.file.flush()

    def close(self):
        with self._lock:
            self.file.close()
