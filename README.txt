RJDAP v1 - Reliable Job Dispatch & Aggregation Protocol
CSE361 Computer Networks Major Task, Fall 2026 - Project 2 - Phase 1 prototype

Video link
https://drive.google.com/drive/folders/1tbqnJVnmzY_JrCySHMQ20SLEOneib6Fg?usp=drive_link


1. WHAT IT DOES
A server (Command Hub) dispatches 1,000 stateless hash-search tasks over UDP to
4 worker nodes. Workers join, send heartbeats, compute, and return results.
The server acknowledges every result, reassigns timed-out tasks, and drops
duplicate results so each task is counted exactly once.

2. REQUIREMENTS
Python 3.8+ (Linux or Windows). Standard library only. No installation needed.

3. FILES
common.py        header pack/unpack, checksum, message types, packet logger
server.py        Command Hub
worker.py        compute node
run_baseline.py  automated Baseline (LAN) scenario (cross-platform)
run_baseline.sh  Linux/macOS wrapper for run_baseline.py

4. RUN THE BASELINE TEST (one command)
Linux:    ./run_baseline.sh
Windows:  python run_baseline.py
Output goes to runs/baseline_<timestamp>_seed42/ and ends with
"BASELINE PASS" if all 1000 tasks finish with zero duplicates.

5. RUN MANUALLY (6 terminals)
python server.py --expect 4 --tasks 1000 --out results --tag manual
python worker.py --id 1 --logs logs --tag manual
python worker.py --id 2 --logs logs --tag manual
python worker.py --id 3 --logs logs --tag manual
python worker.py --id 4 --logs logs --tag manual
For another machine: python worker.py --id 1 --server <SERVER_IP> --port 9000

6. OUTPUT FILES (per run)
server_<tag>_packets.csv      every packet sent/received by the server + events
worker<N>_<tag>_packets.csv   every packet sent/received by worker N
tasks_<tag>.csv               per-task result: worker_id, answered_attempt (the attempt
                              number that actually produced the accepted result),
                              total_dispatches (how many times the server sent the task),
                              redispatches, workers_tried (e.g. 1>4), found, nonce
redispatch_histogram_<tag>.csv  how many tasks were re-dispatched 0,1,2,... times
summary_<tag>.csv             total_completion_time_s, reassigned_task_count (distinct
                              tasks sent to a 2nd worker), redispatch_events (total
                              re-dispatches), max_redispatches_per_task,
                              duplicate_results_dropped, timeouts, bad_packets,
                              rtt_samples_used / rtt_samples_skipped (Karn's rule)
worker<N>_<tag>_summary.csv   tasks executed, compute time, worker_idle_time_ms

7. DETERMINISM
Tasks are derived from --seed (default 42). Same seed = same task set/results.

8. PHASE 1 SCOPE
Implemented: JOIN, HEARTBEAT, TASK_DISPATCH, TASK_RESULT, ACK_RESULT, 13-byte
header with checksum, duplicate suppression, adaptive timeout (RTT sampled only
from unambiguous exchanges; retransmitted results carry FLAG_RETX), task
reassignment with per-task re-dispatch statistics, packet logging, Baseline
scenario script. Each message fits in one datagram, so no fragmentation is needed.
Phase 2: netem scenarios (worker crash, 10% loss, delayed ACKs), pcap capture,
plots, full error handling.
