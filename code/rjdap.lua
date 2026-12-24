-- rjdap.lua : Wireshark dissector for RJDAP v1 (hub UDP port 9000).
-- Install:  copy to ~/.local/lib/wireshark/plugins/  (Linux)  or  %APPDATA%\Wireshark\plugins\  (Windows),
--           or run:  wireshark -X lua_script:rjdap.lua capture.pcap
-- If your capture uses another hub port, change HUB_PORT below (or use "Decode As... UDP -> RJDAP").
local HUB_PORT = 9000
local rjdap = Proto("rjdap", "RJDAP v1 (Reliable Job Dispatch & Aggregation Protocol)")

local types = {[0]="WORKER_JOIN", [1]="HEARTBEAT", [2]="TASK_DISPATCH", [3]="TASK_RESULT", [4]="ACK_RESULT"}
local f = rjdap.fields
f.ver   = ProtoField.uint8 ("rjdap.version", "Version", base.DEC, nil, 0xF0)
f.mtype = ProtoField.uint8 ("rjdap.type", "MsgType", base.DEC, types, 0x0F)
f.flags = ProtoField.uint8 ("rjdap.flags", "Flags", base.HEX)
f.join  = ProtoField.bool  ("rjdap.flags.join_ok", "JOIN_OK", 8, nil, 0x01)
f.done  = ProtoField.bool  ("rjdap.flags.done", "DONE", 8, nil, 0x02)
f.retx  = ProtoField.bool  ("rjdap.flags.retx", "RETX", 8, nil, 0x04)
f.wid   = ProtoField.uint16("rjdap.worker_id", "Worker_ID", base.DEC)
f.tid   = ProtoField.uint32("rjdap.task_id", "Task_ID", base.DEC)
f.att   = ProtoField.uint8 ("rjdap.attempt", "Attempt_Num", base.DEC)
f.plen  = ProtoField.uint16("rjdap.payload_length", "Payload_Length", base.DEC)
f.csum  = ProtoField.uint16("rjdap.checksum", "Payload_Checksum", base.HEX)
f.seed  = ProtoField.uint32("rjdap.seed", "Seed", base.DEC)
f.start = ProtoField.uint64("rjdap.start", "Start", base.DEC)
f.count = ProtoField.uint32("rjdap.count", "Count", base.DEC)
f.bits  = ProtoField.uint8 ("rjdap.bits", "Difficulty_Bits", base.DEC)
f.found = ProtoField.uint8 ("rjdap.found", "Found", base.DEC)
f.nonce = ProtoField.uint64("rjdap.nonce", "Nonce", base.DEC)
f.hashes= ProtoField.uint32("rjdap.hashes_done", "Hashes_Done", base.DEC)

function rjdap.dissector(buf, pinfo, tree)
  if buf:len() < 13 then return end
  pinfo.cols.protocol = "RJDAP"
  local t = tree:add(rjdap, buf(0, buf:len()))
  t:add(f.ver, buf(0,1)); t:add(f.mtype, buf(0,1))
  local ft = t:add(f.flags, buf(1,1))
  ft:add(f.join, buf(1,1)); ft:add(f.done, buf(1,1)); ft:add(f.retx, buf(1,1))
  t:add(f.wid, buf(2,2)); t:add(f.tid, buf(4,4)); t:add(f.att, buf(8,1))
  t:add(f.plen, buf(9,2)); t:add(f.csum, buf(11,2))
  local mt = buf(0,1):uint() % 16
  local fl = buf(1,1):uint()
  local info = (types[mt] or "?") .. " worker=" .. buf(2,2):uint() .. " task=" .. buf(4,4):uint() ..
               " attempt=" .. buf(8,1):uint()
  if bit.band(fl, 0x04) ~= 0 then info = info .. " [RETX]" end
  if bit.band(fl, 0x01) ~= 0 then info = info .. " [JOIN_OK]" end
  if bit.band(fl, 0x02) ~= 0 then info = info .. " [DONE]" end
  if mt == 2 and buf:len() >= 30 then
    t:add(f.seed, buf(13,4)); t:add(f.start, buf(17,8)); t:add(f.count, buf(25,4)); t:add(f.bits, buf(29,1))
  elseif mt == 3 and buf:len() >= 26 then
    t:add(f.found, buf(13,1)); t:add(f.nonce, buf(14,8)); t:add(f.hashes, buf(22,4))
  end
  pinfo.cols.info = info
end
DissectorTable.get("udp.port"):add(HUB_PORT, rjdap)
-- the proxy backend gives each worker a different UDP source port; the hub port above is enough
-- because every datagram has the hub as one endpoint.
