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
const gap = () => new Paragraph({ children: [], spacing: { after: 80 } });


const C = [];
const R1 = (s, k, fm) => fm(R[s][k][1]);
// ---------------- title ----------------
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 20 }, children: [new TextRun({ text: "RJDAP v1 — Reliable Job Dispatch & Aggregation Protocol", font: F, bold: true, size: 32 })] }));
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 20 }, children: [new TextRun({ text: "Mini-RFC · Final version · CSE361 Computer Networks Major Task, Fall 2026 · Project 2 · Group 6", font: F, size: 18, color: "444444" })] }));
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 100 }, children: [new TextRun({ text:
  "Hassan Mohamed Hassan Salaheldin ELhakim (24P0010) · Hla Ahmed Mahmoud Mohamed Ibrahim (24P0107) · Eithar Diaa Amin Abd Al Aziz Mohammed Dawood (24P0383) · Mariam Mohey Ibrahiem Elsayed Arafa (24P0392) · Malak Ahmed Abdelhay Ahmed Mansour (24P0446)", font: F, size: 15, color: "444444" })] }));

// ---------------- 1 ----------------
C.push(H1("1 Introduction"));
C.push(P("RJDAP is an application-layer protocol over UDP in which a central **Command Hub** distributes stateless compute tasks to a pool of **workers** and collects their results. The demo task is a hash search: find the first `n` in a range such that SHA-256(`\"seed:n\"`) has a required number of leading zero bits. The workload is trivial on purpose, so that loss, delay, crashes and retransmission dominate the results. RJDAP provides worker registration, liveness heartbeats, timeout-based reassignment and exactly-once result registration."));
C.push(P("**Why a new protocol.** UDP alone gives no delivery guarantee; TCP adds per-worker connections and head-of-line blocking, and a stalled connection does not say whether a _task_ should be reassigned. CoAP confirmable messages (RFC 7252) de-duplicate by a short-lived Message ID and have no worker liveness or scheduling; MQTT-SN needs a broker and a multi-step QoS 2 exchange. RJDAP uses the task itself as the unit of reliability: Task_ID is both the de-duplication key and the unit of reassignment, and tasks are pure functions of a 17-byte descriptor, so exactly-once accounting needs only RESULT + ACK."));
C.push(table([1500, 8102], ["Assumption", "Value"], [
  ["Transport / scale", "UDP only; one hub; ≥ 4 workers (tested 4); ≥ 1,000 tasks (tested 1,000). Datagram ≤ 512 B: 13-byte header + ≤ 499 B payload; largest v1 message is 30 B, so no fragmentation."],
  ["Network", "Datagrams may be lost, duplicated, corrupted, delayed or reordered. Evaluated: loss ≤ 20 %, 150 ms hub-outbound delay, 5 % duplication, 2 % corruption. Trusted network: no authentication."],
  ["Timeouts", "Hub: adaptive, 200 ms–2 s. Worker result timer: adaptive, 100 ms–1 s. Worker declared dead after 3 s of silence (Section 5)."],
  ["Platform", "Python 3.8+, standard library only; one code base for Linux and Windows."],
], { size: 16 }));
C.push(gap());
C.push(callout(["**Exactly-once, precisely.** Workers retransmit each result until acknowledged (at-least-once delivery) and the hub accepts the first result per Task_ID and ignores the rest (idempotent receiver), so every result is _registered_ exactly once. A task may occasionally be _executed_ more than once (a late worker after reassignment); we report that separately as `duplicate_executions`."]));
C.push(gap());
C.push(H2("1.1 Originality and difference from known protocols"));
C.push(B("**M1 – Attempt echo + RETX flag (Karn-safe RTO).** The dispatch carries `Attempt_Num`, echoed in RESULT and ACK; hub and worker feed their RTT estimators only unambiguous samples."));
C.push(B("**M2 – Descriptor-only tasks + worker result cache.** A task is a 17-byte descriptor; a re-sent dispatch for an answered task makes the worker resend its cached result instead of recomputing."));
C.push(B("**M3 – Piggybacked control signalling.** JOIN_OK and DONE ride on HEARTBEAT: five message types only; version and type share one byte."));
C.push(B("**M4 – Different-worker reassignment.** A task that timed out on worker A is re-dispatched to another live worker when one exists, so reassignment really moves work and `reassigned_task_count` has its defined meaning."));
C.push(B("**M5 – Probation liveness and one-task-at-a-time workers.** After two consecutive timeouts a worker gets no tasks until any packet from it is heard; a worker keeps only the task it is working on (a newer dispatch replaces a waiting one); computation never waits for ACKs."));
C.push(P("No external networking library is used (only `socket`, `struct`, `zlib`, `hashlib`, `threading`)."));

// ---------------- 2 ----------------
C.push(H1("2 Protocol Architecture"));
C.push(P("**Entities.** The **hub** (UDP port 9000) keeps a task queue (a Task_ID is queued at most once), a worker table (address, last-seen, state, busy task, consecutive timeouts, SRTT/RTTVAR/RTO), a pending table keyed by (Task_ID, Worker_ID) and a completed map keyed by Task_ID. A **worker** joins, sends a HEARTBEAT every second from a dedicated thread (liveness is reported even during a long computation), keeps at most one waiting task, a result cache and a table of unacknowledged results."));
C.push(P("**Normal flow.** (1) Worker → Hub: WORKER_JOIN every 0.5 s until (2) Hub → Worker: HEARTBEAT+JOIN_OK. (3) Hub → Worker: TASK_DISPATCH(Task_ID, Attempt=1) once the expected workers joined. (4) Worker computes, caches the result, sends TASK_RESULT echoing Task_ID and Attempt. (5) Hub registers it, replies ACK_RESULT and dispatches the next task. (6) After the last result the hub sends HEARTBEAT+DONE (10 repeats, 50 ms apart). The hub also sends a plain HEARTBEAT to every worker once a second, so a worker can tell a dead hub from an idle one."));
C.push(png("figures/fig_fsm.png", 4.5));
C.push(CAP("**Figure 1.** State machines: (a) per-task at the hub, (b) per-worker liveness at the hub, (c) per-result at the worker."));
C.push(table([2200, 7402], ["Failure", "Behaviour"], [
  ["Lost DISPATCH or worker crash", "Pending entry expires after the worker's RTO; hub doubles that RTO (cap 2 s), requeues the task and re-dispatches it (Attempt+1) to a different idle ACTIVE worker. Two consecutive timeouts ⇒ PROBATION; silence > 3 s ⇒ DEAD."],
  ["Lost RESULT / lost or delayed ACK", "Worker resends with RETX after its adaptive RTO (≥ 100 ms, normally before the hub's 200 ms). The hub re-sends the ACK and drops the duplicate."],
  ["Late result after reassignment", "Accepted if the task is still incomplete, otherwise ACKed and counted as a duplicate. A timeout for a task meanwhile completed elsewhere is not penalised."],
  ["Corrupt / wrong-version / wrong-length datagram", "Dropped silently (hub `bad_packets`, worker `invalid_datagrams`); timers recover. The kernel UDP checksum normally discards on-the-wire corruption first. Valid header with malformed payload: rejected without ACK (`bad_results`)."],
  ["WORKER_JOIN with the Worker_ID of a live worker, from another address", "Rejected without reply; accepted only once the old worker is DEAD."],
], { size: 16 }));
C.push(gap());
C.push(callout([
  "**Timer rule:**  RTO = SRTT + max(G, 4·RTTVAR),  G = 20 ms;  SRTT ← 7/8·SRTT + 1/8·RTT;  RTTVAR ← 3/4·RTTVAR + 1/4·|SRTT − RTT|;  first sample SRTT = RTT, RTTVAR = RTT/2.",
  "RTO is clamped (hub 200 ms–2 s, worker 100 ms–1 s) and **doubled on every timeout**; the back-off persists until the next unambiguous sample."]));
C.push(gap());

// ---------------- 3 ----------------
C.push(H1("3 Message Formats"));
C.push(P("Every datagram starts with a 13-byte header; multi-byte fields are big-endian (`struct` format `\"!BBHIBHH\"`, 104 bits). Payload (0–499 B) follows at byte 13."));
C.push(png("figures/fig_header.png", 5.6));
C.push(CAP("**Figure 2.** The RJDAP common header."));
C.push(table([1500, 1100, 600, 6402], ["Field", "Offset", "Bits", "Description and size rationale"], [
  ["Version", "0 (high)", "4", "Protocol version = 1; others dropped. 16 versions suffice and the nibble shares a byte with MsgType."],
  ["MsgType", "0 (low)", "4", "0 WORKER_JOIN, 1 HEARTBEAT, 2 TASK_DISPATCH, 3 TASK_RESULT, 4 ACK_RESULT; 5–15 reserved."],
  ["Flags", "1", "8", "bit 0 JOIN_OK, bit 1 DONE, bit 2 RETX; bits 3–7 reserved (0)."],
  ["Worker_ID", "2–3", "16", "Operator-assigned identity; 65,535 workers far exceeds any fleet."],
  ["Task_ID", "4–7", "32", "Task number and the de-duplication key; cannot wrap in any realistic queue."],
  ["Attempt_Num", "8", "8", "Dispatch counter (from 1, saturates at 255); echoed in RESULT and ACK (M1)."],
  ["Payload_Length", "9–10", "16", "Bytes after the header (≤ 499); must equal datagram length − 13 or the datagram is dropped."],
  ["Payload_Checksum", "11–12", "16", "CRC-32 over header (checksum = 0) + payload, folded: (c ⊕ (c >> 16)) & 0xFFFF."],
], { size: 16 }));
C.push(gap());
C.push(table([1600, 650, 1300, 2700, 600, 2752], ["Type", "Dir.", "Flags", "Payload (struct)", "Size", "Notes"], [
  ["WORKER_JOIN (0)", "W→H", "–", "none", "13 B", "Every 0.5 s until JOIN_OK."],
  ["HEARTBEAT (1)", "both", "JOIN_OK, DONE (H→W)", "none", "13 B", "Worker: every 1 s (own thread). Hub: every 1 s beacon, join reply, end-of-queue."],
  ["TASK_DISPATCH (2)", "H→W", "–", "`!IQIB`: seed u32, start u64, count u32, bits u8 (17 B)", "30 B", "Search [start, start+count) for SHA-256(\"seed:n\") with ≥ bits leading zeros."],
  ["TASK_RESULT (3)", "W→H", "RETX", "`!BQI`: found u8, nonce u64, hashes u32 (13 B)", "26 B", "Echoes Task_ID, Attempt_Num."],
  ["ACK_RESULT (4)", "H→W", "–", "none", "13 B", "For every valid RESULT, duplicates included."],
], { size: 16 }));
C.push(gap());
C.push(P("**Sample bytes** (seed 42, worker 1, task 0, attempt 1; asserted by `test_rjdap.py`): DISPATCH `12 00 0001 00000000 01 0011 7009 | 0000002a 0000000000000000 000007d0 0c`; RESULT `13 00 0001 00000000 01 000d b97b | 01 0000000000000539 0000053a` (found, nonce 1337, 1338 hashes); ACK `14 00 0001 00000000 01 0000 6128`. v1 never fragments; the unit tests flip every single bit of a 30-byte DISPATCH and all 240 corruptions are rejected."));

// ---------------- 4 ----------------
C.push(H1("4 Communication Procedures"));
C.push(P("**Session start.** A worker repeats WORKER_JOIN every 0.5 s until JOIN_OK (gives up after 60 s). A repeated JOIN from the same address is re-answered, so a lost JOIN_OK is harmless. A JOIN that uses the Worker_ID of a worker that is not DEAD but comes from a different address is rejected without reply, so two processes cannot share an identity; a restarted worker keeps retrying and is accepted once the hub has declared the old one DEAD. The hub starts dispatching when `--expect` workers (default 4) have joined; later joiners are accepted."));
C.push(P("**Data exchange.** The hub keeps at most one task in flight per ACTIVE worker. For an idle ACTIVE worker `w` it scans the first 64 queue entries and takes the first task that did not last time out on `w` (unless no other ACTIVE worker exists); requeued tasks sit at the front, so they go to a different worker (M4). It records `(Task_ID, Worker_ID) → (time, attempt)` and sends TASK_DISPATCH. The worker drains its socket, keeps only the newest dispatch as its waiting task (older ones are dropped and logged `STALE_DROPPED`), computes, caches, sends TASK_RESULT and keeps it until ACKed. On a valid RESULT the hub ACKs, registers it if the Task_ID is new, takes an RTT sample if unambiguous and dispatches the next task."));
C.push(table([2000, 2300, 3300, 2002], ["Event", "Detected by", "Action", "Metric"], [
  ["DISPATCH lost", "Hub RTO", "Requeue, re-dispatch to a different worker", "timeouts, reassigned"],
  ["RESULT lost", "Worker RTO (first), else hub RTO", "RETX resend; if the hub fires first the task also runs elsewhere", "result_retransmissions, duplicate_executions"],
  ["ACK lost / delayed", "Worker RTO", "RETX resend; hub re-ACKs, drops duplicate", "duplicate_results_dropped"],
  ["Worker crash", "Hub RTO, then probation, then silence > 3 s", "Task re-dispatched; no new tasks to the worker", "timeouts, reassigned"],
  ["Duplicate DISPATCH", "Worker cache", "Cached result re-sent, no recompute", "duplicate_dispatches"],
  ["Corrupt datagram", "Kernel UDP checksum, then CRC / length / version", "Drop; timers recover", "bad_packets, invalid_datagrams"],
  ["Duplicate Worker_ID", "Hub, on WORKER_JOIN", "No JOIN_OK sent", "hub console"],
  ["No ACK after 20 tries", "Worker", "GAVE_UP; hub reassigns", "gave_up"],
], { size: 16 }));
C.push(gap());
C.push(P("**Shutdown.** After the last result the hub sends HEARTBEAT+DONE ten times, 50 ms apart; a worker that hears nothing for 10 s exits by itself. Workers write a summary on exit; a hard-killed worker writes none, which the experiment scripts tolerate."));

// ---------------- 5 ----------------
C.push(H1("5 Reliability & Performance Features"));
C.push(P("**Hub timer (Karn-safe).** One estimator per worker. A dispatch→result RTT is used only if the task was sent to that worker exactly once, the echoed attempt matches and RETX is not set (otherwise `rtt_samples_skipped`). Each timeout doubles the worker's RTO; a clean sample recomputes it."));
C.push(P("**Worker timer.** The worker times result→ACK with the same estimator but starts at 200 ms (`--result-rto`) and has a floor of 100 ms, so a lost result or ACK is normally repaired by the worker _before_ the hub's 200 ms timer fires. Each retransmission doubles the RTO and the back-off persists until a clean sample, avoiding Karn starvation. At most 20 transmissions per result. Under a constant 150 ms hub-outbound delay the worker's RTO converged to ≈171 ms in all 20 workers and no result was ever retransmitted."));
C.push(P("**Exactly-once state.** Per task the hub stores the completed flag, the answering worker and attempt; per result the worker stores the cached payload. The hub ACKs every valid RESULT, duplicates included, because the ACK stops the worker's retransmissions. Nothing expires within a job, so a late duplicate can never be counted."));
C.push(P("**Liveness.** Workers heartbeat every second from their own thread; the hub beacons every second. The hub marks a worker PROBATION after two consecutive timeouts (`--probation-after`) and DEAD after 3 s without any packet (`--dead-after`); any packet revives it. In the long crash scenario the hub declared the killed worker dead " + f1(R.dead_extra.kill_to_declared_dead_s[1]) + " s after the kill in all 5 runs."));
const rto = ["rto_100ms", "rto_200ms", "rto_400ms", "rto_800ms"];
C.push(P("**Timeout selection (hub minimum RTO, 10 % loss, 5 runs each).**", { keepNext: true, after: 40 }));
C.push(table([1500, 2400, 1400, 2100, 2202], ["Hub min RTO", "Completion time, s", "Timeouts", "Reassigned tasks", "Duplicate executions"],
  rto.map((s, i) => [["100 ms", "200 ms (chosen)", "400 ms", "800 ms"][i], mm(s, "total_completion_time_s", f1), mm(s, "timeouts", f0), mm(s, "reassigned_task_count", f0), mm(s, "duplicate_executions", f0)]),
  { size: 16, align: ["left", "center", "center", "center", "center"] }));
C.push(P(`Completion time grows about linearly with the RTO because every lost dispatch stalls a worker for one RTO, while redundant work falls (${f0(R.rto_100ms.duplicate_executions[1])} → ${f0(R.rto_800ms.duplicate_executions[1])} duplicate executions per 1,000 tasks) as the worker's own retransmission gets time to repair a lost result. 100 ms is fastest on loopback but costs ${(R.rto_100ms.duplicate_executions[1] / R.rto_200ms.duplicate_executions[1]).toFixed(1)}× the redundant work and would time out spuriously when the RTT exceeds 100 ms (not tested). We keep **200 ms**, the specification's example value.`, { after: 80 }));
C.push(P(`**Non-blocking results.** The Phase 1 worker was stop-and-wait (no new task until the previous result was ACKed). With 10 % loss the median completion time is ${f1(R.severe_loss_sw.total_completion_time_s[1])} s with stop-and-wait and ${f1(R.severe_loss.total_completion_time_s[1])} s without (flag \`--stop-and-wait\` restores the old behaviour); duplicate executions are ${f0(R.severe_loss_sw.duplicate_executions[1])} and ${f0(R.severe_loss.duplicate_executions[1])} respectively, and reassigned tasks ${f0(R.severe_loss_sw.reassigned_task_count[1])} and ${f0(R.severe_loss.reassigned_task_count[1])}.`));
C.push(P(`**Error detection.** In the robustness run (5 % loss, 5 % duplication, 2 % corruption, both ways) the captures hold a median of ${f0(R.robustness.corrupt_in_capture[1])} corrupted datagrams per run. Their UDP checksums are wrong, so the Linux kernel discarded them before the application (\`bad_packets\` = ${f0(R.robustness.bad_packets[2])}), and all 1,000 tasks were still registered exactly once in all 5 runs. The RJDAP CRC is the second line of defence; the unit tests exercise it directly.`));

// ---------------- 6 ----------------
C.push(H1("6 Experimental Evaluation Plan"));
C.push(P("**Metrics.** `total_completion_time` (first dispatch → last registered result), `reassigned_task_count` (distinct tasks dispatched to a second, different worker), `duplicate_results_dropped` (results for an already completed Task_ID that were ACKed and ignored), `worker_idle_time_ms` (worker lifetime − compute time). Extra: `duplicate_executions` (executions − distinct tasks executed; must be 0 in the baseline), `result_retransmissions`, `timeouts`, `bad_packets`."));
C.push(P("**Scenarios and impairment.** All reported results use real `tc netem` on loopback plus tcpdump (`run_experiments.py --impair tc`, root). A user-space proxy (`netem_proxy.py`) is available where netem is not. Delayed ACKs delay only packets leaving the hub, classified by UDP source port 9000. `netem_apply.sh` / `netem_clear.sh` apply and remove each profile.", { keepNext: true }));
C.push(table([1500, 5100, 3002], ["Scenario", "Linux (`<IF>` = lo)", "Windows / no root"], [
  ["Baseline", "none", "none"],
  ["Worker crash", "none; runner SIGKILLs worker 1 right after a dispatch to it, once 40 % of tasks are done (20 % in the long variant)", "`Process.kill()`"],
  ["Severe loss", "`sudo tc qdisc add dev <IF> root netem loss 10%`", "Clumsy Drop 10 %, or `netem_proxy.py --up-loss 10 --down-loss 10`"],
  ["Delayed ACKs", "`tc qdisc add dev <IF> root handle 1: prio`; `tc qdisc add dev <IF> parent 1:3 handle 30: netem delay 150ms`; `tc filter add dev <IF> protocol ip parent 1:0 prio 3 u32 match ip sport 9000 0xffff flowid 1:3`", "`netem_proxy.py --down-delay 150`"],
  ["Cleanup", "`sudo tc qdisc del dev <IF> root`", "stop the proxy"],
], { size: 15 }));
C.push(P("Extra scenarios: loss sweep 0–20 %, timeout study, robustness (`netem loss 5% duplicate 5% corrupt 2%`), stop-and-wait ablation.", { after: 60 }));
C.push(P("**Procedure.** `./run_experiments.sh` runs each scenario **5 times** with task seed 42 (netem's random loss is not seeded; the optional proxy uses seeds 1000 + repetition); `aggregate.py` writes `all_runs.csv`, `scenario_summary.csv` (min/median/max) and `acceptance_report.txt`; `make_plots.py` rebuilds every figure. Each run is stored in `results/raw/<scenario>/rep<k>_seed<S>_<timestamp>/` with all packet logs, per-task CSVs, pcaps, `run_info.json` and `events.csv`. 18 unit/integration tests are in `test_rjdap.py`."));
C.push(P(`**Results** (${R.n_runs} runs, all met their acceptance criteria; median (min–max), 1,000 tasks, 4 workers). Plots and interpretation are in the technical report.`, { keepNext: true, after: 40 }));
const rows = [["baseline", "Baseline"], ["worker_crash", "Worker crash"], ["worker_crash_dead", "Worker crash (long)"], ["severe_loss", "Severe loss 10 %"], ["delayed_acks", "Delayed ACKs 150 ms"]];
C.push(table([1700, 1800, 1300, 1500, 1500, 1802], ["Scenario", "Time, s", "Reassigned", "Dup. results dropped", "Dup. executions", "Idle ms / worker"],
  rows.map(([s, n]) => [n, mm(s, "total_completion_time_s", f2), mm(s, "reassigned_task_count", f0), mm(s, "duplicate_results_dropped", f0), mm(s, "duplicate_executions", f0), mm(s, "worker_idle_time_ms_mean", f0)]),
  { size: 15, align: ["left", "center", "center", "center", "center", "center"] }));
C.push(P(`The crash was detected ${f0(R.crash_extra.kill_to_first_timeout_ms[1])} ms after the kill (one RTO floor) with exactly 2 tasks re-dispatched per run. Loss costs about N·(p + p²) reassignments (110 expected, ${f0(R.severe_loss.reassigned_task_count[1])} observed at p = 10 %). With one task in flight per worker, the 150 ms delay costs one hub→worker delay per task: 250 tasks × ≈153 ms ≈ ${f1(R.delayed_acks.total_completion_time_s[1])} s.`, { after: 60 }));
C.push(callout(["**Evaluation environment.** Linux under WSL2 (kernel 6.18.58.1-microsoft-standard-WSL2), Python 3.14.4, 12 logical CPUs; hub and four workers on one host over `lo`. Impairment by kernel `tc netem`; one tcpdump capture per run. Absolute times depend on this machine."], "FFF4E0"));

// ---------------- 7 ----------------
C.push(H1("7 Example Use Case Walkthrough"));
C.push(png("figures/fig_traces.png", 5.7));
C.push(CAP("**Figure 3.** (a) Two lost ACKs are repaired by two worker retransmissions. (b) A killed worker: the hub's timer expires and another worker completes the task."));
C.push(P("**Trace (a)**, severe_loss rep 1, task 0 (capture merged with the sender logs; netem-dropped datagrams are those sent but never captured):", { keepNext: true, after: 40 }));
C.push(mono([
  "    0.000 ms  H->W  TASK_DISPATCH worker=2 task=0 attempt=1 len=30 seed=42 start=0 count=2000 bits=12",
  "    0.478 ms  W->H  TASK_RESULT   worker=2 task=0 attempt=1 len=26 found=1 nonce=415 hashes=416",
  "    0.608 ms  H->W  ACK_RESULT    ** LOST **",
  "  207.917 ms  W->H  TASK_RESULT   worker=2 task=0 attempt=1 flags=[RETX] len=26      (hub: DUPLICATE_DROPPED)",
  "  208.428 ms  H->W  ACK_RESULT    ** LOST **",
  "  612.857 ms  W->H  TASK_RESULT   worker=2 task=0 attempt=1 flags=[RETX] len=26      (hub: DUPLICATE_DROPPED)",
  "  613.198 ms  H->W  ACK_RESULT    worker=2 task=0 attempt=1 len=13"]));
C.push(P("The worker resent after about 207 ms and, having doubled its timer, again after about 405 ms. The RETX flag keeps both copies out of the RTT estimate. The result was computed once, registered once and two duplicates were counted.", { after: 60 }));
C.push(P("**Trace (b)**, worker_crash rep 1, task 404:", { keepNext: true, after: 40 }));
C.push(mono([
  "    0.000 ms  H->W  TASK_DISPATCH worker=1 task=404 attempt=1               (worker 1 is hard-killed)",
  "  200.375 ms  hub   EVENT TIMEOUT worker=1 attempt=1 rto_now=0.400",
  "  200.396 ms  H->W  TASK_DISPATCH worker=4 task=404 attempt=2",
  "  200.417 ms  hub   EVENT REDISPATCH worker=4 attempt=2 (earlier workers=1)",
  "  201.587 ms  W->H  TASK_RESULT   worker=4 task=404 attempt=2 len=26",
  "  201.656 ms  H->W  ACK_RESULT    worker=4 task=404 attempt=2 len=13"]));
C.push(P("A third excerpt (severe_loss rep 1, task 543) shows a lost result racing the hub timer: the hub re-dispatched at 200.6 ms, worker 4 answered at 202.2 ms, and worker 3's own RETX, arriving at 202.4 ms, was ACKed and dropped: executed twice, counted once. More traces: `results/pcap_excerpts/`; the Wireshark dissector is `code/rjdap.lua`.", { after: 60 }));

// ---------------- 8 ----------------
C.push(H1("8 Limitations & Future Work"));
C.push(B("**One task in flight per worker** caps throughput at one task per round trip per worker (38.2 s in the 150 ms scenario). A window sized to RTT / compute time would hide the delay; the per-task state machine already allows it."));
C.push(B("**Fixed liveness constants** (probation after 2 timeouts, dead after 3 s) are not adapted to the heartbeat loss rate: at very high loss a live worker may be parked until its next heartbeat. Hub-liveness on the worker side is a plain silence timer (10 s)."));
C.push(B("**No authentication**; integrity is a 16-bit checksum, so a malicious node could forge results (a keyed MAC could use the reserved flag bits). **Single hub** is a single point of failure."));
C.push(B("**Measurement caveats.** One machine (WSL2) over loopback, one workload size. netem loss is not seeded, so loss patterns differ between reruns. The reported measurements do not cover native Windows. The duplicate Worker_ID check applies only to WORKER_JOIN; later datagrams are not tied to a source address."));
C.push(B("**Tiny tasks.** Compute time is far below network time; long-running tasks (progress heartbeats, cancellation) are future work."));

// ---------------- 9 ----------------
C.push(H1("9 References"));
C.push(N("J. Postel, “User Datagram Protocol,” RFC 768, 1980.", "refs"));
C.push(N("V. Paxson, M. Allman, J. Chu, M. Sargent, “Computing TCP’s Retransmission Timer,” RFC 6298, 2011.", "refs"));
C.push(N("P. Karn, C. Partridge, “Improving Round-Trip Time Estimates in Reliable Transport Protocols,” ACM SIGCOMM, 1987.", "refs"));
C.push(N("Z. Shelby, K. Hartke, C. Bormann, “The Constrained Application Protocol (CoAP),” RFC 7252, 2014.", "refs"));
C.push(N("A. Stanford-Clark, H. Hong, “MQTT-SN Protocol Specification v1.2,” 2013.", "refs"));
C.push(N("S. Hemminger, “Network Emulation with NetEm,” linux.conf.au, 2005; `tc-netem(8)`.", "refs"));

const doc = new Document({
  creator: "RJDAP Group 6", title: "RJDAP v1 Mini-RFC (Final)",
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
      new TextRun({ text: "RJDAP v1 — Mini-RFC, Final", font: F, size: 16, color: "666666" }),
      new TextRun({ text: "\tCSE361 Computer Networks · Fall 2026 · Project 2", font: F, size: 16, color: "666666" })],
      tabStops: [{ type: D.TabStopType.RIGHT, position: W }] })] }) },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER,
      children: [new TextRun({ children: ["Page ", PageNumber.CURRENT, " of ", PageNumber.TOTAL_PAGES], font: F, size: 16, color: "666666" })] })] }) },
    children: C,
  }],
});
Packer.toBuffer(doc).then((b) => { fs.writeFileSync("RJDAP_RFC_Final.docx", b); console.log("written", b.length); });
