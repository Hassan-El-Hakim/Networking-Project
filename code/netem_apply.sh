#!/bin/bash
# Apply one of the project's netem profiles to an interface (default: lo).  Needs root + iproute2.
#   sudo ./netem_apply.sh severe_loss          # loss 10 % (both directions on lo)
#   sudo ./netem_apply.sh delayed_acks         # delay 150 ms on packets leaving the hub (UDP sport 9000)
#   sudo ./netem_apply.sh loss 5               # arbitrary loss percentage
#   sudo ./netem_clear.sh                      # remove it again
# The worker-crash scenario needs no netem: run_experiments.py hard-kills worker 1 (SIGKILL).
IF=${IFACE:-lo}
PORT=${HUB_PORT:-9000}
tc qdisc del dev "$IF" root 2>/dev/null
case "$1" in
  severe_loss) tc qdisc add dev "$IF" root netem loss 10% ;;
  loss)        tc qdisc add dev "$IF" root netem loss "${2:?percent}%" ;;
  delayed_acks)
      tc qdisc add dev "$IF" root handle 1: prio
      tc qdisc add dev "$IF" parent 1:3 handle 30: netem delay 150ms
      tc filter add dev "$IF" protocol ip parent 1:0 prio 3 u32 match ip sport "$PORT" 0xffff flowid 1:3 ;;
  robustness)  tc qdisc add dev "$IF" root netem loss 5% duplicate 5% corrupt 2% ;;
  *) echo "usage: $0 {severe_loss|loss <pct>|delayed_acks|robustness}"; exit 1 ;;
esac
tc qdisc show dev "$IF"
