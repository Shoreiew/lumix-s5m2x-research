import Foundation

/// Read-only live verification of the CamTop collector against the real camera
/// (normal mode, console 04DA:2380). Sends only /proc reads, devmem2 reads and
/// the dd/gzip/od task-table dump. Writes no camera memory.
@main struct RealCheck {
    static func main() async {
        do {
            let port = try cameraPort()
            print("port:", port)
            let console = try Console(path: port)

            let s0 = try console.sample()
            print("sample0 ticks:", s0.stats.ticks, "load:", s0.stats.load1 ?? -1,
                  "threads:", s0.stats.threads ?? -1, "uptime:", s0.stats.uptime ?? -1,
                  "memKeys:", s0.stats.mem.keys.sorted().joined(separator: ","),
                  "idle:", s0.rtos?.idle ?? [], "clock:", s0.rtos?.before ?? 0, "->", s0.rtos?.after ?? 0)
            try await Task.sleep(until: .now + .seconds(2), clock: .continuous)
            let s1 = try console.sample()
            let r = try s1.compared(to: s0)
            print(String(format: "sample1: cpu %.1f%% mem %.1f%% avail %d/%d load %.2f uptime %.1f threads %d",
                         r.cpu, r.memory, r.available, r.total, r.load1 ?? -1, r.uptime ?? -1, r.threads ?? -1))
            print("sample1 idle:", s1.rtos?.idle ?? [], "clock:", s1.rtos?.before ?? 0, "->", s1.rtos?.after ?? 0)

            let ta = ProcessInfo.processInfo.systemUptime
            let a = try console.poolFrame()
            let ta1 = ProcessInfo.processInfo.systemUptime
            print(String(format: "poolA %.2fs bytes %d clock %@ linuxTotal %@", ta1 - ta, a.bytes.count,
                         "\(a.clock)", a.linux?.total.description ?? "nil"))
            try await Task.sleep(until: .now + .seconds(5), clock: .continuous)
            let tb = ProcessInfo.processInfo.systemUptime
            let b = try console.poolFrame()
            let tb1 = ProcessInfo.processInfo.systemUptime
            print(String(format: "poolB %.2fs bytes %d clock %@", tb1 - tb, b.bytes.count, "\(b.clock)"))
            let scan = try scanTasks(a, b, seconds: tb1 - tb + 5, started: Date(), ended: Date())
            print(String(format: "scan: clock +%.0f rows %d linux %@ coreBusy %@ idleBusy %@ coverage %@",
                         scan.clock, scan.rows.count, scan.linux?.cpu.description ?? "nil",
                         "\(scan.coreBusy)", "\(scan.idleBusy)", "\(scan.coverage)"))
            for row in scan.rows.sorted(by: { ($0.busy ?? -1) > ($1.busy ?? -1) }).prefix(18) {
                print(String(format: "  %-8@ TID %3d core %@ pri %3d busy %@ a=%llu b=%llu idle=%@",
                             row.name as NSString, row.tid & 0xFFFF,
                             (row.core.map { "CPU\($0)" } ?? (row.multi ? "multi" : "-")) as NSString,
                             row.pri, (row.busy.map { String(format: "%.2f%%", $0) } ?? "—") as NSString,
                             row.a, row.b, (row.idle ? "yes" : "no") as NSString))
            }
            let dir = camTopLogDirectory()
            let taskURL = dir.appendingPathComponent("real-scan-\(fileStamp()).csv")
            try taskLogCSV(windows: [(id: 1, scan: scan)]).write(to: taskURL, atomically: true, encoding: .utf8)
            print("saved:", taskURL.path)
        } catch {
            print("ERROR:", error.localizedDescription)
            exit(1)
        }
    }
}
