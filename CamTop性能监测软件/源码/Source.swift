import Foundation
import IOKit
import Darwin

struct Failure: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

func hexBytes(_ text: String) -> Data? {
    let t = text.filter { !$0.isWhitespace }
    guard !t.isEmpty, t.count.isMultiple(of: 2), t.allSatisfy({ $0.isHexDigit }) else { return nil }
    var out = Data()
    out.reserveCapacity(t.count / 2)
    var high: UInt8?
    for ch in t {
        guard let v = ch.hexDigitValue else { return nil }
        if let h = high {
            out.append(h << 4 | UInt8(v))
            high = nil
        } else {
            high = UInt8(v)
        }
    }
    return out
}

func le32(_ data: Data) -> UInt32 {
    var v: UInt32 = 0
    for (i, b) in data.prefix(4).enumerated() { v |= UInt32(b) << (8 * UInt32(i)) }
    return v
}

func le64(_ data: Data) -> UInt64 {
    var v: UInt64 = 0
    for (i, b) in data.prefix(8).enumerated() { v |= UInt64(b) << (8 * UInt64(i)) }
    return v
}

struct Reading: Codable {
    let cpu: Double
    let available: Int
    let total: Int
    var load1: Double? = nil
    var load5: Double? = nil
    var load15: Double? = nil
    var running: Int? = nil
    var threads: Int? = nil
    var uptime: Double? = nil
    var mem: [String: Int]? = nil
    var memory: Double { total > 0 ? 100 * Double(total - available) / Double(total) : 0 }
    func memValue(_ key: String) -> Int? { mem?[key] }
}

struct SceneRecord: Codable {
    let title: String
    let samples: [Reading]
    let host: [Double]
    let instructions: [Double]

    static func load() throws -> [SceneRecord] {
        guard let url = Bundle.main.url(forResource: "scenes", withExtension: "json") else {
            throw Failure("缺少模拟器记录")
        }
        return try JSONDecoder().decode([SceneRecord].self, from: Data(contentsOf: url))
    }
}

/// Linux `/proc` snapshot. Every field except the CPU ticks is optional so
/// minimal test frames and full live frames share the parser.
struct LinuxStats {
    let ticks: [Int64]
    let mem: [String: Int]
    let load1: Double?
    let load5: Double?
    let load15: Double?
    let running: Int?
    let threads: Int?
    let uptime: Double?
    let idleUptime: Double?
    var total: Int { mem["MemTotal"] ?? 0 }
    var available: Int { mem["MemAvailable"] ?? 0 }

    init?(lines: [String]) {
        var ticks: [Int64]?
        var mem: [String: Int] = [:]
        var load1: Double?, load5: Double?, load15: Double?
        var running: Int?, threads: Int?, uptime: Double?, idleUptime: Double?
        for line in lines {
            let f = line.split(whereSeparator: { $0.isWhitespace })
            guard !f.isEmpty else { continue }
            if ticks == nil, f[0] == "cpu", f.count >= 9 {
                let vals = f[1...8].compactMap { Int64($0) }
                if vals.count == 8 { ticks = vals }
                continue
            }
            if f.count == 3, f[0].hasSuffix(":"), f[2] == "kB", let value = Int(f[1]) {
                mem[String(f[0].dropLast())] = value
                continue
            }
            if load1 == nil, f.count == 5, let a = Double(f[0]), let b = Double(f[1]), let c = Double(f[2]) {
                let parts = f[3].split(separator: "/")
                if parts.count == 2, let r = Int(parts[0]), let t = Int(parts[1]) {
                    load1 = a; load5 = b; load15 = c; running = r; threads = t
                    continue
                }
            }
            if uptime == nil, f.count == 2, let u = Double(f[0]), let iu = Double(f[1]) {
                uptime = u; idleUptime = iu
                continue
            }
        }
        guard let t = ticks, t.allSatisfy({ $0 >= 0 && $0 < Int64.max / 8 }) else { return nil }
        self.ticks = t
        self.mem = mem
        self.load1 = load1; self.load5 = load5; self.load15 = load15
        self.running = running; self.threads = threads
        self.uptime = uptime; self.idleUptime = idleUptime
    }

    /// Compares two snapshots. Returns nil when the counters are unusable
    /// (stalled, rewound or the memory size changed) instead of guessing.
    func reading(vs old: LinuxStats?) -> Reading? {
        guard let old else { return nil }
        let delta = zip(ticks, old.ticks).map { $0 - $1 }
        let sum = delta.reduce(0, +)
        guard total > 0, total == old.total, available <= total, sum > 0, delta.allSatisfy({ $0 >= 0 }) else { return nil }
        let busy = sum - delta[3] - delta[4]
        return Reading(cpu: max(0, 100 * Double(busy) / Double(sum)),
                       available: available, total: total,
                       load1: load1, load5: load5, load15: load15,
                       running: running, threads: threads, uptime: uptime, mem: mem)
    }
}

// V2.7 only. Addresses are fixed in the Mac binary. No input from the console
// or the UI is interpolated as an address or a data parameter.
struct RTOSSample {
    static let clock: UInt64 = 0x417D29580
    static let bases: [UInt64] = [0x417D87AB0, 0x417D87C00, 0x417D87D50]
    static let names = ["TSK1002", "TSK2003", "TSK4004"]
    static let identity = bases.flatMap { [$0 + 0x10, $0 + 0x140, $0 + 0x148] }
    static let counters = [clock] + bases.map { $0 + 0x108 } + [clock]
    let before: UInt64
    let after: UInt64
    let idle: [UInt64]
    var midpoint: UInt64 { before + (after - before) / 2 }

    init(before: UInt64, after: UInt64, idle: [UInt64]) {
        self.before = before
        self.after = after
        self.idle = idle
    }

    static func parse(_ lines: [String], expected: [UInt64]) throws -> [UInt64] {
        var values: [UInt64] = []
        for line in lines {
            let fields = line.split(whereSeparator: { $0.isWhitespace })
            guard fields.starts(with: ["Read", "at", "address"]) else { continue }
            guard values.count < expected.count, fields.count >= 5,
                  fields[3].hasPrefix("0x"), UInt64(fields[3].dropFirst(2), radix: 16) == expected[values.count],
                  let text = fields.last, text.hasPrefix("0x"), let value = UInt64(text.dropFirst(2), radix: 16)
            else { throw Failure("RTOS 统计地址或格式不匹配") }
            values.append(value)
        }
        guard values.count == expected.count else { throw Failure("RTOS 读数不完整，请检查 V2.7 控制台") }
        return values
    }

    static func verify(_ lines: [String]) throws {
        let values = try parse(lines, expected: identity)
        for i in 0..<3 {
            let name = names[i].utf8.reversed().reduce(UInt64(0)) { ($0 << 8) | UInt64($1) }
            guard values[3*i] & 0xffffffff == UInt64(0x01000083 + i),
                  values[3*i+1] == name, values[3*i+2] & 0xffffffff == 1 << i else {
                throw Failure("CPU\(i) 空闲任务不匹配，请确认机型、版本和屏幕唤醒状态")
            }
        }
    }

    init(lines: [String]) throws {
        let v = try Self.parse(lines, expected: Self.counters)
        guard v[0] > 0, v[4] >= v[0] else { throw Failure("RTOS 时钟无效或已回退") }
        before = v[0]
        after = v[4]
        let packed = Array(v[1...3])
        idle = packed.map { ($0 >> 32) + ($0 & 0xffffffff) }
    }

    /// Validates the three idle TCBs read through the coherent `/dev/exmem`
    /// mapping. `data` is the concatenation of the three 0x150-byte slots.
    static func verifyTCBs(_ data: Data) throws {
        guard data.count >= 3 * 0x150 else { throw Failure("RTOS 任务表校验数据不完整") }
        for i in 0..<3 {
            let off = i * 0x150
            let tid = le32(data[(off + 0x10)..<(off + 0x14)])
            let nameBytes = data[(off + 0x140)..<(off + 0x148)]
            let name = String(decoding: nameBytes.prefix { $0 != 0 }, as: UTF8.self)
            let aff = le32(data[(off + 0x148)..<(off + 0x14C)])
            guard tid == UInt32(0x01000083 + i), name == names[i], aff == UInt32(1 << i) else {
                throw Failure("CPU\(i) 空闲任务不匹配（期望 \(names[i])），请确认机型 V2.7 与屏幕唤醒状态")
            }
        }
    }
}

struct RTOSWindow {
    var current: RTOSSample?
    var rates: [Double?] = [nil, nil, nil]
    var note = "等待连接"
    private(set) var lastDelta: Double = 0
    private(set) var tickRate: Double?
    private var streak = [0, 0, 0]
    private var lastTime = 0.0
    private var frequency: Double?
    private var invalidWindows = 0
    var shouldStop: Bool { invalidWindows >= 3 }

    mutating func accept(_ sample: RTOSSample, at time: Double) {
        let elapsed = time - lastTime
        let old = current
        current = sample
        lastTime = time
        rates = [nil, nil, nil]
        lastDelta = 0
        guard let old else { note = "已核对三核身份，等待计数增量"; return }
        invalidWindows += 1
        guard sample.before > old.after, (0.5...3).contains(elapsed) else {
            note = "时钟停滞、回退或采样间隔异常"
            streak = [0, 0, 0]
            frequency = nil
            tickRate = nil
            return
        }
        let dt = Double(sample.midpoint - old.midpoint)
        let hz = dt / elapsed
        let spread = Double(max(sample.after - sample.before, old.after - old.before))
        guard dt >= 50, spread <= dt * 0.05,
              frequency.map({ (0.85...1.15).contains(hz / $0) }) ?? true else {
            note = "时钟不同步或读取耗时过长"
            streak = [0, 0, 0]
            frequency = nil
            tickRate = nil
            return
        }
        frequency = frequency ?? hz
        tickRate = hz
        lastDelta = dt
        for i in 0..<3 {
            guard sample.idle[i] >= old.idle[i] else { streak[i] = 0; continue }
            let idle = Double(sample.idle[i] - old.idle[i])
            guard idle > 0, idle <= dt else { streak[i] = 0; continue }
            streak[i] += 1
            if streak[i] >= 2 { rates[i] = 100 * (1 - idle / dt) }
        }
        if streak.contains(where: { $0 > 0 }) { invalidWindows = 0 }
        if streak.contains(0) { note = "缺值核的空闲计数停滞、重置或越界" }
        else if streak.contains(1) { note = "正在复核连续两个采样窗口" }
        else { note = "每核估算 · 本轮时钟 +\(Int(dt))" }
    }
}

struct Snapshot {
    let stats: LinuxStats
    let rtos: RTOSSample?

    init(lines: [String]) throws {
        var linuxLines: [String] = []
        var hexValues: [Data] = []
        var afterMarker = false
        for line in lines {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if trimmed == "CTK" { afterMarker = true; continue }
            if afterMarker {
                if trimmed.isEmpty { continue }
                if let d = hexBytes(trimmed), d.count == 8 { hexValues.append(d) }
            } else if !trimmed.isEmpty {
                linuxLines.append(line)
            }
        }
        guard let stats = LinuxStats(lines: linuxLines), stats.total > 0,
              stats.mem["MemAvailable"] != nil, stats.available <= stats.total else {
            throw Failure("统计格式不完整，请检查相机控制台")
        }
        self.stats = stats
        if hexValues.count == 5 {
            let idle = (1...3).map { idx -> UInt64 in
                let v = le64(hexValues[idx])
                return (v & 0xffffffff) + (v >> 32)
            }
            rtos = RTOSSample(before: le64(hexValues[0]), after: le64(hexValues[4]), idle: idle)
        } else {
            rtos = nil
        }
    }
    var total: Int { stats.total }
    var available: Int { stats.available }
    func compared(to old: Snapshot) throws -> Reading {
        guard let r = stats.reading(vs: old.stats) else {
            throw Failure("计数器停滞或回退，请重新连接")
        }
        return r
    }
}

struct TopTask: Equatable {
    let name: String
    let busy: Double
}

/// Task-level accelerator proxies from one `readmem mem` TCB delta.
/// Values are sums of RTOS task busy % (one core = 100%), NOT hardware engine
/// utilization. Fixed keys match the `ACC` line: gpu, npu (IAOPTSK+SCOJTSK),
/// af (AF-only workers), isp, pb3 (postboot3 mixed), pb1 (postboot1),
/// pb5, sensor, audio.
struct AccelTaskTick: Equatable {
    let gpu: Double
    let npu: Double
    let af: Double
    let isp: Double
    let pb3: Double
    let pb1: Double
    let pb5: Double
    let sensor: Double
    let audio: Double

    static let zero = AccelTaskTick(gpu: 0, npu: 0, af: 0, isp: 0, pb3: 0, pb1: 0, pb5: 0, sensor: 0, audio: 0)
}

struct MemTick {
    let smuUsed: UInt64
    let smuActive: Int
    let smuNS: UInt64
    let smuSec: UInt64
    let stkUsed: UInt64
    let stkRes: UInt64
    let tops: [[TopTask]]
    let accel: AccelTaskTick?
}

/// Parses the one-line `readmem mem` output:
/// `MEM smu_used=... ...` plus optional `TOP0 name=busy ...` lines.
func parseMemTick(_ lines: [String]) -> MemTick? {
    guard let line = lines.first(where: { $0.contains("MEM smu_used=") }) else { return nil }
    var d: [String: UInt64] = [:]
    for tok in line.split(whereSeparator: { $0.isWhitespace }) {
        let parts = tok.split(separator: "=", maxSplits: 1)
        if parts.count == 2, let v = UInt64(parts[1]) { d[String(parts[0])] = v }
    }
    guard let used = d["smu_used"], let active = d["smu_active"], let ns = d["smu_ns"],
          let sec = d["smu_sec"], let stk = d["stk_used"], let res = d["stk_res"] else { return nil }
    var tops: [[TopTask]] = [[], [], []]
    for l in lines {
        let t = l.trimmingCharacters(in: .whitespaces)
        guard t.hasPrefix("TOP"), t.count > 3, let core = Int(t.dropFirst(3).prefix(1)), (0..<3).contains(core) else { continue }
        let f = t.split(whereSeparator: { $0.isWhitespace })
        for tok in f.dropFirst() {
            let parts = tok.split(separator: "=", maxSplits: 1)
            if parts.count == 2, let b = Double(parts[1]) { tops[core].append(TopTask(name: String(parts[0]), busy: b)) }
        }
    }
    var accel: AccelTaskTick?
    if let line = lines.first(where: { $0.trimmingCharacters(in: .whitespaces).hasPrefix("ACC") }) {
        accel = parseAccelLine(line)
    }
    return MemTick(smuUsed: used, smuActive: Int(active), smuNS: ns, smuSec: sec, stkUsed: stk, stkRes: res, tops: tops, accel: accel)
}

func parseAccelLine(_ line: String) -> AccelTaskTick? {
    let parts = line.split(whereSeparator: { $0.isWhitespace })
    guard parts.first == "ACC" else { return nil }
    var d: [String: Double] = [:]
    for tok in parts.dropFirst() {
        let kv = tok.split(separator: "=", maxSplits: 1)
        if kv.count == 2, let v = Double(kv[1]) { d[String(kv[0])] = v }
    }
    guard d["gpu"] != nil || d["isp"] != nil else { return nil }
    return AccelTaskTick(gpu: d["gpu"] ?? 0, npu: d["npu"] ?? 0, af: d["af"] ?? 0, isp: d["isp"] ?? 0,
                         pb3: d["pb3"] ?? 0, pb1: d["pb1"] ?? 0, pb5: d["pb5"] ?? 0,
                         sensor: d["sensor"] ?? 0, audio: d["audio"] ?? 0)
}

/// One read-only `readmem hw` snapshot. Raw fields are kept so the UI can show
/// exactly what was read; the decoded helpers use the GPL snidsp / galcore
/// definitions documented in readmem.c. This is a status snapshot, not a load
/// percentage.
struct AccelHWStatus: Equatable {
    let time: Date
    let gpuOK: Bool
    let gpuIdle: UInt32?
    let gpuChip: UInt32?
    let gpuModel: UInt32?
    let gpuDevice: String
    let npuOK: Bool
    let psumon: UInt32?
    let cnnCtrl1: UInt32?
    let dspDevice: String
    let samples: Int?
    let windowMs: Double?
    let gpuBusyPct: Double?
    let npuBusyPct: Double?
    let dsp0BusyPct: Double?
    let dsp1BusyPct: Double?
    let dspBusyPct: Double?

    init(time: Date, gpuOK: Bool, gpuIdle: UInt32?, gpuChip: UInt32?, gpuModel: UInt32?,
         gpuDevice: String, npuOK: Bool, psumon: UInt32?, cnnCtrl1: UInt32?, dspDevice: String,
         samples: Int? = nil, windowMs: Double? = nil, gpuBusyPct: Double? = nil,
         npuBusyPct: Double? = nil, dsp0BusyPct: Double? = nil, dsp1BusyPct: Double? = nil,
         dspBusyPct: Double? = nil) {
        self.time = time; self.gpuOK = gpuOK; self.gpuIdle = gpuIdle; self.gpuChip = gpuChip
        self.gpuModel = gpuModel; self.gpuDevice = gpuDevice; self.npuOK = npuOK
        self.psumon = psumon; self.cnnCtrl1 = cnnCtrl1; self.dspDevice = dspDevice
        self.samples = samples; self.windowMs = windowMs; self.gpuBusyPct = gpuBusyPct
        self.npuBusyPct = npuBusyPct; self.dsp0BusyPct = dsp0BusyPct
        self.dsp1BusyPct = dsp1BusyPct; self.dspBusyPct = dspBusyPct
    }

    var gpuActive: Bool? {
        guard let v = gpuIdle else { return nil }
        return (v & 0x0FFF) != 0x0FFF
    }
    var gpuBusyEngines: [String] {
        guard let v = gpuIdle else { return [] }
        let names = ["FE", "DE", "PE", "SH", "PA", "SE", "RA", "TX", "VG", "IM", "FP", "TS"]
        return names.enumerated().filter { ((v >> $0.offset) & 1) == 0 }.map { $0.element }
    }
    var cnnSysAck: Bool? { cnnCtrl1.map { ($0 & 1) == 1 } }
    var npuActive: Bool? { cnnCtrl1.map { (($0 >> 4) & 1) == 1 } }
    var dspC0Idle: Bool? { psumon.map { (($0 >> 3) & 1) == 1 } }
    var dspC1Idle: Bool? { psumon.map { (($0 >> 19) & 1) == 1 } }
    var dspActive: Bool? {
        guard let a = dspC0Idle, let b = dspC1Idle else { return nil }
        return !(a && b)
    }
}

func parseHWStatus(_ lines: [String], at: Date = Date()) -> AccelHWStatus? {
    guard let line = lines.first(where: { $0.trimmingCharacters(in: .whitespaces).hasPrefix("HW") }) else { return nil }
    let parts = line.split(whereSeparator: { $0.isWhitespace })
    guard parts.first == "HW" else { return nil }
    var d: [String: String] = [:]
    for tok in parts.dropFirst() {
        let kv = tok.split(separator: "=", maxSplits: 1)
        if kv.count == 2 { d[String(kv[0])] = String(kv[1]) }
    }
    func num(_ k: String) -> UInt32? { d[k].flatMap { UInt32($0) } }
    func dbl(_ k: String) -> Double? { d[k].flatMap { Double($0) } }
    let gpuOK = d["gpu_ok"] == "1"
    let npuOK = d["npu_ok"] == "1"
    guard gpuOK || npuOK else { return nil }
    return AccelHWStatus(time: at, gpuOK: gpuOK, gpuIdle: num("gpu_idle"), gpuChip: num("gpu_chip"),
                         gpuModel: num("gpu_model"), gpuDevice: d["gpu_dev"] ?? "?",
                         npuOK: npuOK, psumon: num("psumon"), cnnCtrl1: num("cnn_ctrl1"),
                         dspDevice: d["dsp_dev"] ?? "?",
                         samples: d["samples"].flatMap(Int.init), windowMs: dbl("ms"),
                         gpuBusyPct: dbl("gpu_busy_pct"), npuBusyPct: dbl("npu_busy_pct"),
                         dsp0BusyPct: dbl("dsp0_busy_pct"), dsp1BusyPct: dbl("dsp1_busy_pct"),
                         dspBusyPct: dbl("dsp_busy_pct"))
}

/// One task's state sample distribution from `readmem states`.
/// In v2.8+ (`mode=state43`), `q2` holds genuine CPU-ready percentage
/// (`state(+0x43)==1 && !in_B`) and `waitObj` holds the last observed TCB +0x18
/// wait object VA while in `state==2`. Legacy captures (`isState43 == false`)
/// preserve the old Q2/ready semantics for offline replay compatibility.
struct TaskStateStat: Identifiable {
    let name: String
    let run: Double
    let q2: Double
    let wait: Double
    let other: Double
    let wake: Int
    let waitObj: UInt64?
    var id: String { name }
    var waitObjHex: String {
        guard let w = waitObj, w != 0 else { return "—" }
        return "0x" + String(w, radix: 16, uppercase: false)
    }

    init(name: String, run: Double, q2: Double, wait: Double, other: Double, wake: Int, waitObj: UInt64? = nil) {
        self.name = name; self.run = run; self.q2 = q2; self.wait = wait
        self.other = other; self.wake = wake; self.waitObj = waitObj
    }
}

struct StateSampleResult {
    let samples: Int
    let windowMs: Double
    let hz: Double
    let avgRun: Double
    let avgQ2: Double
    let avgWait: Double
    let avgOther: Double
    let tasks: [TaskStateStat]
    let isState43: Bool

    init(samples: Int, windowMs: Double, hz: Double, avgRun: Double, avgQ2: Double,
         avgWait: Double, avgOther: Double, tasks: [TaskStateStat], isState43: Bool = false) {
        self.samples = samples; self.windowMs = windowMs; self.hz = hz
        self.avgRun = avgRun; self.avgQ2 = avgQ2; self.avgWait = avgWait
        self.avgOther = avgOther; self.tasks = tasks; self.isState43 = isState43
    }
}

func parseStateSample(_ lines: [String]) -> StateSampleResult? {
    var samples = 0
    var windowMs = 0.0, hz = 0.0
    var avgRun = 0.0, avgQ2 = 0.0, avgWait = 0.0, avgOther = 0.0
    var isState43 = false
    var tasks: [TaskStateStat] = []
    for raw in lines {
        let t = raw.trimmingCharacters(in: .whitespaces)
        if t.hasPrefix("STATE ") {
            var d: [String: String] = [:]
            for tok in t.split(whereSeparator: { $0.isWhitespace }).dropFirst() {
                let kv = tok.split(separator: "=", maxSplits: 1)
                if kv.count == 2 { d[String(kv[0])] = String(kv[1]) }
            }
            samples = d["samples"].flatMap(Int.init) ?? 0
            windowMs = d["ms"].flatMap(Double.init) ?? 0
            hz = d["hz"].flatMap(Double.init) ?? 0
            isState43 = (d["mode"] == "state43") || (d["avg_rdy"] != nil)
            avgRun = d["avg_run"].flatMap(Double.init) ?? 0
            // v2.8 emits avg_rdy (state43); v2.5 emits avg_q2; v2.4 emits avg_ready.
            avgQ2 = (d["avg_rdy"] ?? d["avg_q2"] ?? d["avg_ready"]).flatMap(Double.init) ?? 0
            avgWait = d["avg_wait"].flatMap(Double.init) ?? 0
            avgOther = d["avg_other"].flatMap(Double.init) ?? 0
        } else if t.hasPrefix("ST ") {
            let toks = t.split(whereSeparator: { $0.isWhitespace })
            guard toks.count >= 7 else { continue }
            let name = String(toks[1])
            var d: [String: String] = [:]
            for tok in toks.dropFirst(2) {
                let kv = tok.split(separator: "=", maxSplits: 1)
                if kv.count == 2 { d[String(kv[0])] = String(kv[1]) }
            }
            // v2.8 emits rdy= + wobj=; v2.5 emits q2=; legacy emits ready=.
            guard let run = d["run"].flatMap(Double.init),
                  let q2 = (d["rdy"] ?? d["q2"] ?? d["ready"]).flatMap(Double.init),
                  let wait = d["wait"].flatMap(Double.init), let other = d["other"].flatMap(Double.init),
                  let wake = d["wake"].flatMap(Int.init) else { continue }
            let rawWobj = d["wobj"].flatMap { UInt64($0, radix: 16) }
            let waitObj = (rawWobj ?? 0) != 0 ? rawWobj : nil
            tasks.append(TaskStateStat(name: name, run: run, q2: q2, wait: wait, other: other, wake: wake, waitObj: waitObj))
        }
    }
    guard samples > 0, !tasks.isEmpty else { return nil }
    return StateSampleResult(samples: samples, windowMs: windowMs, hz: hz, avgRun: avgRun, avgQ2: avgQ2, avgWait: avgWait, avgOther: avgOther, tasks: tasks, isState43: isState43)
}

// V2.7 full TCB pool. Read-only dump of 43 pages from PA 0x417D7D000;
// slot i (0..<508) belongs to TID i+3; the pool begins at page offset 0x2B0.
struct PoolFrame {
    static let skip = 4_290_941
    static let pages = 43
    static let basePA: UInt64 = 0x417D7D000
    static let offset = 0x2B0
    static let slotSize = 336
    static let slotCount = 508
    let clock: [UInt64]
    let bytes: [UInt8]
    let linux: LinuxStats?
    var midpoint: UInt64 { clock[0] + (clock[1] - clock[0]) / 2 }

    init(clock: [UInt64], bytes: [UInt8], linux: LinuxStats? = nil) {
        self.clock = clock
        self.bytes = bytes
        self.linux = linux
    }
    func u32(_ at: Int) -> UInt32 {
        UInt32(bytes[at]) | UInt32(bytes[at + 1]) << 8 | UInt32(bytes[at + 2]) << 16 | UInt32(bytes[at + 3]) << 24
    }
    func u64(_ at: Int) -> UInt64 { UInt64(u32(at)) | UInt64(u32(at + 4)) << 32 }
    func slot(_ i: Int) -> Int { Self.offset + i * Self.slotSize }
}

private struct SlotInfo {
    let tid: UInt32, pri: Int, aff: UInt32, status: UInt32
    let entry: UInt64, size: UInt64, top: UInt64, sp: UInt64
    let a: UInt32, b: UInt32
    let name: String?, valid: Bool
}

private func slotInfo(_ f: PoolFrame, _ i: Int) -> SlotInfo {
    let p = f.slot(i)
    let tid = f.u32(p + 0x10)
    var text = Data()
    for j in 0..<8 {
        let c = f.bytes[p + 0x140 + j]
        if c == 0 { break }
        text.append(c)
    }
    let name = String(data: text, encoding: .ascii).flatMap { s in
        !s.isEmpty && s.allSatisfy({ (" "..."~").contains($0) }) ? s : nil
    }
    return SlotInfo(tid: tid, pri: Int(f.bytes[p + 0x40]), aff: f.u32(p + 0x148), status: f.u32(p + 0x20),
                    entry: f.u64(p + 0x28), size: UInt64(f.u32(p + 0x38)), top: f.u64(p + 0x118), sp: f.u64(p + 0x120),
                    a: f.u32(p + 0x108), b: f.u32(p + 0x10c), name: name,
                    valid: tid >> 24 == 1 && (tid & 0xFFFF) == UInt32(i + 3))
}

private func lane(_ new: UInt32, _ old: UInt32) -> UInt64 {
    new >= old ? UInt64(new - old) : UInt64(new) + (1 << 32) - UInt64(old)
}

struct TaskRow: Identifiable {
    let id: Int
    let tid: UInt32, name: String, core: Int?, multi: Bool, pri: Int
    let a: UInt64, b: UInt64
    let busy: Double?
    let idle: Bool, stale: Bool
    let status: UInt32, entry: UInt64, size: UInt64, used: UInt64?
    /// Off-CPU share for a single-core-affinity task: 100 − busy%. For
    /// multi-core tasks busy% can exceed 100, so this clamps to 0.
    var offCPU: Double? { busy.map { max(0, 100 - $0) } }
}

struct Scan {
    let clock: Double
    let seconds: Double
    let rows: [TaskRow]
    let linux: Reading?
    let started: Date
    let ended: Date
    var coverage: [Double] {
        (0..<3).map { c in rows.filter { $0.core == c }.reduce(0) { $0 + ($1.busy ?? 0) } }
    }
    var idleBusy: [Double?] { (0..<3).map { c in rows.first { $0.core == c && $0.idle }?.busy } }
    var coreBusy: [Double?] { idleBusy.map { $0.map { max(0, 100 - $0) } } }
}

func coreBusyOf(_ rows: [TaskRow]) -> [Double?] {
    (0..<3).map { c in rows.first { $0.core == c && $0.idle }?.busy.map { max(0, 100 - $0) } }
}
func idleBusyOf(_ rows: [TaskRow]) -> [Double?] {
    (0..<3).map { c in rows.first { $0.core == c && $0.idle }?.busy }
}

// MARK: Functional grouping (CamTop 1.4)
//
// Categories follow the firmware task-name subsystem table in report 236-b
// (198 named tasks), plus the 443 delivery entry-address evidence for TSK1042
// (main event loop), TSK1043 (raw-file worker), TSK1173/2253/4307 (PBLM tasks),
// TSK2055 (IMS serial), TSK4298 (UPD), TSK1119 (HJ Shell). 577's "current task" was
// corrected by 580 (it read the next array), so it is no longer used for AF claims.
// Remaining TSK#### tasks are kept in `.anonymous` rather than guessed.

enum TaskGroup: String, CaseIterable, Identifiable {
    case mainFrame, afAI, isp, sensor, display, gpu, audio, ipc, periph, anonymous, unattributed, idle
    var id: String { rawValue }
    var title: String {
        switch self {
        case .mainFrame: return "CPU0 主控/事件/文件任务组"
        case .afAI: return "对焦/AI 专用任务"
        case .isp: return "图像管线（ISP 前/后端+控制）"
        case .sensor: return "传感器/读出"
        case .display: return "显示/取景接口"
        case .gpu: return "GPU/UI 图形"
        case .audio: return "音频"
        case .ipc: return "控制/通信（IPCU）"
        case .periph: return "外设/按键/串口/编码"
        case .anonymous: return "其他匿名任务（未归类）"
        case .unattributed: return "未归属时钟"
        case .idle: return "空闲（Idle）"
        }
    }
}

func classifyTask(_ row: TaskRow) -> TaskGroup {
    let n = row.name
    if ["TSK1002", "TSK2003", "TSK4004", "IDLE0", "IDLE1"].contains(n) { return .idle }
    if ["TSK1042", "TSK1043", "TSK1019", "TSK1021", "TSK1022"].contains(n) { return .mainFrame }
    if ["IAFPTSK", "IAOPTSK", "SCOJTSK", "ISPFAM0", "ISPFAM1", "ISPFAS0", "ISPFAS1"].contains(n) { return .afAI }
    if n.hasPrefix("SEN_") || n.hasPrefix("SRO") { return .sensor }
    if n.hasPrefix("VIF") { return .display }
    if n.hasPrefix("GPUS") || n.hasPrefix("GPUU") { return .gpu }
    if n.hasPrefix("AUD_") { return .audio }
    if n.hasPrefix("IPCU") { return .ipc }
    if n.hasPrefix("PER") || ["KEY", "UART_RX", "JPEG"].contains(n) { return .periph }
    if ["B2B", "B2R", "R2Y", "CNOFL", "CNOTF", "IPU", "RSZ", "HDR", "LTM", "TDNR", "IMTOP", "ISP"].contains(where: { n.hasPrefix($0) }) {
        return .isp
    }
    return .anonymous
}

struct GroupStat: Identifiable {
    let group: TaskGroup
    let coreBusy: [Double]
    let total: Double
    let share: Double
    let taskCount: Int
    let top: [TaskRow]
    var id: TaskGroup { group }
}

struct GroupBreakdown {
    let groups: [GroupStat]
    let idle: GroupStat
    let coreBusy: [Double?]
    let idleBusy: [Double?]
    let unattributed: [Double?]
    let multiBusy: Double
    let busyTotal: Double
    let totalCoreTime: Double
}

func groupBreakdown(_ rows: [TaskRow]) -> GroupBreakdown {
    var sums: [TaskGroup: [Double]] = [:]
    var counts: [TaskGroup: Int] = [:]
    var topRows: [TaskGroup: [TaskRow]] = [:]
    var multiBusy = 0.0
    for r in rows {
        let g = classifyTask(r)
        counts[g, default: 0] += 1
        if let b = r.busy, let c = r.core, (0..<3).contains(c) {
            sums[g, default: [0, 0, 0]][c] += b
            topRows[g, default: []].append(r)
        } else if let b = r.busy, r.multi {
            // Multi-core (affinity 0x7) tasks are not attributable to one core;
            // their busy time is part of the per-core unattributed remainder.
            multiBusy += b
        }
    }
    let idleBusy: [Double?] = (0..<3).map { c in rows.first { $0.core == c && $0.idle }?.busy }
    let coreBusy: [Double?] = idleBusy.map { $0.map { max(0, 100 - $0) } }
    let nonIdleGroups = TaskGroup.allCases.filter { $0 != .idle && $0 != .unattributed }
    func sumFor(_ g: TaskGroup) -> [Double] { sums[g] ?? [0, 0, 0] }
    var nonIdleSum = [0.0, 0.0, 0.0]
    for g in nonIdleGroups {
        let s = sumFor(g)
        for c in 0..<3 { nonIdleSum[c] += s[c] }
    }
    let unattributed: [Double?] = (0..<3).map { c in
        guard let cb = coreBusy[c] else { return nil }
        return max(0, cb - nonIdleSum[c])
    }
    let availableCores = coreBusy.compactMap { $0 }.count
    let busyTotal = coreBusy.compactMap { $0 }.reduce(0, +)
    let totalCoreTime: Double = 100 * Double(availableCores > 0 ? availableCores : 3)
    func stat(_ g: TaskGroup, _ s: [Double]) -> GroupStat {
        let total = s.reduce(0, +)
        let top = (topRows[g] ?? []).sorted { ($0.busy ?? 0) > ($1.busy ?? 0) }.prefix(3)
        return GroupStat(group: g, coreBusy: s, total: total,
                         share: busyTotal > 0 ? 100 * total / busyTotal : 0,
                         taskCount: counts[g] ?? 0, top: Array(top))
    }
    var groupStats = nonIdleGroups.map { stat($0, sumFor($0)) }
    groupStats.sort { $0.total > $1.total }
    let gapTotal = unattributed.compactMap { $0 }.reduce(0, +)
    if gapTotal > 0.0001 {
        groupStats.append(stat(.unattributed, unattributed.map { $0 ?? 0 }))
    }
    let idleStat = stat(.idle, sumFor(.idle))
    return GroupBreakdown(groups: groupStats, idle: idleStat, coreBusy: coreBusy, idleBusy: idleBusy,
                          unattributed: unattributed, multiBusy: multiBusy,
                          busyTotal: busyTotal, totalCoreTime: totalCoreTime)
}

// Entry-range module map from 236-b / the 508-task map. Cross-checked against
// the real scan fixture: postboot1 7 tasks, postboot3 74, postboot5 11.
let postboot1EntryRange: Range<UInt64> = 0x11EDB6000..<0x11F3F6000
let postboot3EntryRange: Range<UInt64> = 0x11F416000..<0x11FBF6000
let postboot5EntryRange: Range<UInt64> = 0x11FC16000..<0x11FE00000

/// Coarse but evidence-backed entry bucket. Real 508-task fixture:
/// compress_pr/app 416, postboot1 7, postboot3 74, postboot5 11 (236-b map).
func taskModuleLabel(_ entry: UInt64) -> String {
    if postboot1EntryRange.contains(entry) { return "postboot1" }
    if postboot3EntryRange.contains(entry) { return "postboot3" }
    if postboot5EntryRange.contains(entry) { return "postboot5" }
    if entry < 0x11EDB6000 { return "compress_pr" }
    return "other"
}

struct AccelInfo: Identifiable {
    let id: String
    let title: String
    let hint: String
    let busy: Double
    let count: Int
    let top: [TaskRow]
}

/// Task-level accelerator proxies. Not hardware utilization: these are sums of
/// RTOS task busy % (one core = 100%). GPU tasks are multi-core and included;
/// postboot1/3/5 are classified by entry address; NPU/DSP have no independent
/// TCB. Only IAOPTSK + SCOJTSK are AI/scene workers; IAFPTSK + ISPFAM/AS are
/// AF-only workers and are deliberately NOT labelled NPU.
func accelCategory(_ row: TaskRow) -> String? {
    let n = row.name
    if n == "IAOPTSK" || n == "SCOJTSK" { return "npu" }
    if n == "IAFPTSK" || n.hasPrefix("ISPFAM") || n.hasPrefix("ISPFAS") { return "af" }
    switch classifyTask(row) {
    case .gpu: return "gpu"
    case .isp: return "isp"
    case .sensor: return "sensor"
    case .audio: return "audio"
    default: break
    }
    if postboot3EntryRange.contains(row.entry) { return "pb3" }
    if postboot1EntryRange.contains(row.entry) { return "pb1" }
    if postboot5EntryRange.contains(row.entry) { return "pb5" }
    return nil
}

func accelBreakdown(_ rows: [TaskRow]) -> [AccelInfo] {
    let defs: [(String, String, String)] = [
        ("gpu", "GPU / 2D 图形", "GPUS* + GPUU*（5 任务，多核；248 §6.A）"),
        ("npu", "NPU / AI worker", "IAOPTSK + SCOJTSK（2 任务；CPU 代理）"),
        ("af", "AF 专用任务", "IAFPTSK + ISPFAM/AS（5 任务；不是 NPU）"),
        ("isp", "ISP 图像管线", "ISP 任务组（76 任务，CPU 侧）"),
        ("pb3", "postboot3 模块", "74 任务（VCL/回放/摄像头混合，待细分）"),
        ("pb1", "postboot1 模块", "7 任务（图形/显示，待细分）"),
        ("pb5", "postboot5 模块", "11 任务（待证）"),
        ("sensor", "传感器 / 读出", "SEN_* + SRO*（12 任务）"),
        ("audio", "音频", "AUD_*（2 任务）"),
    ]
    var grouped: [String: [TaskRow]] = [:]
    for r in rows where !r.idle && !r.stale && r.busy != nil {
        if let k = accelCategory(r) { grouped[k, default: []].append(r) }
    }
    return defs.map { (id, title, hint) in
        let g = grouped[id] ?? []
        let total = g.reduce(0) { $0 + ($1.busy ?? 0) }
        let top = Array(g.sorted { ($0.busy ?? 0) > ($1.busy ?? 0) }.prefix(3))
        return AccelInfo(id: id, title: title, hint: hint, busy: total, count: g.count, top: top)
    }
}

/// Chinese business description for a task name. Deliberately conservative:
/// named tasks map to their subsystem role; TSK#### use only evidence-backed
/// hints and mark guesses as 待证.
func taskBusinessHint(name n: String) -> String {
    if ["TSK1002", "TSK2003", "TSK4004", "IDLE0", "IDLE1"].contains(n) { return "空闲任务（Idle）" }
    // 443 delivery package: entry-offset evidence (file 0x4EC4B0 / 0x3C9610 / 0x715CC0-DC0 / 0x73DB60 ...).
    if n == "TSK1042" { return "主事件循环 / 电影命令派发" }
    if n == "TSK1043" { return "raw 文件 worker（DNG/CameraIFD）" }
    if n == "TSK1173" { return "PBLM 归约任务1（AF 相位检测）" }
    if n == "TSK2253" { return "PBLM 归约任务2（AF PD 相位统计链；非视频）" }
    if n == "TSK4307" { return "PBLM 归约任务3（AF 相位检测）" }
    if n == "TSK2055" { return "传感器 IMS 串行任务（ims_serial_task）" }
    if n == "TSK4298" { return "镜像加载/更新相关（UPD，待证）" }
    if n == "TSK1119" { return "HJ Shell 常驻任务（自建）" }
    if n == "TSK4304" { return "菜单态关联（581 模拟器场景，待证）" }
    if n == "TSK4285" { return "postboot1 图形/显示模块任务（角色待证）" }
    if n == "TSK1149" { return "AI 主体检测 hd_task_live" }
    if n == "TSK1019" { return "镜头通道 12 事件主循环" }
    if n == "TSK2262" { return "lens-data 应用消息循环" }
    if n == "TSK1128" { return "AF 请求任务入口（IPC/任务驱动）" }
    if n == "TSK1056" { return "ims 任务泵（取景/显示 plan）" }
    if n == "TSK2266" { return "消息分派/模式一致性门线索（0x7F1590，待证）" }
    if ["TSK2224", "TSK2227", "TSK2247", "TSK2182", "TSK2226", "TSK2225", "TSK2246", "TSK2185", "TSK2190", "TSK2212", "TSK2223", "TSK2228"].contains(n) { return "postboot3 模块任务（角色待证）" }
    if n.hasPrefix("VIF") { return "显示/取景接口（VIF）" }
    if n.hasPrefix("ISPBM") { return "ISP 管线 · Bayer 主控" }
    if n == "ISPBCMN" { return "ISP 管线 · Bayer 通用" }
    if n == "ISPBCAL" { return "ISP 管线 · Bayer 校准" }
    if n == "ISPBHST" { return "ISP 管线 · Bayer 直方图" }
    if n.hasPrefix("ISPBS") { return "ISP 管线 · Bayer 统计" }
    if n == "ISPCMNG" { return "ISP 管线 · 配置管理" }
    if n == "ISPFRAW" || n == "ISPFRCM" { return "ISP 管线 · RAW 前端处理" }
    if ["ISPFS0", "ISPFS1", "ISPFVD"].contains(n) { return "ISP 管线 · 固定模式" }
    if n == "ISPSTAT" { return "ISP 管线 · 统计" }
    if ["ISPFAM0", "ISPFAM1", "ISPFAS0", "ISPFAS1"].contains(n) { return "AF 统计（ISP）" }
    if ["B2B", "B2R", "R2Y", "CNOFL", "CNOTF"].contains(where: { n.hasPrefix($0) }) { return "ISP 前端处理" }
    if n.hasPrefix("HDR") { return "ISP 后端 · HDR 合成" }
    if n.hasPrefix("LTM") { return "ISP 后端 · 局部色调映射" }
    if n.hasPrefix("TDNR") { return "ISP 后端 · 时域降噪" }
    if n.hasPrefix("IMTOP") { return "ISP 后端 · 图像输出后处理" }
    if n.hasPrefix("IPU") { return "ISP 后端处理（IPU）" }
    if n.hasPrefix("RSZ") { return "ISP 后端缩放（RSZ）" }
    if n.hasPrefix("ISP") { return "ISP 管线控制/统计" }
    if n == "IAFPTSK" { return "对焦回调 worker（AF）" }
    if n == "IAOPTSK" { return "AI/对象检测 worker" }
    if n == "SCOJTSK" { return "场景判定（AI/AF）" }
    if n.hasPrefix("SEN_") || n.hasPrefix("SRO") { return "传感器/读出" }
    if n.hasPrefix("GPUS") || n.hasPrefix("GPUU") { return "GPU/UI 图形" }
    if n.hasPrefix("AUD_") { return "音频" }
    if n.hasPrefix("IPCU") { return "核间通信（IPC）" }
    if n.hasPrefix("PER") { return "外设/中断/定时器" }
    if n == "KEY" { return "按键" }
    if n == "UART_RX" { return "调试串口接收" }
    if n == "JPEG" { return "JPEG 编码" }
    if n.hasPrefix("TSK") { return "其他匿名任务（待证）" }
    return "其他任务"
}

func taskRoleHint(_ row: TaskRow) -> String {
    taskBusinessHint(name: row.name)
}

struct CoreTaskStat: Identifiable {
    let core: Int
    let idle: TaskRow?
    let idleBusy: Double?
    let busy: Double?
    let top: [TaskRow]
    let restCount: Int
    let restBusy: Double
    let gap: Double
    let totalTasks: Int
    var id: Int { core }
}

func coreTaskBreakdown(_ rows: [TaskRow], topN: Int = 10) -> [CoreTaskStat] {
    (0..<3).map { c in
        let g = rows.filter { $0.core == c }
        let idle = g.first { $0.idle }
        let idleBusy = idle?.busy
        let non = g.filter { !$0.idle && $0.busy != nil }.sorted { ($0.busy ?? 0) > ($1.busy ?? 0) }
        let top = Array(non.prefix(topN))
        let rest = non.dropFirst(topN)
        let restBusy = rest.reduce(0) { $0 + ($1.busy ?? 0) }
        let busy = idleBusy.map { max(0, 100 - $0) }
        let gap = busy.map { max(0, $0 - non.reduce(0) { $0 + ($1.busy ?? 0) }) } ?? 0
        return CoreTaskStat(core: c, idle: idle, idleBusy: idleBusy, busy: busy, top: top,
                            restCount: rest.count, restBusy: restBusy, gap: gap, totalTasks: g.count)
    }
}

func scanTasks(_ old: PoolFrame, _ new: PoolFrame, seconds: TimeInterval, started: Date = Date(), ended: Date = Date()) throws -> Scan {
    let dt = Double(new.midpoint - old.midpoint)
    guard dt >= 50 else { throw Failure("扫描窗口的时钟增量不足，请加长时长") }
    var rows: [TaskRow] = []
    var valid = 0
    for i in 0..<PoolFrame.slotCount {
        let o = slotInfo(old, i), n = slotInfo(new, i)
        guard o.valid, n.valid, o.tid == n.tid else { continue }
        valid += 1
        let a = lane(n.a, o.a), b = lane(n.b, o.b)
        let ticks = a + b
        let stale = o.name != n.name
        let busy = !stale && ticks <= UInt64(dt * 1.5) ? 100 * Double(ticks) / dt : nil
        let used = n.top != 0 && n.sp != 0 && n.sp <= n.top && n.top - n.sp <= n.size ? n.top - n.sp : nil
        rows.append(TaskRow(id: i, tid: n.tid, name: n.name ?? "TSK\(Int(n.tid & 0xFFFF))",
                            core: [1: 0, 2: 1, 4: 2][Int(n.aff)], multi: n.aff == 7, pri: n.pri,
                            a: a, b: b, busy: busy, idle: RTOSSample.names.contains(n.name ?? ""),
                            stale: stale, status: n.status, entry: n.entry, size: n.size, used: used))
    }
    guard valid >= 400 else { throw Failure("TCB 表校验失败（有效 \(valid)/508），请确认机型 V2.7 与控制台状态") }
    return Scan(clock: dt, seconds: seconds, rows: rows, linux: new.linux?.reading(vs: old.linux),
                started: started, ended: ended)
}

// MARK: Logs / CSV

let liveLogHeader = "time,uptime_s,linux_busy_pct,linux_mem_pct,linux_mem_avail_kb,linux_mem_total_kb,load1,load5,load15,threads,running,rtos_cpu0_pct,rtos_cpu1_pct,rtos_cpu2_pct,rtos_clock_before,rtos_clock_after,idle0,idle1,idle2,mem_free_kb,mem_buffers_kb,mem_cached_kb,swap_total_kb,swap_free_kb,anon_kb,slab_kb,cma_free_kb,note\n"
let taskLogHeader = "window_id,window_start,window_end,linux_busy_pct,linux_mem_pct,clock_delta,slot,TID,name,core,priority,a_ticks,b_ticks,busy_pct,stack_used,stack_size,idle,stale,entry,status\n"

struct LiveSample {
    let time: Date
    let reading: Reading
    let rtos: RTOSSample?
    let rates: [Double?]
    let note: String
}

func csvSafe(_ s: String) -> String {
    s.replacingOccurrences(of: ",", with: ";").replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: "\r", with: " ")
}

let isoFormatter: ISO8601DateFormatter = {
    let f = ISO8601DateFormatter()
    f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    return f
}()
func isoString(_ date: Date) -> String { isoFormatter.string(from: date) }
func parseISODate(_ s: String) -> Date? { isoFormatter.date(from: s) }
func fileStamp() -> String {
    let f = DateFormatter()
    f.dateFormat = "yyyyMMdd-HHmmss"
    return f.string(from: Date())
}
func camTopLogDirectory() -> URL {
    let dir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("CamTop记录", isDirectory: true)
    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    return dir
}
func listLogFiles() -> [URL] {
    let dir = camTopLogDirectory()
    let urls = (try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: [.contentModificationDateKey])) ?? []
    return urls.filter { $0.pathExtension == "csv" }.sorted { a, b in
        let da = (try? a.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast
        let db = (try? b.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast
        return da > db
    }
}

func liveRowCSV(_ s: LiveSample) -> String {
    let r = s.reading
    func d(_ v: Double?) -> String { v.map { String(format: "%.2f", $0) } ?? "" }
    func i(_ v: Int?) -> String { v.map(String.init) ?? "" }
    func u(_ v: UInt64?) -> String { v.map(String.init) ?? "" }
    let rate = (0..<3).map { d($0 < s.rates.count ? s.rates[$0] : nil) }
    let idle = (0..<3).map { idx -> String in
        guard let list = s.rtos?.idle, idx < list.count else { return "" }
        return String(list[idx])
    }
    let fields = [
        isoString(s.time), d(r.uptime), d(r.cpu), d(r.memory),
        i(r.available), i(r.total), d(r.load1), d(r.load5), d(r.load15), i(r.threads), i(r.running),
        rate[0], rate[1], rate[2], u(s.rtos?.before), u(s.rtos?.after), idle[0], idle[1], idle[2],
        i(r.memValue("MemFree")), i(r.memValue("Buffers")), i(r.memValue("Cached")), i(r.memValue("SwapTotal")),
        i(r.memValue("SwapFree")), i(r.memValue("AnonPages")), i(r.memValue("Slab")), i(r.memValue("CmaFree")),
        csvSafe(s.note)
    ]
    return fields.joined(separator: ",") + "\n"
}

func liveCSV(_ samples: [LiveSample]) -> String {
    "\u{FEFF}" + liveLogHeader + samples.map(liveRowCSV).joined()
}

func taskRowsCSV(windowID: Int, scan: Scan) -> String {
    let start = isoString(scan.started), end = isoString(scan.ended)
    let lb = scan.linux.map { String(format: "%.2f", $0.cpu) } ?? ""
    let lm = scan.linux.map { String(format: "%.2f", $0.memory) } ?? ""
    var out = ""
    for r in scan.rows {
        let core = r.core.map { "CPU\($0)" } ?? (r.multi ? "multi" : "-")
        let fields = [
            String(windowID), start, end, lb, lm, String(format: "%.0f", scan.clock), String(r.id),
            String(r.tid & 0xFFFF), csvSafe(r.name), core, String(r.pri), String(r.a), String(r.b),
            r.busy.map { String(format: "%.3f", $0) } ?? "", r.used.map(String.init) ?? "", String(r.size),
            r.idle ? "1" : "0", r.stale ? "1" : "0", String(format: "0x%llX", r.entry), String(format: "0x%08X", r.status)
        ]
        out += fields.joined(separator: ",") + "\n"
    }
    return out
}

func taskLogCSV(windows: [(id: Int, scan: Scan)]) -> String {
    "\u{FEFF}" + taskLogHeader + windows.map { taskRowsCSV(windowID: $0.id, scan: $0.scan) }.joined()
}

/// Single-window export (same layout as the task log).
func scanCSV(_ s: Scan) -> String { taskLogCSV(windows: [(id: 1, scan: s)]) }

func parseCSV(_ text: String) -> [[String]] {
    var s = text
    if s.hasPrefix("\u{FEFF}") { s.removeFirst() }
    return s.components(separatedBy: .newlines).filter { !$0.isEmpty }.map {
        $0.split(separator: ",", omittingEmptySubsequences: false).map { String($0).trimmingCharacters(in: .whitespaces) }
    }
}

func parseHex(_ s: String?) -> UInt64? {
    guard var t = s else { return nil }
    if t.hasPrefix("0x") || t.hasPrefix("0X") { t.removeFirst(2) }
    return UInt64(t, radix: 16)
}

struct LiveLogRow: Identifiable {
    let id: Int
    let time: Date?
    let uptime: Double?
    let linuxBusy: Double?
    let linuxMem: Double?
    let memAvail: Int?
    let memTotal: Int?
    let load1: Double?
    let threads: Int?
    let rtos: [Double?]
    let idle: [UInt64?]
    let note: String
}

struct LiveLog {
    let rows: [LiveLogRow]
}

func parseLiveLog(_ text: String) -> LiveLog? {
    let table = parseCSV(text)
    guard let header = table.first, header.contains("linux_busy_pct"), header.contains("rtos_cpu0_pct") else { return nil }
    var index: [String: Int] = [:]
    for (i, h) in header.enumerated() { index[h] = i }
    func val(_ row: [String], _ key: String) -> String? {
        guard let i = index[key], i < row.count else { return nil }
        let s = row[i]
        return s.isEmpty ? nil : s
    }
    var rows: [LiveLogRow] = []
    for (n, row) in table.dropFirst().enumerated() {
        func d(_ k: String) -> Double? { val(row, k).flatMap(Double.init) }
        func i(_ k: String) -> Int? { val(row, k).flatMap(Int.init) }
        func u(_ k: String) -> UInt64? { val(row, k).flatMap(UInt64.init) }
        let r = LiveLogRow(
            id: n,
            time: val(row, "time").flatMap(parseISODate),
            uptime: d("uptime_s"), linuxBusy: d("linux_busy_pct"), linuxMem: d("linux_mem_pct"),
            memAvail: i("linux_mem_avail_kb"), memTotal: i("linux_mem_total_kb"),
            load1: d("load1"), threads: i("threads"),
            rtos: [d("rtos_cpu0_pct"), d("rtos_cpu1_pct"), d("rtos_cpu2_pct")],
            idle: [u("idle0"), u("idle1"), u("idle2")],
            note: val(row, "note") ?? ""
        )
        rows.append(r)
    }
    return LiveLog(rows: rows)
}

// MARK: High-frequency sampling (CPU0/1/2 RTOS + Linux CPU3 + RAM)

struct FreqSample: Identifiable {
    let id: Int
    let time: Date
    let elapsed: Double
    let intervalMs: Double
    let cpu0: Double?
    let cpu1: Double?
    let cpu2: Double?
    let linux: Double?
    let memPct: Double
    let memAvailKB: Int
    let memTotalKB: Int
    let uptime: Double?
    let smuUsedMiB: Double?
    let smuActive: Int?
    let smuSecMiB: Double?
    let stackUsedKiB: Double?
    let stackResKiB: Double?
    let tops: [[TopTask]]
    let accel: AccelTaskTick?
    let note: String
    var cpu: [Double?] { [cpu0, cpu1, cpu2] }
    var memUsedKB: Int { max(0, memTotalKB - memAvailKB) }
}

let freqLogHeader = "time,elapsed_s,linux_cpu3_pct,rtos_cpu0_pct,rtos_cpu1_pct,rtos_cpu2_pct,mem_pct,mem_avail_kb,mem_total_kb,uptime_s,interval_ms,smu_used_mib,smu_active,smu_sec_mib,rtos_stack_used_kib,rtos_stack_res_kib,acc_gpu_pct,acc_npu_pct,acc_af_pct,acc_isp_pct,acc_pb3_pct,acc_pb1_pct,acc_pb5_pct,acc_sensor_pct,acc_audio_pct,top0,top1,top2,note\n"

func encodeTops(_ xs: [TopTask]) -> String {
    xs.map { "\($0.name):\(String(format: "%.1f", $0.busy))" }.joined(separator: "|")
}

func parseTops(_ s: String?) -> [TopTask] {
    guard let s, !s.isEmpty else { return [] }
    return s.split(separator: "|").compactMap { part in
        let p = part.split(separator: ":", maxSplits: 1)
        guard p.count == 2, let b = Double(p[1]) else { return nil }
        return TopTask(name: String(p[0]), busy: b)
    }
}

func freqRowCSV(_ s: FreqSample) -> String {
    func d(_ v: Double?) -> String { v.map { String(format: "%.2f", $0) } ?? "" }
    let up = s.uptime.map { String(format: "%.2f", $0) } ?? ""
    let smu = s.smuUsedMiB.map { String(format: "%.2f", $0) } ?? ""
    let active = s.smuActive.map(String.init) ?? ""
    let sec = s.smuSecMiB.map { String(format: "%.2f", $0) } ?? ""
    let stk = s.stackUsedKiB.map { String(format: "%.2f", $0) } ?? ""
    let res = s.stackResKiB.map { String(format: "%.2f", $0) } ?? ""
    let t0 = s.tops.indices.contains(0) ? encodeTops(s.tops[0]) : ""
    let t1 = s.tops.indices.contains(1) ? encodeTops(s.tops[1]) : ""
    let t2 = s.tops.indices.contains(2) ? encodeTops(s.tops[2]) : ""
    let a = s.accel
    let ac = [a?.gpu, a?.npu, a?.af, a?.isp, a?.pb3, a?.pb1, a?.pb5, a?.sensor, a?.audio].map { d($0) }.joined(separator: ",")
    return "\(isoString(s.time)),\(String(format: "%.3f", s.elapsed)),\(d(s.linux)),\(d(s.cpu0)),\(d(s.cpu1)),\(d(s.cpu2)),\(String(format: "%.2f", s.memPct)),\(s.memAvailKB),\(s.memTotalKB),\(up),\(String(format: "%.1f", s.intervalMs)),\(smu),\(active),\(sec),\(stk),\(res),\(ac),\(t0),\(t1),\(t2),\(s.note)\n"
}

func freqCSV(_ samples: [FreqSample]) -> String {
    "\u{FEFF}" + freqLogHeader + samples.map(freqRowCSV).joined()
}

func parseFreqLog(_ text: String) -> [FreqSample]? {
    let table = parseCSV(text)
    guard let header = table.first, header.contains("elapsed_s"), header.contains("rtos_cpu0_pct"), header.contains("mem_pct") else { return nil }
    var index: [String: Int] = [:]
    for (i, h) in header.enumerated() { index[h] = i }
    func val(_ row: [String], _ key: String) -> String? {
        guard let i = index[key], i < row.count else { return nil }
        let s = row[i]
        return s.isEmpty ? nil : s
    }
    var out: [FreqSample] = []
    for (n, row) in table.dropFirst().enumerated() {
        guard let time = val(row, "time").flatMap(parseISODate) else { continue }
        guard let memPct = val(row, "mem_pct").flatMap(Double.init) else { continue }
        func d(_ k: String) -> Double? { val(row, k).flatMap(Double.init) }
        let accel: AccelTaskTick? = val(row, "acc_gpu_pct") != nil ? AccelTaskTick(
            gpu: d("acc_gpu_pct") ?? 0, npu: d("acc_npu_pct") ?? 0, af: d("acc_af_pct") ?? 0,
            isp: d("acc_isp_pct") ?? 0, pb3: d("acc_pb3_pct") ?? 0, pb1: d("acc_pb1_pct") ?? 0,
            pb5: d("acc_pb5_pct") ?? 0,
            sensor: d("acc_sensor_pct") ?? 0, audio: d("acc_audio_pct") ?? 0) : nil
        out.append(FreqSample(
            id: n, time: time, elapsed: d("elapsed_s") ?? 0, intervalMs: d("interval_ms") ?? 0,
            cpu0: d("rtos_cpu0_pct"), cpu1: d("rtos_cpu1_pct"), cpu2: d("rtos_cpu2_pct"),
            linux: d("linux_cpu3_pct"), memPct: memPct,
            memAvailKB: val(row, "mem_avail_kb").flatMap(Int.init) ?? 0,
            memTotalKB: val(row, "mem_total_kb").flatMap(Int.init) ?? 0,
            uptime: d("uptime_s"),
            smuUsedMiB: d("smu_used_mib"), smuActive: val(row, "smu_active").flatMap(Int.init),
            smuSecMiB: d("smu_sec_mib"),
            stackUsedKiB: d("rtos_stack_used_kib"), stackResKiB: d("rtos_stack_res_kib"),
            tops: [parseTops(val(row, "top0")), parseTops(val(row, "top1")), parseTops(val(row, "top2"))],
            accel: accel,
            note: val(row, "note") ?? ""
        ))
    }
    return out
}

// MARK: SMU (smuc buffer allocator) / RTOS memory ledger

let smuFlagPA: UInt64 = 0x4_172A6C20
let smuUsedPA: UInt64 = 0x4_11E4C020
let smuPoolBytes: UInt64 = 7471 * 1024 * 1024
let smuAttrNames: [Int: String] = [
    0: "NORMAL_GRP", 1: "NORMAL", 2: "NORMAL_MONRAW", 3: "NORMAL_MONYC", 4: "NORMAL_DSPYC",
    5: "NORMAL_IMG", 6: "NORMAL_IMGMAIN", 7: "NORMAL_MOV", 8: "NORMAL_PLAY", 9: "NORMAL_WIFI",
    10: "RESERVE_REC", 11: "RESERVE_PLAY", 12: "NORMAL_WIFI_RESIZE", 13: "RESERVE_MONW",
    14: "NORMAL_RAW", 15: "RESERVE_APL", 16: "RAW_GRP", 17: "RAW", 18: "RAW_WBM",
    34: "RAW_RCM", 35: "RAW_DNG", 32: "JPG_GRP", 33: "JPG", 48: "MOVWORK_GRP",
    49: "MOVWORK", 64: "MOVWORK_CROSS_GRP", 65: "MOVWORK_CROSS", 80: "SUB_GRP", 81: "SUB_RAW",
    82: "SUB_JPG", 96: "HRSWORK_GRP", 97: "HRSWORK", 112: "HLGWORK_GRP", 113: "HLGWORK",
    114: "MOVBANK", 115: "MONBANK", 128: "LIMITED1G_GRP", 129: "LIMITED1G_YC", 144: "YC_GRP",
    145: "YC", 146: "PREVIEW_YC", 147: "WORK_RAW",
]

struct SMUAllocation: Identifiable {
    let id: Int
    let pa: UInt64
    let size: UInt64
    let attr: Int
    let refcount: Int
    let banks: Int
    var attrName: String { smuAttrNames[attr] ?? "ATTR_\(attr)" }
    var isNonSecure: Bool { pa >= 0x4_0000_0000 && pa < 0x4_8000_0000 }
}

struct SMUAttrStat: Identifiable {
    let attr: Int
    let name: String
    let count: Int
    let bytes: UInt64
    var id: Int { attr }
    var mib: Double { Double(bytes) / 1048576.0 }
}

struct SMUSnapshot {
    let allocations: [SMUAllocation]
    var active: Int { allocations.count }
    var usedBytes: UInt64 { allocations.reduce(0) { $0 + $1.size } }
    var usedMiB: Double { Double(usedBytes) / 1048576.0 }
    var usedPct: Double { smuPoolBytes > 0 ? 100 * Double(usedBytes) / Double(smuPoolBytes) : 0 }
    var nsBytes: UInt64 { allocations.filter { $0.isNonSecure }.reduce(0) { $0 + $1.size } }
    var secBytes: UInt64 { allocations.filter { !$0.isNonSecure }.reduce(0) { $0 + $1.size } }
    var freeLedgerBytes: UInt64 { smuPoolBytes > usedBytes ? smuPoolBytes - usedBytes : 0 }
    var freeAfterFixedMiB: Double { Double(freeLedgerBytes) / 1048576.0 - 182.27 }
    var attrStats: [SMUAttrStat] {
        var map: [Int: (Int, UInt64)] = [:]
        for a in allocations {
            var v = map[a.attr] ?? (0, 0)
            v.0 += 1
            v.1 += a.size
            map[a.attr] = v
        }
        return map.map { SMUAttrStat(attr: $0.key, name: smuAttrNames[$0.key] ?? "ATTR_\($0.key)", count: $0.value.0, bytes: $0.value.1) }
            .sorted { $0.bytes > $1.bytes }
    }
    var topAllocations: [SMUAllocation] { allocations.sorted { $0.size > $1.size }.prefix(8).map { $0 } }
}

func parseSMU(flags: Data, used: Data) throws -> SMUSnapshot {
    guard flags.count >= 4000, used.count >= 648000 else { throw Failure("SMU 表数据不完整") }
    func u32(_ d: Data, _ off: Int) -> UInt32 {
        var v: UInt32 = 0
        for i in 0..<4 { v |= UInt32(d[d.startIndex + off + i]) << (8 * UInt32(i)) }
        return v
    }
    func u64(_ d: Data, _ off: Int) -> UInt64 {
        UInt64(u32(d, off)) | UInt64(u32(d, off + 4)) << 32
    }
    func u16(_ d: Data, _ off: Int) -> UInt16 {
        UInt16(d[d.startIndex + off]) | UInt16(d[d.startIndex + off + 1]) << 8
    }
    var allocs: [SMUAllocation] = []
    for i in 0..<1000 where u32(flags, i * 4) != 0 {
        let off = i * 0x288
        let pa = u64(used, off + 8)
        let size = u64(used, off + 0x10)
        let attr = Int(u32(used, off + 0x20))
        let ref = Int(used[used.startIndex + off + 0x25])
        let banks = Int(u16(used, off + 0x2c))
        guard size > 0, size < 16 * 1024 * 1024 * 1024 else { continue }
        allocs.append(SMUAllocation(id: i, pa: pa, size: size, attr: attr, refcount: ref, banks: banks))
    }
    return SMUSnapshot(allocations: allocs)
}

struct StackUse: Identifiable {
    let id: Int
    let name: String
    let core: String
    let used: UInt64
    let size: UInt64
}

struct StackUsage {
    let used: UInt64
    let reserved: UInt64
    let top: [StackUse]
    var pct: Double { reserved > 0 ? 100 * Double(used) / Double(reserved) : 0 }
}

func taskStackUsage(_ pool: PoolFrame) -> StackUsage {
    var used: UInt64 = 0, reserved: UInt64 = 0
    var rows: [StackUse] = []
    for i in 0..<PoolFrame.slotCount {
        let s = slotInfo(pool, i)
        guard s.valid else { continue }
        let u = s.top > s.sp ? s.top - s.sp : 0
        used += u
        reserved += s.size
        let core: String = s.aff == 1 ? "CPU0" : s.aff == 2 ? "CPU1" : s.aff == 4 ? "CPU2" : s.aff == 7 ? "多核" : "—"
        rows.append(StackUse(id: i, name: s.name ?? "TSK\(i + 3)", core: core, used: u, size: s.size))
    }
    rows.sort { $0.used > $1.used }
    return StackUsage(used: used, reserved: reserved, top: Array(rows.prefix(8)))
}

struct TaskLogWindow: Identifiable {
    let id: Int
    let started: String
    let ended: String
    let linuxBusy: Double?
    let linuxMem: Double?
    let clock: Double
    let rows: [TaskRow]
}

func parseTaskLog(_ text: String) -> [TaskLogWindow]? {
    let table = parseCSV(text)
    guard let header = table.first, header.contains("window_id"), header.contains("busy_pct"), header.contains("name") else { return nil }
    var index: [String: Int] = [:]
    for (i, h) in header.enumerated() { index[h] = i }
    func val(_ row: [String], _ key: String) -> String? {
        guard let i = index[key], i < row.count else { return nil }
        let s = row[i]
        return s.isEmpty ? nil : s
    }
    var order: [Int] = []
    var groups: [Int: [TaskRow]] = [:]
    var meta: [Int: (String, String, Double?, Double?, Double)] = [:]
    for row in table.dropFirst() {
        guard let widS = val(row, "window_id"), let wid = Int(widS) else { continue }
        let tidVal = UInt32(val(row, "TID") ?? "0") ?? 0
        let coreS = val(row, "core") ?? "-"
        let core: Int? = coreS.hasPrefix("CPU") ? Int(coreS.dropFirst(3)) : nil
        let task = TaskRow(
            id: Int(val(row, "slot") ?? "0") ?? 0,
            tid: 0x01000000 | tidVal, name: val(row, "name") ?? "", core: core, multi: coreS == "multi",
            pri: Int(val(row, "priority") ?? "0") ?? 0,
            a: UInt64(val(row, "a_ticks") ?? "0") ?? 0, b: UInt64(val(row, "b_ticks") ?? "0") ?? 0,
            busy: val(row, "busy_pct").flatMap(Double.init), idle: val(row, "idle") == "1",
            stale: val(row, "stale") == "1",
            status: UInt32(truncatingIfNeeded: parseHex(val(row, "status")) ?? 0),
            entry: parseHex(val(row, "entry")) ?? 0,
            size: UInt64(val(row, "stack_size") ?? "0") ?? 0,
            used: val(row, "stack_used").flatMap(UInt64.init)
        )
        if groups[wid] == nil {
            order.append(wid)
            meta[wid] = (val(row, "window_start") ?? "", val(row, "window_end") ?? "",
                         val(row, "linux_busy_pct").flatMap(Double.init), val(row, "linux_mem_pct").flatMap(Double.init),
                         Double(val(row, "clock_delta") ?? "0") ?? 0)
        }
        groups[wid, default: []].append(task)
    }
    return order.compactMap { wid in
        guard let m = meta[wid], let rows = groups[wid] else { return nil }
        return TaskLogWindow(id: wid, started: m.0, ended: m.1, linuxBusy: m.2, linuxMem: m.3, clock: m.4, rows: rows)
    }
}

func averageRows(_ windows: [TaskLogWindow]) -> [TaskRow] {
    var order: [Int] = []
    var groups: [Int: [TaskRow]] = [:]
    for w in windows {
        for r in w.rows {
            if groups[r.id] == nil { order.append(r.id) }
            groups[r.id, default: []].append(r)
        }
    }
    return order.compactMap { id in
        guard let rows = groups[id], let last = rows.last else { return nil }
        let busyVals = rows.compactMap { $0.busy }
        let avgBusy = busyVals.isEmpty ? nil : busyVals.reduce(0, +) / Double(busyVals.count)
        let avgA = rows.reduce(0.0) { $0 + Double($1.a) } / Double(rows.count)
        let avgB = rows.reduce(0.0) { $0 + Double($1.b) } / Double(rows.count)
        return TaskRow(id: id, tid: last.tid, name: last.name, core: last.core, multi: last.multi, pri: last.pri,
                       a: UInt64(avgA), b: UInt64(avgB), busy: avgBusy, idle: last.idle,
                       stale: rows.contains { $0.stale }, status: last.status, entry: last.entry,
                       size: last.size, used: last.used)
    }
}

func gunzip(_ data: Data) throws -> Data {
    let task = Process()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/gzip")
    task.arguments = ["-d", "-c"]
    let input = Pipe(), output = Pipe()
    task.standardInput = input
    task.standardOutput = output
    task.standardError = FileHandle.nullDevice
    try task.run()
    input.fileHandleForWriting.write(data)
    try? input.fileHandleForWriting.close()
    let result = output.fileHandleForReading.readDataToEndOfFile()
    task.waitUntilExit()
    guard task.terminationStatus == 0, !result.isEmpty else { throw Failure("任务表解压失败，请重新扫描") }
    return result
}

// MARK: SD offline recording (plan B) helpers

/// Creates zero-filled placeholder files on the mounted SD card. The camera
/// side `camrec` finds these files by name on exFAT and writes CSV into them.
func sdPreparePlaceholders(at dir: URL, liveMB: Int = 4, taskMB: Int = 16, force: Bool = false) throws -> [URL] {
    var isDir: ObjCBool = false
    guard FileManager.default.fileExists(atPath: dir.path, isDirectory: &isDir), isDir.boolValue else {
        throw Failure("不是有效的文件夹")
    }
    let specs = [("CAMRECL.BIN", liveMB), ("CAMRECT.BIN", taskMB)]
    var out: [URL] = []
    for (name, mb) in specs {
        let url = dir.appendingPathComponent(name)
        let size = mb * 1024 * 1024
        if FileManager.default.fileExists(atPath: url.path) {
            let existing = (try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? -1
            if existing == size { out.append(url); continue }
            guard force else { throw Failure("\(name) 已存在且大小不同，取消覆盖") }
            try FileManager.default.removeItem(at: url)
        }
        FileManager.default.createFile(atPath: url.path, contents: nil)
        let handle = try FileHandle(forWritingTo: url)
        defer { try? handle.close() }
        let chunk = Data(count: 1024 * 1024)
        var left = size
        while left > 0 {
            let n = min(left, chunk.count)
            try handle.write(contentsOf: chunk.prefix(n))
            left -= n
        }
        try handle.synchronize()
        out.append(url)
    }
    return out
}

/// Trims trailing zero padding and validates the CamTop CSV header.
func sdTrimmedCSV(_ data: Data, expectedHeader: String) -> Data? {
    guard let nl = data.lastIndex(of: 0x0A) else { return nil }
    let trimmed = data.prefix(through: nl)
    let header = expectedHeader.trimmingCharacters(in: .newlines)
    guard trimmed.starts(with: Data(header.utf8)) else { return nil }
    return Data(trimmed)
}

/// Imports CAMRECL.BIN / CAMRECT.BIN from a mounted SD card into the CamTop
/// log folder (default ~/CamTop记录) so they show up in 日志回放.
func sdImportLogs(from dir: URL, into outDir: URL = camTopLogDirectory(), stamp: String? = nil) throws -> [URL] {
    let stampValue = stamp ?? fileStamp()
    try FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)
    let specs = [("CAMRECL.BIN", liveLogHeader, "CamTop-SD实时-\(stampValue).csv"),
                 ("CAMRECT.BIN", taskLogHeader, "CamTop-SD任务-\(stampValue).csv")]
    var imported: [URL] = []
    var problems: [String] = []
    for (srcName, header, dstName) in specs {
        let src = dir.appendingPathComponent(srcName)
        guard let raw = try? Data(contentsOf: src) else { problems.append("\(srcName) 不存在"); continue }
        guard let data = sdTrimmedCSV(raw, expectedHeader: header), !data.isEmpty else {
            problems.append("\(srcName) 为空或表头不匹配"); continue
        }
        let dst = outDir.appendingPathComponent(dstName)
        try data.write(to: dst, options: .atomic)
        imported.append(dst)
    }
    guard !imported.isEmpty else { throw Failure(problems.joined(separator: "；")) }
    return imported
}

// Match both IDs on a single ancestor of this exact callout device.
func cameraPort() throws -> String {
    var iterator: io_iterator_t = 0
    guard IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching("IOSerialBSDClient"), &iterator) == KERN_SUCCESS else {
        throw Failure("无法读取 USB 设备列表")
    }
    defer { IOObjectRelease(iterator) }
    func property(_ node: io_object_t, _ key: String) -> Any? {
        IORegistryEntryCreateCFProperty(node, key as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue()
    }
    var matches = Set<String>()
    while true {
        var node = IOIteratorNext(iterator)
        if node == 0 { break }
        defer { IOObjectRelease(node) }
        guard let path = property(node, "IOCalloutDevice") as? String, path.hasPrefix("/dev/cu.usbmodem") else { continue }
        while true {
            if let vid = property(node, "idVendor") as? Int, let pid = property(node, "idProduct") as? Int {
                if vid == 0x04da && pid == 0x2380 { matches.insert(path) }
                break
            }
            var parent: io_object_t = 0
            if IORegistryEntryGetParentEntry(node, kIOServicePlane, &parent) != KERN_SUCCESS { break }
            IOObjectRelease(node)
            node = parent
        }
    }
    guard let path = matches.first else { throw Failure("未找到 04DA:2380，请检查正常开机状态与 USB-C 连接") }
    guard matches.count == 1 else { throw Failure("发现多个控制台，请只保留一台相机") }
    return path
}

final class Console {
    private let fd: Int32
    private var saved: termios
    private let toolData: Data?
    private let skipToolCheck: Bool
    private var toolReady = false
    private var verified = false

    init(path: String, toolData: Data? = nil, skipToolCheck: Bool = false) throws {
        var saved = termios()
        let fd = open(path, O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC)
        guard fd >= 0 else { throw Failure("无法打开控制台，请关闭其他串口程序") }
        guard flock(fd, LOCK_EX | LOCK_NB) == 0, ioctl(fd, TIOCEXCL) == 0, tcgetattr(fd, &saved) == 0 else {
            close(fd)
            throw Failure("控制台不可用或已被占用")
        }
        var raw = saved
        cfmakeraw(&raw)
        guard tcsetattr(fd, TCSANOW, &raw) == 0 else {
            close(fd)
            throw Failure("无法设置串口")
        }
        self.fd = fd
        self.saved = saved
        self.toolData = toolData ?? Console.loadBundledTool()
        self.skipToolCheck = skipToolCheck
    }
    deinit {
        tcsetattr(fd, TCSANOW, &saved)
        close(fd)
    }

    static func loadBundledTool() -> Data? {
        if let url = Bundle.main.url(forResource: "readmem", withExtension: "elf"),
           let d = try? Data(contentsOf: url) { return d }
        if let d = try? Data(contentsOf: URL(fileURLWithPath: "tools/readmem.elf")) { return d }
        return nil
    }

    private func runFrame(_ body: String, timeout: TimeInterval) throws -> [String] {
        let key = String(UInt64.random(in: 1...UInt64.max), radix: 16)
        // Split marker literals so even a wrapped shell echo cannot match a frame.
        let command = "echo; echo CT'B'\(key); \(body); echo CT'E'\(key)\r"
        return try capture(command, key: key, timeout: timeout)
    }

    /// Uploads the small static read-only helper to /tmp on first use (tmpfs,
    /// base64 via openssl, verified by size + usage line). The helper only maps
    /// /dev/exmem O_RDONLY/PROT_READ; it performs no writes to camera memory.
    private func ensureTool() throws {
        if skipToolCheck || toolReady { return }
        let checkBody = "if [ -x /tmp/readmem ]; then /bin/busybox wc -c /tmp/readmem; /tmp/readmem 2>&1 | /bin/busybox head -n 1; else echo TOOL_MISSING; fi"
        let check = try runFrame(checkBody, timeout: 10).joined(separator: "\n")
        // v2.8: require readmem v2.8-bot (single-process tick, +0x43 states/wobj, hw duty-cycle).
        if let data = toolData, !check.contains("TOOL_MISSING"),
           check.contains("\(data.count) /tmp/readmem"), check.contains("readmem v2.8-bot") {
            toolReady = true
            return
        }
        guard let data = toolData, !data.isEmpty else { throw Failure("缺少相机端只读工具 readmem.elf") }
        let b64 = data.base64EncodedString(options: [.lineLength76Characters, .endLineWithLineFeed])
        let lines = b64.split(separator: "\n").map(String.init).filter { !$0.isEmpty }
        _ = try runFrame("rm -f /tmp/rm.b64; : > /tmp/rm.b64", timeout: 8)
        var i = 0
        while i < lines.count {
            let end = min(i + 4, lines.count)
            let group = lines[i..<end].map { "echo '\($0)' >> /tmp/rm.b64" }.joined(separator: "; ")
            _ = try runFrame(group, timeout: 10)
            i = end
        }
        let finish = "openssl enc -base64 -d -in /tmp/rm.b64 -out /tmp/readmem; chmod +x /tmp/readmem; /bin/busybox wc -c /tmp/readmem; /tmp/readmem 2>&1 | /bin/busybox head -n 1; rm -f /tmp/rm.b64"
        let out = try runFrame(finish, timeout: 15).joined(separator: "\n")
        guard out.contains("\(data.count) /tmp/readmem"), out.contains("readmem v2.8-bot") else {
            throw Failure("相机端只读工具部署失败，请重试或重启相机")
        }
        toolReady = true
    }

    private func verifyRTOS() throws {
        let parts = RTOSSample.bases.map { base in
            "/tmp/readmem hex /dev/exmem 0 0x\(String(base, radix: 16)) 0x150"
        }
        let lines = try runFrame(parts.joined(separator: "; "), timeout: 12)
        var data = Data()
        for line in lines {
            let t = line.trimmingCharacters(in: .whitespaces)
            guard !t.isEmpty, let d = hexBytes(t), !d.isEmpty else { continue }
            data.append(d)
        }
        try RTOSSample.verifyTCBs(data)
    }

    private func rtosReadBody() -> String {
        let addrs: [UInt64] = [RTOSSample.clock] + RTOSSample.bases.map { $0 + 0x108 } + [RTOSSample.clock]
        return addrs.map { "/tmp/readmem hex /dev/exmem 0 0x\(String($0, radix: 16)) 8" }.joined(separator: "; ")
    }

    func sample(timeout: TimeInterval = 4.0) throws -> Snapshot {
        try ensureTool()
        if !verified {
            try verifyRTOS()
            verified = true
        }
        try Task.checkCancellation()
        // Single-process readmem tick replaces 9 separate fork+exec calls.
        let sample = try Snapshot(lines: runFrame("/tmp/readmem tick", timeout: timeout))
        guard sample.rtos != nil else { throw Failure("未收到 RTOS 计数") }
        return sample
    }

    /// One single-process call that returns Linux/RTOS counters plus the
    /// compact SMU + RTOS-stack + Top3 + ACC summary (`readmem tick mem`).
    func sampleWithMemory(timeout: TimeInterval = 5.0) throws -> (Snapshot, MemTick?) {
        try ensureTool()
        if !verified {
            try verifyRTOS()
            verified = true
        }
        try Task.checkCancellation()
        let lines = try runFrame("/tmp/readmem tick mem", timeout: timeout)
        let sample = try Snapshot(lines: lines)
        guard sample.rtos != nil else { throw Failure("未收到 RTOS 计数") }
        return (sample, parseMemTick(lines))
    }

    func poolFrame(timeout: TimeInterval = 150) throws -> PoolFrame {
        try ensureTool()
        let body = "head -n 1 /proc/stat; cat /proc/meminfo; cat /proc/loadavg; cat /proc/uptime; echo CTK; "
            + "/tmp/readmem hex /dev/exmem 0 0x\(String(RTOSSample.clock, radix: 16)) 8; "
            + "/tmp/readmem dump /dev/exmem 0 0x\(String(PoolFrame.basePA, radix: 16)) \(PoolFrame.pages * 4096) | /bin/busybox gzip -c | /usr/bin/od -An -tx1 -v; "
            + "/tmp/readmem hex /dev/exmem 0 0x\(String(RTOSSample.clock, radix: 16)) 8"
        return try Self.decode(runFrame(body, timeout: timeout))
    }

    private func dumpMemory(pa: UInt64, len: Int, timeout: TimeInterval) throws -> Data {
        try ensureTool()
        try Task.checkCancellation()
        let body = "/tmp/readmem dump /dev/exmem 0 0x\(String(pa, radix: 16)) \(len) | /bin/busybox gzip -c | /usr/bin/od -An -tx1 -v"
        let lines = try runFrame(body, timeout: timeout)
        var hex = ""
        for line in lines {
            let t = line.trimmingCharacters(in: .whitespaces)
            if t.isEmpty { continue }
            let fields = t.split(whereSeparator: { $0.isWhitespace })
            var part = ""
            var ok = true
            for f in fields {
                if f.count == 2, f.allSatisfy({ $0.isHexDigit }) { part += f } else { ok = false; break }
            }
            if ok { hex += part }
        }
        guard let gz = hexBytes(hex), !gz.isEmpty else { throw Failure("内存表读取结果无效") }
        return try gunzip(gz)
    }

    /// Reads the SMU buffer ledger (flags + used-slot headers) only. No buffer
    /// contents are read; both tables are inside the low 2 GiB read window.
    func smuSnapshot(timeout: TimeInterval = 90) throws -> SMUSnapshot {
        try ensureTool()
        try Task.checkCancellation()
        let flags = try dumpMemory(pa: smuFlagPA, len: 4000, timeout: 20)
        let used = try dumpMemory(pa: smuUsedPA, len: 648000, timeout: timeout)
        return try parseSMU(flags: flags, used: used)
    }

    /// Read-only MMIO status / duty-cycle probe (`readmem hw [ms] [hz]`).
    /// When seconds > 0, polls GPU2D/CNN/XM6 idle registers at `hz` Hz to report
    /// real hardware busy percentages.
    func hwStatus(seconds: Int = 0, hz: Int = 500, timeout: TimeInterval? = nil) throws -> AccelHWStatus {
        try ensureTool()
        try Task.checkCancellation()
        let cmd = seconds > 0 ? "/tmp/readmem hw \(seconds * 1000) \(hz)" : "/tmp/readmem hw"
        let wait = timeout ?? TimeInterval(max(8, seconds + 10))
        let lines = try runFrame(cmd, timeout: wait)
        guard let status = parseHWStatus(lines) else {
            let raw = lines.joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines)
            throw Failure("硬件状态探测无结果（\(raw.isEmpty ? "readmem hw 未返回 HW 行" : String(raw.prefix(160)))）")
        }
        return status
    }

    /// Read-only wait/Q2 sampling (`readmem states <ms> <hz>`); ~20 Hz.
    func stateSample(seconds: Int, hz: Int = 20, timeout: TimeInterval? = nil) throws -> StateSampleResult {
        try ensureTool()
        try Task.checkCancellation()
        let ms = max(500, seconds * 1000)
        let lines = try runFrame("/tmp/readmem states \(ms) \(hz)", timeout: timeout ?? TimeInterval(seconds + 25))
        guard let result = parseStateSample(lines) else {
            let raw = lines.joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines)
            throw Failure("等待/Q2 采样无结果（\(raw.isEmpty ? "readmem states 未返回 STATE 行" : String(raw.prefix(160)))）")
        }
        return result
    }

    static func decode(_ lines: [String]) throws -> PoolFrame {
        var linuxLines: [String] = []
        var afterMarker = false
        var clocks: [UInt64] = []
        var dumpHex = ""
        for line in lines {
            let t = line.trimmingCharacters(in: .whitespaces)
            if t == "CTK" { afterMarker = true; continue }
            if !afterMarker {
                if !t.isEmpty { linuxLines.append(line) }
                continue
            }
            if t.isEmpty { continue }
            let fields = t.split(whereSeparator: { $0.isWhitespace })
            if fields.count == 1, fields[0].count == 16, fields[0].allSatisfy({ $0.isHexDigit }) {
                if let d = hexBytes(String(fields[0])), d.count == 8 { clocks.append(le64(d)) }
                continue
            }
            var part = ""
            var ok = true
            for f in fields {
                if f.count == 2, f.allSatisfy({ $0.isHexDigit }) { part += f } else { ok = false; break }
            }
            if ok && !part.isEmpty { dumpHex += part }
        }
        let bad = Failure("扫描数据不完整，请关闭其他控制台程序后重新扫描")
        guard clocks.count == 2, clocks[1] >= clocks[0], dumpHex.count >= 2048,
              dumpHex.count.isMultiple(of: 2), let gz = hexBytes(dumpHex) else { throw bad }
        var bytes = [UInt8](gz)
        if bytes.count >= 2, bytes[0] == 0x1f, bytes[1] == 0x8b { bytes = [UInt8](try gunzip(Data(bytes))) }
        guard bytes.count >= PoolFrame.pages * 4096 else { throw bad }
        let linux = linuxLines.isEmpty ? nil : LinuxStats(lines: linuxLines)
        return PoolFrame(clock: clocks, bytes: Array(bytes.prefix(PoolFrame.pages * 4096)), linux: linux)
    }

    /// Cheap liveness probe. A camera whose shell stopped answering (sleep /
    /// half-open USB) used to leave the UI at "正在识别相机…" for a long tool
    /// upload timeout; this fails in ~2.5 s with a clear message instead.
    func probe(timeout: TimeInterval = 2.5) throws {
        let lines = try runFrame("echo CT_PROBE", timeout: timeout)
        let ok = lines.contains { $0.trimmingCharacters(in: .whitespacesAndNewlines) == "CT_PROBE" }
        guard ok else { throw Failure("控制台无响应（echo 探针未返回；请唤醒或重新插拔相机）") }
    }

    private func capture(_ command: String, key: String, timeout: TimeInterval) throws -> [String] {
        let sent = command.withCString { write(fd, $0, command.utf8.count) }
        let disconnected = Failure("串口连接已中断，请重新连接")
        guard sent == command.utf8.count else { throw disconnected }
        let deadline = ProcessInfo.processInfo.systemUptime + timeout
        var poller = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
        var buf = [UInt8](repeating: 0, count: 4096)
        let startMarker = "CTB" + key
        let endMarker = "CTE" + key
        var pending = Data()
        var totalBytes = 0
        var inFrame = false
        var frameLines: [String] = []
        while ProcessInfo.processInfo.systemUptime < deadline {
            try Task.checkCancellation()
            let result = poll(&poller, 1, 100)
            if result < 0 && errno == EINTR { continue }
            if result == 0 { continue }
            guard result > 0, poller.revents & Int16(POLLIN) != 0 else { throw disconnected }
            let count = read(fd, &buf, buf.count)
            if count < 0 && (errno == EAGAIN || errno == EINTR) { continue }
            guard count > 0 else { throw disconnected }
            totalBytes += count
            guard totalBytes <= 4_600_000 else { throw Failure("控制台输出超出上限，已断开") }
            pending.append(contentsOf: buf.prefix(count))
            // Incremental O(N) newline scan instead of re-decoding the whole buffer.
            var searchStart = pending.startIndex
            while let nl = pending[searchStart...].firstIndex(of: 0x0A) {
                var slice = pending[searchStart..<nl]
                if slice.last == 0x0D { slice = slice.dropLast() }
                let line = String(decoding: slice, as: UTF8.self).replacingOccurrences(of: "\r", with: "")
                searchStart = pending.index(after: nl)
                if !inFrame {
                    if line == startMarker { inFrame = true }
                } else if line == endMarker {
                    return frameLines
                } else {
                    frameLines.append(line)
                }
            }
            if searchStart > pending.startIndex {
                pending.removeSubrange(pending.startIndex..<searchStart)
            }
        }
        throw Failure("控制台未返回完整数据，请确认串口空闲后重连")
    }
}


/// Opens the camera console with a short retry window. The live loop closes its
/// fd asynchronously on cancellation; scanning immediately after reconnecting
/// could otherwise race it and fail with "无法打开控制台".
func openCameraConsole(_ path: String, attempts: Int = 20, delayMs: UInt64 = 150) async throws -> Console {
    var lastError: Error?
    for attempt in 0..<attempts {
        try Task.checkCancellation()
        do { return try Console(path: path) } catch {
            lastError = error
            if attempt + 1 < attempts {
                try? await Task.sleep(nanoseconds: delayMs * 1_000_000)
            }
        }
    }
    let last = lastError?.localizedDescription ?? "未知错误"
    if last.contains("无法打开") || last.contains("占用") || last.contains("不可用") {
        throw Failure("无法打开控制台（串口仍被占用：可能上一轮采样未释放或其它串口脚本在运行；已重试 \(attempts) 次）")
    }
    throw lastError ?? Failure("无法打开控制台")
}

/// Export of a task-state sample to CSV (all 508 tasks + scan busy/core/priority).
func waitSampleCSV(_ res: StateSampleResult, scan: Scan?, exportedAt: Date) -> String {
    var byName: [String: TaskRow] = [:]
    if let scan { for r in scan.rows { byName[r.name] = r } }
    let header = res.isState43
        ? "name,core,priority,active,busy_pct,run_pct,rdy_pct,wait_pct,other_pct,wake_count,wake_per_s,wait_obj\n"
        : "name,core,priority,active,busy_pct,run_pct,q2_pct,wait_pct,other_pct,wake_count,wake_per_s\n"
    var out = "\u{FEFF}" + header
    let ordered = res.tasks.sorted { $0.wait == $1.wait ? $0.name < $1.name : $0.wait > $1.wait }
    for t in ordered {
        let r = byName[t.name]
        let core = r.map { $0.core.map { "CPU\($0)" } ?? ($0.multi ? "multi" : "-") } ?? ""
        let active = r?.busy.map { $0 > 0 ? "1" : "0" } ?? ""
        let busy = r?.busy.map { String(format: "%.3f", $0) } ?? ""
        var fields = [csvSafe(t.name), core, r.map { String($0.pri) } ?? "", active, busy,
                      String(format: "%.2f", t.run), String(format: "%.2f", t.q2), String(format: "%.2f", t.wait),
                      String(format: "%.2f", t.other), String(t.wake),
                      String(format: "%.3f", Double(t.wake) * 1000 / max(1, res.windowMs))]
        if res.isState43 { fields.append(t.waitObj.map { "0x" + String($0, radix: 16) } ?? "") }
        out += fields.joined(separator: ",") + "\n"
    }
    return out
}

func waitSampleJSON(_ res: StateSampleResult, scan: Scan?, exportedAt: Date) -> String {
    var byName: [String: TaskRow] = [:]
    if let scan { for r in scan.rows { byName[r.name] = r } }
    let tasks: [[String: Any]] = res.tasks.sorted { $0.wait == $1.wait ? $0.name < $1.name : $0.wait > $1.wait }.map { t in
        let r = byName[t.name]
        var d: [String: Any] = ["name": t.name, "run": t.run, "wait": t.wait, "other": t.other,
                                "wake": t.wake, "wake_per_s": Double(t.wake) * 1000 / max(1, res.windowMs)]
        if res.isState43 {
            d["rdy"] = t.q2
            if let w = t.waitObj { d["wait_obj"] = "0x" + String(w, radix: 16) }
        } else {
            d["q2"] = t.q2
        }
        if let r {
            d["core"] = r.core.map { "CPU\($0)" } ?? (r.multi ? "multi" : "-")
            d["priority"] = r.pri
            if let b = r.busy { d["busy_pct"] = b; d["active"] = b > 0 }
        }
        return d
    }
    var root: [String: Any] = [
        "kind": "camtop-wait-sample", "app_version": "2.8",
        "mode": res.isState43 ? "state43" : "legacy-q2",
        "exported_at": isoString(exportedAt),
        "window_ms": res.windowMs, "samples": res.samples, "hz": res.hz,
        "avg_run": res.avgRun, "avg_wait": res.avgWait, "avg_other": res.avgOther,
        "active_basis": "active/busy_pct/core/priority come from the most recent task scan, not from the wait sample itself; see scan metadata + scan_age_s",
        "tasks": tasks
    ]
    if res.isState43 {
        root["avg_rdy"] = res.avgQ2
        root["note"] = "state43 mode: run = B[0..2] active/current; rdy = TCB +0x43 == 1 and not in B (genuine CPU-ready queue); wait = +0x43 == 2 (event/IO wait, with wait_obj = TCB +0x18); other = dormant(8)/free(0)/suspended(4,6)."
    } else {
        root["avg_q2"] = res.avgQ2
        root["note"] = "q2 is the old 'ready' label and is NOT a CPU-ready queue: it includes ~192 tasks with a_ticks=0/busy=0 and idle tasks. Do not read q2 as waiting for CPU. run = B active/current match; wait = object/mailbox chain; CPU-occupancy queueing is not measured by these labels."
    }
    if let scan {
        root["scan"] = ["started": isoString(scan.started), "ended": isoString(scan.ended),
                        "seconds": scan.seconds, "clock": scan.clock]
        root["scan_age_s"] = exportedAt.timeIntervalSince(scan.ended)
    }
    let data = (try? JSONSerialization.data(withJSONObject: root, options: [.prettyPrinted, .sortedKeys])) ?? Data()
    return String(decoding: data, as: UTF8.self)
}
