"""Draws the FSM and trace figures of the Mini-RFC (matplotlib only)."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

def box(ax, x, y, w, h, text, fc="#eef2f7", ec="#333", bold=True, fs=8):
    ax.add_patch(FancyBboxPatch((x - w/2, y - h/2), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                fc=fc, ec=ec, lw=1))
    ax.text(x, y, text, ha="center", va="center", fontsize=fs, fontweight="bold" if bold else "normal")

def arrow(ax, p, q, text="", rad=0.0, tx=None, ty=None, color="#222", fs=6.8, ha="center"):
    ax.annotate("", xy=q, xytext=p, arrowprops=dict(arrowstyle="-|>", color=color, lw=1,
                connectionstyle="arc3,rad=%g" % rad, shrinkA=0, shrinkB=0))
    if text:
        ax.text(tx if tx is not None else (p[0]+q[0])/2, ty if ty is not None else (p[1]+q[1])/2 + 0.12,
                text, ha=ha, va="bottom", fontsize=fs, color=color)

# ---------------- FSMs ----------------
fig, axs = plt.subplots(3, 1, figsize=(7.4, 7.4), gridspec_kw={"height_ratios": [1.1, 1.0, 1.15]})
for a in axs:
    a.set_xlim(0, 10); a.set_axis_off()
a = axs[0]; a.set_ylim(-0.3, 3.0)
a.text(0, 2.95, "(a) Hub: per-task state", fontsize=8.5, fontweight="bold", va="top")
box(a, 1.3, 1.1, 1.9, 0.7, "QUEUED"); box(a, 5.0, 1.1, 1.9, 0.7, "IN_FLIGHT"); box(a, 8.7, 1.1, 1.9, 0.7, "COMPLETED")
arrow(a, (2.25, 1.25), (4.05, 1.25), "dispatch (Attempt++)", ty=1.3)
a.text(3.15, 1.78, "prefers a worker that did not just fail it", fontsize=6.2, ha="center", color="#555")
arrow(a, (4.05, 0.95), (2.25, 0.95), "", ty=0.5)
a.text(3.15, 0.5, "RTO expiry, task not done:\nrequeue", fontsize=6.8, ha="center", va="top")
arrow(a, (5.95, 1.1), (7.75, 1.1), "valid RESULT -> ACK", ty=1.15)
arrow(a, (1.3, 1.47), (8.7, 1.47), "RESULT of an earlier attempt arrives late: accepted once", rad=-0.3, ty=2.55, tx=5.0)
a.text(8.7, 0.55, "dup RESULT: re-ACK, drop, count\n(state stays COMPLETED)", fontsize=6.8, ha="center", va="top", color="#8b1a1a")

a = axs[1]; a.set_ylim(-1.3, 2.3)
a.text(0, 2.25, "(b) Hub: per-worker liveness", fontsize=8.5, fontweight="bold", va="top")
box(a, 1.5, 1.2, 1.9, 0.7, "ACTIVE", fc="#e6f3ea"); box(a, 5.0, 1.2, 1.9, 0.7, "PROBATION", fc="#fff4dc"); box(a, 8.5, 1.2, 1.9, 0.7, "DEAD", fc="#f6dede")
arrow(a, (2.45, 1.2), (4.05, 1.2), "2 consecutive\ntimeouts", ty=1.28)
arrow(a, (5.95, 1.2), (7.55, 1.2), "silent > 3 s", ty=1.28)
arrow(a, (5.0, 0.85), (1.5, 0.85), "", rad=-0.3)
arrow(a, (8.5, 0.85), (2.0, 0.85), "", rad=-0.22)
a.text(5.0, -0.95, "ANY packet from the worker (heartbeat, result, join) returns it to ACTIVE.\nOnly ACTIVE workers receive new tasks.", fontsize=6.8, ha="center", va="center", color="#333")

a = axs[2]; a.set_ylim(-1.0, 3.4)
a.text(0, 3.35, "(c) Worker: per-result state (computing never waits for an ACK)", fontsize=8.5, fontweight="bold", va="top")
box(a, 1.0, 1.4, 1.5, 0.7, "INBOX (<=1)"); box(a, 3.5, 1.4, 1.8, 0.7, "COMPUTING"); box(a, 6.2, 1.4, 1.9, 0.7, "UNACKED"); box(a, 9.0, 1.4, 1.4, 0.7, "ACKED")
a.text(0.1, 2.35, "TASK_DISPATCH\n(new Task_ID)", fontsize=6.5, ha="left", va="center")
arrow(a, (0.5, 2.0), (0.8, 1.75), "")
arrow(a, (1.75, 1.4), (2.6, 1.4), "")
arrow(a, (4.4, 1.4), (5.25, 1.4), "")
a.text(4.83, 1.0, "cache result,\nsend RESULT", fontsize=6.3, ha="center", va="top")
arrow(a, (7.15, 1.4), (8.3, 1.4), "ACK_RESULT", ty=1.5)
arrow(a, (5.7, 1.77), (6.7, 1.77), "", rad=-1.8)
a.text(6.2, 2.62, "RTO expiry: resend RESULT with RETX flag;\nRTO doubles; at most 20 transmissions", fontsize=6.5, ha="center", color="#8b1a1a", va="center")
arrow(a, (6.2, 1.05), (6.2, 0.1), "")
box(a, 6.2, -0.2, 3.0, 0.5, "GAVE_UP (hub will reassign the task)", fc="#f6dede", bold=False, fs=6.8)
a.text(0.0, -0.25, "A newer DISPATCH replaces a task still waiting\nin the INBOX (STALE_DROPPED): one task at a time.\nA DUP_DISPATCH of a cached task re-sends the\ncached RESULT; it is never recomputed.", fontsize=6.3, ha="left", va="center", color="#444")
fig.tight_layout()
fig.savefig("figures/fig_fsm.png", dpi=200)
plt.close(fig)

# ---------------- sequence traces (values from captured runs) ----------------
def lifelines(ax, h, labels=("Worker", "Hub")):
    ax.set_xlim(0, 10); ax.set_ylim(-h, 1.0); ax.set_axis_off()
    for x, l in zip((2.0, 8.0), labels):
        ax.text(x, 0.75, l, ha="center", fontweight="bold", fontsize=8.5)
        ax.plot([x, x], [0.6, -h + 0.1], color="#777", lw=1, ls="--")

def msg(ax, y, src, text, t, dropped=False, color="#1f5fa8"):
    x0, x1 = (2.0, 8.0) if src == "W" else (8.0, 2.0)
    yy = y - 0.35
    ax.annotate("", xy=(x1, yy), xytext=(x0, y), arrowprops=dict(arrowstyle="-|>", color="#c0392b" if dropped else color, lw=1.2,
                ls=":" if dropped else "-"))
    mid = 5.0
    ax.text(mid, (y + yy)/2 + 0.07, text, ha="center", fontsize=6.8, color="#c0392b" if dropped else "#222")
    ax.text(0.0 if src == "W" else 0.0, y - 0.15, t, fontsize=6.3, color="#555", ha="left")
    if dropped:
        xm = 5.0 + (1.2 if src == "W" else -2.4)
        ax.text(xm, (y + yy)/2, "X", color="#c0392b", fontsize=11, fontweight="bold", ha="center", va="center")

def note(ax, y, x, text, color="#8b1a1a"):
    ax.text(x, y, text, fontsize=6.6, color=color, ha="center", va="center",
            bbox=dict(boxstyle="round,pad=0.25", fc="#fff8e6", ec="#d9b45a", lw=0.6))

fig, axs = plt.subplots(1, 2, figsize=(7.6, 4.1))
a = axs[0]; lifelines(a, 6.6)
a.set_title("(a) Lost ACK  (task 13, severe_loss rep 1)", fontsize=8, pad=14)
msg(a, 0.45, "H", "TASK_DISPATCH  att=1", "0.0 ms")
msg(a, -0.6, "W", "TASK_RESULT  att=1", "1.3 ms")
msg(a, -1.65, "H", "ACK_RESULT  att=1", "1.3 ms", dropped=True)
note(a, -2.8, 2.0, "RTO 108 ms")
msg(a, -3.5, "W", "TASK_RESULT  att=1  [RETX]", "109.1 ms")
note(a, -4.55, 8.0, "task already COMPLETED:\ndrop + count duplicate")
msg(a, -5.2, "H", "ACK_RESULT  att=1", "109.3 ms")
a = axs[1]; lifelines(a, 6.6)
a.set_title("(b) Worker crash  (task 407, worker_crash rep 1)", fontsize=8, pad=14)
a.texts[0].set_text("W1, then W4")
msg(a, 0.45, "H", "TASK_DISPATCH  att=1  (to W1)", "0.0 ms")
a.text(2.0, -0.35, "W1 hard-killed\n(SIGKILL)", fontsize=6.6, color="#c0392b", ha="center", va="center",
       bbox=dict(boxstyle="round,pad=0.25", fc="#fdecea", ec="#c0392b", lw=0.6))
note(a, -1.55, 8.0, "RTO expires at 202.0 ms:\nhub requeues the task")
a.text(0.0, -2.2, "202.2 ms", fontsize=6.3, color="#555")
a.annotate("", xy=(2.0, -3.1), xytext=(8.0, -2.65), arrowprops=dict(arrowstyle="-|>", color="#1f5fa8", lw=1.2))
a.text(5.0, -2.78, "TASK_DISPATCH  att=2  (to W4)", ha="center", fontsize=6.8)
msg(a, -3.8, "W", "TASK_RESULT  att=2 (W4)", "208.7 ms")
msg(a, -4.85, "H", "ACK_RESULT  att=2", "208.9 ms")
fig.tight_layout()
fig.savefig("figures/fig_traces.png", dpi=200)
print("ok")
