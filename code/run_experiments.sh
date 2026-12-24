#!/bin/bash
# Reproducible full evaluation: every required scenario x 5 repetitions, then CSV + plots.
#
#   Graded Linux testbed (real netem + tcpdump pcaps):   sudo ./run_experiments.sh
#   No root / Windows-WSL / containers (user-space netem): ./run_experiments.sh
#
# Extra arguments are passed to run_experiments.py, e.g.
#   ./run_experiments.sh --scenarios baseline,severe_loss --reps 5
#   ./run_experiments.sh --scenarios all                       # + loss sweep, timeout study, ablation
cd "$(dirname "$0")"
PY=python3; command -v python3 >/dev/null || PY=python

if [ "$(id -u)" -eq 0 ] && command -v tc >/dev/null 2>&1 && [ "$(uname -s)" = "Linux" ]; then
    IMPAIR=tc
else
    IMPAIR=proxy
    echo "[run_experiments.sh] not root / no tc -> using the user-space netem proxy (netem_proxy.py)"
fi

# always remove any qdisc we installed, even on Ctrl-C
trap 'tc qdisc del dev lo root 2>/dev/null' EXIT INT TERM

$PY run_experiments.py --impair "$IMPAIR" --reps 5 "$@" || exit 1
$PY aggregate.py   || exit 1
$PY make_plots.py  || exit 1
echo "Done. See ../results (all_runs.csv, scenario_summary.csv, acceptance_report.txt, plots/)"
