pcap retention: all runs of the four required scenarios (baseline, worker_crash, severe_loss, delayed_acks) and
worker_crash_dead keep their pcaps (capture_<scenario>.pcap written by the proxy, capture_lo_<scenario>.pcap real tcpdump).
For the extra scenarios (loss sweep, timeout study, robustness, ablation, baseline_direct) only repetitions 1-2
keep pcaps to limit the size of the submission; all logs and CSVs of every run are kept.
