# RJDAP final demo video - script (target 9 min, hard limit 10 min)

Upload the recording (access: "anyone with the link can view"), then paste the link into README.txt (only the link goes in the README).
Record the terminal at a large font size. Prepare: `cd code`, `pip install matplotlib` (only needed for plots), a second window with Wireshark (load `rjdap.lua`) is optional.

| Time | Show | Say (key points) |
|---|---|---|
| 0:00-0:40 | Slide 1-2 | Team, goal: exactly-once job dispatch over UDP; hub + 4 workers; what can go wrong on UDP. |
| 0:40-2:30 | **Slide 3 + `common.py` (HEADER_FMT)** | **Header fields and why those lengths**: 13 bytes = Ver/Type 4+4 bits, Flags 8, Worker_ID 16 (65k workers is plenty), Task_ID 32 (dedup key, cannot wrap), Attempt 8 (echoed so timers use clean samples), Length 16 (must match datagram), Checksum 16 (folded CRC-32). Sample bytes in RFC section 3; run `python3 -m unittest -v test_rjdap.HeaderTests` to show the RFC vectors and the all-240-bit-flips test. |
| 2:30-4:30 | **Slide 4 + RFC Fig. 1** | **How loss and reordering are handled**: worker resends until ACK (RETX flag, adaptive RTO >= 100 ms); hub accepts first result per Task_ID, re-ACKs duplicates; hub timeout (>= 200 ms) requeues to a *different* worker; probation after 2 timeouts, dead after 3 s; reordering is harmless because every datagram carries Task_ID + Attempt and state is keyed by them; corrupt datagrams are dropped by the checksum. |
| 4:30-6:30 | **Terminal: `python3 demo.py`** then slide 5 | Run the 10 % loss demo live (`demo.py` uses the software proxy; say so) (about 8 s). Show the printed summary (all tasks completed, duplicates dropped, never counted twice). Then point at the printed **annotated trace: lost ACK -> RETX -> re-ACK, and a reassignment after a lost result**. Optional: `python3 pcap_tools.py decode ../results/demo/severe_loss/rep1_*/capture_severe_loss.pcap --task 1` or open the pcap in Wireshark with `rjdap.lua` and filter `rjdap.attempt > 1 || rjdap.flags.retx`. |
| 6:30-8:15 | **Slide 7-8 (or `results/plots`)** | **One experiment and why it looks that way**: loss sweep. reassigned ~ N(p + p^2): 10 % -> model 110, measured 117 in the sweep. Each timeout idles one of 4 workers for an RTO, so time grows faster than linearly (0.28 s at 0 %, 33 s at 20 %). Mention variance ~ sqrt(Np) ~ 10 tasks. Optionally also the crash demo: `python3 demo.py --scenario worker_crash` (detected ~200 ms after SIGKILL). |
| 8:15-9:15 | Slide 9, `results/acceptance_report.txt` | 90/90 runs pass; limits (one task in flight, no auth, one machine over loopback); next steps. |

## Checklist before recording
- [ ] `python3 -m unittest test_rjdap` passes on the recording machine.
- [ ] If you re-ran the experiments with real `tc netem` (`sudo ./run_experiments.sh --scenarios all`), update the numbers you quote.
- [ ] Say in the video that the reported results use real `tc netem` under WSL2, and that the live demo uses the software proxy.
- [ ] Every team member speaks at least once (course expectation: team presentation).
