RJDAP v1 - Reliable Job Dispatch & Aggregation Protocol
CSE361 Computer Networks Major Task, Fall 2026 - Project 2 - Group 6 - FINAL (PHASE 3) SUBMISSION

VIDEO LINKS (access: anyone with the link can view)
Phase 1 prototype demo : https://drive.google.com/drive/folders/1tbqnJVnmzY_JrCySHMQ20SLEOneib6Fg?usp=drive_link
FINAL demo video (<=10 min): <<< PASTE THE LINK HERE AFTER RECORDING - script and commands: docs/demo_video_script.md >>>

1. WHAT RJDAP IS
A UDP protocol in which a Command Hub dispatches 1,000 stateless hash-search tasks to 4 workers and registers every
result exactly once despite loss, delay, duplication, corruption and worker crashes (13-byte header, 5 message types).

2. REPOSITORY MAP
code/      protocol (common.py, server.py, worker.py), software netem (netem_proxy.py), experiment automation
           (run_experiments.py/.sh, aggregate.py, make_plots.py), pcap tools (pcap_tools.py, pcap_excerpt.py, rjdap.lua),
           tc helpers (netem_apply.sh, netem_clear.sh), demo.py, tests (test_rjdap.py), Phase 1 baseline (run_baseline.*)
results/   raw/<scenario>/rep<k>_seed<S>_<timestamp>/ (every packet log, per-task CSV, pcaps, run_info.json) ;
           all_runs.csv ; scenario_summary.csv (min/median/max) ; acceptance_report.txt ; plots/ ; pcap_excerpts/ ; netem_commands.txt
docs/      RJDAP_RFC_Final.pdf/.docx (Mini-RFC, 7 pages) ; RJDAP_Technical_Report.pdf/.docx (report, 6 pages) ;
           slides/ (RJDAP_slides.pptx, 9 slides, + HTML source) ; demo_video_script.md ; phase1/ (proposal + RFC draft)
All deliverables by phase: Phase 1 = docs/phase1, code/run_baseline.*, README ; Phase 2 = code + results + RFC ;
Phase 3 = final RFC, report, slides, demo script, git history (git log).

3. REQUIREMENTS
Python 3.8+ (Linux or Windows), standard library only for the protocol and the experiments.
matplotlib only for make_plots.py.  Real netem needs Linux + root + iproute2 (tc) + tcpdump.

4. QUICK START (from code/)
  python3 -m unittest -v test_rjdap          18 unit + integration tests (about 35 s)
  python3 demo.py                            live demo: 10 % loss, prints metrics and annotated pcap traces
  python3 demo.py --scenario worker_crash    (also: baseline, delayed_acks, robustness)
  ./run_baseline.sh                          Phase 1 baseline script (1,000 tasks, no impairment)
  sudo ./run_experiments.sh --scenarios all  FULL evaluation with REAL tc netem + tcpdump (graded Linux testbed)
  ./run_experiments.sh                       same without root: uses netem_proxy.py (software netem)
  python3 run_experiments.py --list          every scenario with its tc and proxy commands
  python3 aggregate.py ; python3 make_plots.py   rebuild CSV summaries, acceptance report and all plots
Manual run:  python server.py --expect 4 --tasks 1000 --out out --tag manual   and, in 4 terminals,
             python worker.py --id N --logs out --tag manual          (N = 1..4; --server IP for another host)

5. SCENARIOS
baseline / baseline_direct | worker_crash (SIGKILL worker 1 at 40 %) | worker_crash_dead (kill at 20 %, run > 3 s: dead-worker
detection) | severe_loss (10 %) | delayed_acks (150 ms hub outbound) | robustness (loss+dup+corrupt) | severe_loss_sw
(Phase 1 stop-and-wait worker) | sweep_loss_00..20 | rto_100ms..800ms
netem commands (Linux, <IF>=lo): see results/netem_commands.txt, netem_apply.sh, netem_clear.sh, Mini-RFC section 6.2.
  Severe loss  : sudo tc qdisc add dev <IF> root netem loss 10%
  Delayed ACKs : tc qdisc add dev <IF> root handle 1: prio ; tc qdisc add dev <IF> parent 1:3 handle 30: netem delay 150ms ;
                 tc filter add dev <IF> protocol ip parent 1:0 prio 3 u32 match ip sport 9000 0xffff flowid 1:3
  Remove       : sudo tc qdisc del dev <IF> root          Windows development: Clumsy, or netem_proxy.py

6. RESULTS SUMMARY (real tc netem; median of 5 runs; 90 runs, all pass; details in results/ and the report)
baseline 0.283 s | worker_crash 0.73 s, 2 reassigned, detected 200 ms after kill | worker_crash_dead: declared dead 3.0 s after kill
severe_loss 11.4 s, 106 reassigned, 127 duplicate results dropped, none counted twice | delayed_acks 38.2 s, 0 retransmissions

7. HOW THE INCLUDED RESULTS WERE PRODUCED
- Linux under WSL2 (kernel 6.18.58.1-microsoft-standard-WSL2), Python 3.14.4, 12 logical CPUs, loopback.
- Real tc netem (sudo ./run_experiments.sh --scenarios all). One tcpdump capture per run: capture_<scenario>.pcap
  (none for baseline_direct). netem-dropped datagrams appear in the sender logs, not in the capture.
- netem loss is not seeded, so loss patterns differ between reruns. Task seed is 42.
- The reported measurements do not cover native Windows (run_experiments.sh is bash; use run_experiments.py there).
- Commit history: the earlier commits were grouped by component when the project was packaged.

8. WHAT IS ORIGINAL (see Mini-RFC section 1.1)
M1 attempt echo + RETX flag (Karn-safe RTO) | M2 descriptor-only tasks + result cache | M3 piggybacked control flags |
M4 different-worker reassignment | M5 probation liveness, one-task-at-a-time non-blocking workers. No external networking library.
