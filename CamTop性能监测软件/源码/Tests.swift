import SwiftUI
import Darwin

struct PoolBuilder {
    var bytes = [UInt8](repeating: 0, count: PoolFrame.pages * 4096)
    private func at(_ slot: Int, _ off: Int) -> Int { PoolFrame.offset + slot * PoolFrame.slotSize + off }
    mutating func u32(_ slot: Int, _ off: Int, _ v: UInt32) {
        for i in 0..<4 { bytes[at(slot, off) + i] = UInt8((v >> (8 * UInt32(i))) & 0xff) }
    }
    mutating func u64(_ slot: Int, _ off: Int, _ v: UInt64) {
        u32(slot, off, UInt32(truncatingIfNeeded: v)); u32(slot, off + 4, UInt32(v >> 32))
    }
    mutating func name(_ slot: Int, _ s: String) {
        for (i, c) in s.utf8.prefix(8).enumerated() { bytes[at(slot, 0x140) + i] = c }
    }
    mutating func task(_ slot: Int, _ name: String, aff: UInt32, pri: UInt8, a: UInt32, b: UInt32) {
        u32(slot, 0x10, 0x01000000 | UInt32(slot + 3))
        self.name(slot, name)
        bytes[at(slot, 0x40)] = pri
        u32(slot, 0x148, aff); u32(slot, 0x108, a); u32(slot, 0x10c, b)
        u32(slot, 0x38, 0x6000); u64(slot, 0x28, 0x1_1D5E_6580)
    }
}

@main struct Tests {
    @MainActor static func main() throws {
        setvbuf(stdout, nil, _IONBF, 0)
        let mem = ["MemTotal:  1000 kB", "MemFree: 200 kB", "MemAvailable: 600 kB"]
        let baseline = try Snapshot(lines: ["cpu 1 2 3 4 5 6 7 8 0 0"] + mem)
        let next = try Snapshot(lines: ["cpu 11 2 10 74 15 7 9 8 2 1"] + mem)
        let reading = try next.compared(to: baseline)
        precondition(reading.cpu == 20 && reading.memory == 40)
        precondition((try? next.compared(to: next)) == nil)
        precondition((try? baseline.compared(to: next)) == nil)
        precondition((try? Snapshot(lines: ["cpu 1 2 3 4 5 6 7 8"] + mem.dropLast())) == nil)
        print("PASS historical scenarios, Linux delta, memory, stall, reset, partial frame")
        try testLinuxDetail()
        try testCounters()
        let scan = try testScan()
        let (liveLog, taskWindows) = try testLogs(scan)
        let sdFixture = try testSDFixtures()
        try testSDHelpers()
        try testGrouping()
        try testCoreBreakdown()
        try testAccelerators()
        try testWaitStates()
        try testFreqSampling()
        try testSMUMemory()
        try serialTest()
        let monitor = Monitor()
        monitor.stop("offline", error: true)
        precondition(monitor.failed && monitor.live.isEmpty && !monitor.running)
        let _ = NSApplication.shared
        let view = Dashboard()
        let renderer = ImageRenderer(content: view)
        guard let image = renderer.cgImage, let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else { throw Failure("render failed") }
        try png.write(to: URL(fileURLWithPath: "live.png"))
        let detailMonitor = Monitor()
        detailMonitor.scan = scan
        try render(Detail(monitor: detailMonitor).frame(width: 732), "detail.png")
        try render(LiveReplay(log: liveLog).frame(width: 732), "replay-live.png")
        try render(TaskReplay(windows: taskWindows).frame(width: 732), "replay-task.png")
        try render(LiveReplay(log: sdFixture.live).frame(width: 732), "replay-sd-live.png")
        try render(TaskReplay(windows: sdFixture.task).frame(width: 732), "replay-sd-task.png")
        print("PASS clearing screen and rendering overview, detail and both replay views")
        print("PASS SD offline fixtures parse and render")
    }

    @MainActor static func render<V: View>(_ view: V, _ name: String) throws {
        let renderer = ImageRenderer(content: view)
        guard let image = renderer.cgImage, let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else { throw Failure("render failed: \(name)") }
        try png.write(to: URL(fileURLWithPath: name))
    }

    struct SDFixture { let live: LiveLog; let task: [TaskLogWindow] }

    static func testSDFixtures() throws -> SDFixture {
        let base = URL(fileURLWithPath: "sd-fixture")
        let liveURL = base.appendingPathComponent("CamTop-SD实时-fixture.csv")
        let taskURL = base.appendingPathComponent("CamTop-SD任务-fixture.csv")
        guard FileManager.default.fileExists(atPath: liveURL.path), FileManager.default.fileExists(atPath: taskURL.path) else {
            throw Failure("missing sd-fixture files (run camera offline test first)")
        }
        let liveText = try String(contentsOf: liveURL, encoding: .utf8)
        guard let live = parseLiveLog(liveText) else { throw Failure("SD live CSV not parsed") }
        precondition(live.rows.count == 100)
        let first = live.rows[0]
        precondition(first.linuxBusy == 5.0 && abs((first.linuxMem ?? 0) - 36.04) < 0.02)
        precondition(first.rtos == [60.0, 30.0, 20.0])
        precondition(first.load1 == 0.50 && first.threads == 86)
        precondition(first.idle == [1400, 1700, 1800])
        let second = live.rows[1]
        precondition(second.idle == [1800, 2400, 2600] && second.linuxBusy == 5.0)

        let taskText = try String(contentsOf: taskURL, encoding: .utf8)
        guard let windows = parseTaskLog(taskText), !windows.isEmpty else { throw Failure("SD task CSV not parsed") }
        precondition(windows.count == 10)
        precondition(windows.allSatisfy { $0.rows.count == 508 })
        let row0 = windows[0].rows[0]
        precondition(row0.tid == 0x01000003 && row0.name == "TSK0003" && row0.core == 0)
        precondition(row0.busy == 1.0 && row0.a == 100 && row0.b == 0 && row0.idle == false)
        let idleRow = windows[0].rows.first { $0.tid & 0xFFFF == 131 }
        precondition(idleRow?.idle == true && idleRow?.name == "TSK1002")
        let avg = averageRows(windows)
        precondition(avg.count == 508)
        print("PASS SD fixtures: live=100 rows, task=10 windows x 508 rows, values match camrec simulation")
        return SDFixture(live: live, task: windows)
    }

    @MainActor static func testSMUMemory() throws {
        let base = URL(fileURLWithPath: "smu-fixture")
        let flags = try Data(contentsOf: base.appendingPathComponent("flags_20261217.bin"))
        let used = try Data(contentsOf: base.appendingPathComponent("used_20261217.bin"))
        precondition(flags.count == 4000 && used.count == 648000)
        let smu = try parseSMU(flags: flags, used: used)
        precondition(smu.active == 122, "active \(smu.active)")
        precondition(smu.usedBytes == 1_879_554_176, "used \(smu.usedBytes)")
        precondition(smu.nsBytes == 1_358_411_904 && smu.secBytes == 521_142_272)
        precondition(abs(smu.usedMiB - 1792.4825) < 0.01)
        precondition(abs(smu.usedPct - 23.99) < 0.05)
        precondition(smu.attrStats.first?.name == "NORMAL_MONYC" && smu.attrStats.first?.count == 7)
        precondition(smu.topAllocations.first?.size == 243_335_296)
        // Memory panel render with the live snapshot + a synthetic stack summary.
        let m = Monitor()
        m.stop("offline", error: false)
        m.smu = smu
        m.memStack = StackUsage(used: 355_680, reserved: 18_505_984, top: [
            StackUse(id: 0, name: "TSK1062", core: "CPU0", used: 44_512, size: 106_496),
            StackUse(id: 1, name: "TSK1064", core: "CPU0", used: 21_520, size: 106_496),
        ])
        m.memLinuxPct = 37.6
        m.memLinuxAvailKB = 83_944
        m.memLinuxTotalKB = 134_468
        m.memUpdatedAt = Date()
        try render(SamplerView(monitor: m).frame(width: 1100), "sampler-memory.png")
        print("PASS SMU/RTOS memory: 122 slots, 1792.48 MiB, NS/secure split and attr top match; panel render")
    }

    @MainActor static func testFreqSampling() throws {
        var samples: [FreqSample] = []
        let t0 = Date(timeIntervalSince1970: 1_800_000_000)
        for i in 0..<100 {
            let e = Double(i) * 0.2
            let c0: Double? = i < 5 ? nil : (40 + 6 * sin(Double(i) * 0.12))
            let c1: Double? = i < 5 ? nil : (25 + 8 * sin(Double(i) * 0.10 + 1))
            let c2: Double? = i < 5 ? nil : (72 + 10 * sin(Double(i) * 0.08 + 2))
            let lx: Double? = i < 5 ? nil : (8 + 3 * sin(Double(i) * 0.2))
            let accel: AccelTaskTick? = i < 5 ? nil : AccelTaskTick(
                gpu: 0.15 + 0.05 * sin(Double(i) * 0.15), npu: 0.3 + 0.2 * sin(Double(i) * 0.09),
                af: 1.2 + 0.4 * sin(Double(i) * 0.11), isp: 22 + 3 * sin(Double(i) * 0.07),
                pb3: 0.4 + 0.2 * cos(Double(i) * 0.1), pb1: 12 + 4 * sin(Double(i) * 0.05 + 1),
                pb5: 0.05 + 0.02 * sin(Double(i) * 0.2),
                sensor: 0.6 + 0.1 * cos(Double(i) * 0.1), audio: 0.02 + 0.01 * sin(Double(i) * 0.3))
            samples.append(FreqSample(id: i, time: t0.addingTimeInterval(e), elapsed: e, intervalMs: 200,
                                      cpu0: c0, cpu1: c1, cpu2: c2, linux: lx,
                                      memPct: 35.8 + 0.1 * sin(Double(i) * 0.1),
                                      memAvailKB: 86300, memTotalKB: 134468, uptime: 100 + e,
                                      smuUsedMiB: 1800 + 60 * sin(Double(i) * 0.06),
                                      smuActive: 122 + i / 20,
                                      smuSecMiB: 497 + 3 * sin(Double(i) * 0.04),
                                      stackUsedKiB: 340 + 20 * sin(Double(i) * 0.15),
                                      stackResKiB: 18072.25,
                                      tops: i < 5 ? [[], [], []] : [
                                        [TopTask(name: "TSK1042", busy: 13.5 + Double(i % 5)), TopTask(name: "TSK1043", busy: 7.0), TopTask(name: "TSK1019", busy: 6.2)],
                                        [TopTask(name: "TSK2266", busy: 9.0 + Double(i % 4)), TopTask(name: "TSK2250", busy: 3.5), TopTask(name: "TSK2253", busy: 3.0)],
                                        [TopTask(name: "TSK4285", busy: 35.0 + Double(i % 10)), TopTask(name: "TSK4304", busy: 12.0), TopTask(name: "ISPBCMN", busy: 5.0)],
                                      ],
                                      accel: accel,
                                      note: i < 5 ? "预热" : "1 秒滑动窗口"))
        }
        let csv = freqCSV(samples)
        guard let back = parseFreqLog(csv), back.count == 100 else { throw Failure("freq csv roundtrip") }
        precondition(back[10].id == 10)
        precondition(abs((back[20].cpu2 ?? 0) - (samples[20].cpu2 ?? 0)) < 0.01)
        precondition(abs(back[99].memPct - samples[99].memPct) < 0.01)
        precondition(back[99].memTotalKB == 134468)
        precondition(back[0].cpu0 == nil && back[0].note == "预热")
        precondition(abs((back[20].smuUsedMiB ?? 0) - (samples[20].smuUsedMiB ?? 0)) < 0.01)
        precondition(back[99].smuActive == 126 && back[99].stackResKiB == 18072.25)
        precondition(abs((back[99].stackUsedKiB ?? 0) - (samples[99].stackUsedKiB ?? 0)) < 0.01)
        precondition(back[99].tops.count == 3 && back[99].tops[2].first?.name == "TSK4285" && back[99].tops[1].count == 3)
        precondition(back[0].tops[0].isEmpty && back[20].tops[0].count == 3)
        precondition(back[0].accel == nil && back[99].accel != nil)
        precondition(csv.contains("acc_gpu_pct") && csv.contains("acc_audio_pct"))
        precondition(abs((back[20].accel?.isp ?? 0) - (samples[20].accel?.isp ?? 0)) < 0.01)
        precondition(abs((back[99].accel?.gpu ?? 0) - (samples[99].accel?.gpu ?? 0)) < 0.01)
        let mt = parseMemTick(["MEM smu_used=1879554176 smu_active=122 smu_ns=1358411904 smu_sec=521142272 stk_used=355680 stk_res=18505984",
                               "TOP0 TSK1042=13.7 TSK1043=7.6 TSK1019=7.4",
                               "TOP2 TSK4285=49.2 TSK4304=12.1 ISPBCMN=6.1",
                               "ACC gpu=0.2 npu=0.3 af=1.7 isp=28.7 pb3=0.0 pb1=9.3 pb5=0.1 sensor=0.7 audio=0.0"])
        precondition(mt?.smuUsed == 1_879_554_176 && mt?.smuActive == 122 && mt?.stkUsed == 355_680 && mt?.stkRes == 18_505_984)
        precondition(mt?.tops[0].first?.name == "TSK1042" && mt?.tops[0].first?.busy == 13.7)
        precondition(mt?.tops[1].isEmpty == true && mt?.tops[2].count == 3 && mt?.tops[2].first?.name == "TSK4285")
        precondition(mt?.accel?.gpu == 0.2 && mt?.accel?.npu == 0.3 && mt?.accel?.af == 1.7 && mt?.accel?.isp == 28.7 && mt?.accel?.pb1 == 9.3)
        precondition(parseMemTick(["MEM ERR open"]) == nil)
        precondition(taskBusinessHint(name: "TSK4285").contains("图形/显示") && taskBusinessHint(name: "TSK1042").contains("主事件循环"))
        precondition(taskBusinessHint(name: "TSK1043").contains("raw 文件") && taskBusinessHint(name: "ISPBM1").contains("ISP"))
        precondition(taskBusinessHint(name: "TSK4304").contains("菜单") && taskBusinessHint(name: "PERTI00").contains("外设"))
        precondition(taskBusinessHint(name: "TSK2253").contains("PBLM") && taskBusinessHint(name: "TSK1173").contains("PBLM") && taskBusinessHint(name: "TSK4307").contains("PBLM"))
        precondition(taskBusinessHint(name: "TSK2266").contains("待证") && taskBusinessHint(name: "TSK1019").contains("镜头通道"))
        precondition(taskBusinessHint(name: "TSK1149").contains("hd_task_live") && taskBusinessHint(name: "TSK2253").contains("PBLM") && taskBusinessHint(name: "TSK4285").contains("待证"))
        precondition(taskBusinessHint(name: "TSK2055").contains("IMS") && taskBusinessHint(name: "TSK2224").contains("postboot3"))
        // The live log parser must not mistake this format for a normal live log.
        precondition(parseLiveLog(csv) == nil)
        let subtitle = "2026-12-17 23:15:00–23:15:20 · 20.0 s · 100 个样本 · 实际 ≈5.0 Hz · RTOS CPU0/1/2 + Linux CPU3 + RAM + SMU/RTOS 内存"
        try render(FreqChartView(samples: samples, title: "高频采样：四核 + RAM / SMU / RTOS 内存 + 加速器任务代理", subtitle: subtitle).frame(width: 1200, height: 1250), "freq-chart-preview.png")
        let m = Monitor()
        m.stop("点击开始采样", error: false)
        m.accelHW = parseHWStatus(["HW gpu_ok=1 gpu_dev=mem gpu_idle=4094 gpu_chip=0 gpu_model=853 npu_ok=1 dsp_dev=mem psumon=524288 cnn_ctrl1=16"])
        m.accelHWUpdatedAt = Date()
        try render(SamplerView(monitor: m).frame(width: 1100), "sampler-page.png")
        try render(FreqChartView(samples: samples, title: "高频采样：四核 + RAM / SMU / RTOS 内存 + 加速器任务代理", subtitle: subtitle).frame(width: 1200, height: 1250), "freq-chart-accelerators.png")
        print("PASS high-frequency sampling: CSV round-trip 100 samples (incl. 9 accelerator columns), chart + sampler render")
    }

    @MainActor static func testAccelerators() throws {
        let fixture = URL(fileURLWithPath: "sd-fixture/real-scan-20261217-195549.csv")
        let text = try String(contentsOf: fixture, encoding: .utf8)
        guard let windows = parseTaskLog(text), let rows = windows.first?.rows else { throw Failure("fixture") }
        let stats = accelBreakdown(rows)
        let m = Dictionary(uniqueKeysWithValues: stats.map { ($0.id, $0) })
        precondition(stats.count == 9)
        precondition(m["gpu"]?.count == 5 && abs((m["gpu"]?.busy ?? 0) - 0.19) < 0.06)
        precondition(m["npu"]?.count == 2 && abs((m["npu"]?.busy ?? 0) - 0.277) < 0.06)
        precondition(m["af"]?.count == 5 && abs((m["af"]?.busy ?? 0) - 1.696) < 0.1)
        precondition(m["isp"]?.count == 76 && abs((m["isp"]?.busy ?? 0) - 28.73) < 0.25)
        precondition(m["pb3"]?.count == 74 && m["pb1"]?.count == 7 && m["pb5"]?.count == 11)
        precondition(m["sensor"]?.count == 12 && m["audio"]?.count == 2)
        precondition(m["pb1"]?.top.first?.name == "TSK4285")
        precondition(accelCategory(rows.first { $0.name == "GPUS000" }!) == "gpu")
        precondition(accelCategory(rows.first { $0.name == "IAOPTSK" }!) == "npu")
        precondition(accelCategory(rows.first { $0.name == "SCOJTSK" }!) == "npu")
        precondition(accelCategory(rows.first { $0.name == "IAFPTSK" }!) == "af")
        precondition(accelCategory(rows.first { $0.name == "ISPFAM0" }!) == "af")
        precondition(accelCategory(rows.first { $0.name == "ISPBCMN" }!) == "isp")
        var mods: [String: Int] = [:]
        for r in rows { mods[taskModuleLabel(r.entry), default: 0] += 1 }
        precondition(mods["compress_pr"] == 416 && mods["postboot1"] == 7 && mods["postboot3"] == 74 && mods["postboot5"] == 11)
        // ACC line -> typed tick; old MEM/TOP-only input has accel == nil.
        let tick = parseAccelLine("ACC gpu=0.2 npu=0.3 af=1.7 isp=28.7 pb3=0.0 pb1=9.3 pb5=0.1 sensor=0.7 audio=0.0")
        precondition(tick?.gpu == 0.2 && tick?.npu == 0.3 && tick?.af == 1.7 && tick?.pb3 == 0 && tick?.pb1 == 9.3 && tick?.pb5 == 0.1 && tick?.audio == 0)
        precondition(parseAccelLine("ACC broken") == nil)
        // HW status decode: GPU idle bits 0..11; CNN CACTIVE bit4; XM6 CORIDLE0 bit3 / CORIDLE1 bit19.
        let idle = parseHWStatus(["HW gpu_ok=1 gpu_dev=mem gpu_idle=4095 gpu_chip=0 gpu_model=853 npu_ok=1 dsp_dev=mem psumon=524296 cnn_ctrl1=0"])
        precondition(idle?.gpuActive == false && idle?.gpuModel == 0x355 && idle?.npuActive == false)
        precondition(idle?.dspC0Idle == true && idle?.dspC1Idle == true && idle?.dspActive == false)
        let busy = parseHWStatus(["HW gpu_ok=1 gpu_dev=mem gpu_idle=4094 gpu_chip=0 gpu_model=853 npu_ok=1 dsp_dev=mem psumon=524288 cnn_ctrl1=16"])
        precondition(busy?.gpuActive == true && busy?.gpuBusyEngines == ["FE"])
        precondition(busy?.npuActive == true && busy?.cnnSysAck == false)
        precondition(busy?.dspC0Idle == false && busy?.dspC1Idle == true && busy?.dspActive == true)
        precondition(parseHWStatus(["HW ERR mmap"]) == nil && parseHWStatus(["no hw line"]) == nil)
        let mon = Monitor()
        mon.stop("offline", error: false)
        mon.accelHW = busy
        mon.accelHWUpdatedAt = Date()
        try render(AcceleratorPanel(monitor: mon, rows: rows).frame(width: 900), "accelerator-panel.png")
        try render(AcceleratorPanel(monitor: Monitor()).frame(width: 900), "accelerator-empty.png")
        print("PASS accelerators: GPU 5/0.19%, NPU-AI worker 2/0.28%, AF-only 5/1.70%, ISP 76/28.73%, postboot3 74, postboot1 7/9.31%, postboot5 11, sensor 12, audio 2; ACC/HW parse; panel render")
    }

    @MainActor static func testWaitStates() throws {
        let fixture = URL(fileURLWithPath: "sd-fixture/real-scan-20261217-195549.csv")
        let text = try String(contentsOf: fixture, encoding: .utf8)
        guard let windows = parseTaskLog(text), let rows = windows.first?.rows else { throw Failure("fixture") }
        // Off-CPU = 100 − busy%; multi-core busy can exceed 100 and clamps to 0.
        precondition(abs((rows.first { $0.name == "GPUU000" }!.offCPU ?? 0) - 99.81) < 0.02)
        precondition((rows.first { $0.name == "TSK1002" }!.offCPU ?? 0) >= 0)
        // Parse states output (20 Hz, 5 s window).
        let lines = [
            "STATE samples=100 ms=5000 hz=20 avg_run=3.0 avg_q2=194.7 avg_wait=294.5 avg_other=8.1",
            "ST IAFPTSK run=1.0 q2=4.0 wait=94.0 other=1.0 wake=6",
            "ST TSK1042 run=10.0 q2=20.0 wait=70.0 other=0.0 wake=12",
            "ST SEN_M run=2.0 q2=95.0 wait=2.0 other=1.0 wake=100",
            "ST GPUS000 run=0.0 q2=0.0 wait=100.0 other=0.0 wake=0",
        ]
        guard let parsed = parseStateSample(lines) else { throw Failure("state parse") }
        precondition(parsed.samples == 100 && parsed.windowMs == 5000 && parsed.hz == 20)
        precondition(parsed.tasks.count == 4 && abs(parsed.avgWait - 294.5) < 0.01)
        precondition(parsed.tasks[0].name == "IAFPTSK" && parsed.tasks[0].wait == 94.0 && parsed.tasks[0].wake == 6)
        precondition(parsed.tasks[3].wait == 100.0 && parsed.tasks[3].run == 0)
        precondition(abs(parsed.avgQ2 - 194.7) < 0.01 && parsed.tasks[0].q2 == 4.0)
        // Saved v2.4 raw captures used avg_ready/ready=; parser must stay compatible.
        let legacy = [
            "STATE samples=10 ms=500 hz=20 avg_run=3.0 avg_ready=202.4 avg_wait=294.5 avg_other=8.1",
            "ST OLD run=1.0 ready=2.0 wait=3.0 other=4.0 wake=5",
        ]
        guard let old = parseStateSample(legacy) else { throw Failure("legacy state parse") }
        precondition(abs(old.avgQ2 - 202.4) < 0.01 && old.tasks[0].q2 == 2.0)
        precondition(parseStateSample(["STATE ERR open"]) == nil)
        precondition(parseStateSample(["ST bad run=1"]) == nil)
        // Realistic wait view: use fixture busy%, synthetic state distribution.
        let stateFor: [(String, Double, Double, Double, Double, Int)] = [
            ("IAFPTSK", 1.0, 3.0, 94.0, 2.0, 6),
            ("IAOPTSK", 0.5, 1.5, 96.5, 1.5, 4),
            ("SCOJTSK", 0.0, 1.0, 98.0, 1.0, 2),
            ("ISPFAM0", 0.0, 0.0, 100.0, 0.0, 0),
            ("TSK1042", 12.0, 18.0, 68.0, 2.0, 12),
            ("TSK1043", 2.0, 6.0, 90.0, 2.0, 8),
            ("SEN_M", 2.0, 95.0, 2.0, 1.0, 100),
            ("B2B0M", 3.0, 90.0, 6.0, 1.0, 100),
            ("GPUS000", 0.0, 0.0, 100.0, 0.0, 0),
            ("GPUU000", 1.0, 2.0, 97.0, 0.0, 3),
            ("TSK4285", 8.0, 88.0, 3.0, 1.0, 80),
            ("ISPBCMN", 4.0, 82.0, 12.0, 2.0, 90),
            ("VIFPVL0", 5.0, 90.0, 3.0, 2.0, 60),
            ("IAFPTSK2", 0.0, 0.0, 100.0, 0.0, 0),
        ]
        let validNames = Set(rows.map(\.name))
        let stats = stateFor.filter { validNames.contains($0.0) }.map {
            TaskStateStat(name: $0.0, run: $0.1, q2: $0.2, wait: $0.3, other: $0.4, wake: $0.5)
        }
        let sample = StateSampleResult(samples: 100, windowMs: 5000, hz: 20, avgRun: 3.0, avgQ2: 194.7,
                                       avgWait: 294.5, avgOther: 8.1, tasks: stats)
        let mon = Monitor()
        mon.waitLoading = true; mon.accelHWLoading = true; mon.memLoading = true
        mon.stop("offline", error: false)
        precondition(!mon.waitLoading && !mon.accelHWLoading && !mon.memLoading)
        mon.scan = Scan(clock: 0, seconds: 5, rows: rows, linux: nil, started: Date(), ended: Date())
        mon.waitStates = sample
        mon.waitUpdatedAt = Date()
        // Export helpers: CSV includes q2 (not "ready") + scan busy/core; JSON carries metadata.
        let csv = waitSampleCSV(sample, scan: mon.scan, exportedAt: Date())
        precondition(csv.contains("q2_pct") && !csv.contains("ready_pct"))
        precondition(csv.contains("IAFPTSK") && csv.contains("CPU2") && csv.contains("active"))
        let json = waitSampleJSON(sample, scan: mon.scan, exportedAt: Date())
        precondition(json.contains("\"avg_q2\"") && json.contains("NOT a CPU-ready queue"))
        precondition(json.contains("\"scan_age_s\"") && json.contains("\"active_basis\""))
        precondition((try? JSONSerialization.jsonObject(with: Data(json.utf8))) != nil)
        // v2.8 state43 + wait object attribution + HW 500 Hz duty-cycle parsing.
        let s43Lines = [
            "STATE samples=100 ms=5000 hz=20 mode=state43 avg_run=3.0 avg_rdy=1.4 avg_wait=312.0 avg_other=191.6",
            "ST IAFPTSK run=1.0 rdy=0.5 wait=98.5 other=0.0 wake=12 wobj=117dd5710",
            "ST TSK1042 run=12.0 rdy=2.0 wait=86.0 other=0.0 wake=40 wobj=117dd1d90",
            "ST TSK0003 run=0.0 rdy=0.0 wait=0.0 other=100.0 wake=0 wobj=0",
        ]
        guard let s43 = parseStateSample(s43Lines) else { throw Failure("state43 parse") }
        precondition(s43.isState43 && abs(s43.avgQ2 - 1.4) < 0.01 && s43.tasks[0].waitObj == 0x117dd5710)
        precondition(s43.tasks[0].waitObjHex == "0x117dd5710" && s43.tasks[2].waitObj == nil)
        let s43CSV = waitSampleCSV(s43, scan: mon.scan, exportedAt: Date())
        precondition(s43CSV.contains("rdy_pct") && s43CSV.contains("wait_obj") && s43CSV.contains("0x117dd5710"))
        let s43JSON = waitSampleJSON(s43, scan: mon.scan, exportedAt: Date())
        precondition(s43JSON.contains("\"mode\" : \"state43\"") && s43JSON.contains("\"avg_rdy\"") && s43JSON.contains("0x117dd5710"))
        precondition((try? JSONSerialization.jsonObject(with: Data(s43JSON.utf8))) != nil)
        let hwDuty = parseHWStatus(["HW gpu_ok=1 gpu_dev=mem gpu_idle=4095 gpu_chip=0 gpu_model=853 npu_ok=1 dsp_dev=mem psumon=524296 cnn_ctrl1=1 samples=1500 ms=3002 gpu_busy_pct=18.5 npu_busy_pct=42.3 dsp0_busy_pct=12.0 dsp1_busy_pct=0.0 dsp_busy_pct=12.0"])
        precondition(hwDuty?.samples == 1500 && hwDuty?.gpuBusyPct == 18.5 && hwDuty?.npuBusyPct == 42.3 && hwDuty?.dspBusyPct == 12.0)
        mon.waitStates = s43
        try render(WaitAnalysisView(monitor: mon).frame(width: 1100), "wait-analysis.png")
        try render(Detail(monitor: mon).frame(width: 1100), "detail-accelerators.png")
        print("PASS wait/state43 sampling + wobj + HW duty-cycle parse, export CSV/JSON, off-CPU=100−busy, wait view render")
    }

    @MainActor static func testCoreBreakdown() throws {
        let fixture = URL(fileURLWithPath: "sd-fixture/real-scan-20261217-195549.csv")
        let text = try String(contentsOf: fixture, encoding: .utf8)
        guard let windows = parseTaskLog(text), let rows = windows.first?.rows else { throw Failure("fixture") }
        let cores = coreTaskBreakdown(rows, topN: 10)
        precondition(cores.count == 3)
        let c0 = cores[0], c1 = cores[1], c2 = cores[2]
        precondition(c0.totalTasks == 242 && c0.idle?.name == "TSK1002")
        precondition(abs((c0.idleBusy ?? 0) - 61.325) < 0.01 && abs((c0.busy ?? 0) - 38.675) < 0.01)
        precondition(c0.top.count == 10 && c0.top.first?.name == "TSK1042" && abs((c0.top.first?.busy ?? 0) - 14.189) < 0.01)
        precondition(c0.restCount == 231 && abs(c0.restBusy - 1.609) < 0.01 && abs(c0.gap - 3.375) < 0.01)
        precondition(c1.totalTasks == 141 && c1.idle?.name == "TSK2003" && c1.top.first?.name == "ISPBM0")
        precondition(c1.restCount == 130 && abs(c1.gap - 0.328) < 0.01)
        precondition(c2.totalTasks == 120 && c2.idle?.name == "TSK4004" && c2.top.first?.name == "TSK4304")
        precondition(c2.restCount == 109 && abs(c2.gap - 1.849) < 0.01)
        precondition(taskRoleHint(c0.top[0]).contains("主事件循环") && taskRoleHint(c0.top[1]).contains("raw 文件") && taskRoleHint(c2.top[0]).contains("菜单"))
        precondition(taskRoleHint(c2.top[1]).contains("postboot1") && taskRoleHint(c2.top[1]).contains("图形"))
        try render(CoreTaskBreakdownView(rows: rows).frame(width: 732), "core-task-breakdown.png")
        try render(CoreTaskBreakdownView(rows: rows, initialPage: 1).frame(width: 732), "core-task-page2.png")
        try render(CoreTaskBreakdownView(rows: rows, initialPage: 2).frame(width: 732), "core-task-page3.png")
        print("PASS per-core task breakdown: CPU0 242 / CPU1 141 / CPU2 120 tasks, Top10 + rest + gap match, 3 pages")
    }

    @MainActor static func testGrouping() throws {
        let fixture = URL(fileURLWithPath: "sd-fixture/real-scan-20261217-195549.csv")
        let text = try String(contentsOf: fixture, encoding: .utf8)
        guard let windows = parseTaskLog(text), windows.count == 1, windows[0].rows.count == 508 else {
            throw Failure("real-scan fixture parse failed")
        }
        let rows = windows[0].rows
        func group(_ name: String) -> TaskGroup { classifyTask(rows.first { $0.name == name }!) }
        precondition(group("TSK1002") == .idle && group("TSK1042") == .mainFrame)
        precondition(group("IAFPTSK") == .afAI && group("ISPFAM0") == .afAI)
        precondition(group("ISPBCMN") == .isp && group("B2B0M") == .isp && group("IPUM0") == .isp)
        precondition(group("SEN_M") == .sensor && group("VIFPVL0") == .display)
        precondition(group("GPUS000") == .gpu && group("AUD_IN") == .audio)
        precondition(group("IPCUS0") == .ipc && group("PERTI02") == .periph && group("JPEG") == .periph)
        precondition(group("TSK4304") == .anonymous)

        let bd = groupBreakdown(rows)
        func stat(_ g: TaskGroup) -> GroupStat { bd.groups.first { $0.group == g } ?? GroupStat(group: g, coreBusy: [0,0,0], total: 0, share: 0, taskCount: 0, top: []) }
        precondition(abs(stat(.mainFrame).total - 27.60) < 0.15, "mainFrame \(stat(.mainFrame).total)")
        precondition(abs(stat(.isp).total - 28.73) < 0.2, "isp \(stat(.isp).total)")
        precondition(abs(stat(.anonymous).total - 31.96) < 0.2, "anon \(stat(.anonymous).total)")
        precondition(abs(stat(.afAI).total - 1.97) < 0.05, "afai \(stat(.afAI).total)")
        precondition(abs(stat(.display).total - 1.56) < 0.05)
        precondition(abs(stat(.sensor).total - 0.68) < 0.05)
        precondition(abs(bd.idle.total - 200.59) < 0.15, "idle \(bd.idle.total)")
        precondition(abs((bd.coreBusy[0] ?? 0) - 38.67) < 0.05)
        precondition(abs((bd.coreBusy[1] ?? 0) - 14.36) < 0.05)
        precondition(abs((bd.coreBusy[2] ?? 0) - 46.38) < 0.05)
        precondition(abs((bd.unattributed[0] ?? 0) - 3.38) < 0.05)
        precondition(abs((bd.unattributed[1] ?? 0) - 0.33) < 0.05)
        precondition(abs((bd.unattributed[2] ?? 0) - 1.85) < 0.05)
        let shareSum = bd.groups.reduce(0) { $0 + $1.share }
        precondition(abs(shareSum - 100) < 0.05, "share sum \(shareSum)")
        precondition(stat(.mainFrame).top.first?.name == "TSK1042")
        precondition(stat(.afAI).top.first?.name == "IAFPTSK")
        try render(GroupBreakdownView(rows: rows).frame(width: 732), "group-breakdown.png")
        try render(TaskReplay(windows: windows).frame(width: 732), "replay-real-scan.png")
        print("PASS functional grouping: idle=200.59, main=27.60, isp=28.73, anon=31.96, afAI=1.97, core gaps match")
    }

    static func testSDHelpers() throws {
        let fm = FileManager.default
        let base = fm.temporaryDirectory.appendingPathComponent("camtop-sd-test-\(UUID().uuidString)")
        let vol = base.appendingPathComponent("vol")
        let out = base.appendingPathComponent("out")
        try fm.createDirectory(at: vol, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: base) }
        let made = try sdPreparePlaceholders(at: vol, liveMB: 1, taskMB: 1, force: true)
        precondition(made.count == 2)
        let size = 1024 * 1024
        let fixture = URL(fileURLWithPath: "sd-fixture")
        let liveData = try Data(contentsOf: fixture.appendingPathComponent("CamTop-SD实时-fixture.csv"))
        let taskData = try Data(contentsOf: fixture.appendingPathComponent("CamTop-SD任务-fixture.csv"))
        precondition(liveData.count < size && taskData.count < size)
        try (liveData + Data(count: size - liveData.count)).write(to: vol.appendingPathComponent("CAMRECL.BIN"))
        try (taskData + Data(count: size - taskData.count)).write(to: vol.appendingPathComponent("CAMRECT.BIN"))
        let imported = try sdImportLogs(from: vol, into: out, stamp: "t")
        precondition(imported.count == 2)
        let liveText = try String(contentsOf: imported.first { $0.lastPathComponent.contains("实时") }!, encoding: .utf8)
        precondition(parseLiveLog(liveText)?.rows.count == 100)
        let taskText = try String(contentsOf: imported.first { $0.lastPathComponent.contains("任务") }!, encoding: .utf8)
        precondition(parseTaskLog(taskText)?.count == 10)
        let badDir = base.appendingPathComponent("bad")
        try fm.createDirectory(at: badDir, withIntermediateDirectories: true)
        try Data("wrong,header\n".utf8).write(to: badDir.appendingPathComponent("CAMRECL.BIN"))
        precondition((try? sdImportLogs(from: badDir, into: out, stamp: "bad")) == nil)
        let guardDir = base.appendingPathComponent("guard")
        try fm.createDirectory(at: guardDir, withIntermediateDirectories: true)
        try Data([0]).write(to: guardDir.appendingPathComponent("CAMRECL.BIN"))
        precondition((try? sdPreparePlaceholders(at: guardDir, liveMB: 1, taskMB: 1, force: false)) == nil)
        print("PASS SD helpers: prepare, padded import, header rejection, overwrite guard")
    }

    static func testLinuxDetail() throws {
        let oldLines = ["cpu 1 2 3 4 5 6 7 8 0 0", "MemTotal: 1000 kB", "MemFree: 200 kB", "MemAvailable: 600 kB",
                        "Buffers: 10 kB", "Cached: 300 kB", "SwapTotal: 0 kB", "SwapFree: 0 kB", "CmaFree: 16 kB",
                        "0.50 0.40 0.30 1/48 1234", "100.00 40.00"]
        let newLines = ["cpu 11 2 10 74 15 7 9 8 2 1", "MemTotal: 1000 kB", "MemFree: 180 kB", "MemAvailable: 500 kB",
                        "Buffers: 12 kB", "Cached: 310 kB", "SwapTotal: 0 kB", "SwapFree: 0 kB", "CmaFree: 24 kB",
                        "1.25 0.80 0.60 2/50 5678", "101.00 40.00"]
        let a = try Snapshot(lines: oldLines), b = try Snapshot(lines: newLines)
        let r = try b.compared(to: a)
        precondition(r.cpu == 20 && r.memory == 50)
        precondition(r.load1 == 1.25 && r.load5 == 0.80 && r.load15 == 0.60)
        precondition(r.running == 2 && r.threads == 50 && r.uptime == 101.0)
        precondition(r.memValue("Cached") == 310 && r.memValue("Buffers") == 12 && r.memValue("MemFree") == 180 && r.memValue("CmaFree") == 24)
        let noLoad = "cpu 1 2 3 4 5 6 7 8 0 0"
        let s = try Snapshot(lines: [noLoad] + ["MemTotal: 1000 kB", "MemAvailable: 600 kB"])
        precondition(s.stats.load1 == nil && s.stats.threads == nil)
        print("PASS detailed Linux stats: memory keys, loadavg, uptime, optional fields")
    }

    static func hexDump(_ bytes: [UInt8]) -> String { bytes.map { String(format: "%02x", $0) }.joined() }
    static func hexLine(_ value: UInt64) -> String {
        let bytes = (0..<8).map { UInt8((value >> (8 * UInt64($0))) & 0xff) }
        return hexDump(bytes)
    }
    static func odLines(_ bytes: [UInt8]) -> [String] {
        stride(from: 0, to: bytes.count, by: 16).map { i in
            " " + bytes[i..<min(i + 16, bytes.count)].map { String(format: "%02x", $0) }.joined(separator: " ")
        }
    }
    static func gzip(_ data: Data) throws -> Data {
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/gzip")
        task.arguments = ["-c"]
        let input = Pipe(), output = Pipe()
        task.standardInput = input; task.standardOutput = output; task.standardError = FileHandle.nullDevice
        try task.run()
        input.fileHandleForWriting.write(data)
        try? input.fileHandleForWriting.close()
        let result = output.fileHandleForReading.readDataToEndOfFile()
        task.waitUntilExit()
        precondition(task.terminationStatus == 0)
        return result
    }

    static func testScan() throws -> Scan {
        func build(_ idle: (UInt32, UInt32, UInt32), _ busy: UInt32, wrap: Bool, renamed: Bool, clock: [UInt64]) -> PoolFrame {
            var p = PoolBuilder()
            for i in 0..<PoolFrame.slotCount {
                p.task(i, "TSK\(i + 3)", aff: UInt32([1, 2, 4][i % 3]), pri: 10, a: 0, b: 0)
            }
            p.task(128, "TSK1002", aff: 1, pri: 125, a: idle.0, b: 0)
            p.task(129, "TSK2003", aff: 2, pri: 125, a: idle.1, b: 0)
            p.task(130, "TSK4004", aff: 4, pri: 125, a: idle.2, b: 0)
            p.task(135, "ISPBUSY", aff: 1, pri: 20, a: busy, b: 0)
            p.task(200, "WRAPTASK", aff: 2, pri: 30, a: wrap ? 4 : 0xFFFFFFFE, b: wrap ? 0x10 : 0xFFFFFFF0)
            p.task(300, renamed ? "NEWNAME" : "GONETASK", aff: 4, pri: 40, a: renamed ? 80 : 50, b: 0)
            p.u32(400, 0x10, 0x02000099)  // invalid TID shape, must be excluded
            return PoolFrame(clock: clock, bytes: p.bytes)
        }
        let old = build((1000, 1000, 1000), 100, wrap: false, renamed: false, clock: [1000, 1060])
        let new = build((1515, 1000, 1000), 500, wrap: true, renamed: true, clock: [1970, 2090])
        let scan = try scanTasks(old, new, seconds: 10)
        precondition(scan.rows.count == 507 && scan.clock == 1000)
        func row(_ name: String) -> TaskRow { scan.rows.first { $0.name == name }! }
        precondition(row("TSK1002").busy! == 51.5 && row("TSK1002").idle)
        precondition(row("ISPBUSY").busy! == 40)
        let wrap = row("WRAPTASK")
        precondition(wrap.a == 6 && wrap.b == 32 && abs(wrap.busy! - 3.8) < 0.001)
        precondition(row("TSK2003").busy == 0)
        let gone = scan.rows.first { $0.id == 300 }!
        precondition(gone.name == "NEWNAME" && gone.stale && gone.busy == nil)
        precondition(abs(scan.coverage[0] - 91.5) < 0.01 && abs(scan.coverage[1] - 3.8) < 0.01 && scan.coverage[2] == 0)
        precondition(scan.coreBusy[0] == 48.5 && scan.idleBusy[0] == 51.5)
        precondition(scan.linux == nil)
        let csv = scanCSV(scan)
        precondition(csv.utf8.prefix(3).elementsEqual([0xEF, 0xBB, 0xBF]) && csv.split(separator: "\n").count == 508)
        let header = csv.split(separator: "\n").first!.dropFirst(1).split(separator: ",").map(String.init)
        let firstRow = csv.split(separator: "\n")[1].split(separator: ",", omittingEmptySubsequences: false)
        precondition(firstRow.count == header.count)

        // Linux stats carried through a pool frame -> pool frame comparison
        func linux(_ ticks: [Int64], avail: Int, load: Double, uptime: Double) -> LinuxStats {
            LinuxStats(lines: ["cpu " + ticks.map(String.init).joined(separator: " ") + " 0 0",
                               "MemTotal: 1000 kB", "MemFree: 200 kB", "MemAvailable: \(avail) kB",
                               "Cached: 300 kB", "CmaFree: 16 kB",
                               "\(load) 0.40 0.30 1/48 1234", "\(uptime) 40.00"])!
        }
        let oldL = PoolFrame(clock: [1000, 1060], bytes: old.bytes, linux: linux([1, 2, 3, 4, 5, 6, 7, 8], avail: 600, load: 0.50, uptime: 100))
        let newL = PoolFrame(clock: [1970, 2090], bytes: new.bytes, linux: linux([11, 2, 10, 74, 15, 7, 9, 8], avail: 500, load: 1.25, uptime: 101))
        let scanL = try scanTasks(oldL, newL, seconds: 10)
        precondition(scanL.linux?.cpu == 20 && scanL.linux?.memory == 50 && scanL.linux?.load1 == 1.25)

        let frame = try Console.decode(["CTK", hexLine(1000)] + odLines(old.bytes) + [hexLine(1060)])
        precondition(frame.clock == [1000, 1060] && frame.bytes == old.bytes && frame.linux == nil)
        let frameWithLinux = try Console.decode(["cpu 1 2 3 4 5 6 7 8 0 0", "MemTotal: 1000 kB", "MemAvailable: 600 kB",
                                                 "0.50 0.40 0.30 1/48 1234", "100.00 40.00", "CTK",
                                                 hexLine(1000)] + odLines(old.bytes) + [hexLine(1060)])
        precondition(frameWithLinux.linux?.total == 1000 && frameWithLinux.linux?.load1 == 0.50)
        let real = try Data(contentsOf: URL(fileURLWithPath: "../../emuirq/sysmem_frame2.bin"))
        let start = 0x417D_7D000 - 0x4146_4EE20
        let slice = real.subdata(in: start..<start + PoolFrame.pages * 4096)
        let gz = try Console.decode(["CTK", hexLine(34543)] + odLines([UInt8](try gzip(slice))) + [hexLine(34543)])
        precondition(gz.bytes == [UInt8](slice))
        precondition(gz.u32(PoolFrame.offset + 128 * PoolFrame.slotSize + 0x10) == 0x01000083)
        precondition(String(decoding: gz.bytes[(PoolFrame.offset + 128 * PoolFrame.slotSize + 0x140)..<(PoolFrame.offset + 128 * PoolFrame.slotSize + 0x147)], as: UTF8.self) == "TSK1002")
        precondition(gz.u32(PoolFrame.offset + 128 * PoolFrame.slotSize + 0x108) == 16998)
        var tcbData = Data()
        for base in RTOSSample.bases {
            let slot = Int((base - (PoolFrame.basePA + UInt64(PoolFrame.offset))) / UInt64(PoolFrame.slotSize))
            let off = PoolFrame.offset + slot * PoolFrame.slotSize
            tcbData.append(contentsOf: gz.bytes[off..<(off + 0x150)])
        }
        try RTOSSample.verifyTCBs(tcbData)
        var bad = tcbData
        bad[0x140] = 0x58
        precondition((try? RTOSSample.verifyTCBs(bad)) == nil)
        precondition((try? Console.decode(["CTK", hexLine(1000), hexLine(1060)])) == nil)
        precondition((try? Console.decode(["CTK", hexLine(1060)] + odLines(old.bytes) + [hexLine(1000)])) == nil)
        precondition((try? Console.decode(["CTK", hexLine(1000), "000102", hexLine(1060)])) == nil)
        print("PASS pool decode/gzip, real layout, TCB identity, lane wrap, stale row, coverage, Linux stats, CSV header")
        return scan
    }

    static func testLogs(_ scan: Scan) throws -> (LiveLog, [TaskLogWindow]) {
        // Task log round-trip
        let taskText = taskLogCSV(windows: [(id: 1, scan: scan), (id: 2, scan: scan)])
        guard let windows = parseTaskLog(taskText) else { throw Failure("task log parse failed") }
        precondition(windows.count == 2 && windows[0].id == 1 && windows[0].rows.count == 507)
        precondition(windows[0].rows.first { $0.name == "ISPBUSY" }?.busy == 40)
        precondition(windows[0].rows.first { $0.name == "TSK1002" }?.idle == true)
        precondition(windows[0].rows.first { $0.id == 300 }?.stale == true)
        let averaged = averageRows(windows)
        precondition(averaged.count == 507 && averaged.first { $0.name == "ISPBUSY" }?.busy == 40)
        let empty = taskLogCSV(windows: [])
        precondition(parseTaskLog(empty)?.isEmpty == true)

        // Live log round-trip
        let rtosSample = try RTOSSample(lines: lines(RTOSSample.counters, [2000, 500, 250, 750, 2030]))
        let r = Reading(cpu: 12.3, available: 600, total: 1000, load1: 0.5, load5: 0.4, load15: 0.3,
                        running: 1, threads: 48, uptime: 123.4,
                        mem: ["MemTotal": 1000, "MemAvailable": 600, "MemFree": 200, "Buffers": 50,
                              "Cached": 300, "SwapTotal": 0, "SwapFree": 0, "AnonPages": 100, "Slab": 20, "CmaFree": 16])
        let sample = LiveSample(time: Date(), reading: r, rtos: rtosSample, rates: [50, 75, 25], note: "每核估算 · 本轮时钟 +1000")
        let liveText = liveCSV([sample, sample])
        guard let live = parseLiveLog(liveText) else { throw Failure("live log parse failed") }
        precondition(live.rows.count == 2)
        let row = live.rows[0]
        precondition(row.linuxBusy == 12.3 && row.linuxMem == 40 && row.rtos == [50, 75, 25])
        precondition(row.idle == [500, 250, 750] && row.load1 == 0.5 && row.threads == 48)
        precondition(row.memAvail == 600 && row.memTotal == 1000 && row.time != nil)
        let headerCols = liveLogHeader.split(separator: ",").count
        let rowCols = liveText.split(separator: "\n")[1].split(separator: ",", omittingEmptySubsequences: false).count
        precondition(rowCols == headerCols)
        print("PASS task log round-trip, average over windows, live log round-trip, column counts")
        return (live, windows)
    }

    static let ids: [UInt64] = [0xffffffff01000083, 0x323030314b5354, 1, 0xffffffff01000084, 0x333030324b5354, 2, 0xfffdffff01000085, 0x343030344b5354, 4]
    static func lines(_ addresses: [UInt64], _ values: [UInt64]) -> [String] {
        zip(addresses, values).map { String(format: "Read at address  0x%llX (0x7f8ec305a0): 0x%016llX", $0, $1) }
    }
    static func testCounters() throws {
        try RTOSSample.verify(lines(RTOSSample.identity, ids))
        let wrongID = Array(ids.dropLast()) + [UInt64(1)]
        precondition((try? RTOSSample.verify(lines(RTOSSample.identity, wrongID))) == nil)
        func sample(_ t: UInt64, _ x: UInt64, _ y: UInt64, _ z: UInt64, _ lag: UInt64 = 4) throws -> RTOSSample {
            try RTOSSample(lines: lines(RTOSSample.counters, [t, x, y, z, t + lag]))
        }
        var w = RTOSWindow()
        w.accept(try sample(1000, 0, 0, 0), at: 1)
        w.accept(try sample(2000, 500, 250, 750), at: 2)
        precondition(w.rates.allSatisfy { $0 == nil })
        w.accept(try sample(3000, 1000, 500, 750 + (750 << 32)), at: 3)
        precondition(w.rates == [50, 75, 25])
        w.accept(try sample(4000, 1000, 750, 100), at: 4)
        precondition(w.rates == [nil, 75, nil])
        w.accept(try sample(5000, 2300, 900, 500, 180), at: 5)
        precondition(w.rates.allSatisfy { $0 == nil })
        for t in 6...8 { w.accept(try sample(5000, 2300, 900, 500), at: Double(t)) }
        precondition(w.shouldStop && w.rates.allSatisfy { $0 == nil })
        print("PASS RTOS identity, split fields, two windows, freeze, reset, skew and stale clock")
    }
    static func serialTest() throws {
        var master: Int32 = 0, slave: Int32 = 0
        guard openpty(&master, &slave, nil, nil, nil) == 0, let name = ttyname(slave) else { throw Failure("openpty failed") }
        let path = String(cString: name)
        defer { close(slave) }
        let console = try Console(path: path, toolData: nil, skipToolCheck: true)
        let port = master
        DispatchQueue.global().async {
            let idleCmd = "/tmp/readmem tick"
            let identCmd = "/tmp/readmem hex /dev/exmem 0 0x417d87ab0 0x150; /tmp/readmem hex /dev/exmem 0 0x417d87c00 0x150; /tmp/readmem hex /dev/exmem 0 0x417d87d50 0x150"
            for i in 0..<5 {
                var command = ""
                while !command.hasSuffix("\r") {
                    var byte: UInt8 = 0
                    guard read(port, &byte, 1) == 1 else { return }
                    command.append(Character(UnicodeScalar(byte)))
                }
                let key = command.split(separator: ";")[1].dropFirst(" echo CT'B'".count)
                let body = i == 0 ? identCmd : idleCmd
                precondition(command == "echo; echo CT'B'\(key); \(body); echo CT'E'\(key)\r")
                let echo = i == 3 ? "# \r\n" : "# " + command + "\nCTBwrong\r\nCTEwrong\r\n"
                var reply = "CTB\(key)\r\n"
                if i == 0 {
                    var p = PoolBuilder()
                    for n in 0..<PoolFrame.slotCount { p.task(n, "TSK\(n + 3)", aff: UInt32([1, 2, 4][n % 3]), pri: 10, a: 0, b: 0) }
                    p.task(128, "TSK1002", aff: 1, pri: 125, a: 100, b: 0)
                    p.task(129, "TSK2003", aff: 2, pri: 125, a: 100, b: 0)
                    p.task(130, "TSK4004", aff: 4, pri: 125, a: 100, b: 0)
                    for base in RTOSSample.bases {
                        let slot = Int((base - (PoolFrame.basePA + UInt64(PoolFrame.offset))) / UInt64(PoolFrame.slotSize))
                        let off = PoolFrame.offset + slot * PoolFrame.slotSize
                        let bytes = Array(p.bytes[off..<(off + 0x150)])
                        for j in stride(from: 0, to: bytes.count, by: 64) {
                            reply += hexDump(Array(bytes[j..<min(j + 64, bytes.count)])) + "\r\n"
                        }
                    }
                } else {
                    let n = i - 1
                    let proc = "cpu  \(n * 5) 0 0 \(n * 95) 0 0 0 0 0 0\r\nMemTotal: 1000 kB\r\nMemFree: 123 kB\r\nMemAvailable: 500 kB\r\nCached: 300 kB\r\n0.50 0.40 0.30 1/48 1234\r\n100.00 40.00\r\nCTK\r\n"
                    let clock = UInt64(1000 * (n + 1))
                    let idle = n == 0 ? [500, 250, 750] : n == 1 ? [1000, 500, 1500] : [1500, 750, 2250]
                    let vals = [hexLine(clock), hexLine(UInt64(idle[0])), hexLine(UInt64(idle[1])), hexLine(UInt64(idle[2])), hexLine(clock)]
                    reply += proc + vals.joined(separator: "\r\n") + "\r\n"
                }
                reply += "CTE\(key)\r\n# "
                for byte in (echo + (i == 4 ? "" : reply)).utf8 {
                    var b = byte
                    guard write(port, &b, 1) == 1 else { return }
                }
            }
        }
        let s1 = try console.sample()
        precondition(s1.rtos?.idle == [500, 250, 750] && s1.rtos?.before == 1000 && s1.rtos?.after == 1000)
        let s2 = try console.sample()
        let second = try s2.compared(to: s1)
        precondition(second.cpu == 5 && second.memory == 50)
        precondition(second.load1 == 0.50 && second.threads == 48 && second.memValue("Cached") == 300)
        precondition(s2.rtos?.idle == [1000, 500, 1500] && s2.rtos?.before == 2000)
        let s3 = try console.sample()
        precondition(s3.rtos?.before == 3000 && s3.rtos?.idle == [1500, 750, 2250])
        var w = RTOSWindow()
        w.accept(s1.rtos!, at: 1)
        w.accept(s2.rtos!, at: 2)
        precondition(w.rates.allSatisfy { $0 == nil })
        w.accept(s3.rtos!, at: 3)
        precondition(w.rates == [50, 75, 25])
        precondition((try? console.sample(timeout: 0.25)) == nil)
        close(master)
        precondition((try? console.sample()) == nil)
        print("PASS pseudo-terminal: readmem frames, TCB identity, CTK sample parse, rates, echo-only timeout, unplug")
    }
}
