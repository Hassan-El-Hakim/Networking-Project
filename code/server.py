"""RJDAP v1 Command Hub (server) - Phase 2.

Phase 2 additions over the Phase 1 prototype
  * worker liveness states  active -> probation -> dead  (revived by ANY packet)
  * reassignment prefers a DIFFERENT worker than the one that timed out
  * a task is never queued twice and never re-sent while another copy is in flight
  * timeouts of tasks that were meanwhile completed elsewhere are not penalised
  * malformed (but checksum-valid) results are rejected, not ACKed
  * completion timeline (progress_<tag>.csv) and richer summary for the report
  * periodic hub HEARTBEAT to every worker (workers can tell hub-dead from hub-idle)
  * --max-runtime safety cap: a stuck run still writes its summary and exits
"""
import argparse #reads 
import csv
import os
import socket
import struct # turns numbers into bytes and back
import time
from collections import deque #add to both ends fast

from common import *


def main():
    ap = argparse.ArgumentParser(description="RJDAP v1 command hub") #option reader to configure from terminal
    ap.add_argument("--host", default="0.0.0.0") #options
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--tasks", type=int, default=1000)
    ap.add_argument("--count", type=int, default=2000, help="hashes per task")
    ap.add_argument("--bits", type=int, default=12, help="leading zero bits = hit")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--expect", type=int, default=4, help="workers to wait for")
    ap.add_argument("--min-rto", type=float, default=0.2, help="initial/min timeout (s)")
    ap.add_argument("--max-rto", type=float, default=2.0)
    ap.add_argument("--probation-after", type=int, default=2,
                    help="consecutive timeouts before a worker stops receiving tasks")
    ap.add_argument("--dead-after", type=float, default=3.0,
                    help="seconds of silence before a worker is declared dead")
    ap.add_argument("--hb-interval", type=float, default=1.0,
                    help="seconds between hub HEARTBEATs to workers (liveness beacon)")
    ap.add_argument("--join-wait", type=float, default=60.0)
    ap.add_argument("--max-runtime", type=float, default=600.0,
                    help="abort (and still write the summary) after this many seconds")
    ap.add_argument("--out", default="results")
    ap.add_argument("--tag", default="run")
    args = ap.parse_args() #read arguments

    os.makedirs(args.out, exist_ok=True) #results folder
    log = PacketLog(os.path.join(args.out, "server_%s_packets.csv" % args.tag))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM) #ipv4 , UDP socket
    sock.bind((args.host, args.port)) #listen on this ip and port
    sock.settimeout(0.01)

    workers = {} # worker_id -> state dict #workers = {
   # 1: {
   #     "state": "active",
    #    "busy": 5,
    #    "consec_to": 0,
    #    "last_seen": 100.5
  #  }
  # }
    queue = deque(range(args.tasks)) #tasks waiting to be assigned
    in_queue = set(queue) # guard: a task id is in the queue at most once
    attempts = [0] * args.tasks # [task one attempts,task two attemptes,...]
    completed = {} # task_id -> (worker_id, ANSWERED attempt, found, nonce)
    history = [[] for _ in range(args.tasks)] #task with who they where assigned to list for each task                                     # task_id -> worker ids, one per dispatch
    pending = {} # (task_id, worker_id) -> (sent_time, attempt) tasks that havent returned a result yet
    progress = [] # (seconds since first dispatch, task_id, worker_id)
    stats = {"duplicates": 0, "timeouts": 0, "bad_packets": 0, "bad_results": 0,
             "rtt_used": 0, "rtt_skipped": 0, "probation": 0, "dead": 0,
             "revived": 0, "dispatches": 0, "results_rx": 0, "acks_tx": 0,
             "bytes_tx": 0, "bytes_rx": 0}
    start_time = None
    boot = time.time()
    last_hb_tx = 0.0
    aborted = None

    def send(msg_type, wid, tid, attempt, addr, payload=b"", flags=0):
        pkt = pack_msg(msg_type, wid, tid, attempt, payload, flags) #convert in to bytes
        try:
            sock.sendto(pkt, addr) # send packet over udp
        except OSError:
            pass
        stats["bytes_tx"] += len(pkt) #counts transimtied bits
        log.log("TX", TYPE_NAMES[msg_type], wid, tid, attempt, len(pkt)) #record in transmision log

    def requeue(t):
        """Put a timed-out task back at the front, unless it is already queued or
        another worker is still working on it."""
        if t in completed or t in in_queue: #check that it is not completed or queued 
            return
        if any(k[0] == t for k in pending): # if any other worker is working on it dont queue it
            return
        queue.appendleft(t) #put at the front
        in_queue.add(t)

    def pick_task(wid):
        """Next task for `wid`. A task that last timed out on `wid` is skipped when
        another live worker exists, so that reassignment really moves the task."""
        while queue and queue[0] in completed: # drop stale entries
            in_queue.discard(queue.popleft())
        others = any(o != wid and ow["state"] == "active" for o, ow in workers.items()) #does another worker exist
        for i, t in enumerate(queue):
            if i > 64: # dont look too far
                break
            if t in completed:
                continue
            if history[t] and history[t][-1] == wid and others: #if this is the worker that just failed and others exist skipp
                continue
            del queue[i] #delete from queue
            in_queue.discard(t)
            return t # return the task
        return None

    def dispatch(wid, t): # assign task to worker
        w = workers[wid]
        attempts[t] += 1 #add attempts
        history[t].append(wid) #and that this worker worked on this task
        stats["dispatches"] += 1
        payload = struct.pack(DISPATCH_FMT, args.seed, t * args.count,
                              args.count, args.bits)
        send(TASK_DISPATCH, wid, t, attempts[t], w["addr"], payload)
        pending[(t, wid)] = (time.time(), attempts[t]) # add to pending and record sent time
        w["busy"] = t # cahneg state
        if attempts[t] > 1:
            log.log("EVT", "REDISPATCH", wid, t, attempts[t], 0,
                    "dispatch #%d, earlier workers=%s" % (
                        attempts[t], ">".join(map(str, history[t][:-1]))))

    def heard_from(w, wid, now): #detecting that a worker is alive and remove probaition and dead
        w["last_seen"] = now
        w["consec_to"] = 0 #resets consictive time outs beacuse we heard from the worker know
        if w["state"] != "active": #if it was on probaition or dead make it acive again
            log.log("EVT", "WORKER_REVIVED", wid, -1, 0, 0, "was %s" % w["state"])
            stats["revived"] += 1
            w["state"] = "active"

    print("[server] listening on %s:%d, waiting for %d workers"
          % (args.host, args.port, args.expect))
    print("[server] probation after %d timeouts, dead after %.1f s of silence"
          % (args.probation_after, args.dead_after))

    try:
        while len(completed) < args.tasks:
            now = time.time()
            if start_time is None and now - boot > args.join_wait:
                aborted = "not enough workers joined"
                break
            if now - boot > args.max_runtime:
                aborted = "max runtime exceeded"
                break

            try: #recieving a packet
                data, addr = sock.recvfrom(2048) #get a packet and its sender ip
                stats["bytes_rx"] += len(data)
                msg = unpack_msg(data) #unpack and check
                if msg is None: #corrupted
                    stats["bad_packets"] += 1 #igonre and add to stats
                    log.log("RX", "BAD", -1, -1, 0, len(data), "invalid/corrupt")
                else:
                    mt, wid, tid = msg["type"], msg["worker_id"], msg["task_id"]
                    log.log("RX", TYPE_NAMES.get(mt, "?"), wid, tid, msg["attempt"], len(data))
                    if mt == WORKER_JOIN: #want to jojn
                        if wid not in workers: #new worker joined
                            workers[wid] = {"addr": addr, "last_seen": now, "state": "active",
                                            "busy": None, "consec_to": 0,
                                            "est": RtoEstimator(args.min_rto, args.min_rto, args.max_rto)}
                            print("[server] worker %d joined from %s:%d" % (wid, addr[0], addr[1]))
                        elif workers[wid]["addr"] != addr and workers[wid]["state"] != "dead":
                            print("[server] rejected duplicate worker id %d from %s:%d" % (wid, addr[0], addr[1]))
                        else:
                            workers[wid]["addr"] = addr #same worker different address
                            heard_from(workers[wid], wid, now)
                        if workers[wid]["addr"] == addr:
                            send(HEARTBEAT, wid, 0, 0, addr, flags=FLAG_JOIN_OK)
                    elif wid in workers:
                        w = workers[wid]
                        heard_from(w, wid, now) #just heard from 
                        if mt == TASK_RESULT:
                            if len(msg["payload"]) < RESULT_LEN or not 0 <= tid < args.tasks: #if not the expected lenthg or id doesnt exsits
                                stats["bad_results"] += 1
                                log.log("EVT", "BAD_RESULT", wid, tid, msg["attempt"], 0,
                                        "malformed payload / task id out of range")
                            else:
                                stats["results_rx"] += 1
                                found, nonce, _hashes = struct.unpack(RESULT_FMT, msg["payload"][:RESULT_LEN])
                                send(ACK_RESULT, wid, tid, msg["attempt"], w["addr"]) #send ack
                                stats["acks_tx"] += 1
                                if tid in completed:
                                    stats["duplicates"] += 1
                                    log.log("EVT", "DUPLICATE_DROPPED", wid, tid, msg["attempt"], 0)
                                else:
                                    completed[tid] = (wid, msg["attempt"], found, nonce)
                                    if start_time is not None:
                                        progress.append((now - start_time, tid, wid))
                                sample = pending.pop((tid, wid), None) #stop the timer and remove from pending
                                if sample:
                                    # Karn's rule: use the RTT only if it is unambiguous
                                    # Karn's rule: use the RTT only if it is unambiguous
                                    clean = (history[tid].count(wid) == 1
                                             and msg["attempt"] == sample[1]
                                             and not (msg["flags"] & FLAG_RETX))
                                    if clean:
                                        w["est"].sample(now - sample[0])
                                        stats["rtt_used"] += 1
                                    else:
                                        stats["rtt_skipped"] += 1
                                if w["busy"] == tid: #free worker
                                    w["busy"] = None
            except socket.timeout:
                pass
            except ConnectionResetError:
                pass
             #Timeouts and dead workers

            now = time.time() #get current time
            for key in list(pending.keys()): #get the tasks we are still waiting for
                tid, wid = key
                sent, att = pending[key] #sent when and when attempt num
                w = workers[wid]
                if now - sent > w["est"].rto: #did it timwout
                    del pending[key] #delete pending
                    if w["busy"] == tid: # free worker
                        w["busy"] = None
                    if tid in completed: # answered elsewhere: not a real timeout
                        continue
                    w["est"].backoff() #double rto (make estmitor re estmate)
                    w["consec_to"] += 1 #add consivtive time out
                    stats["timeouts"] += 1
                    log.log("EVT", "TIMEOUT", wid, tid, att, 0, "rto_now=%.3f" % w["est"].rto)
                    if w["state"] == "active" and w["consec_to"] >= args.probation_after:
                        w["state"] = "probation"
                        stats["probation"] += 1
                        log.log("EVT", "WORKER_PROBATION", wid, -1, 0, 0,
                                "%d consecutive timeouts" % w["consec_to"])
                    requeue(tid)

            for wid, w in workers.items(): #detect dead workers
                if w["state"] != "dead" and now - w["last_seen"] > args.dead_after: #no heartbeat for more than 3 sec
                    w["state"] = "dead"
                    stats["dead"] += 1
                    log.log("EVT", "WORKER_DEAD", wid, -1, 0, 0,
                            "silent for %.1f s" % (now - w["last_seen"]))
                    print("[server] worker %d declared dead (silent %.1f s)" % (wid, now - w["last_seen"]))

            if now - last_hb_tx >= args.hb_interval: # send heartbeat of sever to workers
                last_hb_tx = now
                for wid, w in workers.items(): #to all of them
                    send(HEARTBEAT, wid, 0, 0, w["addr"])

            if len(workers) >= args.expect:
                for wid, w in sorted(workers.items(), key=lambda kv: kv[1]["consec_to"]):
                    if w["state"] == "active" and w["busy"] is None:
                        t = pick_task(wid)
                        if t is None:
                            continue
                        if start_time is None:
                            start_time = time.time()
                        dispatch(wid, t)
    except KeyboardInterrupt:
        aborted = "interrupted"
    #finished

    total = time.time() - start_time if start_time else 0.0
    if aborted:
        print("[server] ABORTED: %s (%d/%d tasks done)" % (aborted, len(completed), args.tasks))
    for _ in range(10): # tell workers to stop 10 times incase udp loses it
        for wid, w in workers.items():
            send(HEARTBEAT, wid, 0, 0, w["addr"], flags=FLAG_DONE)
        time.sleep(0.05) #sleep between each scream

    redisp = [max(0, attempts[t] - 1) for t in range(args.tasks)] #array for each task how many times it was resent             # per-task re-dispatches
    reassigned_tasks = sum(1 for t in range(args.tasks) if len(set(history[t])) > 1)
#task csv = result of completed tasks
#progress csv = records when task was completed
#Redispatch 
    with open(os.path.join(args.out, "tasks_%s.csv" % args.tag), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["task_id", "worker_id", "answered_attempt", "total_dispatches",
                     "redispatches", "workers_tried", "found", "nonce"])
        for t in sorted(completed):
            wid_, ans_att, found, nonce = completed[t]
            wr.writerow([t, wid_, ans_att, attempts[t], redisp[t],
                         ">".join(map(str, history[t])), found, nonce])
    with open(os.path.join(args.out, "progress_%s.csv" % args.tag), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["t_s", "task_id", "worker_id"])
        for t_s, tid, wid in progress:
            wr.writerow(["%.4f" % t_s, tid, wid])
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
                     "duplicate_results_dropped", "timeouts", "bad_packets", "bad_results",
                     "rtt_samples_used", "rtt_samples_skipped", "dispatches_total",
                     "results_received", "acks_sent", "workers_probation_events",
                     "workers_dead_events", "workers_revived_events", "bytes_tx", "bytes_rx",
                     "aborted"])
        wr.writerow([args.tasks, len(completed), "%.3f" % total, reassigned_tasks,
                     sum(redisp), max(redisp), stats["duplicates"], stats["timeouts"],
                     stats["bad_packets"], stats["bad_results"], stats["rtt_used"],
                     stats["rtt_skipped"], stats["dispatches"], stats["results_rx"],
                     stats["acks_tx"], stats["probation"], stats["dead"], stats["revived"],
                     stats["bytes_tx"], stats["bytes_rx"], aborted or ""])
    log.close()
    print("[server] done: %d/%d tasks in %.3f s | reassigned_tasks=%d redispatch_events=%d "
          "max_per_task=%d duplicates_dropped=%d timeouts=%d"
          % (len(completed), args.tasks, total, reassigned_tasks, sum(redisp),
             max(redisp), stats["duplicates"], stats["timeouts"]))


if __name__ == "__main__":
    main()