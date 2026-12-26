#!/bin/bash
# Remove any netem/prio qdisc from the interface (default: lo).
IF=${IFACE:-lo}
tc qdisc del dev "$IF" root 2>/dev/null && echo "qdisc removed from $IF" || echo "nothing to remove on $IF"
