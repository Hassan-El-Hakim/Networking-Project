"""Unit + integration tests for RJDAP v1.   Run:  python3 -m unittest -v test_rjdap

Unit:        header layout, RFC sample vectors, checksum/corruption rejection, RTO estimator.
Integration: hub + 4 workers (+ netem_proxy) for 200 tasks under loss / duplication / corruption;
             asserts every task is registered exactly once.
"""
import csv
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest

from common import *

HERE = os.path.dirname(os.path.abspath(__file__))


class HeaderTests(unittest.TestCase):
    def test_header_is_13_bytes(self):
        self.assertEqual(HEADER_LEN, 13)
        self.assertEqual(len(pack_msg(WORKER_JOIN, 1, 0, 0)), 13)

    def test_roundtrip(self):
        p = struct.pack(DISPATCH_FMT, 42, 0, 2000, 12)
        m = unpack_msg(pack_msg(TASK_DISPATCH, 7, 123456, 3, p, FLAG_RETX))
        self.assertEqual((m["type"], m["worker_id"], m["task_id"], m["attempt"], m["flags"]),
                         (TASK_DISPATCH, 7, 123456, 3, FLAG_RETX))
        self.assertEqual(m["payload"], p)

    def test_rfc_sample_vectors(self):
        """Section 3.4 of the Mini-RFC (seed 42, worker 1, task 0, attempt 1)."""
        d = pack_msg(TASK_DISPATCH, 1, 0, 1, struct.pack(DISPATCH_FMT, 42, 0, 2000, 12))
        self.assertEqual(d.hex(), "120000010000000001001170" "09" "0000002a0000000000000000000007d00c")
        r = pack_msg(TASK_RESULT, 1, 0, 1, struct.pack(RESULT_FMT, 1, 1337, 1338))
        self.assertEqual(r[:13].hex(), "13000001000000000100" "0d" "b97b")
        a = pack_msg(ACK_RESULT, 1, 0, 1)
        self.assertEqual(a.hex(), "14000001000000000100006128")

    def test_datagram_limit(self):
        self.assertEqual(MAX_PAYLOAD, 499)
        with self.assertRaises(ValueError):
            pack_msg(TASK_DISPATCH, 1, 1, 1, b"x" * 500)
        pkt = pack_msg(TASK_DISPATCH, 1, 1, 1, b"x" * 499)
        self.assertEqual(len(pkt), 512)
        self.assertIsNotNone(unpack_msg(pkt))
        self.assertIsNone(unpack_msg(pkt + b"x"))

    def test_rejects_bad_version_length_and_short(self):
        good = bytearray(pack_msg(ACK_RESULT, 1, 5, 1))
        bad_ver = bytearray(good); bad_ver[0] = (2 << 4) | 4
        self.assertIsNone(unpack_msg(bytes(bad_ver)))
        self.assertIsNone(unpack_msg(bytes(good[:12])))
        self.assertIsNone(unpack_msg(bytes(good) + b"\x00"))     # length field mismatch

    def test_every_single_bit_flip_is_detected(self):
        pkt = pack_msg(TASK_DISPATCH, 1, 9, 1, struct.pack(DISPATCH_FMT, 42, 18000, 2000, 12))
        undetected = []
        for byte in range(len(pkt)):
            for bit in range(8):
                b = bytearray(pkt); b[byte] ^= 1 << bit
                if unpack_msg(bytes(b)) is not None:
                    undetected.append((byte, bit))
        self.assertEqual(undetected, [], "undetected single-bit errors: %s" % undetected)

    def test_attempt_saturates(self):
        self.assertEqual(unpack_msg(pack_msg(ACK_RESULT, 1, 1, 999))["attempt"], 255)


class RtoTests(unittest.TestCase):
    def test_first_sample_and_floor(self):
        e = RtoEstimator(0.2, 0.2, 2.0)
        e.sample(0.001)
        self.assertEqual(e.rto, 0.2)                 # clamped to the floor
        e2 = RtoEstimator(0.2, 0.0, 5.0, gran=0.0)
        e2.sample(0.1)
        self.assertAlmostEqual(e2.rto, 0.1 + 4 * 0.05)   # SRTT + 4*RTTVAR, RTTVAR = RTT/2

    def test_backoff_doubles_and_caps(self):
        e = RtoEstimator(0.3, 0.1, 1.0)
        e.backoff(); self.assertAlmostEqual(e.rto, 0.6)
        e.backoff(); self.assertEqual(e.rto, 1.0)
        e.backoff(); self.assertEqual(e.rto, 1.0)

    def test_sample_resets_after_backoff(self):
        e = RtoEstimator(0.2, 0.1, 1.0)
        for _ in range(5): e.backoff()
        e.sample(0.01)
        self.assertLess(e.rto, 0.5)


def run_session(tasks, extra_proxy, port, tmp, worker_extra=()):
    """hub + 4 workers through netem_proxy; returns (summary dict, tasks rows)."""
    py = sys.executable
    pport = port + 1
    stop = os.path.join(tmp, "stop")
    procs = []
    try:
        procs.append(subprocess.Popen([py, "netem_proxy.py", "--listen-port", str(pport),
                                       "--server-port", str(port), "--stop-file", stop] + extra_proxy,
                                      cwd=HERE, stdout=subprocess.DEVNULL))
        time.sleep(0.3)
        srv = subprocess.Popen([py, "server.py", "--expect", "4", "--tasks", str(tasks),
                                "--port", str(port), "--out", tmp, "--tag", "t",
                                "--max-runtime", "90"], cwd=HERE, stdout=subprocess.DEVNULL)
        procs.append(srv)
        time.sleep(0.4)
        ws = [subprocess.Popen([py, "worker.py", "--id", str(i), "--port", str(pport),
                                "--logs", tmp, "--tag", "t"] + list(worker_extra),
                               cwd=HERE, stdout=subprocess.DEVNULL) for i in range(1, 5)]
        procs += ws
        srv.wait(timeout=120)
        for w in ws:
            w.wait(timeout=20)
    finally:
        open(stop, "w").close()
        for p in procs:
            if p.poll() is None:
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()
    with open(os.path.join(tmp, "summary_t.csv")) as f:
        summ = list(csv.DictReader(f))[0]
    with open(os.path.join(tmp, "tasks_t.csv")) as f:
        rows = list(csv.DictReader(f))
    return summ, rows


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check_exactly_once(self, summ, rows, n):
        self.assertEqual(int(summ["tasks_completed"]), n)
        ids = [int(r["task_id"]) for r in rows]
        self.assertEqual(sorted(ids), list(range(n)), "a task was lost or counted twice")

    def test_clean_network(self):
        s, r = run_session(200, [], 9710, self.tmp)
        self.check_exactly_once(s, r, 200)
        self.assertEqual(s["duplicate_results_dropped"], "0")
        self.assertEqual(s["timeouts"], "0")

    def test_20_percent_loss(self):
        s, r = run_session(200, ["--up-loss", "20", "--down-loss", "20", "--seed", "7"], 9720, self.tmp)
        self.check_exactly_once(s, r, 200)

    def test_duplication_and_corruption(self):
        args = ["--up-dup", "10", "--down-dup", "10", "--up-corrupt", "5", "--down-corrupt", "5",
                "--up-loss", "3", "--down-loss", "3", "--seed", "11"]
        s, r = run_session(200, args, 9730, self.tmp)
        self.check_exactly_once(s, r, 200)
        self.assertGreater(int(s["bad_packets"]) + int(s["duplicate_results_dropped"]), 0)

    def test_heavy_ack_delay_bounded_retransmission(self):
        s, r = run_session(40, ["--down-delay", "300", "--down-jitter", "50", "--seed", "3"], 9740, self.tmp)
        self.check_exactly_once(s, r, 40)
        for i in range(1, 5):
            with open(os.path.join(self.tmp, "worker%d_t_summary.csv" % i)) as f:
                row = list(csv.DictReader(f))[0]
            self.assertEqual(row["gave_up"], "0")


class HeartbeatThreadTest(unittest.TestCase):
    def test_heartbeats_continue_during_long_computation(self):
        """A 4 s computation (> hub dead-after of 3 s) must not get the worker declared dead."""
        tmp = tempfile.mkdtemp()
        try:
            py = sys.executable
            srv = subprocess.Popen([py, "server.py", "--expect", "1", "--tasks", "2", "--port", "9750",
                                    "--out", tmp, "--tag", "t", "--dead-after", "3",
                                    "--min-rto", "10", "--max-rto", "12"], cwd=HERE, stdout=subprocess.DEVNULL)
            time.sleep(0.4)
            wk = subprocess.Popen([py, "worker.py", "--id", "1", "--port", "9750", "--logs", tmp, "--tag", "t",
                                   "--compute-delay", "4000"], cwd=HERE, stdout=subprocess.DEVNULL)
            srv.wait(timeout=60)
            wk.wait(timeout=20)
            with open(os.path.join(tmp, "server_t_packets.csv")) as f:
                rows = list(csv.DictReader(f))
            self.assertFalse([r for r in rows if r["type"] == "WORKER_DEAD"], "worker wrongly declared dead")
            hb = [float(r["timestamp"]) for r in rows if r["direction"] == "RX" and r["type"] == "HEARTBEAT"]
            self.assertGreaterEqual(len(hb), 6)                       # ~8 s run, 1 per second
            self.assertLess(max(b - a for a, b in zip(hb, hb[1:])), 1.5)   # never a gap near the 4 s compute
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class OneTaskAtATimeTest(unittest.TestCase):
    def test_worker_drops_superseded_waiting_tasks(self):
        """Flood a slow worker with dispatches 0..3: it computes task 0 (already running) and the
        newest task 3, and silently drops the stale waiting tasks 1 and 2."""
        import socket
        tmp = tempfile.mkdtemp()
        hub = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        hub.bind(("127.0.0.1", 9760)); hub.settimeout(5)
        wk = None
        try:
            wk = subprocess.Popen([sys.executable, "worker.py", "--id", "1", "--port", "9760", "--logs", tmp,
                                   "--tag", "t", "--compute-delay", "400"], cwd=HERE, stdout=subprocess.DEVNULL)
            while True:                                           # wait for JOIN, accept it
                data, addr = hub.recvfrom(2048)
                m = unpack_msg(data)
                if m and m["type"] == WORKER_JOIN:
                    hub.sendto(pack_msg(HEARTBEAT, 1, 0, 0, b"", FLAG_JOIN_OK), addr)
                    break
            desc = struct.pack(DISPATCH_FMT, 42, 0, 2000, 12)
            hub.sendto(pack_msg(TASK_DISPATCH, 1, 0, 1, desc), addr)
            time.sleep(0.15)                                      # task 0 is now computing (400 ms)
            for tid in (1, 2, 3):
                hub.sendto(pack_msg(TASK_DISPATCH, 1, tid, 1, struct.pack(DISPATCH_FMT, 42, tid * 2000, 2000, 12)), addr)
            answered, t_end = [], time.time() + 3.0
            while time.time() < t_end:
                try:
                    data, a2 = hub.recvfrom(2048)
                except socket.timeout:
                    break
                m = unpack_msg(data)
                if m and m["type"] == TASK_RESULT:
                    if m["task_id"] not in answered:
                        answered.append(m["task_id"])
                    hub.sendto(pack_msg(ACK_RESULT, 1, m["task_id"], m["attempt"]), a2)
                if len(answered) >= 2 and time.time() > t_end - 2.0:
                    break
            self.assertEqual(sorted(answered), [0, 3])
            for _ in range(3):
                hub.sendto(pack_msg(HEARTBEAT, 1, 0, 0, b"", FLAG_DONE), addr)
            wk.wait(timeout=10)
            with open(os.path.join(tmp, "worker1_t_summary.csv")) as f:
                row = list(csv.DictReader(f))[0]
            self.assertEqual(row["tasks_executed"], "2")
            self.assertEqual(row["stale_tasks_dropped"], "2")
        finally:
            hub.close()
            if wk and wk.poll() is None:
                wk.kill()
            shutil.rmtree(tmp, ignore_errors=True)


class HubHeartbeatTest(unittest.TestCase):
    def test_hub_sends_periodic_heartbeats(self):
        """A joined but idle worker must receive a hub HEARTBEAT about every second."""
        import socket
        tmp = tempfile.mkdtemp()
        srv = subprocess.Popen([sys.executable, "server.py", "--expect", "2", "--tasks", "10", "--port", "9770",
                                "--out", tmp, "--tag", "t", "--max-runtime", "6"], cwd=HERE, stdout=subprocess.DEVNULL)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(0.3)
        try:
            time.sleep(0.4)
            s.sendto(pack_msg(WORKER_JOIN, 1, 0, 0), ("127.0.0.1", 9770))
            beats, t_end = [], time.time() + 4.0
            while time.time() < t_end:
                try:
                    data, _ = s.recvfrom(2048)
                except socket.timeout:
                    continue
                m = unpack_msg(data)
                if m and m["type"] == HEARTBEAT and not m["flags"] & FLAG_JOIN_OK:
                    beats.append(time.time())
            self.assertGreaterEqual(len(beats), 3)
            self.assertLess(max(b - a for a, b in zip(beats, beats[1:])), 1.4)
        finally:
            s.close()
            srv.kill(); srv.wait()
            shutil.rmtree(tmp, ignore_errors=True)

class DuplicateIdTest(unittest.TestCase):
    def test_second_worker_with_same_id_is_rejected(self):
        import os, socket, subprocess, sys, tempfile, time
        from common import pack_msg, WORKER_JOIN
        here = os.path.dirname(os.path.abspath(__file__))
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        with tempfile.TemporaryDirectory() as tmp:
            server = subprocess.Popen(
                [sys.executable, os.path.join(here, "server.py"), "--port", str(port), "--out", tmp],
                stdout=subprocess.DEVNULL, cwd=tmp)
            a = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                time.sleep(1.0)
                join = pack_msg(WORKER_JOIN, 1, 0, 0, b"", 0)
                a.settimeout(2.0)
                a.sendto(join, ("127.0.0.1", port))
                self.assertTrue(a.recvfrom(2048))
                b.settimeout(0.5)
                b.sendto(join, ("127.0.0.1", port))
                with self.assertRaises(socket.timeout):
                    b.recvfrom(2048)
            finally:
                a.close()
                b.close()
                server.kill()
                server.wait()

if __name__ == "__main__":
    unittest.main(verbosity=2)
