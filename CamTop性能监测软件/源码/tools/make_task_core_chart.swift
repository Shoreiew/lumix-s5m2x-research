#!/usr/bin/env swift
// Per-core task attribution infographic from a CamTop task scan CSV.
// usage: make_task_core_chart.swift <scan.csv> <out.png>
import Foundation
import AppKit
import CoreGraphics

let args = CommandLine.arguments
let csvPath = args.count > 1 ? args[1] : NSString(string: "~/CamTop记录/real-scan-20261217-195549.csv").expandingTildeInPath
let outPath = args.count > 2 ? args[2] : "task-by-core.png"

let raw = try String(contentsOfFile: csvPath, encoding: .utf8)
var lines = raw.components(separatedBy: .newlines).filter { !$0.isEmpty }
let header = lines.removeFirst().replacingOccurrences(of: "\u{FEFF}", with: "").split(separator: ",").map(String.init)
var col: [String: Int] = [:]
for (i, h) in header.enumerated() { col[h] = i }

struct Row {
    let tid: Int, name: String, core: String, pri: Int, busy: Double, idle: Bool, entry: String, used: String, size: String
}
func field(_ p: [String], _ k: String) -> String { guard let i = col[k], i < p.count else { return "" }; return p[i] }
var rows: [Row] = []
for l in lines {
    let p = l.split(separator: ",", omittingEmptySubsequences: false).map(String.init)
    guard p.count > 10, let tid = Int(field(p, "TID")), let pri = Int(field(p, "priority")), let busy = Double(field(p, "busy_pct")) else { continue }
    rows.append(Row(tid: tid, name: field(p, "name"), core: field(p, "core"), pri: pri, busy: busy,
                    idle: field(p, "idle") == "1", entry: field(p, "entry"), used: field(p, "stack_used"), size: field(p, "stack_size")))
}
guard rows.count > 100 else { fatalError("not a task scan") }

let window = lines.isEmpty ? "" : ""
_ = window
let scanName = (csvPath as NSString).lastPathComponent

// role text (evidence-based; anonymous tasks explicitly marked)
let roles: [String: String] = [
    "TSK1042": "主控/帧（AF 决策链，577）", "TSK1043": "主控/帧（AF 决策链，577）",
    "TSK1019": "主控/帧（AF 决策链，577）", "TSK1021": "主控/帧（577 同组）", "TSK1022": "主控/帧（577 同组）",
    "TSK1157": "匿名（未归类）", "TSK1149": "匿名（未归类）", "TSK1113": "匿名（未归类）", "TSK1064": "匿名（未归类）",
    "TSK4304": "匿名（菜单/UI 待证）", "TSK4285": "图形/显示（postboot1）",
    "TSK2266": "匿名（未归类）", "TSK2262": "匿名（未归类）",
    "ISPBM0": "ISP Bayer 主控", "ISPBM1": "ISP Bayer 主控", "ISPBCMN": "ISP Bayer 通用",
    "ISPFS0": "ISP 固定模式", "ISPFS1": "ISP 固定模式", "ISPCMNG": "ISP 配置管理",
    "VIFPVL0": "显示/取景 PVL0", "R2Y0": "ISP 前端 RGB→YUV", "RSZIN": "ISP 后端缩放输入",
    "IAFPTSK": "AF 回调 worker（正常不跑）", "IAOPTSK": "AI/对象检测 worker", "PERTI02": "外设中断任务",
]
let colors: [String: (CGFloat, CGFloat, CGFloat)] = [
    // main/frame (amber)
    "TSK1042": (0.85, 0.47, 0.02), "TSK1043": (0.96, 0.62, 0.04), "TSK1019": (0.98, 0.75, 0.14),
    "TSK1021": (0.99, 0.84, 0.30), "TSK1022": (0.99, 0.90, 0.55),
    // anonymous (purple family)
    "TSK1157": (0.49, 0.23, 0.93), "TSK1149": (0.58, 0.34, 0.96), "TSK1113": (0.66, 0.44, 0.99), "TSK1064": (0.76, 0.60, 1.0),
    "TSK4304": (0.43, 0.16, 0.85), "TSK4285": (0.58, 0.34, 0.96), "TSK2266": (0.43, 0.16, 0.85), "TSK2262": (0.58, 0.34, 0.96),
    // ISP (blue family)
    "ISPBM0": (0.11, 0.31, 0.85), "ISPBM1": (0.15, 0.39, 0.92), "ISPBCMN": (0.11, 0.31, 0.85),
    "ISPFS0": (0.15, 0.39, 0.92), "ISPFS1": (0.24, 0.48, 0.98), "R2Y0": (0.24, 0.48, 0.98),
    "RSZIN": (0.58, 0.77, 0.99), "ISPCMNG": (0.58, 0.77, 0.99),
    // display / AF-AI / peripheral
    "VIFPVL0": (0.05, 0.58, 0.53), "IAFPTSK": (0.86, 0.15, 0.47), "IAOPTSK": (0.96, 0.45, 0.71),
    "PERTI02": (0.40, 0.64, 0.05),
]
func taskColor(_ name: String) -> NSColor {
    if let c = colors[name] { return NSColor(calibratedRed: c.0, green: c.1, blue: c.2, alpha: 1) }
    return NSColor(calibratedRed: 0.80, green: 0.83, blue: 0.87, alpha: 1)
}

struct CoreData {
    let core: String, idx: Int, title: String, accent: NSColor
    let total: Int, idleName: String, idle: Double, busy: Double
    let top: [Row], rest: Double, gap: Double, restCount: Int
    var nonidleSum: Double { top.reduce(0) { $0 + $1.busy } + rest }
}
func coreData(_ core: String, _ idx: Int, accent: NSColor) -> CoreData {
    let g = rows.filter { $0.core == core }
    let idleRow = g.first { $0.idle }!
    let non = g.filter { !$0.idle }.sorted { $0.busy > $1.busy }
    let top = Array(non.prefix(8))
    let rest = non.dropFirst(8).reduce(0) { $0 + $1.busy }
    let idle = idleRow.busy
    return CoreData(core: core, idx: idx, title: core, accent: accent, total: g.count, idleName: idleRow.name,
                    idle: idle, busy: 100 - idle, top: top, rest: rest, gap: max(0, 100 - idle - top.reduce(0) { $0 + $1.busy } - rest),
                    restCount: max(0, non.count - 8))
}
let amber = NSColor(calibratedRed: 0.85, green: 0.47, blue: 0.02, alpha: 1)
let blue = NSColor(calibratedRed: 0.15, green: 0.39, blue: 0.92, alpha: 1)
let purple = NSColor(calibratedRed: 0.49, green: 0.23, blue: 0.93, alpha: 1)
let cores = [coreData("CPU0", 0, accent: amber), coreData("CPU1", 1, accent: blue), coreData("CPU2", 2, accent: purple)]
let multiCount = rows.filter { $0.core == "multi" }.count
let multiBusy = rows.filter { $0.core == "multi" }.reduce(0) { $0 + $1.busy }
let idleTotal = cores.reduce(0) { $0 + $1.idle }
let busyTotal = cores.reduce(0) { $0 + $1.busy }

// ---------- drawing ----------
let W: CGFloat = 1600, H: CGFloat = 1024
let cs = CGColorSpaceCreateDeviceRGB()
guard let cg = CGContext(data: nil, width: Int(W), height: Int(H), bitsPerComponent: 8, bytesPerRow: 0,
                         space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { fatalError("ctx") }
cg.translateBy(x: 0, y: H); cg.scaleBy(x: 1, y: -1)
let nsctx = NSGraphicsContext(cgContext: cg, flipped: true)
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = nsctx
cg.interpolationQuality = .high
cg.setShouldAntialias(true)

func rgb(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> NSColor { NSColor(calibratedRed: r, green: g, blue: b, alpha: a) }
let bg = rgb(0.957, 0.965, 0.980)
let ink = rgb(0.063, 0.094, 0.161)
let ink2 = rgb(0.18, 0.24, 0.33)
let sub = rgb(0.39, 0.45, 0.55)
let border = rgb(0.886, 0.910, 0.941)
let idleColor = rgb(0.898, 0.914, 0.937)
let restColor = rgb(0.816, 0.839, 0.867)
let gapColor = rgb(0.392, 0.455, 0.545)

func fillRect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ color: NSColor, radius: CGFloat = 0) {
    color.setFill()
    if radius > 0 { NSBezierPath(roundedRect: CGRect(x: x, y: y, width: w, height: h), xRadius: radius, yRadius: radius).fill() }
    else { NSBezierPath(rect: CGRect(x: x, y: y, width: w, height: h)).fill() }
}
func strokeRect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ color: NSColor, radius: CGFloat = 0, width: CGFloat = 1) {
    color.setStroke()
    let p = radius > 0 ? NSBezierPath(roundedRect: CGRect(x: x, y: y, width: w, height: h), xRadius: radius, yRadius: radius) : NSBezierPath(rect: CGRect(x: x, y: y, width: w, height: h))
    p.lineWidth = width; p.stroke()
}
@discardableResult
func txt(_ s: String, x: CGFloat, y: CGFloat, w: CGFloat? = nil, size: CGFloat, weight: NSFont.Weight = .regular,
         color: NSColor = ink, align: NSTextAlignment = .left) -> CGFloat {
    let ps = NSMutableParagraphStyle(); ps.alignment = align; ps.lineBreakMode = .byWordWrapping; ps.lineSpacing = 3
    let attr = NSAttributedString(string: s, attributes: [.font: NSFont.systemFont(ofSize: size, weight: weight), .foregroundColor: color, .paragraphStyle: ps])
    let width = w ?? ceil(attr.size().width) + 2
    let h = ceil(attr.boundingRect(with: CGSize(width: width, height: .greatestFiniteMagnitude), options: [.usesLineFragmentOrigin, .usesFontLeading]).height) + 2
    attr.draw(with: CGRect(x: x, y: y, width: width, height: h), options: [.usesLineFragmentOrigin, .usesFontLeading])
    return h
}
func textColor(on c: NSColor) -> NSColor {
    let rgbc = c.usingColorSpace(.deviceRGB) ?? c
    let lum = 0.2126 * rgbc.redComponent + 0.7152 * rgbc.greenComponent + 0.0722 * rgbc.blueComponent
    return lum > 0.62 ? ink : .white
}
func bar(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ segs: [(String, Double, NSColor)], axisMax: Double, labelInside: Bool, radius: CGFloat = 5, fontSize: CGFloat = 10.5) {
    let total = axisMax > 0 ? axisMax : segs.reduce(0) { $0 + $1.1 }
    var cx = x
    let path = NSBezierPath(roundedRect: CGRect(x: x, y: y, width: w, height: h), xRadius: radius, yRadius: radius)
    NSGraphicsContext.saveGraphicsState()
    path.addClip()
    for (name, val, color) in segs where val > 0 {
        let sw = w * CGFloat(val / total)
        fillRect(cx, y, sw, h, color)
        if labelInside && !name.isEmpty {
            let fs = min(fontSize, 11.5)
            let tw = ceil(NSAttributedString(string: name, attributes: [.font: NSFont.systemFont(ofSize: fs, weight: .semibold)]).size().width)
            if sw >= tw + 14 {
                let tc = textColor(on: color)
                txt(name, x: cx + 7, y: y + (h - fs * 1.45) / 2, size: fs, weight: .semibold, color: tc)
            }
        }
        cx += sw
    }
    NSGraphicsContext.restoreGraphicsState()
    // hairline separators between segments
    var sx2 = x
    for (_, val, _) in segs where val > 0 { sx2 += w * CGFloat(val / total); let l = NSBezierPath(); l.move(to: CGPoint(x: sx2, y: y)); l.line(to: CGPoint(x: sx2, y: y + h)); l.lineWidth = 1; NSColor.white.withAlphaComponent(0.35).setStroke(); l.stroke() }
}

// background + header
fillRect(0, 0, W, H, bg)
txt("CamTop 任务扫描 · 2026-12-17 19:55:49 · 5.78 秒窗口", x: 70, y: 32, size: 13, weight: .semibold, color: sub)
txt("每个核上谁在吃 CPU？— 逐任务 + 核心归属", x: 70, y: 54, size: 33, weight: .bold, color: ink)
txt("508/508 有效任务 · 242→CPU0 / 141→CPU1 / 120→CPU2 / 5→GPU 多核 · 窗口 clock_delta 5779 tick · Linux CPU3 8.87% · 内存 38.59%",
    x: 70, y: 106, size: 14.5, color: sub)
txt("数据：\(scanName)", x: 1180, y: 32, w: 350, size: 12, color: sub, align: .right)

// panels
let panelX: CGFloat = 60, panelW: CGFloat = 1480, panelH: CGFloat = 242, panelGap: CGFloat = 12
let panelTop0: CGFloat = 138
let barX: CGFloat = 84, barW: CGFloat = 1432
for (pi, cd) in cores.enumerated() {
    let top = panelTop0 + CGFloat(pi) * (panelH + panelGap)
    fillRect(panelX, top, panelW, panelH, .white, radius: 16)
    strokeRect(panelX, top, panelW, panelH, border, radius: 16)
    // header
    fillRect(84, top + 14, 66, 25, cd.accent, radius: 7)
    txt(cd.core, x: 84, y: top + 18, w: 66, size: 13, weight: .bold, color: .white, align: .center)
    txt(String(format: "忙碌 %.2f%%  ·  空闲 %.2f%%  ·  %d 个任务", cd.busy, cd.idle, cd.total),
        x: 162, y: top + 17, size: 14.5, weight: .semibold, color: ink)
    txt(String(format: "未归属 %.2f%%  ·  亲和掩码 0x%X（仅 %@）", cd.gap, 1 << cd.idx, cd.core),
        x: 970, y: top + 20, w: 546, size: 11.5, color: sub, align: .right)

    // full-time bar
    txt("全部时间（100% = 该核全部采样时间）", x: barX, y: top + 47, size: 10.5, color: sub)
    var fullSegs: [(String, Double, NSColor)] = [("空闲 \(String(format: "%.1f%%", cd.idle))", cd.idle, idleColor)]
    for r in cd.top { fullSegs.append(("", r.busy, taskColor(r.name))) }
    fullSegs.append(("", cd.rest, restColor)); fullSegs.append(("", cd.gap, gapColor))
    bar(barX, top + 64, barW, 16, fullSegs, axisMax: 100, labelInside: true, radius: 5, fontSize: 10)

    // busy-only bar
    txt("只看忙碌时间（宽度按忙碌归一；条内数字 = 占该核全部时间的 %，相加 = 忙碌率）", x: barX, y: top + 87, size: 10.5, color: sub)
    txt(String(format: "其余 %d 个任务 %.2f%%  ·  未归属 %.2f%%", cd.restCount, cd.rest, cd.gap),
        x: barX, y: top + 87, w: barW, size: 10.5, color: sub, align: .right)
    var busySegs: [(String, Double, NSColor)] = []
    for r in cd.top {
        let nm = String(format: "%@ %.1f%%", r.name, r.busy)
        busySegs.append((nm, r.busy, taskColor(r.name)))
    }
    if cd.rest > 0.0001 { busySegs.append((String(format: "其余小任务 %.1f%%", cd.rest), cd.rest, restColor)) }
    if cd.gap > 0.0001 { busySegs.append((String(format: "未归属 %.1f%%", cd.gap), cd.gap, gapColor)) }
    bar(barX, top + 105, barW, 34, busySegs, axisMax: cd.busy, labelInside: true, radius: 6, fontSize: 11.5)

    // chips grid 4 x 2
    let cols = 4, gap: CGFloat = 14
    let cellW = (barW - CGFloat(cols - 1) * gap) / CGFloat(cols)
    for (i, r) in cd.top.enumerated() {
        let cx = barX + CGFloat(i % cols) * (cellW + gap)
        let cy = top + 151 + CGFloat(i / cols) * 40
        fillRect(cx, cy + 3, 9, 9, taskColor(r.name), radius: 2)
        txt(r.name, x: cx + 15, y: cy, size: 13.5, weight: .semibold, color: ink)
        txt(String(format: "%.2f%%", r.busy), x: cx + cellW - 86, y: cy, w: 86, size: 13, weight: .bold, color: ink, align: .right)
        let role = roles[r.name] ?? "匿名（未归类）"
        txt("TID \(r.tid) · pri \(r.pri) · \(role)", x: cx + 15, y: cy + 19, size: 10.5, color: sub)
    }
}

// footer
let fy: CGFloat = 914
txt("怎么读：每个核有两根条——「全部时间」看 空闲 vs 忙碌；「只看忙碌时间」把忙碌部分放大，色块宽度 = 该任务占忙碌时间的比例，条内数字 = 占该核全部时间的 %（相加 = 忙碌率）。色块颜色与下方任务标签一一对应。",
    x: 70, y: fy, w: 1460, size: 11.5, color: sub)
txt("归属：508 个任务全部有效，按 TCB 亲和掩码：只允许 CPU0 的 242 个、CPU1 的 141 个、CPU2 的 120 个、3 核都可调的 GPU 5 个（多核 busy 0.19%，未分摊到单核）。每任务 busy 来自任务栏计时估算；“未归属”是窗口内没落到有效 TCB 的核时间。",
    x: 70, y: fy + 20, w: 1460, size: 11.5, color: sub)
txt("和 20:24 的关系：20:24 实时日志只有三核总占用、没有逐任务字段（20:38 的“任务连续”CSV 也只有表头、0 窗口）；本图是 19:55:49 的 5.78 秒基线扫描。20:24 的 ③④ 高负载段 CPU2/CPU1 同步上升约 +33/+30 个百分点、CPU0 不变 → 新增负载落在 CPU1/CPU2 上；要确认具体任务，请在对应操作时跑「任务明细 → 连续记录」，等至少 1–2 个窗口再停止。",
    x: 70, y: fy + 52, w: 1460, size: 11.5, color: sub)

NSGraphicsContext.restoreGraphicsState()
guard let cgImage = cg.makeImage() else { fatalError("image") }
let rep = NSBitmapImageRep(cgImage: cgImage)
guard let png = rep.representation(using: .png, properties: [:]) else { fatalError("png") }
try png.write(to: URL(fileURLWithPath: outPath))
print("wrote \(outPath) \(cgImage.width)x\(cgImage.height)")
