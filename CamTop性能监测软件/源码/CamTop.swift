import SwiftUI
import AppKit
import UniformTypeIdentifiers

let mint = Color(red: 0.32, green: 0.89, blue: 0.74)
let blue = Color(red: 0.45, green: 0.72, blue: 1)
let amber = Color(red: 1, green: 0.74, blue: 0.42)
let purple = Color(red: 0.78, green: 0.60, blue: 1)

func pct(_ value: Double?) -> String {
    value.map { String(format: "%.1f%%", $0) } ?? "—"
}
func fmt2(_ value: Double?) -> String {
    value.map { String(format: "%.2f", $0) } ?? "—"
}
func mb(_ kb: Int?) -> String {
    kb.map { String(format: "%.1f MiB", Double($0) / 1024) } ?? "—"
}
func avgOf(_ xs: [Double]) -> Double? {
    xs.isEmpty ? nil : xs.reduce(0, +) / Double(xs.count)
}
func peakOf(_ xs: [Double]) -> Double? { xs.max() }
let clockFormatter: DateFormatter = {
    let f = DateFormatter()
    f.dateFormat = "HH:mm:ss"
    return f
}()
func clockString(_ date: Date?) -> String { date.map { clockFormatter.string(from: $0) } ?? "—" }

@MainActor final class Monitor: ObservableObject {
    @Published var live: [LiveSample] = []
    @Published var rtos = RTOSWindow()
    @Published var scan: Scan?
    @Published var scanning = false
    @Published var continuous = false
    @Published var scanCount = 0
    @Published var status = "正常开机后，用 USB-C 连接已启用调试控制台的相机"
    @Published var running = false
    @Published var failed = false
    @Published var liveLogPath: URL?
    @Published var taskLogPath: URL?
    @Published var markerLogPath: URL?
    @Published var lastMarker = ""
    @Published var freqSampling = false
    @Published var freqSamples: [FreqSample] = []
    @Published var freqLogPath: URL?
    @Published var freqChartPath: URL?
    @Published var freqStamp = ""
    @Published var freqTargetMs = 200
    @Published var freqDurationSec = 0
    @Published var freqActualHz: Double = 0
    @Published var smu: SMUSnapshot?
    @Published var memStack: StackUsage?
    @Published var memLinuxPct: Double?
    @Published var memLinuxAvailKB: Int?
    @Published var memLinuxTotalKB: Int?
    @Published var memUpdatedAt: Date?
    @Published var memLoading = false
    @Published var memError: String?
    @Published var accelHW: AccelHWStatus?
    @Published var accelHWLoading = false
    @Published var accelHWError: String?
    @Published var accelHWUpdatedAt: Date?
    @Published var waitStates: StateSampleResult?
    @Published var waitLoading = false
    @Published var waitError: String?
    @Published var waitUpdatedAt: Date?
    @Published var waitExportURL: URL?
    @Published var waitExportMessage: String?
    private var job: Task<Void, Never>?
    private var session = 0

    func stop(_ reason: String = "已断开连接", error: Bool = false) {
        session += 1
        job?.cancel()
        job = nil
        live = []
        rtos = RTOSWindow()
        scanning = false
        continuous = false
        scanCount = 0
        freqSampling = false
        // A cancelled auxiliary sample must not leave its loading flag stuck.
        memLoading = false
        accelHWLoading = false
        waitLoading = false
        status = reason
        failed = error
        running = false
    }

    func connect() {
        stop("正在识别相机…")
        liveLogPath = nil
        running = true
        let token = session
        job = Task.detached { [self] in
            var file: FileHandle?
            defer { try? file?.close() }
            do {
                let port = try cameraPort()
                try Task.checkCancellation()
                let console = try await openCameraConsole(port)
                // Fast liveness probe: fail in ~2.5 s with a clear message instead
                // of hanging at "正在识别相机…" through the tool-upload timeouts.
                try console.probe()
                let dir = camTopLogDirectory()
                let url = dir.appendingPathComponent("CamTop-实时-\(fileStamp()).csv")
                try liveCSV([]).write(to: url, atomically: true, encoding: .utf8)
                let handle = try FileHandle(forWritingTo: url)
                try handle.seekToEnd()
                file = handle
                await MainActor.run { if session == token { liveLogPath = url } }
                var last: Snapshot?
                var window = RTOSWindow()
                while !Task.isCancelled {
                    let start = ContinuousClock.now
                    let t0 = ProcessInfo.processInfo.systemUptime
                    let sample = try console.sample()
                    let t1 = ProcessInfo.processInfo.systemUptime
                    guard let counters = sample.rtos else { throw Failure("缺少三核计数") }
                    window.accept(counters, at: (t0 + t1) / 2)
                    if window.shouldStop { throw Failure("RTOS 连续三轮无有效增量，已停止读取") }
                    let reading = try last.map { try sample.compared(to: $0) }
                    last = sample
                    var item: LiveSample?
                    if let reading {
                        let sampleItem = LiveSample(time: Date(), reading: reading, rtos: counters,
                                                    rates: window.rates, note: window.note)
                        try handle.write(contentsOf: Data(liveRowCSV(sampleItem).utf8))
                        item = sampleItem
                    }
                    let currentWindow = window
                    let published = item
                    await MainActor.run {
                        guard session == token else { return }
                        rtos = currentWindow
                        if let item = published {
                            live = Array((live + [item]).suffix(600))
                            status = "正在监视   ·   \(port)   ·   只读   ·   日志已自动保存"
                        } else {
                            status = "已连接，等待第二次采样…"
                        }
                    }
                    try await Task.sleep(until: start + .seconds(1), clock: .continuous)
                }
            } catch {
                let message = error.localizedDescription
                let auto = ProcessInfo.processInfo.arguments.contains("--auto-connect")
                let retryable = auto && (message.contains("未找到 04DA:2380") || message.contains("串口连接已中断")
                    || message.contains("控制台未返回完整数据") || message.contains("无法打开控制台")
                    || message.contains("控制台无响应"))
                await MainActor.run {
                    guard session == token else { return }
                    if retryable {
                        let waitingSession = session
                        job = nil
                        running = false
                        failed = false
                        status = message.contains("控制台无响应")
                            ? "相机未响应（控制台无回显，每 2 秒自动重试）…"
                            : "等待相机连接（每 2 秒自动重试）…"
                        Task { @MainActor [weak self] in
                            try? await Task.sleep(until: .now + .seconds(2), clock: .continuous)
                            guard let self, self.session == waitingSession, !self.running else { return }
                            self.connect()
                        }
                    } else {
                        stop(message, error: true)
                    }
                }
            }
        }
    }

    func startHighFreq(intervalMs: Int = 200, durationSec: Int = 30) {
        guard !freqSampling, !scanning, !memLoading, !accelHWLoading, !waitLoading else { return }
        stop("正在开始高频采样…")
        freqSamples = []
        freqLogPath = nil
        freqChartPath = nil
        freqTargetMs = intervalMs
        freqDurationSec = durationSec
        freqActualHz = 0
        let stamp = fileStamp()
        freqStamp = stamp
        running = true
        failed = false
        freqSampling = true
        status = durationSec > 0
            ? "后台高频采样中 · 目标每 \(intervalMs) ms 一次 · \(durationSec) 秒后自动生成图表"
            : "后台高频采样中 · 点「停止并生成图表」结束"
        let token = session
        job = Task.detached { [self] in
            var file: FileHandle?
            defer { try? file?.close() }
            do {
                let port = try cameraPort()
                try Task.checkCancellation()
                let console = try await openCameraConsole(port)
                // Warm up tool upload + TCB identity before the timed loop starts.
                _ = try console.sampleWithMemory()
                try Task.checkCancellation()
                let dir = camTopLogDirectory()
                let url = dir.appendingPathComponent("CamTop-高频-\(stamp).csv")
                try ("\u{FEFF}" + freqLogHeader).write(to: url, atomically: true, encoding: .utf8)
                let handle = try FileHandle(forWritingTo: url)
                try handle.seekToEnd()
                file = handle
                await MainActor.run { if session == token { freqLogPath = url } }

                let start = Date()
                var raw: [(Date, Snapshot)] = []
                var previousTime: Date?
                var sid = 0
                var next = ContinuousClock.now
                while !Task.isCancelled {
                    let (snap, mt) = try console.sampleWithMemory()
                    let now = Date()
                    raw.append((now, snap))
                    let interval = previousTime.map { now.timeIntervalSince($0) * 1000 } ?? 0
                    previousTime = now
                    let memPct = snap.total > 0 ? 100 * Double(snap.total - snap.available) / Double(snap.total) : 0

                    // CPU rates over a ~1 s sliding window (reduces 200 ms tick quantization).
                    var c0: Double?, c1: Double?, c2: Double?, lx: Double?
                    let base = raw.dropLast().first { now.timeIntervalSince($0.0) <= 1.10 && now.timeIntervalSince($0.0) >= 0.75 }
                    if let base {
                        let window = now.timeIntervalSince(base.0)
                        if let old = base.1.rtos, let cur = snap.rtos {
                            let dt = Double(cur.midpoint - old.midpoint)
                            let hz = dt / max(0.001, window)
                            if dt > 100, (750...1250).contains(hz) {
                                var rates: [Double?] = [nil, nil, nil]
                                for i in 0..<3 where cur.idle[i] >= old.idle[i] {
                                    let idle = Double(cur.idle[i] - old.idle[i])
                                    if idle <= dt { rates[i] = max(0, min(100, 100 * (1 - idle / dt))) }
                                }
                                c0 = rates[0]; c1 = rates[1]; c2 = rates[2]
                            }
                        }
                        lx = snap.stats.reading(vs: base.1.stats)?.cpu
                    }
                    let note: String
                    if base == nil { note = "预热（等待 1 秒窗口）" }
                    else if c0 == nil && lx == nil { note = "窗口无效" }
                    else { note = "1 秒滑动窗口" }

                    let sample = FreqSample(id: sid, time: now, elapsed: now.timeIntervalSince(start),
                                            intervalMs: interval, cpu0: c0, cpu1: c1, cpu2: c2,
                                            linux: lx, memPct: memPct, memAvailKB: snap.available,
                                            memTotalKB: snap.total, uptime: snap.stats.uptime,
                                            smuUsedMiB: mt.map { Double($0.smuUsed) / 1048576 },
                                            smuActive: mt?.smuActive,
                                            smuSecMiB: mt.map { Double($0.smuSec) / 1048576 },
                                            stackUsedKiB: mt.map { Double($0.stkUsed) / 1024 },
                                            stackResKiB: mt.map { Double($0.stkRes) / 1024 },
                                            tops: mt?.tops ?? [[], [], []],
                                            accel: mt?.accel,
                                            note: note)
                    sid += 1
                    try file?.write(contentsOf: Data(freqRowCSV(sample).utf8))
                    // keep raw short
                    if raw.count > 12 { raw.removeFirst(raw.count - 12) }

                    let elapsed = sample.elapsed
                    let completed = sid
                    let hzNow = elapsed > 0 ? Double(max(0, completed - 1)) / elapsed : 0
                    let cur = sample
                    await MainActor.run {
                        guard session == token else { return }
                        freqSamples.append(cur)
                        freqActualHz = hzNow
                        status = "后台高频采样中 · 已采 \(completed) 个样本 · 已用 \(String(format: "%.1f", elapsed)) s · 实际 ≈\(String(format: "%.1f", hzNow)) Hz"
                    }
                    if durationSec > 0 && elapsed >= Double(durationSec) { break }
                    next = next + .milliseconds(intervalMs)
                    if next < .now { next = .now }
                    try await Task.sleep(until: next, clock: .continuous)
                }
                let n = sid
                await MainActor.run {
                    guard session == token else { return }
                    freqSampling = false
                    running = false
                    failed = false
                    job = nil
                    let dur = freqSamples.last?.elapsed ?? 0
                    status = "高频采样完成 · \(n) 个样本 · \(String(format: "%.1f", dur)) s · 实际 ≈\(String(format: "%.1f", freqActualHz)) Hz"
                }
            } catch {
                let message = error.localizedDescription
                await MainActor.run {
                    guard session == token else { return }
                    freqSampling = false
                    running = false
                    failed = true
                    job = nil
                    status = "高频采样失败：\(message)"
                }
            }
        }
    }

    func stopHighFreq() {
        let n = freqSamples.count
        let dur = freqSamples.last?.elapsed ?? 0
        stop(n > 0 ? "高频采样已停止 · \(n) 个样本 · \(String(format: "%.1f", dur)) s · 正在生成图表…" : "高频采样已停止")
    }

    func refreshMemory() {
        guard !memLoading, !accelHWLoading, !waitLoading, !freqSampling, !scanning else { return }
        let wasRunning = running
        stop("正在读取 SMU / RTOS 内存…")
        memLoading = true
        memError = nil
        running = true
        let token = session
        job = Task.detached { [self] in
            do {
                let port = try cameraPort()
                try Task.checkCancellation()
                let console = try await openCameraConsole(port)
                let smuSnap = try console.smuSnapshot()
                let pool = try console.poolFrame()
                let stack = taskStackUsage(pool)
                let sample = try console.sample()
                let lxPct = sample.total > 0 ? 100 * Double(sample.total - sample.available) / Double(sample.total) : nil
                let reconnect = wasRunning || ProcessInfo.processInfo.arguments.contains("--auto-connect")
                let now = Date()
                await MainActor.run {
                    guard session == token else { return }
                    smu = smuSnap
                    memStack = stack
                    memLinuxPct = lxPct
                    memLinuxAvailKB = sample.available
                    memLinuxTotalKB = sample.total
                    memUpdatedAt = now
                    memLoading = false
                    memError = nil
                    failed = false
                    running = false
                    job = nil
                    status = "内存已读取 · SMU \(String(format: "%.1f", smuSnap.usedMiB)) MiB（\(String(format: "%.1f", smuSnap.usedPct))%）· 任务栈 \(String(format: "%.2f", Double(stack.used) / 1048576)) MiB"
                    if reconnect {
                        Task { @MainActor [weak self] in
                            try? await Task.sleep(until: .now + .seconds(0.3), clock: .continuous)
                            guard let self, self.session == token, !self.running else { return }
                            self.connect()
                        }
                    }
                }
            } catch {
                let message = error.localizedDescription
                await MainActor.run {
                    guard session == token else { return }
                    memLoading = false
                    memError = message
                    running = false
                    failed = true
                    job = nil
                    status = "读取内存失败：\(message)"
                }
            }
        }
    }

    /// Read-only MMIO snapshot for GPU2D / CNN / XM6 (separate from sampling).
    /// Stops live/serial work first, then reconnects if it was running.
    func refreshAccelHW() {
        guard !accelHWLoading, !memLoading, !waitLoading, !freqSampling, !scanning else { return }
        let wasRunning = running
        if wasRunning { stop("正在只读探测 GPU / NPU / DSP 硬件状态…") }
        else { status = "正在只读探测 GPU / NPU / DSP 硬件状态…" }
        accelHWLoading = true
        accelHWError = nil
        let token = session
        job = Task.detached { [self] in
            do {
                let port = try cameraPort()
                try Task.checkCancellation()
                let console = try await openCameraConsole(port)
                let st = try console.hwStatus(seconds: 3, hz: 500)
                let now = Date()
                await MainActor.run {
                    guard session == token else { return }
                    accelHW = st
                    accelHWUpdatedAt = now
                    accelHWLoading = false
                    accelHWError = nil
                    failed = false
                    running = false
                    job = nil
                    if let g = st.gpuBusyPct, let n = st.npuBusyPct, let d = st.dspBusyPct {
                        status = String(format: "硬件轮询完成（%d 样本）· GPU 引擎忙 %.1f%% · NPU/DSP 唤醒态 %.0f%%/%.0f%%（非算力利用率）", st.samples ?? 0, g, n, d)
                    } else {
                        status = "硬件状态已读取 · 只读 MMIO 快照（\(clockString(now))）"
                    }
                    if wasRunning {
                        Task { @MainActor [weak self] in
                            try? await Task.sleep(until: .now + .seconds(0.3), clock: .continuous)
                            guard let self, self.session == token, !self.running else { return }
                            self.connect()
                        }
                    }
                }
            } catch {
                let message = error.localizedDescription
                await MainActor.run {
                    guard session == token else { return }
                    accelHWLoading = false
                    accelHWError = message
                    failed = true
                    running = false
                    job = nil
                    status = "硬件状态探测失败：\(message)"
                    if wasRunning {
                        Task { @MainActor [weak self] in
                            try? await Task.sleep(until: .now + .seconds(0.3), clock: .continuous)
                            guard let self, self.session == token, !self.running else { return }
                            self.connect()
                        }
                    }
                }
            }
        }
    }

    /// Read-only wait/Q2/running sampling (readmem states). Stops serial
    /// work first and reconnects if live monitoring was running.
    /// Q2 is the old "ready" label (not a CPU-ready queue; see 2026-12-20 recheck).
    func sampleWaitStates(seconds: Int = 5) {
        guard !waitLoading, !memLoading, !accelHWLoading, !freqSampling, !scanning else { return }
        let wasRunning = running
        if wasRunning { stop("正在只读采样任务等待 / Q2 状态…") }
        else { status = "正在只读采样任务等待 / Q2 状态…" }
        waitLoading = true
        waitError = nil
        let token = session
        job = Task.detached { [self] in
            do {
                let port = try cameraPort()
                try Task.checkCancellation()
                let console = try await openCameraConsole(port)
                let res = try console.stateSample(seconds: seconds)
                let now = Date()
                await MainActor.run {
                    guard session == token else { return }
                    waitStates = res
                    waitUpdatedAt = now
                    waitLoading = false
                    waitError = nil
                    waitExportMessage = nil
                    failed = false
                    running = false
                    job = nil
                    status = res.isState43
                        ? String(format: "状态采样完成（+0x43）· %d 样本 · 平均每采样 运行 %.1f / 等CPU(rdy) %.1f / 等待 %.1f / 休眠·其它 %.1f 任务", res.samples, res.avgRun, res.avgQ2, res.avgWait, res.avgOther)
                        : String(format: "等待/Q2 采样完成 · %d 样本 · 平均每采样 运行 %.1f / Q2(旧称就绪) %.1f / 等待 %.1f / 其它 %.1f 任务", res.samples, res.avgRun, res.avgQ2, res.avgWait, res.avgOther)
                    if wasRunning {
                        Task { @MainActor [weak self] in
                            try? await Task.sleep(until: .now + .seconds(0.3), clock: .continuous)
                            guard let self, self.session == token, !self.running else { return }
                            self.connect()
                        }
                    }
                }
            } catch {
                let message = error.localizedDescription
                await MainActor.run {
                    guard session == token else { return }
                    waitLoading = false
                    waitError = message
                    failed = true
                    running = false
                    job = nil
                    status = "等待/Q2 采样失败：\(message)"
                    if wasRunning {
                        Task { @MainActor [weak self] in
                            try? await Task.sleep(until: .now + .seconds(0.3), clock: .continuous)
                            guard let self, self.session == token, !self.running else { return }
                            self.connect()
                        }
                    }
                }
            }
        }
    }

    /// Saves the last wait/Q2 sample (all tasks + scan busy/core/priority) as
    /// CSV + JSON with metadata, so A/B results no longer have to be copied out
    /// of the on-screen table by hand.
    func exportWaitSample() {
        guard let res = waitStates else { waitExportMessage = "尚无等待/Q2 采样结果"; return }
        let now = Date()
        let stamp = fileStamp()
        let dir = camTopLogDirectory()
        let csvURL = dir.appendingPathComponent("CamTop-等待-\(stamp).csv")
        let jsonURL = dir.appendingPathComponent("CamTop-等待-\(stamp).json")
        do {
            try waitSampleCSV(res, scan: scan, exportedAt: now).write(to: csvURL, atomically: true, encoding: .utf8)
            try waitSampleJSON(res, scan: scan, exportedAt: now).write(to: jsonURL, atomically: true, encoding: .utf8)
            waitExportURL = csvURL
            waitExportMessage = "已导出 \(csvURL.lastPathComponent) + \(jsonURL.lastPathComponent)"
            if !scanning && !freqSampling { status = waitExportMessage ?? status }
        } catch {
            waitExportMessage = "导出失败：\(error.localizedDescription)"
            waitError = waitExportMessage
        }
    }

    func addMarker(_ label: String) {
        guard let url = markerLogPath else { return }
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let line = "\(f.string(from: Date())),\(label),\(scanCount)\n"
        do {
            let handle = try FileHandle(forWritingTo: url)
            try handle.seekToEnd()
            try handle.write(contentsOf: Data(line.utf8))
            try handle.close()
            lastMarker = "已标记「\(label)」 · 窗口 \(scanCount)"
        } catch {
            lastMarker = "标记写入失败：\(error.localizedDescription)"
        }
    }

    func startScan(seconds: Int, continuous: Bool) {
        guard !scanning, !continuous, !freqSampling, !memLoading, !accelHWLoading, !waitLoading else { return }
        let wasRunning = running
        stop(continuous ? "正在准备连续记录…" : "正在准备深度扫描…")
        taskLogPath = nil
        markerLogPath = nil
        lastMarker = ""
        running = true
        scanning = true
        self.continuous = continuous
        scanCount = 0
        status = continuous ? "连续记录：正在读取第一张任务表…" : "扫描 1/2：读取任务表，约需十几秒，请勿断开 USB"
        let token = session
        job = Task.detached { [self] in
            var file: FileHandle?
            defer { try? file?.close() }
            do {
                let port = try cameraPort()
                try Task.checkCancellation()
                let console = try await openCameraConsole(port)
                let dir = camTopLogDirectory()
                if continuous {
                    let stamp = fileStamp()
                    let url = dir.appendingPathComponent("CamTop-任务连续-\(stamp).csv")
                    try ("\u{FEFF}" + taskLogHeader).write(to: url, atomically: true, encoding: .utf8)
                    let handle = try FileHandle(forWritingTo: url)
                    try handle.seekToEnd()
                    file = handle
                    let markerURL = dir.appendingPathComponent("CamTop-标记-\(stamp).csv")
                    try "time,label,window_id\n".write(to: markerURL, atomically: true, encoding: .utf8)
                    await MainActor.run {
                        if session == token {
                            taskLogPath = url
                            markerLogPath = markerURL
                        }
                    }
                }
                let ta0 = ProcessInfo.processInfo.systemUptime
                var previous = try console.poolFrame()
                let ta1 = ProcessInfo.processInfo.systemUptime
                var prevMono = (ta0 + ta1) / 2
                var prevDate = Date(timeIntervalSinceNow: -(ta1 - (ta0 + ta1) / 2))
                var windowID = 0
                while !Task.isCancelled {
                    try await Task.sleep(until: .now + .seconds(Double(seconds)), clock: .continuous)
                    try Task.checkCancellation()
                    let tb0 = ProcessInfo.processInfo.systemUptime
                    let current = try console.poolFrame()
                    let tb1 = ProcessInfo.processInfo.systemUptime
                    let midMono = (tb0 + tb1) / 2
                    let midDate = Date(timeIntervalSinceNow: -(tb1 - midMono))
                    let wall = max(0.1, midMono - prevMono)
                    windowID += 1
                    let result = try scanTasks(previous, current, seconds: wall, started: prevDate, ended: midDate)
                    if continuous {
                        try file?.write(contentsOf: Data(taskRowsCSV(windowID: windowID, scan: result).utf8))
                    } else {
                        let url = dir.appendingPathComponent("CamTop-任务-\(fileStamp()).csv")
                        try taskLogCSV(windows: [(id: 1, scan: result)]).write(to: url, atomically: true, encoding: .utf8)
                        await MainActor.run { if session == token { taskLogPath = url } }
                    }
                    previous = current
                    prevMono = midMono
                    prevDate = midDate
                    let updated = result
                    let count = windowID
                    await MainActor.run {
                        guard session == token else { return }
                        scan = updated
                        scanCount = count
                        if continuous {
                            status = "连续记录中   ·   窗口 \(count)   ·   时钟 +\(Int(updated.clock))   ·   有效 \(updated.rows.count)/508"
                        } else {
                            scanning = false
                            running = false
                            job = nil
                            status = "扫描完成   ·   时钟 +\(Int(updated.clock))   ·   有效 \(updated.rows.count)/508"
                            if wasRunning {
                                Task { @MainActor [weak self] in
                                    try? await Task.sleep(until: .now + .seconds(0.3), clock: .continuous)
                                    guard let self, self.session == token, !self.running else { return }
                                    self.connect()
                                }
                            }
                        }
                    }
                    if !continuous { break }
                }
            } catch {
                await MainActor.run {
                    if session == token { stop(error.localizedDescription, error: true) }
                }
            }
        }
    }
}

func saveText(_ text: String, _ base: String, _ ext: String) {
    let panel = NSSavePanel()
    panel.allowedContentTypes = [.commaSeparatedText]
    let format = DateFormatter()
    format.dateFormat = "yyyyMMdd-HHmmss"
    panel.nameFieldStringValue = "\(base)-\(format.string(from: Date())).\(ext)"
    guard panel.runModal() == .OK, let url = panel.url else { return }
    try? text.write(to: url, atomically: true, encoding: .utf8)
}

struct Metric: View {
    let name: String
    let values: [Double]
    let color: Color
    let detail: String
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label(name, systemImage: color == mint ? "cpu" : "memorychip").foregroundStyle(color)
                .font(.system(size: 14, weight: .semibold))
            Text(pct(values.last)).font(.system(size: 38, weight: .medium, design: .rounded)).monospacedDigit()
            Canvas { context, size in
                for f in [0.0, 0.5, 1.0] {
                    var line = Path()
                    line.move(to: CGPoint(x: 0, y: f * size.height))
                    line.addLine(to: CGPoint(x: size.width, y: f * size.height))
                    context.stroke(line, with: .color(.white.opacity(0.13)), style: StrokeStyle(lineWidth: 1, dash: [3, 4]))
                }
                guard !values.isEmpty else { return }
                var path = Path()
                var point = CGPoint.zero
                for (i, v) in values.enumerated() {
                    point = CGPoint(x: size.width * Double(i) / Double(max(1, values.count - 1)), y: size.height * (1 - v / 100))
                    if i == 0 { path.move(to: point) } else { path.addLine(to: point) }
                }
                context.stroke(path, with: .color(color), lineWidth: 2)
                context.fill(Path(ellipseIn: CGRect(x: point.x - 3, y: point.y - 3, width: 6, height: 6)), with: .color(color))
            }.frame(height: 64).padding(.vertical, 4)
            Text(detail).font(.callout).foregroundStyle(.secondary).monospacedDigit()
        }.frame(maxWidth: .infinity, alignment: .leading).padding(18)
            .background(.white.opacity(0.055), in: RoundedRectangle(cornerRadius: 14))
    }
}

struct StatCard: View {
    let title: String
    let avg: Double?
    let peak: Double?
    let color: Color
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(pct(avg)).font(.title3.weight(.medium)).monospacedDigit().foregroundStyle(color)
            Text("峰值 \(pct(peak))").font(.caption2).monospacedDigit().foregroundStyle(.secondary)
        }.frame(maxWidth: .infinity, alignment: .leading).padding(12)
            .background(.white.opacity(0.055), in: RoundedRectangle(cornerRadius: 10))
    }
}

struct ChartSeries: Identifiable {
    let id: Int
    let name: String
    let color: Color
    let values: [Double?]
}

struct LineChart: View {
    let series: [ChartSeries]
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 14) {
                ForEach(series) { s in
                    HStack(spacing: 4) {
                        Capsule().fill(s.color).frame(width: 12, height: 3)
                        Text(s.name).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            Canvas { context, size in
                for f in [0.0, 0.25, 0.5, 0.75, 1.0] {
                    var line = Path()
                    line.move(to: CGPoint(x: 0, y: f * size.height))
                    line.addLine(to: CGPoint(x: size.width, y: f * size.height))
                    context.stroke(line, with: .color(.white.opacity(f == 0 || f == 1 ? 0.16 : 0.08)),
                                   style: StrokeStyle(lineWidth: 1, dash: f == 0 || f == 1 ? [] : [3, 4]))
                }
                for s in series {
                    let n = s.values.count
                    guard n > 0 else { continue }
                    var path = Path()
                    var pen = false
                    for (i, v) in s.values.enumerated() {
                        guard let v else { pen = false; continue }
                        let x = n == 1 ? size.width : size.width * Double(i) / Double(n - 1)
                        let y = size.height * (1 - min(max(v, 0), 100) / 100)
                        let point = CGPoint(x: x, y: y)
                        if pen { path.addLine(to: point) } else { path.move(to: point); pen = true }
                    }
                    context.stroke(path, with: .color(s.color), lineWidth: 1.8)
                }
            }.frame(height: 130)
        }
    }
}

extension TaskGroup {
    var color: Color {
        switch self {
        case .mainFrame: return amber
        case .afAI: return Color(red: 1.0, green: 0.45, blue: 0.70)
        case .isp: return blue
        case .sensor: return mint
        case .display: return purple
        case .gpu: return Color(red: 1.0, green: 0.58, blue: 0.30)
        case .audio: return Color(red: 0.95, green: 0.85, blue: 0.40)
        case .ipc: return Color(red: 0.55, green: 0.65, blue: 0.95)
        case .periph: return Color(red: 0.55, green: 0.82, blue: 0.45)
        case .anonymous: return Color(red: 0.72, green: 0.68, blue: 0.60)
        case .unattributed: return Color(red: 0.38, green: 0.40, blue: 0.45)
        case .idle: return Color(red: 0.25, green: 0.28, blue: 0.33)
        }
    }
}

struct BarSegment: Identifiable {
    let id: Int
    let group: TaskGroup
    let value: Double
}

struct StackedBar: View {
    let segments: [BarSegment]
    var body: some View {
        let total = segments.reduce(0) { $0 + max(0, $1.value) }
        GeometryReader { geo in
            HStack(spacing: 0) {
                ForEach(segments) { seg in
                    Rectangle().fill(seg.group.color)
                        .frame(width: total > 0 ? geo.size.width * max(0, seg.value) / total : 0)
                }
            }
        }
        .frame(height: 14)
        .clipShape(RoundedRectangle(cornerRadius: 4))
        .background(RoundedRectangle(cornerRadius: 4).fill(.white.opacity(0.07)))
    }
}

func coreBarSegments(_ bd: GroupBreakdown, _ shown: [GroupStat], _ core: Int) -> [BarSegment] {
    var segs: [BarSegment] = [BarSegment(id: 0, group: .idle, value: bd.idleBusy[core] ?? 0)]
    for (i, s) in shown.enumerated() where s.group != .unattributed {
        if s.coreBusy[core] > 0.0001 {
            segs.append(BarSegment(id: i + 1, group: s.group, value: s.coreBusy[core]))
        }
    }
    if let u = bd.unattributed[core], u > 0.0001 {
        segs.append(BarSegment(id: 99, group: .unattributed, value: u))
    }
    return segs
}

struct GroupLegendItem: View {
    let stat: GroupStat
    var body: some View {
        HStack(spacing: 6) {
            RoundedRectangle(cornerRadius: 2).fill(stat.group.color).frame(width: 9, height: 9)
            Text(stat.group.title).font(.callout)
            Text(pct(stat.share)).font(.callout.monospacedDigit()).foregroundStyle(.secondary)
        }
    }
}

struct GroupCompositionPanel: View {
    let bd: GroupBreakdown
    let shown: [GroupStat]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("三核忙碌时间构成").font(.headline)
                Spacer()
                Text("三核平均忙碌 \(pct(avgBusy))   ·   空闲 \(pct(avgIdle))")
                    .font(.callout).foregroundStyle(.secondary)
            }
            StackedBar(segments: shown.enumerated().map {
                BarSegment(id: $0.offset, group: $0.element.group, value: $0.element.share)
            })
            LazyVGrid(columns: [GridItem(.flexible(), alignment: .leading), GridItem(.flexible(), alignment: .leading)], alignment: .leading, spacing: 5) {
                ForEach(shown) { s in
                    GroupLegendItem(stat: s)
                }
            }
        }
    }

    private var coreCount: Double { Double(max(1, bd.coreBusy.compactMap { $0 }.count)) }
    private var avgBusy: Double { bd.busyTotal / coreCount }
    private var avgIdle: Double { bd.idle.total / coreCount }
}

struct GroupCoreRow: View {
    let bd: GroupBreakdown
    let segs: [BarSegment]
    let core: Int

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 8) {
                Text("CPU\(core)").font(.body.monospaced())
                Text("忙碌 \(pct(bd.coreBusy[core]))  ·  空闲 \(pct(bd.idleBusy[core]))")
                    .font(.callout).foregroundStyle(.secondary)
                Spacer()
            }
            StackedBar(segments: segs)
        }
    }
}

struct GroupCoreBars: View {
    let bd: GroupBreakdown
    let shown: [GroupStat]

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            Text("各核构成（100% = 该核全部时间；深灰 = 空闲）").font(.headline)
            ForEach(0..<3, id: \.self) { c in
                GroupCoreRow(bd: bd, segs: coreBarSegments(bd, shown, c), core: c)
            }
        }
    }
}

struct GroupTableRow: View {
    let stat: GroupStat

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .top, spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 5) {
                        RoundedRectangle(cornerRadius: 2).fill(stat.group.color).frame(width: 8, height: 8)
                        Text(stat.group.title).font(.callout)
                    }
                    if !stat.top.isEmpty {
                        Text(stat.top.map { "\($0.name) \(pct($0.busy))" }.joined(separator: " · "))
                            .font(.caption).foregroundStyle(.secondary).lineLimit(2)
                    }
                }.frame(maxWidth: .infinity, alignment: .leading)
                Text(pct(stat.coreBusy[0])).frame(width: 52, alignment: .trailing).monospacedDigit().font(.callout)
                Text(pct(stat.coreBusy[1])).frame(width: 52, alignment: .trailing).monospacedDigit().font(.callout)
                Text(pct(stat.coreBusy[2])).frame(width: 52, alignment: .trailing).monospacedDigit().font(.callout)
                Text(pct(stat.share)).frame(width: 56, alignment: .trailing).monospacedDigit().font(.callout)
            }.padding(.vertical, 4)
            Divider().opacity(0.15)
        }
    }
}

struct GroupTablePanel: View {
    let shown: [GroupStat]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Text("功能").frame(maxWidth: .infinity, alignment: .leading)
                Text("CPU0").frame(width: 52, alignment: .trailing)
                Text("CPU1").frame(width: 52, alignment: .trailing)
                Text("CPU2").frame(width: 52, alignment: .trailing)
                Text("占忙碌").frame(width: 56, alignment: .trailing)
            }.font(.caption).foregroundStyle(.secondary).padding(.bottom, 4)
            ForEach(shown) { s in
                GroupTableRow(stat: s)
            }
        }
    }
}

struct GroupFootnote: View {
    let omitted: [GroupStat]
    let multiBusy: Double

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if !omitted.isEmpty {
                Text("未显示（≈0%）：" + omitted.map { $0.group.title }.joined(separator: "、"))
                    .font(.caption).foregroundStyle(.secondary)
            }
            if multiBusy > 0.005 {
                Text(String(format: "多核 GPU 任务 busy 合计 %.2f%%（绑定 3 核、无法落到单核，计入各核“未归属”）。", multiBusy))
                    .font(.caption).foregroundStyle(.secondary)
            }
            Text("分类依据：原厂任务名/子系统表（236-b，198 个命名任务）+ 443 交付包入口归属（TSK1042=主事件循环/电影命令派发、TSK1043=raw 文件 worker/DNG-CameraIFD、TSK2253/1173/4307=PBLM 归约任务2/1/3、TSK1019=镜头通道12事件主循环、TSK2262=lens-data 消息循环、TSK1128=AF 请求任务入口、TSK1056=ims 任务泵、TSK1149=AI 主体检测 hd_task_live、TSK2055=IMS 串行）。**TSK4285=postboot1 图形/显示模块任务（角色待证；443 未覆盖，不能写 443 主任务）；TSK4304=菜单态关联（581 模拟器 host 场景，待证）；TSK2266=消息分派/模式一致性门线索（0x7F1590，待证）；TSK1179/2256/4270 等完全匿名。** TSK2253 的 PBLM 证据来自 443 §119.35.2 / 01_PD targets，不是 236-b 的匿名“子系统”列（那是 TID+155）。577 §10.3 的运行时“当前任务/占用率”表读 A(next)，已由 580 降级；不能把 TSK1042/1043/1019 的 run%/busy 当 AF 算法占用；577 §10.2 的 QMP PC 采样仍把 AF 执行器/DFD 服务放在 CPU0 主控帧上下文（具体任务级上下文需复核）。其余 TSK#### 无业务条目，归入“其他匿名任务（待证）”。空闲任务不计入“忙碌构成”；“未归属时钟”为窗口内未落到有效 TCB 槽的核时间。\n注：“CPU0 主控/事件/文件任务组”是中性命名，含主事件循环、raw 文件 worker 与匿名任务；不能把该组占用都算成 AF 算法；“对焦/AI 专用任务”只包含按任务名可确认的 AF/AI worker 与 AF 统计任务，NPU/DSP 无独立 TCB。")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }
}

struct GroupBreakdownView: View {
    let rows: [TaskRow]

    var body: some View {
        let bd = groupBreakdown(rows)
        let shown = bd.groups.filter { $0.total > 0.005 }
        let omitted = bd.groups.filter { $0.total <= 0.005 }
        VStack(alignment: .leading, spacing: 14) {
            GroupCompositionPanel(bd: bd, shown: shown)
            GroupCoreBars(bd: bd, shown: shown)
            Divider().opacity(0.3)
            GroupTablePanel(shown: shown)
            GroupFootnote(omitted: omitted, multiBusy: bd.multiBusy)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct CoreBarSeg: Identifiable {
    let id: Int
    let color: Color
    let value: Double
}

struct CoreMiniBar: View {
    let segments: [CoreBarSeg]

    var body: some View {
        let total = max(0.0001, segments.reduce(0) { $0 + $1.value })
        GeometryReader { geo in
            HStack(spacing: 1) {
                ForEach(segments) { seg in
                    Rectangle().fill(seg.color).frame(width: max(0, geo.size.width * CGFloat(seg.value / total) - 1))
                }
            }
        }
        .frame(height: 11)
        .clipShape(RoundedRectangle(cornerRadius: 3))
        .background(RoundedRectangle(cornerRadius: 3).fill(.white.opacity(0.06)))
    }
}

struct CoreTaskCard: View {
    let stat: CoreTaskStat

    var body: some View {
        let idleSeg = CoreBarSeg(id: 0, color: .white.opacity(0.14), value: stat.idleBusy ?? 0)
        let taskSegs = stat.top.enumerated().compactMap { i, r -> CoreBarSeg? in
            guard let b = r.busy, b > 0.0001 else { return nil }
            return CoreBarSeg(id: i + 1, color: classifyTask(r).color, value: b)
        }
        let restSeg = CoreBarSeg(id: 90, color: .gray.opacity(0.5), value: stat.restBusy)
        let gapSeg = CoreBarSeg(id: 99, color: Color(red: 0.38, green: 0.40, blue: 0.45), value: stat.gap)
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 8) {
                Text("CPU\(stat.core)").font(.system(size: 14, weight: .bold, design: .monospaced))
                Text("忙碌 \(pct(stat.busy))  ·  空闲 \(pct(stat.idleBusy))  ·  \(stat.totalTasks) 个任务")
                    .font(.callout).foregroundStyle(.secondary)
                Spacer()
                Text("未归属 \(pct(stat.gap))").font(.caption).foregroundStyle(.secondary)
            }
            CoreMiniBar(segments: [idleSeg] + taskSegs + [restSeg, gapSeg])
            VStack(spacing: 2) {
                ForEach(stat.top) { r in
                    HStack(spacing: 6) {
                        RoundedRectangle(cornerRadius: 2).fill(classifyTask(r).color).frame(width: 8, height: 8)
                        Text(r.name).font(.system(size: 12, weight: .semibold, design: .monospaced))
                            .frame(width: 82, alignment: .leading)
                        Text("TID \(r.tid & 0xFFFF)").font(.system(size: 11, design: .monospaced))
                            .foregroundStyle(.secondary).frame(width: 58, alignment: .leading)
                        Text("pri \(r.pri)").font(.system(size: 11, design: .monospaced))
                            .foregroundStyle(.secondary).frame(width: 46, alignment: .leading)
                        Text(taskRoleHint(r)).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                        Spacer(minLength: 4)
                        Text(pct(r.busy)).font(.system(size: 12, weight: .semibold, design: .monospaced))
                            .foregroundStyle(r.idle ? Color.secondary : mint)
                    }
                }
            }
            HStack(spacing: 8) {
                Text("其余 \(stat.restCount) 个任务 合计 \(pct(stat.restBusy))  ·  空闲 \(stat.idle?.name ?? "—") \(pct(stat.idleBusy))  ·  未归属 \(pct(stat.gap))")
                    .font(.caption).foregroundStyle(.secondary)
                Spacer()
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 9).fill(.white.opacity(0.04)))
        .overlay(RoundedRectangle(cornerRadius: 9).stroke(.white.opacity(0.07), lineWidth: 1))
    }
}

struct CoreTaskBreakdownView: View {
    let rows: [TaskRow]
    @State private var page: Int

    init(rows: [TaskRow], initialPage: Int = 0) {
        self.rows = rows
        _page = State(initialValue: max(0, min(2, initialPage)))
    }

    var body: some View {
        let cores = coreTaskBreakdown(rows, topN: 10)
        let multi = rows.filter { $0.core == nil && $0.multi }.compactMap { $0.busy }.reduce(0, +)
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Picker("核", selection: $page) {
                    ForEach(cores) { c in
                        Text("CPU\(c.core) · 忙碌 \(pct(c.busy))").tag(c.core)
                    }
                }.pickerStyle(.segmented).labelsHidden().frame(width: 440)
                Button("上一页") { page = max(0, page - 1) }.disabled(page <= 0)
                Button("下一页") { page = min(2, page + 1) }.disabled(page >= 2)
                Spacer()
                Text("第 \(page + 1) / \(cores.count) 页").font(.caption).foregroundStyle(.secondary)
            }
            if cores.indices.contains(page) {
                CoreTaskCard(stat: cores[page])
            }
            Text(String(format: "当前第 %d / %d 页（用上方 CPU0/CPU1/CPU2 或上一页/下一页切换）。每核 100%% = 该核全部时间：浅灰 = 空闲，彩色 = 该核占用最高的 10 个任务（颜色对应功能分组），灰条 = 其余任务合计，深灰 = 未归属。多核 GPU 任务 busy %.2f%%（不落单核，计入各核未归属）。**core 来自 TCB +0x148 亲和掩码（静态绑核，不是当前运行核）；CPU0=控制/AF 主链；CPU1=ISP/预览0/AI worker/录制多数；CPU2=传感器/ISP/显示/AF·AI worker；GPU 5 个为 multi。** 角色提示依据报告 236-b / 443 / 577；匿名任务未归类。", page + 1, cores.count, multi))
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 2)
    }
}

let freqC0 = Color(red: 0.98, green: 0.66, blue: 0.10)
let freqC1 = Color(red: 0.26, green: 0.54, blue: 0.98)
let freqC2 = Color(red: 0.72, green: 0.58, blue: 1.0)
let freqCL = Color(red: 0.20, green: 0.83, blue: 0.60)
let freqCM = Color(red: 0.15, green: 0.83, blue: 0.93)
let freqInk = Color(red: 0.93, green: 0.95, blue: 0.98)
let freqSub = Color(red: 0.58, green: 0.65, blue: 0.75)

struct FreqStatCard: View {
    let title: String
    let value: String
    let detail: String
    let color: Color

    var body: some View {
        HStack(spacing: 8) {
            RoundedRectangle(cornerRadius: 2).fill(color).frame(width: 4, height: 34)
            VStack(alignment: .leading, spacing: 1) {
                Text(title).font(.system(size: 11.5, weight: .semibold)).foregroundStyle(freqSub)
                Text(value).font(.system(size: 21, weight: .bold, design: .rounded)).monospacedDigit().foregroundStyle(color)
            }
            Spacer(minLength: 2)
            Text(detail).font(.system(size: 10.5)).foregroundStyle(freqSub)
                .multilineTextAlignment(.trailing).lineLimit(2)
        }
        .padding(.horizontal, 10).padding(.vertical, 7)
        .frame(maxWidth: .infinity, minHeight: 56)
        .background(RoundedRectangle(cornerRadius: 9).fill(.white.opacity(0.055)))
        .overlay(RoundedRectangle(cornerRadius: 9).stroke(.white.opacity(0.07), lineWidth: 1))
    }
}

let freqSMU = Color(red: 1.0, green: 0.56, blue: 0.28)
let freqSTK = Color(red: 0.66, green: 0.86, blue: 0.38)
let accelGPU = Color(red: 0.72, green: 0.58, blue: 1.0)
let accelNPU = Color(red: 1.0, green: 0.56, blue: 0.28)
let accelAF = Color(red: 0.96, green: 0.48, blue: 0.72)
let accelISP = Color(red: 0.20, green: 0.83, blue: 0.60)
let accelPB3 = Color(red: 0.26, green: 0.54, blue: 0.98)
let accelPB1 = Color(red: 0.98, green: 0.66, blue: 0.10)
let accelPB5 = Color(red: 0.15, green: 0.83, blue: 0.93)
let accelSensor = Color(red: 0.66, green: 0.86, blue: 0.38)
let accelAudio = Color(red: 0.62, green: 0.80, blue: 0.96)

struct AccelSpec: Identifiable {
    let id: String
    let title: String
    let hint: String
    let color: Color
    let keyPath: KeyPath<AccelTaskTick, Double>
}

let accelSpecs: [AccelSpec] = [
    AccelSpec(id: "gpu", title: "GPU / 2D", hint: "GPUS*+GPUU*（5 任务）", color: accelGPU, keyPath: \.gpu),
    AccelSpec(id: "npu", title: "NPU / AI worker", hint: "IAOPTSK+SCOJTSK（2 任务，CPU 代理）", color: accelNPU, keyPath: \.npu),
    AccelSpec(id: "af", title: "AF 专用任务", hint: "IAFPTSK+ISPFAM/AS（5 任务，非 NPU）", color: accelAF, keyPath: \.af),
    AccelSpec(id: "isp", title: "ISP 图像管线", hint: "ISP 任务组（76 任务）", color: accelISP, keyPath: \.isp),
    AccelSpec(id: "pb3", title: "postboot3 模块", hint: "74 任务（VCL/回放/摄像头，待细分）", color: accelPB3, keyPath: \.pb3),
    AccelSpec(id: "pb1", title: "postboot1 模块", hint: "7 任务（图形/显示，待细分）", color: accelPB1, keyPath: \.pb1),
    AccelSpec(id: "pb5", title: "postboot5 模块", hint: "11 任务（待证）", color: accelPB5, keyPath: \.pb5),
    AccelSpec(id: "sensor", title: "传感器 / 读出", hint: "SEN_*+SRO*（12 任务）", color: accelSensor, keyPath: \.sensor),
    AccelSpec(id: "audio", title: "音频", hint: "AUD_*（2 任务）", color: accelAudio, keyPath: \.audio),
]

func hex32(_ v: UInt32?) -> String { v.map { String(format: "0x%08X", $0) } ?? "—" }
func hwState(_ active: Bool?) -> String {
    guard let active else { return "—" }
    return active ? "活跃" : "空闲"
}

struct FreqChartView: View {
    let samples: [FreqSample]
    let title: String
    let subtitle: String

    var body: some View {
        let c0 = samples.compactMap { $0.cpu0 }
        let c1 = samples.compactMap { $0.cpu1 }
        let c2 = samples.compactMap { $0.cpu2 }
        let lx = samples.compactMap { $0.linux }
        let mm = samples.map { $0.memPct }
        let smu = samples.compactMap { $0.smuUsedMiB }
        let stk = samples.compactMap { $0.stackUsedKiB }.map { $0 / 1024.0 }
        let slots = samples.compactMap { $0.smuActive }
        let ledger = smu.map { $0 + 307.01 }
        let acc = samples.compactMap { $0.accel }
        let gpuVals = acc.map(\.gpu)
        let npuVals = acc.map(\.npu)
        let afVals = acc.map(\.af)
        let ispVals = acc.map(\.isp)
        let pb3Vals = acc.map(\.pb3)
        let pb1Vals = acc.map(\.pb1)
        let avgMem = mm.isEmpty ? 0 : mm.reduce(0, +) / Double(mm.count)
        let peakMem = mm.max() ?? 0
        let iv = samples.map { $0.intervalMs }.filter { $0 > 0 }.sorted()
        let medMs = iv.isEmpty ? 0 : iv[iv.count / 2]
        ZStack(alignment: .topLeading) {
            Color(red: 0.055, green: 0.075, blue: 0.105)
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(title).font(.system(size: 23, weight: .bold)).foregroundStyle(freqInk)
                        Text(subtitle).font(.system(size: 11.5)).foregroundStyle(freqSub).lineLimit(1)
                    }
                    Spacer()
                    Text("CamTop · 高频采样").font(.system(size: 11, weight: .semibold)).foregroundStyle(freqSub).padding(.top, 5)
                }
                HStack(spacing: 8) {
                    FreqStatCard(title: "CPU0 · RTOS", value: pct(avgOf(c0)), detail: "峰值 \(pct(peakOf(c0)))", color: freqC0)
                    FreqStatCard(title: "CPU1 · RTOS", value: pct(avgOf(c1)), detail: "峰值 \(pct(peakOf(c1)))", color: freqC1)
                    FreqStatCard(title: "CPU2 · RTOS", value: pct(avgOf(c2)), detail: "峰值 \(pct(peakOf(c2)))", color: freqC2)
                    FreqStatCard(title: "Linux CPU3", value: pct(avgOf(lx)), detail: "峰值 \(pct(peakOf(lx)))", color: freqCL)
                    FreqStatCard(title: "Linux RAM", value: String(format: "%.1f%%", avgMem), detail: String(format: "峰值 %.1f%%", peakMem), color: freqCM)
                }
                HStack(spacing: 8) {
                    FreqStatCard(title: "SMU 已用", value: smu.isEmpty ? "—" : String(format: "%.0f MiB", avgOf(smu) ?? 0),
                                 detail: String(format: "峰值 %.0f MiB · 池 7471 MiB", smu.max() ?? 0), color: freqSMU)
                    FreqStatCard(title: "SMU 槽", value: slots.isEmpty ? "—" : String(format: "%.0f / 1000", avgOf(slots.map { Double($0) }) ?? 0),
                                 detail: "峰值 \(slots.max() ?? 0) · 非安全/安全", color: freqSMU)
                    FreqStatCard(title: "RTOS 账本", value: ledger.isEmpty ? "—" : String(format: "%.0f MiB", avgOf(ledger) ?? 0),
                                 detail: "静态124.7+固定182.3+SMU", color: freqC2)
                    FreqStatCard(title: "RTOS 任务栈", value: stk.isEmpty ? "—" : String(format: "%.2f MiB", avgOf(stk) ?? 0),
                                 detail: "保留 17.65 MiB", color: freqSTK)
                }
                HStack(spacing: 8) {
                    FreqStatCard(title: "GPU 任务", value: pct(avgOf(gpuVals)), detail: "峰值 \(pct(peakOf(gpuVals)))", color: accelGPU)
                    FreqStatCard(title: "NPU / AI worker", value: pct(avgOf(npuVals)), detail: "峰值 \(pct(peakOf(npuVals)))", color: accelNPU)
                    FreqStatCard(title: "AF 专用任务", value: pct(avgOf(afVals)), detail: "峰值 \(pct(peakOf(afVals)))", color: accelAF)
                    FreqStatCard(title: "ISP 管线", value: pct(avgOf(ispVals)), detail: "峰值 \(pct(peakOf(ispVals)))", color: accelISP)
                    FreqStatCard(title: "postboot3", value: pct(avgOf(pb3Vals)), detail: "峰值 \(pct(peakOf(pb3Vals)))", color: accelPB3)
                    FreqStatCard(title: "postboot1", value: pct(avgOf(pb1Vals)), detail: "峰值 \(pct(peakOf(pb1Vals)))", color: accelPB1)
                }
                HStack(spacing: 8) {
                    PeakTopCard(core: 0, samples: samples, color: freqC0)
                    PeakTopCard(core: 1, samples: samples, color: freqC1)
                    PeakTopCard(core: 2, samples: samples, color: freqC2)
                }
                Canvas { context, size in
                    drawCanvas(&context, size: size)
                }.frame(height: 770)
                Text(footnote(medMs: medMs)).font(.system(size: 10.5)).foregroundStyle(freqSub)
            }
            .padding(24)
        }
        .frame(width: 1200, height: 1250)
    }

    private func footnote(medMs: Double) -> String {
        String(format: "采样中位间隔 %.0f ms（≈%.1f Hz）· CPU 占用率按约 1 秒滑动窗口；Linux RAM / SMU / RTOS 任务栈为每采样点同步值 · SMU 池 7471 MiB；RTOS 账本 = 静态 124.7 + 固定 182.3 + SMU；任务栈 = 508 任务 top−SP 合计；GPU/NPU/AF/ISP/postboot3/postboot1 为 RTOS 任务 busy 代理（1 核=100%%，非硬件引擎利用率；DSP 无独立 TCB；NPU/AI=IAOPTSK+SCOJTSK，AF 专用单列）；Top3 业务说明来自任务名子系统表/443 交付包入口归属（TSK1042/1043/PBLM 等），标（待证）为推断；空白 = 该点无有效读数", medMs, medMs > 0 ? 1000 / medMs : 0)
    }

    private func drawCanvas(_ context: inout GraphicsContext, size: CGSize) {
        let W = size.width
        let n = samples.count
        guard n > 0 else { return }
        let maxE = max(0.001, samples.last?.elapsed ?? 0.001)
        let plotL: CGFloat = 46, plotR = W - 8
        let plotW = plotR - plotL
        let cpuTop: CGFloat = 30, cpuBottom: CGFloat = 232
        let ramTop: CGFloat = 278, ramBottom: CGFloat = 346
        let smuTop: CGFloat = 392, smuBottom: CGFloat = 486
        let stkTop: CGFloat = 532, stkBottom: CGFloat = 606
        let accTop: CGFloat = 652, accBottom: CGFloat = 742
        let timeY: CGFloat = 754

        func label(_ s: String, _ x: CGFloat, _ y: CGFloat, _ sz: CGFloat, _ weight: Font.Weight = .regular,
                   _ color: Color = freqSub, _ anchor: UnitPoint = .topLeading) {
            let t = Text(s).font(.system(size: sz, weight: weight)).foregroundStyle(color)
            context.draw(context.resolve(t), at: CGPoint(x: x, y: y), anchor: anchor)
        }
        func xFor(_ e: Double) -> CGFloat { plotL + CGFloat(min(max(e, 0), maxE) / maxE) * plotW }
        func cpuY(_ v: Double) -> CGFloat { cpuBottom - CGFloat(min(max(v, 0), 100) / 100) * (cpuBottom - cpuTop) }

        label("CPU 核心占用率（%）", 0, 2, 12.5, .semibold, freqInk)
        label("RTOS CPU0/1/2 + Linux CPU3", W, 4, 10.5, .regular, freqSub, .topTrailing)
        label("Linux RAM 占用率（%）", 0, 250, 12.5, .semibold, freqInk)
        if let last = samples.last {
            label(String(format: "%.1f / %.1f MB", Double(last.memUsedKB) / 1024, Double(last.memTotalKB) / 1024), W, 252, 10.5, .regular, freqSub, .topTrailing)
        }
        label("SMU 已用（MiB）/ 池 7471 MiB", 0, 364, 12.5, .semibold, freqInk)
        label("共 \(samples.last?.smuActive ?? 0) 槽 · 每采样点同步", W, 366, 10.5, .regular, freqSub, .topTrailing)
        label("RTOS 任务栈已用（MiB）/ 保留 17.65 MiB", 0, 504, 12.5, .semibold, freqInk)
        label("508 任务 top−SP 合计", W, 506, 10.5, .regular, freqSub, .topTrailing)
        label("加速器 / 专用模块任务代理（%）", 0, 624, 12.5, .semibold, freqInk)
        label("GPU / NPU / AF / ISP / postboot3 / postboot1 · 1 核=100% · 非硬件引擎利用率", W, 626, 10.5, .regular, freqSub, .topTrailing)

        // vertical time grid over all four panels
        let tickCount = 6
        for k in 0..<tickCount {
            let idx = Int((Double(k) * Double(n - 1) / Double(tickCount - 1)).rounded())
            let x = xFor(samples[idx].elapsed)
            for (top, bottom) in [(cpuTop, cpuBottom), (ramTop, ramBottom), (smuTop, smuBottom), (stkTop, stkBottom), (accTop, accBottom)] {
                var p = Path(); p.move(to: CGPoint(x: x, y: top)); p.addLine(to: CGPoint(x: x, y: bottom))
                context.stroke(p, with: .color(.white.opacity(0.055)), lineWidth: 1)
            }
            label(clockString(samples[idx].time), x, timeY, 10, .regular, freqSub, .top)
        }

        // ---- CPU ----
        for p in [0, 25, 50, 75, 100] {
            let y = cpuBottom - CGFloat(Double(p) / 100) * (cpuBottom - cpuTop)
            var path = Path(); path.move(to: CGPoint(x: plotL, y: y)); path.addLine(to: CGPoint(x: plotR, y: y))
            context.stroke(path, with: .color(.white.opacity(p == 0 || p == 100 ? 0.14 : 0.08)), lineWidth: 1)
            label("\(p)%", plotL - 7, y, 10, .regular, freqSub, .trailing)
        }
        let series: [([Double?], Color)] = [
            (samples.map { $0.cpu0 }, freqC0), (samples.map { $0.cpu1 }, freqC1),
            (samples.map { $0.cpu2 }, freqC2), (samples.map { $0.linux }, freqCL),
        ]
        for (vals, color) in series {
            var path = Path(); var started = false
            for (i, v) in vals.enumerated() {
                guard let v else { started = false; continue }
                let pt = CGPoint(x: xFor(samples[i].elapsed), y: cpuY(v))
                if started { path.addLine(to: pt) } else { path.move(to: pt); started = true }
            }
            context.stroke(path, with: .color(color), style: StrokeStyle(lineWidth: 2.2, lineCap: .round, lineJoin: .round))
        }

        // ---- Linux RAM ----
        let mm = samples.map { $0.memPct }
        let mn = mm.min() ?? 0, mx = mm.max() ?? 100
        let pad = max(0.6, (mx - mn) * 0.3)
        let lo = max(0, floor((mn - pad) / 2) * 2)
        let hi = min(100, ceil((mx + pad) / 2) * 2)
        let rLo = hi > lo ? lo : max(0, mn - 1)
        let rHi = hi > lo ? hi : min(100, mx + 1)
        func ramY(_ v: Double) -> CGFloat { ramBottom - CGFloat((min(max(v, rLo), rHi) - rLo) / max(0.001, rHi - rLo)) * (ramBottom - ramTop) }
        for f in [0.0, 0.5, 1.0] {
            let v = rLo + (rHi - rLo) * f
            let y = ramY(v)
            var path = Path(); path.move(to: CGPoint(x: plotL, y: y)); path.addLine(to: CGPoint(x: plotR, y: y))
            context.stroke(path, with: .color(.white.opacity(f == 0 ? 0.14 : 0.08)), lineWidth: 1)
            label(String(format: "%.1f%%", v), plotL - 7, y, 10, .regular, freqSub, .trailing)
        }
        fillSeries(&context, samples.map { Optional($0.memPct) }, xFor: xFor, yFor: ramY, top: ramTop, bottom: ramBottom, color: freqCM)

        // ---- SMU used (0..8000 MiB, pool 7471) ----
        func smuY(_ v: Double) -> CGFloat { smuBottom - CGFloat(min(max(v, 0), 8000) / 8000) * (smuBottom - smuTop) }
        for p in [0, 2000, 4000, 6000, 8000] {
            let y = smuY(Double(p))
            var path = Path(); path.move(to: CGPoint(x: plotL, y: y)); path.addLine(to: CGPoint(x: plotR, y: y))
            context.stroke(path, with: .color(.white.opacity(p == 0 ? 0.14 : 0.08)), lineWidth: 1)
            label("\(p)", plotL - 7, y, 10, .regular, freqSub, .trailing)
        }
        let poolY = smuY(7471)
        var poolLine = Path(); poolLine.move(to: CGPoint(x: plotL, y: poolY)); poolLine.addLine(to: CGPoint(x: plotR, y: poolY))
        context.stroke(poolLine, with: .color(freqSMU.opacity(0.55)), style: StrokeStyle(lineWidth: 1, dash: [4, 4]))
        label("池 7471", plotR - 2, poolY - 12, 9.5, .regular, freqSMU, .topTrailing)
        fillSeries(&context, samples.map { $0.smuUsedMiB }, xFor: xFor, yFor: smuY, top: smuTop, bottom: smuBottom, color: freqSMU)

        // ---- RTOS stack used (0..20 MiB, reserved 17.65) ----
        func stkY(_ v: Double) -> CGFloat { stkBottom - CGFloat(min(max(v, 0), 20) / 20) * (stkBottom - stkTop) }
        for p in [0, 10, 20] {
            let y = stkY(Double(p))
            var path = Path(); path.move(to: CGPoint(x: plotL, y: y)); path.addLine(to: CGPoint(x: plotR, y: y))
            context.stroke(path, with: .color(.white.opacity(p == 0 ? 0.14 : 0.08)), lineWidth: 1)
            label("\(p)", plotL - 7, y, 10, .regular, freqSub, .trailing)
        }
        let resY = stkY(17.65)
        var resLine = Path(); resLine.move(to: CGPoint(x: plotL, y: resY)); resLine.addLine(to: CGPoint(x: plotR, y: resY))
        context.stroke(resLine, with: .color(freqSTK.opacity(0.55)), style: StrokeStyle(lineWidth: 1, dash: [4, 4]))
        label("保留 17.65", plotR - 2, resY - 12, 9.5, .regular, freqSTK, .topTrailing)
        fillSeries(&context, samples.map { $0.stackUsedKiB.map { $0 / 1024 } }, xFor: xFor, yFor: stkY, top: stkTop, bottom: stkBottom, color: freqSTK)

        // ---- GPU / NPU / AF / ISP / postboot3 / postboot1 task proxies (auto scale) ----
        let accSeries: [(KeyPath<AccelTaskTick, Double>, Color)] = [
            (\.gpu, accelGPU), (\.npu, accelNPU), (\.af, accelAF), (\.isp, accelISP),
            (\.pb3, accelPB3), (\.pb1, accelPB1),
        ]
        let accValues = samples.compactMap { $0.accel }.flatMap { a in accSeries.map { a[keyPath: $0.0] } }
        let accMax = accValues.max() ?? 0
        let accHi = max(5.0, ceil(accMax / 5.0) * 5.0)
        func accY(_ v: Double) -> CGFloat { accBottom - CGFloat(min(max(v, 0), accHi) / accHi) * (accBottom - accTop) }
        for f in [0.0, 0.5, 1.0] {
            let v = accHi * f
            let y = accY(v)
            var path = Path(); path.move(to: CGPoint(x: plotL, y: y)); path.addLine(to: CGPoint(x: plotR, y: y))
            context.stroke(path, with: .color(.white.opacity(f == 0 ? 0.14 : 0.08)), lineWidth: 1)
            label(String(format: "%.0f%%", v), plotL - 7, y, 10, .regular, freqSub, .trailing)
        }
        for (kp, color) in accSeries {
            var path = Path(); var started = false
            for s in samples {
                guard let a = s.accel else { started = false; continue }
                let pt = CGPoint(x: xFor(s.elapsed), y: accY(a[keyPath: kp]))
                if started { path.addLine(to: pt) } else { path.move(to: pt); started = true }
            }
            context.stroke(path, with: .color(color), style: StrokeStyle(lineWidth: 2.0, lineCap: .round, lineJoin: .round))
        }
    }

    private func fillSeries(_ context: inout GraphicsContext, _ vals: [Double?], xFor: (Double) -> CGFloat,
                            yFor: (Double) -> CGFloat, top: CGFloat, bottom: CGFloat, color: Color) {
        var pts: [CGPoint] = []
        for (i, v) in vals.enumerated() {
            if let v { pts.append(CGPoint(x: xFor(samples[i].elapsed), y: yFor(v))) }
        }
        guard pts.count > 1 else { return }
        var line = Path(); line.move(to: pts[0])
        for p in pts.dropFirst() { line.addLine(to: p) }
        var area = line
        area.addLine(to: CGPoint(x: pts.last!.x, y: bottom))
        area.addLine(to: CGPoint(x: pts.first!.x, y: bottom))
        area.closeSubpath()
        context.fill(area, with: .color(color.opacity(0.11)))
        context.stroke(line, with: .color(color), style: StrokeStyle(lineWidth: 2.2, lineCap: .round, lineJoin: .round))
    }
}

struct PeakTopCard: View {
    let core: Int
    let samples: [FreqSample]
    let color: Color

    var body: some View {
        let pairs = samples.enumerated().compactMap { (i, s) -> (Int, Double)? in
            guard i < samples.count, let v = s.cpu[core] else { return nil }
            return (i, v)
        }
        let peak = pairs.max { $0.1 < $1.1 }
        let tops: [TopTask] = peak.flatMap { p in
            let t = samples[p.0].tops
            return t.indices.contains(core) ? t[core] : []
        } ?? []
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 5) {
                Text("CPU\(core) 峰值 Top3").font(.system(size: 11.5, weight: .semibold)).foregroundStyle(color)
                Spacer()
                if let p = peak {
                    Text(String(format: "%.1f%% · %.1f s", p.1, samples[p.0].elapsed))
                        .font(.system(size: 10)).foregroundStyle(freqSub).monospacedDigit()
                }
            }
            if tops.isEmpty {
                Text("— 无任务明细").font(.system(size: 10.5)).foregroundStyle(freqSub)
            } else {
                ForEach(Array(tops.prefix(3).enumerated()), id: \.offset) { idx, t in
                    HStack(spacing: 6) {
                        Text("\(idx + 1)").font(.system(size: 10, weight: .bold)).foregroundStyle(color).frame(width: 10, alignment: .leading)
                        VStack(alignment: .leading, spacing: 0) {
                            Text(t.name).font(.system(size: 10.5, weight: .semibold, design: .monospaced)).foregroundStyle(freqInk)
                            Text(taskBusinessHint(name: t.name)).font(.system(size: 9.2)).foregroundStyle(freqSub).lineLimit(1).minimumScaleFactor(0.7)
                        }
                        Spacer(minLength: 4)
                        Text(String(format: "%.1f%%", t.busy)).font(.system(size: 11.5, weight: .semibold, design: .monospaced)).foregroundStyle(freqInk)
                    }
                }
            }
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .frame(height: 112, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 8).fill(.white.opacity(0.045)))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(color.opacity(0.3), lineWidth: 1))
    }
}

struct AccelTile: View {
    let spec: AccelSpec
    let value: Double?
    let peak: Double?
    let count: Int?

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 5) {
                Circle().fill(spec.color).frame(width: 6, height: 6)
                Text(spec.title).font(.system(size: 11.5, weight: .semibold)).foregroundStyle(.primary.opacity(0.92)).lineLimit(1)
                Spacer(minLength: 2)
                if let count { Text("\(count) 任务").font(.system(size: 9.5)).foregroundStyle(.secondary) }
            }
            Text(value.map { String(format: "%.2f%%", $0) } ?? "—")
                .font(.system(size: 18, weight: .bold, design: .monospaced)).foregroundStyle(spec.color)
            Text(spec.hint).font(.system(size: 9.5)).foregroundStyle(.secondary).lineLimit(1)
            if let peak { Text(String(format: "峰值 %.2f%%", peak)).font(.system(size: 9.5)).foregroundStyle(.secondary).monospacedDigit() }
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(.white.opacity(0.04)))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(spec.color.opacity(0.22), lineWidth: 1))
    }
}

struct AccelHardwareView: View {
    @ObservedObject var monitor: Monitor

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 8) {
                Label("硬件状态与占空比 · 只读 MMIO（500 Hz）", systemImage: "bolt.horizontal.circle").font(.callout.weight(.semibold))
                Button(monitor.accelHWLoading ? "采样中(3s)…" : "只读测 GPU / NPU / DSP 占空比") { monitor.refreshAccelHW() }
                    .buttonStyle(.bordered).controlSize(.small)
                    .disabled(monitor.accelHWLoading || monitor.freqSampling || monitor.scanning)
                if let t = monitor.accelHWUpdatedAt { Text("更新 \(clockString(t))").font(.caption2).foregroundStyle(.secondary) }
                Spacer()
                if monitor.accelHWLoading { ProgressView().controlSize(.small) }
            }
            Text("独立只读 500 Hz 轮询（3 s）：GPU2D HI_IDLE_STATE(0x16E00004) 反映真实渲染引擎忙碌占空比；CNN_CTRL1.CACTIVE(0x1D0000C4) 与 XM6 PSUMON0(0x1D000054) 仅反映电源/时钟唤醒使能态（低负载可恒 100%，非算力利用率）。")
                .font(.caption2).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if let hw = monitor.accelHW {
                if let n = hw.samples, let ms = hw.windowMs {
                    let g = hw.gpuBusyPct.map { String(format: "%.1f%%", $0) } ?? "—"
                    let npu = hw.npuBusyPct.map { String(format: "%.0f%%", $0) } ?? "—"
                    let dsp = hw.dspBusyPct.map { String(format: "%.0f%%", $0) } ?? "—"
                    let d0 = hw.dsp0BusyPct.map { String(format: "%.0f%%", $0) } ?? "—"
                    let d1 = hw.dsp1BusyPct.map { String(format: "%.0f%%", $0) } ?? "—"
                    Text("500 Hz 轮询（\(n) 样本 / \(String(format: "%.1f", ms / 1000)) s）：GPU2D 真实引擎忙 \(g) · NPU 唤醒态 \(npu) · DSP 唤醒态 \(dsp)（core0 \(d0) / core1 \(d1)，非算力占比）")
                        .font(.callout.weight(.semibold).monospacedDigit()).foregroundStyle(mint)
                }
                if hw.gpuOK {
                    Text("GPU2D（GC355 级）：\(hwState(hw.gpuActive))" + (hw.gpuActive == true ? " · 非 idle：\(hw.gpuBusyEngines.joined(separator: ","))" : " · 12 引擎全 idle") + " · model \(hex32(hw.gpuModel)) · idle \(hex32(hw.gpuIdle))")
                        .font(.caption.monospacedDigit()).foregroundStyle(.primary.opacity(0.88))
                } else {
                    Text("GPU2D：不可读").font(.caption).foregroundStyle(.secondary)
                }
                if hw.npuOK {
                    Text("NPU / CNN（VeriSilicon VIP）：\(hwState(hw.npuActive)) · CACTIVE=\(hw.npuActive == true ? 1 : 0) · CSYSACK=\(hw.cnnSysAck == true ? 1 : 0) · CNN_CTRL1 \(hex32(hw.cnnCtrl1))")
                        .font(.caption.monospacedDigit()).foregroundStyle(.primary.opacity(0.88))
                    Text("DSP / XM6（CEVA）：\(hwState(hw.dspActive)) · core0 \(hw.dspC0Idle == true ? "空闲" : "活跃") / core1 \(hw.dspC1Idle == true ? "空闲" : "活跃") · PSUMON0 \(hex32(hw.psumon))")
                        .font(.caption.monospacedDigit()).foregroundStyle(.primary.opacity(0.88))
                    Text("来源 \(hw.dspDevice)（GPU \(hw.gpuDevice)）· CORIDLE=1 空闲，CACTIVE=1 活跃" + (hw.samples != nil ? " · 高频轮询占空比" : " · 单次快照，不是利用率"))
                        .font(.caption2).foregroundStyle(.secondary)
                } else {
                    Text("NPU / DSP：不可读").font(.caption).foregroundStyle(.secondary)
                }
            } else if let e = monitor.accelHWError {
                Text("硬件探测失败：\(e)").font(.caption).foregroundStyle(amber).fixedSize(horizontal: false, vertical: true)
            } else {
                Text("尚未探测。相机在线时可点按钮读取硬件状态；若 /dev/mem 与 /dev/exmem 均不允许映射，会显示失败而不影响采样与任务监测。")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(9)
        .background(RoundedRectangle(cornerRadius: 8).fill(.white.opacity(0.035)))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(.white.opacity(0.07), lineWidth: 1))
    }
}

func accelPeaks(_ samples: [FreqSample]) -> [String: Double] {
    var p: [String: Double] = [:]
    for s in samples {
        guard let a = s.accel else { continue }
        for spec in accelSpecs {
            p[spec.id] = max(p[spec.id] ?? 0, a[keyPath: spec.keyPath])
        }
    }
    return p
}

struct AcceleratorPanel: View {
    @ObservedObject var monitor: Monitor
    var rows: [TaskRow]? = nil
    var showHardware: Bool = true

    var body: some View {
        let samples = monitor.freqSamples
        let last = samples.last { $0.accel != nil }
        let scanRows = rows ?? monitor.scan?.rows
        let scanStats = scanRows.map { accelBreakdown($0) } ?? []
        let scanMap = Dictionary(uniqueKeysWithValues: scanStats.map { ($0.id, $0) })
        let useScan = rows != nil || last == nil
        let peaks = accelPeaks(samples)
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 8) {
                Label("加速器 / 专用模块", systemImage: "cpu").font(.headline)
                Text("任务代理：RTOS 任务 busy 合计（1 核 = 100%），不是硬件引擎利用率").font(.caption).foregroundStyle(.secondary)
                Spacer()
                if let last { Text("最新 \(clockString(last.time))").font(.caption2).foregroundStyle(.secondary) }
            }
            let cols = Array(repeating: GridItem(.flexible(minimum: 120), spacing: 8), count: 3)
            LazyVGrid(columns: cols, spacing: 8) {
                ForEach(accelSpecs) { spec in
                    let v: Double? = useScan ? scanMap[spec.id]?.busy : last?.accel.map { $0[keyPath: spec.keyPath] }
                    let pk: Double? = useScan ? nil : peaks[spec.id]
                    AccelTile(spec: spec, value: v, peak: pk, count: scanMap[spec.id]?.count)
                }
            }
            Text(sourceNote(useScan: useScan, scanRows: scanRows, last: last, sampleCount: samples.filter { $0.accel != nil }.count))
                .font(.caption2).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if showHardware { AccelHardwareView(monitor: monitor) }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 10).fill(.white.opacity(0.045)))
        .overlay(RoundedRectangle(cornerRadius: 10).stroke(.white.opacity(0.08), lineWidth: 1))
    }

    private func sourceNote(useScan: Bool, scanRows: [TaskRow]?, last: FreqSample?, sampleCount: Int) -> String {
        if useScan, let r = scanRows {
            return "来源：任务扫描（\(r.count) 个有效任务槽）· 以上为 RTOS 任务 busy 合计，不是硬件引擎利用率。GPU=GPUS*/GPUU*（5 任务）；NPU/AI worker=IAOPTSK+SCOJTSK（2）；AF 专用=IAFPTSK+ISPFAM/AS（5，非 NPU）；ISP=ISP 任务组（76）；postboot3=74 任务（VCL/回放/摄像头混合，待细分）；postboot1=7 任务（图形/显示，待细分）；postboot5=11；DSP 无独立 TCB。"
        }
        if !useScan, let last {
            return "来源：高频采样（\(sampleCount) 个带 ACC 的样本，最新 \(clockString(last.time))）；每采样点由 readmem mem 的同一 TCB 差值给出。GPU/NPU/AF/ISP/postboot 均为任务 busy 代理，不是硬件引擎利用率；NPU/AI=IAOPTSK+SCOJTSK，AF 专用单列；DSP 无独立 TCB。"
        }
        return "先运行「单次深度扫描」或「开始采样」；GPU/NPU/AF/ISP/postboot3 等显示为任务级 CPU 代理，DSP 需硬件探测（无独立 TCB）。"
    }
}

struct SamplerView: View {
    @ObservedObject var monitor: Monitor
    @State private var freqIndex = 0
    @State private var durationIndex = 1
    @State private var chartImage: NSImage?
    @State private var chartMessage = ""

    private let freqs = [5, 2, 1]
    private let durations = [10, 30, 60, 0]

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            controls
            statusArea
            AcceleratorPanel(monitor: monitor)
            memoryPanel
            if let img = chartImage {
                chartArea(img)
            } else {
                placeholder
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onAppear {
            if !monitor.freqSampling, chartImage == nil, !monitor.freqSamples.isEmpty { finishChart() }
        }
        .onChange(of: monitor.freqSampling) { _, sampling in
            if sampling { chartImage = nil; chartMessage = "" }
            else { finishChart() }
        }
    }

    private var controls: some View {
        HStack(spacing: 10) {
            Picker("频率", selection: $freqIndex) {
                Text("5 Hz（200 ms）").tag(0); Text("2 Hz（500 ms）").tag(1); Text("1 Hz").tag(2)
            }.pickerStyle(.segmented).labelsHidden().frame(width: 280).disabled(monitor.freqSampling)
            Picker("时长", selection: $durationIndex) {
                Text("10 s").tag(0); Text("30 s").tag(1); Text("60 s").tag(2); Text("连续").tag(3)
            }.pickerStyle(.segmented).labelsHidden().frame(width: 220).disabled(monitor.freqSampling)
            if monitor.freqSampling {
                Button("■ 停止并生成图表") { monitor.stopHighFreq() }.buttonStyle(.borderedProminent).tint(.orange)
            } else {
                Button("● 开始采样（后台）") { start() }.buttonStyle(.borderedProminent).tint(.teal)
            }
            Spacer()
        }
    }

    private var latest: FreqSample? {
        monitor.freqSamples.last { $0.cpu0 != nil || $0.linux != nil } ?? monitor.freqSamples.last
    }

    private var statusArea: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Circle().fill(monitor.freqSampling ? Color.orange : (monitor.failed ? Color.orange : Color.gray)).frame(width: 8)
                Text(monitor.status).font(.callout).foregroundStyle(monitor.failed ? amber : .secondary)
                    .lineLimit(1).truncationMode(.middle)
                Spacer()
            }
            if let last = latest {
                HStack(spacing: 12) {
                    Text("最新").font(.caption).foregroundStyle(.secondary)
                    Text("CPU0 \(pct(last.cpu0))").foregroundStyle(freqC0)
                    Text("CPU1 \(pct(last.cpu1))").foregroundStyle(freqC1)
                    Text("CPU2 \(pct(last.cpu2))").foregroundStyle(freqC2)
                    Text("Linux \(pct(last.linux))").foregroundStyle(freqCL)
                    Text(String(format: "RAM %.1f%%", last.memPct)).foregroundStyle(freqCM)
                }.font(.system(size: 12, weight: .semibold, design: .monospaced))
            }
            if monitor.freqSampling, monitor.freqDurationSec > 0 {
                ProgressView(value: min(1, (monitor.freqSamples.last?.elapsed ?? 0) / Double(monitor.freqDurationSec))).tint(.teal)
            }
            Text("后台采样：开始后可切页面或操作相机，不影响采样；到时自动停止并生成图表。")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private var placeholder: some View {
        VStack(spacing: 10) {
            Image(systemName: "chart.xyaxis.line").font(.system(size: 34)).foregroundStyle(.secondary)
            Text(monitor.freqSampling
                 ? "后台采样中…结束后自动生成图表"
                 : "点击「开始采样（后台）」：每 200 ms 同步采四核占用率 + RAM + SMU/RTOS 内存 + 加速器任务代理（GPU/NPU/AF/ISP/postboot3/…）；默认 30 秒后自动生成一张图表。")
                .font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center)
        }.frame(maxWidth: .infinity, minHeight: 240)
    }

    private var memoryPanel: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                Label("SMU / RTOS 内存", systemImage: "memorychip").font(.headline)
                Button(monitor.memLoading ? "读取中…" : "刷新 SMU/RTOS 内存") { monitor.refreshMemory() }
                    .buttonStyle(.bordered).disabled(monitor.memLoading)
                if let t = monitor.memUpdatedAt {
                    Text("更新 \(clockString(t))").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                if monitor.memLoading { ProgressView().controlSize(.small) }
            }
            if let e = monitor.memError {
                Text("读取失败：\(e)").font(.caption).foregroundStyle(amber)
            }
            if let smu = monitor.smu {
                smuRows(smu)
            } else if !monitor.memLoading {
                Text("点「刷新 SMU/RTOS 内存」：只读读取 SMU 账本（SMU_FLAG + SMU_USED 表）与 RTOS 任务池，约 2–3 秒；不会停止/修改相机。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 10).fill(.white.opacity(0.045)))
        .overlay(RoundedRectangle(cornerRadius: 10).stroke(.white.opacity(0.08), lineWidth: 1))
    }

    @ViewBuilder private func smuRows(_ smu: SMUSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Text(String(format: "SMU 已用 %.1f MiB / 7471 MiB（%.1f%%）", smu.usedMiB, smu.usedPct))
                    .font(.callout.weight(.semibold)).monospacedDigit()
                Spacer()
                Text(String(format: "%d / 1000 槽 · 非安全 %.1f MiB · 安全 %.1f MiB", smu.active, Double(smu.nsBytes) / 1048576, Double(smu.secBytes) / 1048576))
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
            }
            ProgressView(value: min(100, smu.usedPct), total: 100).tint(.orange)
            Text("主要分配：" + smu.attrStats.prefix(5).map { "\($0.name) \(String(format: "%.1f", $0.mib)) MiB×\($0.count)" }.joined(separator: " · "))
                .font(.caption).foregroundStyle(.secondary).lineLimit(2)
            let staticMiB = 124.74, fixedMiB = 182.27
            let rtosTotal = staticMiB + fixedMiB + smu.usedMiB
            Text(String(format: "RTOS 账本：静态 %.1f + 固定缓冲 %.1f + SMU 动态 %.1f ≈ %.1f MiB（%.2f GiB）", staticMiB, fixedMiB, smu.usedMiB, rtosTotal, rtosTotal / 1024))
                .font(.callout).monospacedDigit()
            if let st = monitor.memStack {
                let top = st.top.prefix(4).map { "\($0.name) \(String(format: "%.1f", Double($0.used) / 1024)) KiB" }.joined(separator: "、")
                Text(String(format: "RTOS 任务栈当前 %.3f / %.2f MiB（%.2f%%）· 最高：%@", Double(st.used) / 1048576, Double(st.reserved) / 1048576, st.pct, top))
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit().lineLimit(2)
            }
            if let pct = monitor.memLinuxPct, let avail = monitor.memLinuxAvailKB, let total = monitor.memLinuxTotalKB {
                Text(String(format: "Linux RAM：%.1f%% 已用 · 可用 %.0f / %.0f MiB（Linux 侧 160 MiB 内存区，与 RTOS/SMU 分开）", pct, Double(avail) / 1024, Double(total) / 1024))
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
            }
            Text("口径：SMU = RTOS 的 smuc buffer 账本（只读 SMU_FLAG[1000] + SMU_USED[1000]）；RTOS 账本为已证实区域合计，不是单一 OS 计数器；SMU 账本空闲 ≠ Linux 可读空闲（0x48 受低 2 GiB 窗口限制）。采样时已同步采集 SMU/RTOS 内存（见图表/CSV）；本面板用于按需查看完整账本与 attr。")
                .font(.caption2).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func chartArea(_ img: NSImage) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Image(nsImage: img).resizable().scaledToFit()
                .frame(maxWidth: .infinity)
                .clipShape(RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(.white.opacity(0.08), lineWidth: 1))
            HStack(spacing: 10) {
                if let p = monitor.freqChartPath { Button("打开图表 PNG") { NSWorkspace.shared.open(p) } }
                if let p = monitor.freqLogPath { Button("打开采样 CSV") { NSWorkspace.shared.open(p) } }
                if let p = monitor.freqChartPath { Button("在 Finder 显示") { NSWorkspace.shared.activateFileViewerSelecting([p]) } }
                Spacer()
                Text(chartMessage).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            }
        }
    }

    private func start() {
        chartImage = nil
        chartMessage = ""
        monitor.startHighFreq(intervalMs: 1000 / freqs[freqIndex], durationSec: durations[durationIndex])
    }

    private func finishChart() {
        let samples = monitor.freqSamples
        guard samples.count >= 3 else {
            if !monitor.freqSampling { chartMessage = "样本不足，未生成图表" }
            return
        }
        let stamp = monitor.freqStamp.isEmpty ? fileStamp() : monitor.freqStamp
        let url = camTopLogDirectory().appendingPathComponent("CamTop-采样图表-\(stamp).png")
        let dur = samples.last?.elapsed ?? 0
        let hz = dur > 0 ? Double(samples.count - 1) / dur : 0
        let sub = "\(clockString(samples.first?.time))–\(clockString(samples.last?.time)) · \(String(format: "%.1f", dur)) s · \(samples.count) 个样本 · 实际 ≈\(String(format: "%.1f", hz)) Hz · RTOS CPU0/1/2 + Linux CPU3 + RAM + SMU/RTOS 内存 + 加速器任务代理"
        let view = FreqChartView(samples: samples, title: "高频采样：四核 + RAM / SMU / RTOS 内存 + 加速器任务代理", subtitle: sub)
        let renderer = ImageRenderer(content: view)
        renderer.scale = 2
        guard let cg = renderer.cgImage else { chartMessage = "图表渲染失败"; return }
        let rep = NSBitmapImageRep(cgImage: cg)
        guard let png = rep.representation(using: .png, properties: [:]) else { chartMessage = "PNG 编码失败"; return }
        do {
            try png.write(to: url)
            monitor.freqChartPath = url
            if let img = NSImage(contentsOf: url) { chartImage = img }
            chartMessage = "已保存 \(url.lastPathComponent)（\(cg.width)×\(cg.height)）"
        } catch {
            chartMessage = "保存图表失败：\(error.localizedDescription)"
        }
    }
}

struct WaitAnalysisView: View {
    @ObservedObject var monitor: Monitor
    @State private var seconds = 5
    @State private var sortBy = 0
    @State private var keyOnly = false

    static func isKey(_ n: String) -> Bool {
        if ["IAFPTSK", "IAOPTSK", "SCOJTSK", "ISPFAM0", "ISPFAM1", "ISPFAS0", "ISPFAS1",
            "TSK1042", "TSK1043", "TSK4285", "GPUS000", "GPUU000"].contains(n) { return true }
        return n.hasPrefix("ISP") || n.hasPrefix("GPU") || n.hasPrefix("VIF")
            || n.hasPrefix("SEN_") || n.hasPrefix("SRO")
    }

    private func busyMap() -> [String: Double] {
        var d: [String: Double] = [:]
        if let scan = monitor.scan {
            for r in scan.rows { if let b = r.busy { d[r.name] = b } }
        }
        return d
    }

    private func sortedTasks() -> [TaskStateStat] {
        guard let res = monitor.waitStates else { return [] }
        let base = keyOnly ? res.tasks.filter { Self.isKey($0.name) } : res.tasks
        return base.sorted { a, b in
            switch sortBy {
            case 1: return a.q2 > b.q2
            case 2: return a.run > b.run
            case 3: return a.wake > b.wake
            default: return a.wait > b.wait
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                Picker("采样时长", selection: $seconds) {
                    Text("3 s").tag(3); Text("5 s").tag(5); Text("10 s").tag(10)
                }.pickerStyle(.segmented).labelsHidden().frame(width: 180)
                    .disabled(monitor.waitLoading || monitor.freqSampling || monitor.scanning)
                Button(monitor.waitLoading ? "采样中…" : "● 只读采样任务状态（+0x43 / 等待对象）") { monitor.sampleWaitStates(seconds: seconds) }
                    .buttonStyle(.borderedProminent).tint(.teal)
                    .disabled(monitor.waitLoading || monitor.freqSampling || monitor.scanning)
                if monitor.waitLoading { ProgressView().controlSize(.small) }
                if let t = monitor.waitUpdatedAt { Text("更新 \(clockString(t))").font(.caption).foregroundStyle(.secondary) }
                Button("导出 CSV/JSON") { monitor.exportWaitSample() }
                    .buttonStyle(.bordered).controlSize(.small)
                    .disabled(monitor.waitStates == nil || monitor.waitLoading)
                Spacer()
                Toggle("只看关键任务", isOn: $keyOnly).font(.caption)
                Picker("排序", selection: $sortBy) {
                    Text("等待%").tag(0); Text(monitor.waitStates?.isState43 == true ? "等CPU%" : "Q2%").tag(1); Text("运行%").tag(2); Text("唤醒").tag(3)
                }.pickerStyle(.segmented).labelsHidden().frame(width: 240)
            }
            if let res = monitor.waitStates {
                let bm = busyMap()
                let list = sortedTasks()
                let activeCount = list.filter { (bm[$0.name] ?? 0) > 0 }.count
                let zeroCount = list.filter { bm[$0.name] != nil && (bm[$0.name] ?? 0) == 0 }.count
                if res.isState43 {
                    Text(String(format: "窗口 %.1f s · %d 样本 · %.0f Hz 采样（+0x43 真状态）· 平均每采样：运行 %.1f / 等CPU(rdy) %.1f / 事件等待 %.1f / 休眠·其它 %.1f 个任务", res.windowMs / 1000, res.samples, res.hz, res.avgRun, res.avgQ2, res.avgWait, res.avgOther))
                        .font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                } else {
                    Text(String(format: "窗口 %.1f s · %d 样本 · %.0f Hz 采样 · 平均每采样：运行 %.1f / Q2（旧称就绪）%.1f / 等待 %.1f / 其它 %.1f 个任务", res.windowMs / 1000, res.samples, res.hz, res.avgRun, res.avgQ2, res.avgWait, res.avgOther))
                        .font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                }
                let scanAt = monitor.scan.map { clockString($0.ended) } ?? "无"
                Text(res.isState43
                     ? "列表内：busy>0 活跃 \(activeCount) 个 · busy=0 \(zeroCount) 个（来自最近扫描 \(scanAt)）。等CPU(rdy) = state(+0x43)==1 且不在 B[0..2]（真正 CPU 排队）；等待对象 = TCB +0x18（邮箱/信号量/事件标志 VA）。"
                     : "列表内：busy>0 活跃 \(activeCount) 个 · busy=0（休眠/无记账，未细分）\(zeroCount) 个（来自最近扫描 \(scanAt)）。旧 Q2 不是 CPU 就绪率。")
                    .font(.caption2).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                Table(list) {
                    TableColumn("任务 / 角色") { s in
                        VStack(alignment: .leading, spacing: 1) {
                            Text(s.name).font(.callout.monospaced()).foregroundStyle(.primary)
                            Text(taskBusinessHint(name: s.name)).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                        }
                    }.width(min: 190, ideal: 240)
                    TableColumn("活跃") { s in
                        let b = bm[s.name]
                        Text(b == nil ? "—" : ((b ?? 0) > 0 ? "活跃" : "busy=0"))
                            .font(.caption2)
                            .foregroundStyle(b == nil ? Color.secondary : ((b ?? 0) > 0 ? mint : Color.secondary))
                    }.width(min: 32, ideal: 42)
                    TableColumn("busy%") { s in
                        Text(bm[s.name].map { String(format: "%.2f%%", $0) } ?? "—").monospacedDigit().foregroundStyle(mint)
                    }.width(min: 48, ideal: 56)
                    TableColumn("非CPU%") { s in
                        Text(bm[s.name].map { String(format: "%.1f%%", max(0, 100 - $0)) } ?? "—").monospacedDigit().foregroundStyle(.secondary)
                    }.width(min: 52, ideal: 60)
                    TableColumn(res.isState43 ? "等CPU%" : "Q2%") { s in
                        Text(String(format: "%.1f%%", s.q2)).monospacedDigit().foregroundStyle(amber)
                    }.width(min: 48, ideal: 56)
                    TableColumn("等待%") { s in
                        Text(String(format: "%.1f%%", s.wait)).monospacedDigit().foregroundStyle(Color(red: 1, green: 0.56, blue: 0.28))
                    }.width(min: 44, ideal: 52)
                    TableColumn("运行%") { s in
                        Text(String(format: "%.1f%%", s.run)).monospacedDigit().foregroundStyle(mint)
                    }.width(min: 44, ideal: 52)
                    TableColumn("唤醒/s") { s in
                        Text(String(format: "%.1f", Double(s.wake) * 1000 / max(1, res.windowMs))).monospacedDigit().foregroundStyle(.secondary)
                    }.width(min: 42, ideal: 50)
                    TableColumn("等待对象") { s in
                        Text(s.waitObjHex).font(.caption2.monospaced()).foregroundStyle(.secondary)
                    }.width(min: 86, ideal: 102)
                }.alternatingRowBackgrounds().frame(minHeight: 260)
                Text("排序按所选列降序；「只看关键任务」= AF/AI worker、AF 统计、TSK1042/1043、postboot1 图形、GPU、ISP、VIF/SEN/SRO。busy% / 非CPU% 来自最近一次任务扫描（没有扫描则 —）；非CPU% = 100 − busy%（多核任务 >100 → 0）；「活跃」= busy>0，busy=0 只表示“休眠/无记账”，未细分。")
                    .font(.caption2).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                if let m = monitor.waitExportMessage {
                    Text(m).font(.caption2).foregroundStyle(.secondary).textSelection(.enabled)
                }
            } else if let e = monitor.waitError {
                Text("等待/Q2 采样失败：\(e)").font(.callout).foregroundStyle(amber).fixedSize(horizontal: false, vertical: true)
            } else if monitor.waitLoading {
                Text("正在采样：约 \(seconds) 秒；会暂停实时监视/占用串口，完成后自动恢复。").font(.callout).foregroundStyle(.secondary)
            } else {
                Text("点击「只读采样等待 / Q2 状态」：约 3–10 秒只读采样 508 任务的 active/current 指针与 TCB 队列链，估计运行 / Q2（旧称就绪） / 等待 / 其它占比及唤醒次数；结合上次扫描的 busy% 显示活跃/休眠，并计算非CPU%。")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            Text("口径（v2.8 已接入 +0x43 真状态与 +0x18 等待对象）：运行 = active/current 数组 B（0x1_17D295A0）命中；等CPU(rdy) = TCB +0x43 == 1 且不在 B（真正 CPU 排队）；等待 = +0x43 == 2（事件/IO/同步对象等待，等待对象列显示 TCB +0x18 VA）；休眠·其它 = +0x43 为 0/4/6/8（含休眠 8）。20 Hz run% 对 <50 ms 短任务仍低估，需要毫秒级抢占细节可跑 readmem trace 5000 200。")
                .font(.caption2).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            Text("显示内容 A/B 提示：保持场景/曝光/帧率/AF 模式不变，按 D2（全开）→ D0（全关）→ D0 → D2 记录；比较 IAFPTSK/IAOPTSK/SCOJTSK 的 wait% 与 wake/s、postboot1/5 与 VIF/ISPFS/ISPBCMN 的 busy%，并看 CPU2 峰值。只有 CPU 峰值升高、AF/AI 等待不变，不能称影响追焦/AI；AF 实际速度/准确度仍需直接指标。")
                .font(.caption2).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }
}

struct TaskTableView: View {
    let rows: [TaskRow]
    @State private var core = -1
    @State private var query = ""
    @State private var byName = false

    var filtered: [TaskRow] {
        let wanted: (TaskRow) -> Bool = { r in
            let c = switch core {
            case -1: true
            case 3: r.multi
            default: r.core == core
            }
            let q = query.isEmpty || r.name.localizedCaseInsensitiveContains(query)
                || String(r.tid & 0xFFFF).contains(query)
            return c && q
        }
        return rows.filter(wanted).sorted {
            byName ? $0.name < $1.name : ($0.busy ?? -1) > ($1.busy ?? -1)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                Picker("核", selection: $core) {
                    Text("全部").tag(-1); Text("CPU0").tag(0); Text("CPU1").tag(1); Text("CPU2").tag(2); Text("多核").tag(3)
                }.pickerStyle(.segmented).labelsHidden().frame(width: 290)
                Picker("排序", selection: $byName) { Text("占用").tag(false); Text("名称").tag(true) }
                    .pickerStyle(.segmented).labelsHidden().frame(width: 120)
                TextField("筛选 名称 / TID", text: $query).textFieldStyle(.roundedBorder).frame(width: 160)
                Spacer()
                Text("\(filtered.count) 行").font(.callout).foregroundStyle(.secondary)
            }
            Table(filtered) {
                TableColumn("名称") { row in
                    VStack(alignment: .leading, spacing: 0) {
                        Text(row.name).font(.body.monospaced()).foregroundStyle(row.idle ? .secondary : .primary)
                        Text(taskModuleLabel(row.entry)).font(.caption2).foregroundStyle(.secondary)
                    }
                }.width(min: 80, ideal: 96)
                TableColumn("TID") { Text(String($0.tid & 0xFFFF)).monospacedDigit() }.width(min: 40, ideal: 46)
                TableColumn("核") { Text($0.core.map { "CPU\($0)" } ?? ($0.multi ? "多核" : "—")) }.width(min: 40, ideal: 46)
                TableColumn("优先级") { Text(String($0.pri)).monospacedDigit() }.width(min: 42, ideal: 48)
                TableColumn("CPU%") {
                    Text($0.stale ? "变更" : pct($0.busy)).monospacedDigit()
                        .foregroundStyle($0.busy == nil ? Color.secondary : ($0.idle ? Color.secondary : mint))
                }.width(min: 52, ideal: 60)
                TableColumn("非CPU%") {
                    Text(($0.idle || $0.stale) ? "—" : pct($0.offCPU)).monospacedDigit().foregroundStyle(.secondary)
                }.width(min: 56, ideal: 66)
                TableColumn("任务栏") { Text($0.a.formatted(.number.grouping(.automatic))).monospacedDigit() }.width(min: 58, ideal: 70)
                TableColumn("中断栏") { Text($0.b.formatted(.number.grouping(.automatic))).monospacedDigit() }.width(min: 58, ideal: 70)
                TableColumn("栈") { row in
                    Text(row.used.map { String(format: "%.1f/%uK", Double($0) / 1024, UInt32(truncatingIfNeeded: row.size) / 1024) }
                        ?? "—/\(UInt32(truncatingIfNeeded: row.size) / 1024)K")
                        .monospacedDigit().font(.callout)
                }.width(min: 86, ideal: 110)
                TableColumn("入口") { Text(String(format: "0x%llX", $0.entry)).font(.caption.monospaced()) }.width(min: 96, ideal: 118)
            }
            .alternatingRowBackgrounds()
            .frame(minHeight: 250)
        }
    }
}

struct Detail: View {
    @ObservedObject var monitor: Monitor
    @State private var seconds = 5
    @State private var tab = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Picker("窗口", selection: $seconds) {
                    Text("5 s").tag(5); Text("10 s").tag(10); Text("30 s").tag(30); Text("60 s").tag(60)
                }.pickerStyle(.segmented).labelsHidden().frame(width: 200)
                    .disabled(monitor.scanning || monitor.continuous)
                if monitor.continuous {
                    Button("停止连续记录") { monitor.stop("连续记录已停止") }
                        .buttonStyle(.borderedProminent).tint(.gray)
                } else if monitor.scanning {
                    Button("取消扫描") { monitor.stop("扫描已取消") }
                        .buttonStyle(.borderedProminent).tint(.gray)
                } else {
                    Button("单次深度扫描") { monitor.startScan(seconds: seconds, continuous: false) }
                        .buttonStyle(.borderedProminent).tint(.teal)
                    Button("连续记录") { monitor.startScan(seconds: seconds, continuous: true) }
                        .buttonStyle(.bordered).tint(.teal)
                }
                Spacer()
                Button("导出当前窗口 CSV") {
                    if let scan = monitor.scan { saveText(scanCSV(scan), "CamTop-任务", "csv") }
                }.disabled(monitor.scan == nil)
            }
            if let scan = monitor.scan {
                let summary: String = {
                    var parts: [String] = []
                    parts.append("窗口 \(String(format: "%.1f", scan.seconds)) s")
                    parts.append("时钟 +\(Int(scan.clock)) tick")
                    parts.append("有效 \(scan.rows.count)/508")
                    if let l = scan.linux { parts.append("Linux CPU3 \(pct(l.cpu)) · 内存 \(pct(l.memory))") }
                    for i in 0..<3 { parts.append("CPU\(i) 忙碌 \(pct(scan.coreBusy[i])) · 空闲 \(pct(scan.idleBusy[i]))") }
                    return parts.joined(separator: "   ·   ")
                }()
                Text(summary).font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                if let path = monitor.taskLogPath {
                    HStack(spacing: 8) {
                        Text("日志：\(path.lastPathComponent)").font(.caption).foregroundStyle(.secondary)
                        Button("打开日志文件夹") { NSWorkspace.shared.open(camTopLogDirectory()) }
                            .buttonStyle(.link).font(.caption)
                    }
                }
                HStack(spacing: 12) {
                    Picker("显示", selection: $tab) {
                        Text("逐核任务").tag(0)
                        Text("功能分组").tag(1)
                        Text("任务列表（508）").tag(2)
                        Text("加速器").tag(3)
                        Text("等待分析").tag(4)
                    }.pickerStyle(.segmented).labelsHidden().frame(width: 460)
                    Spacer()
                }
                if tab == 0 {
                    CoreTaskBreakdownView(rows: scan.rows)
                } else if tab == 1 {
                    GroupBreakdownView(rows: scan.rows)
                } else if tab == 2 {
                    TaskTableView(rows: scan.rows)
                } else if tab == 3 {
                    AcceleratorPanel(monitor: monitor, rows: scan.rows)
                } else {
                    WaitAnalysisView(monitor: monitor)
                }
            } else {
                VStack(spacing: 10) {
                    Image(systemName: "list.bullet.rectangle.text").font(.largeTitle).foregroundStyle(.secondary)
                    Text(monitor.scanning ? monitor.status : "「单次深度扫描」两次读取整张 508 任务表，计算窗口内每任务 CPU 占用率；完成后默认显示「逐核任务」：CPU0/CPU1/CPU2 各自有哪些任务、占用多少。\n「连续记录」按窗口间隔反复扫描并自动保存 CSV，边操作相机边记录。")
                        .font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center)
                }.frame(maxWidth: .infinity, minHeight: 290)
            }
            Text("计数来自原厂 RTOS 计时记账：任务栏累计任务态时间，中断栏累计任务内中断态时间；CPU% 为估算，窗口内 100% = 该核全程忙碌。每次扫描耗时 = 选定窗口 + 约 1 秒整表读取（176 KB，真机实测约 0.45 s）；连续记录的实际间隔 = 扫描耗时 + 设定等待。扫描模式会暂停 1 秒实时监视，串口独占。")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct LiveReplay: View {
    let log: LiveLog
    var body: some View {
        let rows = log.rows
        let cpu = rows.compactMap { $0.linuxBusy }
        let mem = rows.compactMap { $0.linuxMem }
        let r0 = rows.compactMap { $0.rtos[0] }
        let r1 = rows.compactMap { $0.rtos[1] }
        let r2 = rows.compactMap { $0.rtos[2] }
        let dur = (rows.last?.time ?? .distantPast).timeIntervalSince(rows.first?.time ?? .distantPast)
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 10) {
                StatCard(title: "Linux CPU3", avg: avgOf(cpu), peak: peakOf(cpu), color: mint)
                StatCard(title: "RTOS CPU0", avg: avgOf(r0), peak: peakOf(r0), color: amber)
                StatCard(title: "RTOS CPU1", avg: avgOf(r1), peak: peakOf(r1), color: blue)
                StatCard(title: "RTOS CPU2", avg: avgOf(r2), peak: peakOf(r2), color: purple)
            }
            Text("采样 \(rows.count) 条 · 时长 \(String(format: "%.1f", max(0, dur))) s · 内存均值 \(pct(avgOf(mem))) · 内存峰值 \(pct(peakOf(mem)))")
                .font(.callout).foregroundStyle(.secondary)
            LineChart(series: [
                ChartSeries(id: 0, name: "Linux CPU3", color: mint, values: rows.map { $0.linuxBusy }),
                ChartSeries(id: 1, name: "RTOS CPU0", color: amber, values: rows.map { $0.rtos[0] }),
                ChartSeries(id: 2, name: "RTOS CPU1", color: blue, values: rows.map { $0.rtos[1] }),
                ChartSeries(id: 3, name: "RTOS CPU2", color: purple, values: rows.map { $0.rtos[2] })
            ])
            Table(rows) {
                TableColumn("时间") { Text(clockString($0.time)).monospacedDigit() }.width(min: 56, ideal: 64)
                TableColumn("Linux") { Text(pct($0.linuxBusy)).monospacedDigit() }.width(min: 50, ideal: 58)
                TableColumn("内存") { Text(pct($0.linuxMem)).monospacedDigit() }.width(min: 50, ideal: 58)
                TableColumn("CPU0") { Text(pct($0.rtos[0])).monospacedDigit() }.width(min: 50, ideal: 58)
                TableColumn("CPU1") { Text(pct($0.rtos[1])).monospacedDigit() }.width(min: 50, ideal: 58)
                TableColumn("CPU2") { Text(pct($0.rtos[2])).monospacedDigit() }.width(min: 50, ideal: 58)
                TableColumn("负载") { Text($0.load1.map { String(format: "%.2f", $0) } ?? "—").monospacedDigit() }.width(min: 44, ideal: 52)
                TableColumn("线程") { Text($0.threads.map(String.init) ?? "—").monospacedDigit() }.width(min: 40, ideal: 48)
            }.alternatingRowBackgrounds().frame(minHeight: 230)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct TaskReplay: View {
    let windows: [TaskLogWindow]
    @State private var selection = 0
    @State private var tab = 0
    var body: some View {
        let effective = (selection == 0 || windows.contains { $0.id == selection }) ? selection : 0
        let selected = windows.first { $0.id == effective }
        let rows = effective == 0 ? averageRows(windows) : (selected?.rows ?? [])
        let busy = coreBusyOf(rows)
        let idle = idleBusyOf(rows)
        let avgLb = avgOf(windows.compactMap { $0.linuxBusy })
        let avgLm = avgOf(windows.compactMap { $0.linuxMem })
        let avgClock = avgOf(windows.map { $0.clock })
        let selLb: Double? = effective == 0 ? avgLb : selected?.linuxBusy
        let selLm: Double? = effective == 0 ? avgLm : selected?.linuxMem
        let selClock: Double? = effective == 0 ? avgClock : selected?.clock
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Picker("窗口", selection: $selection) {
                    Text("全部窗口均值（\(windows.count) 窗）").tag(0)
                    ForEach(windows) { w in Text("窗口 \(w.id)  \(clockString(parseISODate(w.started)))").tag(w.id) }
                }.pickerStyle(.menu).frame(width: 250)
                Spacer()
                Text(rows.isEmpty ? "" : "任务 \(rows.count) 个").font(.callout).foregroundStyle(.secondary)
            }
            let summary: String = {
                var parts: [String] = []
                parts.append(effective == 0 ? "全部窗口均值（\(windows.count) 窗）" : "窗口 \(effective)")
                if let c = selClock { parts.append("时钟 +\(Int(c)) tick") }
                parts.append("Linux CPU3 \(pct(selLb)) · 内存 \(pct(selLm))")
                for i in 0..<3 { parts.append("CPU\(i) 忙碌 \(pct(busy[i])) · 空闲 \(pct(idle[i]))") }
                return parts.joined(separator: "   ·   ")
            }()
            Text(summary).font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 12) {
                Picker("显示", selection: $tab) {
                    Text("逐核任务").tag(0)
                    Text("功能分组").tag(1)
                    Text("任务列表（508）").tag(2)
                }.pickerStyle(.segmented).labelsHidden().frame(width: 300)
                Spacer()
                Text(rows.isEmpty ? "" : "任务 \(rows.count) 个").font(.callout).foregroundStyle(.secondary)
            }
            if tab == 0 {
                CoreTaskBreakdownView(rows: rows)
            } else if tab == 1 {
                GroupBreakdownView(rows: rows)
            } else {
                TaskTableView(rows: rows)
            }
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct LogView: View {
    var initialPath: String? = nil
    @State private var files: [URL] = []
    @State private var selectedPath: String?
    @State private var live: LiveLog?
    @State private var task: [TaskLogWindow]?
    @State private var message = "还没有日志。连接相机或执行深度扫描后会自动保存到记录文件夹。"

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Button("刷新列表") { reload() }
                Picker("文件", selection: $selectedPath) {
                    ForEach(files, id: \.self) { url in
                        Text(url.lastPathComponent).tag(Optional(url.path))
                    }
                }.labelsHidden().frame(maxWidth: 330)
                    .onChange(of: selectedPath) { _, path in load(path) }
                Button("打开日志文件夹") { NSWorkspace.shared.open(camTopLogDirectory()) }
                Spacer()
            }
            HStack(spacing: 12) {
                Button("准备 SD 卡…") { prepareSD() }
                Button("从 SD 卡导入…") { importSD() }
                Text("SD 离线记录：准备占位文件 → 相机运行 /tmp/camrec → 插回 Mac 导入")
                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                Spacer()
            }
            if let path = selectedPath {
                Text(path).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            }
            if let live {
                LiveReplay(log: live)
            } else if let task {
                TaskReplay(windows: task).id(selectedPath)
            } else {
                VStack(spacing: 8) {
                    Image(systemName: "doc.text.magnifyingglass").font(.largeTitle).foregroundStyle(.secondary)
                    Text(message).font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    Text(camTopLogDirectory().path).font(.caption).foregroundStyle(.secondary)
                }.frame(maxWidth: .infinity, minHeight: 280)
            }
        }.frame(maxWidth: .infinity, alignment: .leading).onAppear { reload(initial: initialPath) }
    }

    private func reload(initial: String? = nil) {
        files = listLogFiles()
        if let initial, files.contains(where: { $0.path == initial }) {
            selectedPath = initial
            load(initial)
        } else if let path = selectedPath, files.contains(where: { $0.path == path }) {
            load(path)
        } else {
            selectedPath = files.first?.path
            load(selectedPath)
        }
        if files.isEmpty { message = "还没有日志。连接相机或执行深度扫描后会自动保存到记录文件夹。" }
    }

    private func load(_ path: String?) {
        guard let path else { live = nil; task = nil; return }
        let url = URL(fileURLWithPath: path)
        guard let text = try? String(contentsOf: url, encoding: .utf8) else {
            live = nil; task = nil; message = "无法读取该文件"; return
        }
        if let l = parseLiveLog(text), !l.rows.isEmpty {
            live = l; task = nil
        } else if let t = parseTaskLog(text), !t.isEmpty {
            task = t; live = nil
        } else {
            live = nil; task = nil; message = "无法识别该文件格式（仅支持 CamTop 生成的 CSV）"
        }
    }

    private func chooseDirectory(_ title: String) -> URL? {
        let panel = NSOpenPanel()
        panel.title = title
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.canCreateDirectories = false
        return panel.runModal() == .OK ? panel.url : nil
    }

    private func prepareSD() {
        guard let dir = chooseDirectory("选择已挂载的 SD 卡") else { return }
        let existing = ["CAMRECL.BIN", "CAMRECT.BIN"].contains {
            FileManager.default.fileExists(atPath: dir.appendingPathComponent($0).path)
        }
        if existing {
            let alert = NSAlert()
            alert.messageText = "覆盖 SD 卡上的 CAMRECL.BIN / CAMRECT.BIN？"
            alert.informativeText = "已有的离线记录会被清空。"
            alert.addButton(withTitle: "覆盖")
            alert.addButton(withTitle: "取消")
            guard alert.runModal() == .alertFirstButtonReturn else { return }
        }
        do {
            _ = try sdPreparePlaceholders(at: dir, force: true)
            message = "已准备 SD 卡：CAMRECL.BIN (4 MiB) / CAMRECT.BIN (16 MiB)。请推出卡片插回相机，运行 /tmp/camrec <秒数>。"
            reload()
        } catch {
            live = nil; task = nil
            message = "准备 SD 卡失败：\(error.localizedDescription)"
        }
    }

    private func importSD() {
        guard let dir = chooseDirectory("选择含 CAMRECL.BIN / CAMRECT.BIN 的 SD 卡") else { return }
        do {
            let urls = try sdImportLogs(from: dir)
            selectedPath = urls.first?.path
            reload()
            selectedPath = urls.first?.path
            message = "已导入 \(urls.count) 个 SD 日志文件到 \(camTopLogDirectory().path)"
        } catch {
            live = nil; task = nil
            message = "导入 SD 日志失败：\(error.localizedDescription)"
        }
    }
}

struct Dashboard: View {
    @StateObject var monitor = Monitor()
    @State var mode = 0
    @State private var logRequest = 0
    @State private var playbackPath: String?
    var points: [Reading] { monitor.live.map(\.reading) }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack {
                Image(systemName: "waveform.path.ecg.rectangle.fill").font(.title).foregroundStyle(mint)
                Text("CamTop").font(.title2.bold())
                Text("DC-S5M2X").font(.callout.monospaced()).foregroundStyle(.secondary)
                Spacer()
                Picker("视图", selection: $mode) {
                    Text("总览").tag(0); Text("采样").tag(1); Text("任务明细").tag(2); Text("日志回放").tag(3)
                }.pickerStyle(.segmented).labelsHidden().frame(width: 320)
            }
            HStack(spacing: 9) {
                Circle().fill(monitor.failed ? amber : (monitor.running ? mint : Color.gray)).frame(width: 8)
                Text(monitor.status).foregroundStyle(monitor.failed ? amber : Color.white.opacity(0.82))
                    .lineLimit(1).truncationMode(.middle)
                Spacer()
                Button(monitor.running ? "断开" : "连接相机") {
                    if monitor.running { monitor.stop() } else { monitor.connect() }
                }.buttonStyle(.borderedProminent).tint(monitor.running ? Color.gray : Color.teal)
            }.frame(height: 36)
            #if TESTING
            contentArea
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            #else
            ScrollView {
                contentArea.frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            #endif
        }.padding(24)
            .frame(minWidth: 1000, idealWidth: 1180, maxWidth: .infinity, minHeight: 640, idealHeight: 860, maxHeight: .infinity, alignment: .topLeading)
            .background(Color(red: 0.056, green: 0.079, blue: 0.111).ignoresSafeArea())
            .environment(\.colorScheme, .dark)
            .onAppear {
                if ProcessInfo.processInfo.arguments.contains("--auto-connect"), !monitor.running {
                    monitor.connect()
                }
            }
            .onDisappear { monitor.stop() }
    }

    @ViewBuilder private var contentArea: some View {
        if mode == 1 {
            SamplerView(monitor: monitor)
        } else if mode == 2 {
            Detail(monitor: monitor)
        } else if mode == 3 {
            LogView(initialPath: playbackPath).id(logRequest)
        } else {
            overviewContent()
        }
    }

    @ViewBuilder private func overviewContent() -> some View {
        HStack(spacing: 14) {
            let cpu = points.map(\.cpu)
            Metric(name: "CPU3 · Linux 忙碌率", values: cpu, color: mint,
                   detail: cpu.isEmpty ? "等待连续采样" : "均值 \(pct(avgOf(cpu)))     峰值 \(pct(peakOf(cpu)))")
            Metric(name: "Linux 内存占用", values: points.map(\.memory), color: blue,
                   detail: points.last.map { String(format: "可用 %.1f / %.1f MiB", Double($0.available) / 1024, Double($0.total) / 1024) } ?? "等待内存数据")
        }
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("RTOS · 三核忙碌率估算").font(.headline)
                Spacer()
                Text(monitor.rtos.note).font(.callout).foregroundStyle(.secondary)
            }
            ForEach(0..<3) { i in
                let value = monitor.rtos.rates[i]
                HStack(spacing: 16) {
                    Text("CPU\(i)").font(.body.monospaced())
                    Text(RTOSSample.names[i]).font(.callout.monospaced()).foregroundStyle(.secondary)
                    Text(monitor.rtos.current.map { "空闲 \($0.idle[i])" } ?? "空闲 —").font(.callout.monospacedDigit()).frame(width: 128, alignment: .leading)
                    GeometryReader { proxy in
                        Capsule().fill(.white.opacity(0.09))
                        if let value {
                            Capsule().fill(mint).frame(width: proxy.size.width * value / 100)
                        }
                    }.frame(height: 7)
                    Text(pct(value)).monospacedDigit().frame(width: 60, alignment: .trailing)
                }
            }
        }.padding(18).background(.white.opacity(0.055), in: RoundedRectangle(cornerRadius: 14))
        AcceleratorPanel(monitor: monitor)
        if let last = monitor.live.last {
            let r = last.reading
            Text("负载 \(fmt2(r.load1)) / \(fmt2(r.load5)) / \(fmt2(r.load15))   ·   线程 \(r.threads.map(String.init) ?? "—")   ·   运行 \(fmt2(r.uptime)) s   ·   缓存 \(mb(r.memValue("Cached")))   ·   缓冲 \(mb(r.memValue("Buffers")))   ·   空闲 \(mb(r.memValue("MemFree")))   ·   Swap \(mb(r.memValue("SwapFree")))/\(mb(r.memValue("SwapTotal")))   ·   CMA 空闲 \(mb(r.memValue("CmaFree")))   ·   RTOS 时钟 \(monitor.rtos.tickRate.map { String(format: "%.0f tick/s", $0) } ?? "—")")
                .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        HStack(spacing: 10) {
            Button("打开日志文件夹") { NSWorkspace.shared.open(camTopLogDirectory()) }
            if let p = monitor.liveLogPath {
                Text("实时日志：\(p.lastPathComponent)").font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            }
            Text("自动保存 · CSV").font(.caption).foregroundStyle(.secondary)
            Spacer()
        }
        Text("约每秒采样一次，保留最近 600 个读数并自动写入 CSV 日志。RTOS 为原厂空闲计数估算；要看每个核具体是哪些任务、各占多少 CPU，请切到「任务明细」点「单次深度扫描」，默认显示「逐核任务」（每核 Top 任务）；也可切「功能分组」看对焦/AI、图像管线、主控帧等占比，或切「加速器」看 GPU/NPU/AF/ISP/postboot3 等任务代理与只读硬件状态。单次扫描与连续记录都会自动保存任务 CSV，操作结束后可在「日志回放」逐窗口查看。")
            .font(.callout).foregroundStyle(.secondary).frame(maxWidth: .infinity, alignment: .leading)
    }
}

final class Delegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        if CommandLine.arguments.contains("--offline-check") {
            DispatchQueue.main.async {
                guard NSApp.windows.contains(where: { $0.contentView != nil && $0.isVisible && $0.frame.width >= 680 }) else {
                    exit(1)
                }
                print("PASS app window and bundle resources")
                NSApp.terminate(nil)
            }
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

#if !TESTING
@main struct CamTop: App {
    @NSApplicationDelegateAdaptor(Delegate.self) var delegate
    var body: some Scene {
        Window("CamTop", id: "monitor") {
            Dashboard().preferredColorScheme(.dark)
        }
        .defaultSize(width: 1180, height: 820)
        .windowResizability(.contentMinSize)
    }
}
#endif
