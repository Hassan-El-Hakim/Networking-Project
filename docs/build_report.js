const fs = require("fs");
const D = require("docx");
const { Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, ImageRun, Header, Footer,
  AlignmentType, LevelFormat, HeadingLevel, BorderStyle, WidthType, ShadingType, PageNumber } = D;
const R = JSON.parse(fs.readFileSync("rfc_data.json"));

const W = 9602;                       // content width (A4, 0.8" margins)
const F = "Arial";
const f1 = (x) => x.toFixed(1), f2 = (x) => x.toFixed(2), f0 = (x) => Math.round(x).toString();
const mm = (s, k, fm) => `${fm(R[s][k][1])} (${fm(R[s][k][0])}–${fm(R[s][k][2])})`;

// ---- inline markup: **bold**, `code`, _italic_ ----
function rt(s, base = {}) {
  const runs = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|(?<![A-Za-z0-9])_[^_\n]+_(?![A-Za-z0-9]))/g;
  let last = 0, m;
  while ((m = re.exec(s)) !== null) {
    if (m.index > last) runs.push(new TextRun({ text: s.slice(last, m.index), font: F, ...base }));
    const t = m[0];
    if (t.startsWith("**")) runs.push(new TextRun({ text: t.slice(2, -2), bold: true, font: F, ...base }));
    else if (t.startsWith("`")) runs.push(new TextRun({ text: t.slice(1, -1), font: "Courier New", ...base, size: (base.size || 20) - 2 }));
    else runs.push(new TextRun({ text: t.slice(1, -1), italics: true, font: F, ...base }));
    last = m.index + t.length;
  }
  if (last < s.length) runs.push(new TextRun({ text: s.slice(last), font: F, ...base }));
  return runs;
}
const P = (s, o = {}) => new Paragraph({ children: rt(s, o.run || {}), spacing: { after: o.after ?? 70, line: 244 },
  alignment: o.align, keepNext: o.keepNext, indent: o.indent });
const H1 = (s) => new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun({ text: s, font: F })] });
const H2 = (s) => new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun({ text: s, font: F })] });
const B = (s) => new Paragraph({ numbering: { reference: "bul", level: 0 }, children: rt(s), spacing: { after: 50, line: 256 } });
const N = (s, ref = "num") => new Paragraph({ numbering: { reference: ref, level: 0 }, children: rt(s), spacing: { after: 50, line: 256 } });
const CAP = (s) => new Paragraph({ children: rt(s, { size: 17, color: "444444" }), spacing: { after: 160 }, alignment: AlignmentType.LEFT });

const bd = { style: BorderStyle.SINGLE, size: 4, color: "B0B0B0" };
const borders = { top: bd, bottom: bd, left: bd, right: bd };
function cell(txt, w, o = {}) {
  const paras = (Array.isArray(txt) ? txt : [txt]).map((t) => new Paragraph({
    children: rt(String(t), { size: o.size || 17, bold: o.bold }), spacing: { after: 20, line: 240 }, alignment: o.align }));
  return new TableCell({ children: paras, width: { size: w, type: WidthType.DXA }, borders,
    shading: o.fill ? { fill: o.fill, type: ShadingType.CLEAR, color: "auto" } : undefined,
    margins: { top: 40, bottom: 40, left: 80, right: 80 } });
}
function table(widths, head, rows, o = {}) {
  const tot = widths.reduce((a, b) => a + b, 0);
  const tr = [new TableRow({ tableHeader: true, children: head.map((h, i) => cell(h, widths[i], { bold: true, fill: "DCE6F2", size: o.size })) })];
  rows.forEach((r) => tr.push(new TableRow({ cantSplit: true, children: r.map((c, i) => cell(c, widths[i], { size: o.size, align: o.align && o.align[i] })) })));
  return new Table({ width: { size: tot, type: WidthType.DXA }, columnWidths: widths, rows: tr });
}
function callout(lines, fill = "F2F2F2") {
  return new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: [W], rows: [new TableRow({ children: [
    new TableCell({ width: { size: W, type: WidthType.DXA }, borders, shading: { fill, type: ShadingType.CLEAR, color: "auto" },
      margins: { top: 80, bottom: 80, left: 140, right: 140 },
      children: lines.map((l) => new Paragraph({ children: rt(l, { size: 18 }), spacing: { after: 40, line: 250 } })) })] })] });
}
function mono(lines) {
  return new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: [W], rows: [new TableRow({ children: [
    new TableCell({ width: { size: W, type: WidthType.DXA }, borders, shading: { fill: "F7F7F7", type: ShadingType.CLEAR, color: "auto" },
      margins: { top: 60, bottom: 60, left: 100, right: 100 },
      children: lines.map((l) => new Paragraph({ children: [new TextRun({ text: l, font: "Courier New", size: 14 })], spacing: { after: 0, line: 200 } })) })] })] });
}
function png(path, wIn) {
  const b = fs.readFileSync(path);
  const w = b.readUInt32BE(16), h = b.readUInt32BE(20);
  const wpx = Math.round(wIn * 96), hpx = Math.round(wpx * h / w);
  return new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 60, after: 40 }, keepNext: true,
    children: [new ImageRun({ type: "png", data: b, transformation: { width: wpx, height: hpx },
      altText: { title: path, description: path, name: path } })] });
}
function png2(a, b, wIn, capA, capB) {
  const mk = (p) => { const bb = fs.readFileSync(p); const w = bb.readUInt32BE(16), h = bb.readUInt32BE(20);
    const wpx = Math.round(wIn * 96); return new ImageRun({ type: "png", data: bb, transformation: { width: wpx, height: Math.round(wpx * h / w) }, altText: { title: p, description: p, name: p } }); };
  const nb = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
  const nbs = { top: nb, bottom: nb, left: nb, right: nb };
  const c = (p, cap) => new TableCell({ width: { size: W / 2, type: WidthType.DXA }, borders: nbs, margins: { top: 0, bottom: 0, left: 20, right: 20 },
    children: [new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 20 }, keepNext: true, children: [mk(p)] }),
               new Paragraph({ children: rt(cap, { size: 15, color: "444444" }), spacing: { after: 60 } })] });
  return new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: [W / 2, W / 2], rows: [new TableRow({ cantSplit: true, children: [c(a, capA), c(b, capB)] })] });
}
const gap = () => new Paragraph({ children: [], spacing: { after: 80 } });



const C = [];
const T = (s, k, fm) => mm(s, k, fm);
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 30 }, children: [new TextRun({ text: "RJDAP: Design, Implementation and Evaluation of a Reliable UDP Job-Dispatch Protocol", font: F, bold: true, size: 30 })] }));
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 20 }, children: [new TextRun({ text: "Technical Report · CSE361 Computer Networks Major Task, Fall 2026 · Project 2 · Group 6", font: F, size: 18, color: "444444" })] }));
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 100 }, children: [new TextRun({ text:
  "Hassan Mohamed Hassan Salaheldin ELhakim (24P0010) · Hla Ahmed Mahmoud Mohamed Ibrahim (24P0107) · Eithar Diaa Amin Abd Al Aziz Mohammed Dawood (24P0383) · Mariam Mohey Ibrahiem Elsayed Arafa (24P0392) · Malak Ahmed Abdelhay Ahmed Mansour (24P0446)", font: F, size: 15, color: "444444" })] }));

C.push(H1("Abstract"));
C.push(P(`RJDAP is a custom UDP protocol that distributes 1,000 stateless hash-search tasks from a Command Hub to four workers and registers every result exactly once, despite loss, delay, duplication, corruption and worker crashes. We evaluated it in four required scenarios (baseline, worker crash, 10 % loss, 150 ms delayed ACKs) and five extra studies, with 5 repetitions each (${R.n_runs} runs). All runs completed 1,000/1,000 tasks, no result was ever counted twice, and the baseline had zero duplicate executions. With real \`tc netem\`, a 10 % loss rate raises completion time from ${f2(R.baseline.total_completion_time_s[1])} s to ${f1(R.severe_loss.total_completion_time_s[1])} s; the cost is explained by a simple model of stalls on lost datagrams. The report describes the methodology, results, interpretation and limitations. Protocol details are in the Mini-RFC.`));

C.push(H1("1 Goals and Scope"));
C.push(P("The project asks for an original application-layer protocol over UDP that (i) distributes tasks to a worker pool, (ii) detects crashed workers and reassigns their work, (iii) guarantees exactly-once result registration when results or acknowledgments are lost, and (iv) is evaluated under controlled impairment with reproducible scripts, logs and packet captures. Section 2 summarises the design, Section 3 the method, Sections 4–5 the results, Section 6 interprets them and Section 7 lists limitations. Appendix A maps every project requirement to the artifact that satisfies it."));

C.push(H1("2 System Overview"));
C.push(P("The hub keeps a task queue, a per-worker state (ACTIVE, PROBATION, DEAD) with an adaptive RFC 6298-style retransmission timer, a pending table and a completed map. Workers join, send heartbeats from a dedicated thread, keep one task at a time and retransmit each result until acknowledged. The wire format is a 13-byte header (Version/Type, Flags, Worker_ID, Task_ID, Attempt_Num, Payload_Length, Payload_Checksum) with five message types. Five mechanisms distinguish the design: attempt echo with a RETX flag so that timers use only unambiguous samples (M1), descriptor-only tasks with a worker result cache (M2), control signalling piggybacked on HEARTBEAT (M3), reassignment to a different worker (M4), and probation liveness with one-task-at-a-time, non-blocking workers (M5). Exactly-once registration is an at-least-once sender plus an idempotent receiver keyed by Task_ID; a task can still be _executed_ twice when a slow worker and its replacement both run it, which we measure as `duplicate_executions`."));

C.push(H2("2.1 Implementation and testing"));
C.push(P("The hub (`server.py`, one event loop with a 10 ms receive timeout) and the worker (`worker.py`: a main loop that drains the socket and computes, plus a heartbeat thread) share `common.py` (header packing, CRC folding, the RTO estimator, a thread-safe packet log). Every datagram sent or received is logged with a timestamp, type, worker, task and attempt, together with protocol events (TIMEOUT, REDISPATCH, DUPLICATE_DROPPED, EXEC, RETX, STALE_DROPPED, WORKER_DEAD); the experiment scripts compute all metrics from these logs, so the numbers can be audited against the pcaps. `test_rjdap.py` holds 18 automated tests: 7 on the header (layout, round trip, the RFC sample bytes, the 512-byte limit, rejection of bad version/length, **all 240 single-bit corruptions of a DISPATCH detected**, attempt saturation), 3 on the RTO estimator, 4 end-to-end sessions of 200 tasks (clean, 20 % loss, duplication + corruption, 300 ms ACK delay with jitter; each asserts every task is registered exactly once) and 4 behaviour tests (a second worker using a live Worker_ID is rejected, heartbeats continue during a 4 s computation, a worker keeps only the newest of four flooded dispatches, the hub beacons every second)."));
C.push(H1("3 Methodology"));
C.push(P("**Workload.** 1,000 tasks, each a search of 2,000 candidates for a 12-bit hash prefix (about 1 ms of CPU); seed 42 in every run; 4 workers and 1 hub on one host. **Scenarios** follow the project specification: Baseline (no impairment); Worker crash (SIGKILL of worker 1 right after a dispatch to it, at 40 % completion; a long variant kills at 20 % with 20 ms extra compute per task so the run outlasts the 3 s dead-worker timeout); Severe loss (10 % loss, both directions); Delayed ACKs (150 ms delay on every packet leaving the hub). **Extra studies:** loss sweep 0–20 %, hub minimum-RTO study, robustness (5 % loss + 5 % duplication + 2 % corruption), and an ablation with the Phase 1 stop-and-wait worker."));
C.push(P("**Impairment backend.** All results use Linux `tc netem` on the loopback interface (`run_experiments.py --impair tc`; the exact commands are in each `run_info.json`). One tcpdump capture per run records both directions. Datagrams that netem drops never appear in a capture; they show up as sends in the packet logs with no matching captured datagram. `netem_proxy.py`, a user-space equivalent, remains available for machines without netem. **Machine:** Linux under WSL2 (kernel 6.18.58.1-microsoft-standard-WSL2), Python 3.14.4, 12 logical CPUs. **Procedure:** each scenario is run 5 times by `run_experiments.py`; `aggregate.py` computes min/median/max and checks the acceptance criteria; `make_plots.py` reproduces every figure from the CSVs. Raw outputs of each run are kept in `results/raw/<scenario>/rep<k>_seed<S>_<timestamp>/`."));
C.push(P("**Metrics.** `total_completion_time` (first dispatch to last registered result), `reassigned_task_count` (distinct tasks dispatched to a second worker), `duplicate_results_dropped`, `worker_idle_time_ms` (lifetime minus compute time), plus `duplicate_executions` (executions minus distinct tasks executed), `timeouts`, `result_retransmissions` and `bad_packets`. **Threats to validity:** one machine, loopback only, one workload size; netem loss is not seeded, so loss patterns differ between reruns."));

C.push(H1("4 Results of the Required Scenarios"));
const rows = [["baseline", "Baseline"], ["baseline_direct", "Baseline (no capture)"], ["worker_crash", "Worker crash"], ["worker_crash_dead", "Worker crash, long"], ["severe_loss", "Severe loss 10 %"], ["delayed_acks", "Delayed ACKs 150 ms"]];
C.push(table([2000, 1700, 1300, 1500, 1400, 1702], ["Scenario", "Time, s", "Reassigned", "Dup. results dropped", "Dup. exec.", "Idle ms / worker"],
  rows.map(([s, n]) => [n, T(s, "total_completion_time_s", f2), T(s, "reassigned_task_count", f0), T(s, "duplicate_results_dropped", f0), T(s, "duplicate_executions", f0), T(s, "worker_idle_time_ms_mean", f0)]),
  { size: 15, align: ["left", "center", "center", "center", "center", "center"] }));
C.push(CAP("**Table 1.** Median (min–max) over 5 runs; 1,000 tasks, 4 workers. Every run completed all tasks and registered each exactly once; 90/90 runs met their acceptance criteria."));
C.push(png("figures/fig1_required_scenarios.png", 6.4));
C.push(CAP("**Figure 1.** The four required scenarios: median with min–max whiskers; grey dots are single runs."));
C.push(P(`**Baseline.** ${f2(R.baseline.total_completion_time_s[1])} s (${f2(R.baseline.total_completion_time_s[0])}–${f2(R.baseline.total_completion_time_s[2])}), and ${f2(R.baseline_direct.total_completion_time_s[1])} s in the reference runs without packet capture: no timeouts, no reassignment, no duplicates, all 1,000 RTT samples used. With 250 tasks per worker this is about 1.1 ms per task, most of it the hash search itself.`));
C.push(png2("figures/fig8_crash_timeline.png", "figures/fig8b_crash_dead_timeline.png", 3.2, "**Figure 2.** Worker crash (40 %): cumulative results; worker 1 is killed at the dashed line.", "**Figure 3.** Long crash variant (20 %): the run outlasts the 3 s dead-worker timeout."));
C.push(P(`**Worker crash.** The hub detected the failure ${f0(R.crash_extra.kill_to_first_timeout_ms[1])} ms (${f0(R.crash_extra.kill_to_first_timeout_ms[0])}–${f0(R.crash_extra.kill_to_first_timeout_ms[2])}) after the kill, which is one RTO floor, and re-dispatched exactly 2 tasks in every run: the in-flight task (first timeout, 200 ms) and one task offered to the dead worker before it entered PROBATION (second timeout, 400 ms). Nothing deadlocked and no result was lost (Fig. 2). The run takes ${f2(R.worker_crash.total_completion_time_s[1])} s against ${f2(R.baseline.total_completion_time_s[1])} s for the baseline. Most of the difference is waiting for those two timers: the second one expires about 0.6 s after the kill, at the very end of the run, so this short scenario measures recovery latency rather than lost capacity. In the long variant (${T("worker_crash_dead", "total_completion_time_s", f2)} s) the hub declared worker 1 DEAD ${f1(R.dead_extra.kill_to_declared_dead_s[1])} s after the kill in all 5 runs (Fig. 3), matching the 3 s silence rule.`));
C.push(P(`**Severe loss (10 %).** Completion took ${f1(R.severe_loss.total_completion_time_s[1])} s, ${(R.severe_loss.total_completion_time_s[1] / R.baseline.total_completion_time_s[1]).toFixed(1)}× the baseline, with ${f0(R.severe_loss.reassigned_task_count[1])} tasks reassigned and ${f0(R.severe_loss.duplicate_results_dropped[1])} duplicate results dropped by the hub; each of the ${R.n_runs ? 5 : 5} runs registered 1,000 distinct results. Lost ACKs (≈ N·p = 100) cause worker retransmissions that the hub recognises by Task_ID, re-ACKs and drops; ${f0(R.severe_loss.duplicate_executions[1])} tasks (${(R.severe_loss.duplicate_executions[1] / 10).toFixed(1)} %) were executed twice, when the hub timer fired before the worker's retransmission could repair a lost result (Mini-RFC, Section 7).`));
C.push(P(`**Delayed ACKs (150 ms).** ${f1(R.delayed_acks.total_completion_time_s[1])} s with a spread of under 1 %: the delay applies to every dispatch and ACK, each worker has one task in flight, so each task costs one 150 ms hub→worker delay plus the result path (≈153 ms), i.e. 250 tasks × 153 ms ≈ 38.2 s per worker. The worker's RTO adapted to ≈171 ms in all 20 workers, so no result was ever retransmitted (maximum 1 transmission), there were no timeouts and all workers exited normally. The 38 s of idle time per worker is waiting for the next dispatch; it reveals the throughput limit of one-task-in-flight dispatch (Section 7).`));

C.push(H1("5 Additional Studies"));
C.push(png2("figures/fig3_loss_vs_reassignments.png", "figures/fig2_loss_vs_completion_time.png", 3.1, "**Figure 4.** Loss vs reassigned_task_count (median, min–max band).", "**Figure 5.** Loss vs completion time."));
const lv = [0, 2, 5, 10, 15, 20];
C.push(table([1500, 1500, 1700, 1700, 1700, 1502], ["Loss p", "Time, s", "Reassigned (obs.)", "N(p + p²) (model)", "Dup. results dropped", "Dup. executions"],
  lv.map((p) => { const s = "sweep_loss_" + String(p).padStart(2, "0"), q = p / 100; return [p + " %", f1(R[s].total_completion_time_s[1]), f0(R[s].reassigned_task_count[1]), f0(1000 * (q + q * q)), f0(R[s].duplicate_results_dropped[1]), f0(R[s].duplicate_executions[1])]; }),
  { size: 15, align: ["center", "center", "center", "center", "center", "center"] }));
C.push(CAP("**Table 2.** Loss sweep, median of 5 runs per level."));
C.push(P(`**Loss sweep.** Reassignments follow N·(p + p²): a task is reassigned when its dispatch is lost (p) or when a lost result is not repaired by the worker's retransmission (≈ p²). The model is within 7 % from 5 % loss upward; at 2 % it predicts 20 and we measured ${f0(R.sweep_loss_02.reassigned_task_count[1])}, a difference of about one standard deviation. Completion time grows faster than linearly (${f2(R.sweep_loss_00.total_completion_time_s[1])} s → ${f1(R.sweep_loss_20.total_completion_time_s[1])} s for 0 → 20 %), because every timeout stalls one of four workers for an RTO that doubles on consecutive timeouts; Fig. 9 shows that all overhead counters grow with p.`));
C.push(png("figures/fig6_rto_study.png", 6.3));
C.push(CAP("**Figure 6.** Timeout study at 10 % loss: hub minimum RTO vs completion time, hub timeouts and duplicate executions (median, min–max band)."));
C.push(P(`**Timeout study.** Raising the hub's minimum RTO from 100 to 800 ms increases the median time from ${f1(R.rto_100ms.total_completion_time_s[1])} to ${f1(R.rto_800ms.total_completion_time_s[1])} s but reduces duplicate executions from ${f0(R.rto_100ms.duplicate_executions[1])} to ${f0(R.rto_800ms.duplicate_executions[1])} per 1,000 tasks (Fig. 6). A short timer reacts faster to loss but fires before the worker's own retransmission can repair a lost result, so work is duplicated. We kept 200 ms (${f1(R.rto_200ms.total_completion_time_s[1])} s, ${f0(R.rto_200ms.duplicate_executions[1])} duplicate executions), the value suggested by the specification and a middle point; a shorter value would also risk spurious timeouts when the RTT approaches it, as in the delayed-ACK scenario (not tested).`));
C.push(png("figures/fig7_ablation_blocking.png", 5.6));
C.push(CAP("**Figure 7.** Ablation at 10 % loss: Phase 1 stop-and-wait worker vs the non-blocking worker."));
C.push(P(`**Ablation and re-dispatch distribution.** A worker that waits for each ACK before computing the next task idles whenever an ACK is lost: median ${f1(R.severe_loss_sw.total_completion_time_s[1])} s versus ${f1(R.severe_loss.total_completion_time_s[1])} s for the non-blocking worker (Fig. 7), and also has more reassigned tasks (${f0(R.severe_loss_sw.reassigned_task_count[1])} vs ${f0(R.severe_loss.reassigned_task_count[1])}); duplicate executions are ${f0(R.severe_loss_sw.duplicate_executions[1])} vs ${f0(R.severe_loss.duplicate_executions[1])}. Fig. 8 shows that almost all re-dispatched tasks need exactly one re-dispatch and that multiple re-dispatches fall off geometrically, as expected for independent losses. **Robustness.** With 5 % loss, 5 % duplication and 2 % corruption on both directions each capture holds a median of ${f0(R.robustness.corrupt_in_capture[1])} (${f0(R.robustness.corrupt_in_capture[0])}–${f0(R.robustness.corrupt_in_capture[2])}) corrupted datagrams. All have a wrong UDP checksum and the application logged none, so the Linux kernel discarded them before the protocol's own CRC was needed. The hub also dropped ${f0(R.robustness.duplicate_results_dropped[1])} duplicate results and still registered all 1,000 tasks exactly once in 5/5 runs (median ${f1(R.robustness.total_completion_time_s[1])} s).`));

C.push(png2("figures/fig9_redispatch_histogram.png", "figures/fig11_overhead_vs_loss.png", 3.1, "**Figure 8.** Re-dispatches per task at 10 % loss (mean of 5 runs, log scale).", "**Figure 9.** Protocol overhead events per 1,000 tasks vs loss."));
C.push(H1("6 Discussion"));
C.push(P(`**Why the numbers look this way.** A first-order model explains the loss results: T ≈ T₀ + (stalled worker-time) / W. In the severe-loss runs the hub logs show about ${f0(R.stall.timeout_s)} worker-seconds spent waiting for its timers and a further ${f0(R.stall.repair_s)} waiting for results that a worker retransmission repaired first. With T₀ = ${f2(R.baseline.total_completion_time_s[1])} s and W = 4 this gives ${(R.baseline.total_completion_time_s[1] + (R.stall.timeout_s + R.stall.repair_s) / 4).toFixed(1)} s against ${f1(R.severe_loss.total_completion_time_s[1])} s measured. For delayed ACKs, 250 tasks per worker × 153 ms reproduces the result. **Variance.** Severe loss ranges over ${f1(R.severe_loss.total_completion_time_s[0])}–${f1(R.severe_loss.total_completion_time_s[2])} s because the number and position of lost datagrams is random (the standard deviation of about ${f0(R.severe_loss.reassigned_task_count[1])} reassignments is ≈ √(N·p) ≈ 10). The baseline and delayed-ACK scenarios, which lose nothing, vary by under 2 %.`));
C.push(png("figures/fig10_slowdown_vs_baseline.png", 3.7));
C.push(CAP("**Figure 10.** Slowdown relative to the baseline median (log scale; whiskers min–max)."));
C.push(P(`**Comparison with the baseline.** The protocol's own overhead on a clean network is zero: no retransmissions, duplicates or timeouts, and each task needs exactly three datagrams (DISPATCH, RESULT, ACK) plus one-second heartbeats. Under impairment the cost is time, not correctness: all 1,000 results were registered exactly once in all ${R.n_runs} runs. The slowdown is ${(R.severe_loss.total_completion_time_s[1] / R.baseline.total_completion_time_s[1]).toFixed(0)}× at 10 % loss and ${(R.delayed_acks.total_completion_time_s[1] / R.baseline.total_completion_time_s[1]).toFixed(0)}× for a 150 ms hub-outbound delay (Fig. 10). The ratios are large because the loopback baseline is very fast; the delay figure is a property of one-task-in-flight dispatch rather than of loss recovery.`));

C.push(png("figures/fig12_tasks_per_worker.png", 5.4));
C.push(CAP("**Figure 11.** Results registered per worker (median, min–max of 5 runs)."));
const span = (v) => `${Math.min(...v)}–${Math.max(...v)}`, med = (v) => [...v].sort((x, y) => x - y)[Math.floor(v.length / 2)];
const sp = R.split, all = (sc) => Object.values(sp[sc]).flat(), rest = [...sp.worker_crash[2], ...sp.worker_crash[3], ...sp.worker_crash[4]];
C.push(P(`**Load balance.** Dispatch is demand-driven (the hub gives work to whichever worker is idle), so the split mirrors worker speed (Fig. 11). In the baseline each worker registers about 250 results (${span(all("baseline"))}); in the delayed-ACK scenario the split is exactly 250 each because every worker sees the same deterministic delay. After worker 1 is killed at 40 % it has registered ${med(sp.worker_crash[1])} results (${span(sp.worker_crash[1])}) and the other three workers about ${med(rest)} each, without any rebalancing step. Under 10 % loss the split is visibly uneven (${span(all("severe_loss"))} per worker): a worker that loses a packet stalls for an RTO and the others take its share, which is the intended behaviour of demand-driven dispatch.`));
C.push(P(`**Adaptive timers.** The worker's result timer ends at its 100 ms floor when ACKs return within about a millisecond (baseline and crash runs), at ${f0(R.final_rto.delayed_acks[1])} ms (${f0(R.final_rto.delayed_acks[0])}–${f0(R.final_rto.delayed_acks[2])}) under the 150 ms delay, which is why not one result was retransmitted there, and anywhere between 100 ms and 1 s at the end of lossy runs because every retransmission doubles it until a clean sample pulls it down. The ${f0(R.severe_loss.result_retransmissions[1])} result retransmissions per 10 %-loss run are consistent with about 100 lost ACKs, about 100 lost results and some lost retransmissions.`));
C.push(P("**On a real network.** Loopback RTTs are tens of microseconds, so the 200 ms timer floor dominates every recovery. On a real LAN or WAN the adaptive estimator would track the true RTT; the floor would remain the main recovery cost for short RTTs, and the hub and worker floors (200 ms / 100 ms) would be the first parameters to tune. Reordering, which was not part of these netem runs, should be harmless to the protocol because each datagram is self-describing and every state transition is keyed by Task_ID and Attempt."));
C.push(H1("7 Limitations"));
C.push(P("(1) One task in flight per worker caps throughput at one task per round trip; a dispatch window would hide delay. (2) Liveness constants are fixed (probation after 2 timeouts, dead after 3 s). (3) No authentication; a 16-bit checksum protects only against accidental corruption. (4) Single hub, no replication. (5) The evaluation used one WSL2 machine over loopback, with unseeded netem loss; absolute times will differ on other machines and real links. (6) The reported measurements do not cover native Windows. (7) Tasks are tiny; behaviour for long-running tasks is untested."));

C.push(H1("8 Conclusion"));
C.push(P("RJDAP meets its functional goals: a small 13-byte-header UDP protocol with exactly-once result registration, crash detection and reassignment, and adaptive timers, validated by 18 automated tests and 90 experiment runs. Loss and delay cost time in a predictable way, the timeout study shows the speed/redundancy trade-off, and every figure can be regenerated from the included scripts."));

C.push(H1("References"));
C.push(N("V. Paxson, M. Allman, J. Chu, M. Sargent, “Computing TCP’s Retransmission Timer,” RFC 6298, 2011.", "refs"));
C.push(N("P. Karn, C. Partridge, “Improving Round-Trip Time Estimates in Reliable Transport Protocols,” ACM SIGCOMM, 1987.", "refs"));
C.push(N("S. Hemminger, “Network Emulation with NetEm,” linux.conf.au, 2005.", "refs"));

C.push(H1("Appendix A – Requirement Compliance Matrix"));
C.push(table([3700, 5902], ["Requirement (project description)", "Where / status"], [
  ["UDP only; 13-byte binary header with Task_ID, Worker_ID, Attempt_Num, Payload_Checksum", "`code/common.py`; Mini-RFC §3. Met."],
  ["Message types WORKER_JOIN, HEARTBEAT, TASK_DISPATCH, TASK_RESULT, ACK_RESULT; exactly-once; worker simulates compute", "`server.py`, `worker.py`; `test_rjdap.py`. Met."],
  ["Payload ≤ 512 B; ≥ 4 workers; ≥ 1,000 tasks; server-defined timeout", "512 B datagram, 4 workers, 1,000 tasks, adaptive RTO (200 ms floor). Met."],
  ["Four scenarios with acceptance criteria and four metrics", "`run_experiments.py`, `aggregate.py` (`acceptance_report.txt`: 90/90 pass). Met."],
  ["Log all packets with timestamps; ≥ 2 pcaps per scenario; ≥ 5 repetitions, min/median/max", "`results/raw/*` (a tcpdump pcap for each of the 5 runs of every scenario except the no-capture reference), `scenario_summary.csv`. Met."],
  ["Reproducible scripts; deterministic seeds; netem commands and cleanup", "`run_experiments.sh`, `netem_apply.sh`, `netem_clear.sh`; task seed 42. Scripts met; netem loss itself is not seeded (only the optional proxy is)."],
  ["Runs on Linux and Windows", "Pure standard-library Python; measured on Linux (WSL2); no native Windows results. Partly verified."],
  ["Original protocol: name + version, ≥ 2 original mechanisms, justification, no external libraries", "Mini-RFC §1.1 (M1–M5); standard library only. Met."],
  ["Phase 1: proposal, RFC §1–3, prototype, README + video link, baseline script", "`docs/phase1/`, `run_baseline.py/.sh`, README. Met."],
  ["Phase 2: full implementation, evidence, updated RFC", "This repository. Met."],
  ["Phase 3: final RFC (5–8 p.), repository with commit history, report (6–8 p.), slides (8–10), video ≤ 10 min", "`docs/RJDAP_RFC_Final.pdf` (7 p.), git history, this report, `docs/slides/RJDAP_slides.pptx` (9 slides), `docs/demo_video_script.md`. Video must be recorded and linked by the team."],
], { size: 15 }));
const doc = new Document({
  creator: "RJDAP Group 6", title: "RJDAP Technical Report",
  styles: {
    default: { document: { run: { font: F, size: 19 } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: F, size: 26, bold: true, color: "1F3864" }, paragraph: { spacing: { before: 180, after: 70 }, keepNext: true, outlineLevel: 0,
        border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: "1F3864", space: 2 } } } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: F, size: 21, bold: true, color: "2F5496" }, paragraph: { spacing: { before: 110, after: 40 }, keepNext: true, outlineLevel: 1 } },
    ] },
  numbering: { config: [
    { reference: "bul", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 270 } } } }] },
    { reference: "refs", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "[%1]", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 400 } } } }] },
    { reference: "num", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 300 } } } }] },
  ] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1000, bottom: 950, left: 1152, right: 1152 } } },
    headers: { default: new Header({ children: [new Paragraph({ children: [
      new TextRun({ text: "RJDAP — Technical Report", font: F, size: 16, color: "666666" }),
      new TextRun({ text: "\tCSE361 Computer Networks · Fall 2026 · Project 2", font: F, size: 16, color: "666666" })],
      tabStops: [{ type: D.TabStopType.RIGHT, position: W }] })] }) },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER,
      children: [new TextRun({ children: ["Page ", PageNumber.CURRENT, " of ", PageNumber.TOTAL_PAGES], font: F, size: 16, color: "666666" })] })] }) },
    children: C,
  }],
});
Packer.toBuffer(doc).then((b) => { fs.writeFileSync("RJDAP_Technical_Report.docx", b); console.log("written", b.length); });
