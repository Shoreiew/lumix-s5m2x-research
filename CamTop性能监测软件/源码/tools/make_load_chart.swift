#!/usr/bin/env swift
// Generate a plain-language load timeline infographic for a CamTop live CSV.
// usage: make_load_chart.swift <csv> <out.png>
import Foundation
import AppKit
import CoreGraphics

let args = CommandLine.arguments
let logPath = args.count > 1 ? args[1] : NSString(string: "~/CamTop记录/CamTop-实时-20261217-202434.csv").expandingTildeInPath
let outPath = args.count > 2 ? args[2] : "load-timeline.png"

let raw = try String(contentsOfFile: logPath, encoding: .utf8)
var lines = raw.components(separatedBy: .newlines).filter { !$0.isEmpty }
let header = lines.removeFirst().replacingOccurrences(of: "\u{FEFF}", with: "").split(separator: ",").map(String.init)
var col: [String: Int] = [:]
for (i, h) in header.enumerated() { col[h] = i }

let iso = ISO8601DateFormatter()
iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]

struct Sample {
    let t: Double        // unix epoch seconds
    let ls: Double       // seconds since local midnight (UTC+8)
    let c0: Double?
    let c1: Double?
    let c2: Double?
    let lx: Double?
    let load1: Double?
}

func field(_ parts: [String], _ k: String) -> String {
    guard let i = col[k], i < parts.count else { return "" }
    return parts[i]
}
func dval(_ parts: [String], _ k: String) -> Double? {
    let s = field(parts, k)
    return s.isEmpty ? nil : Double(s)
}

var samples: [Sample] = []
for line in lines {
    let parts = line.split(separator: ",", omittingEmptySubsequences: false).map(String.init)
    let ts = field(parts, "time")
    guard let date = iso.date(from: ts) else { continue }
    let t = date.timeIntervalSince1970
    let ls = (t + 8 * 3600).truncatingRemainder(dividingBy: 86400)
    samples.append(Sample(t: t, ls: ls, c0: dval(parts, "rtos_cpu0_pct"), c1: dval(parts, "rtos_cpu1_pct"),
                          c2: dval(parts, "rtos_cpu2_pct"), lx: dval(parts, "linux_busy_pct"), load1: dval(parts, "load1")))
}
guard samples.count > 20 else { fatalError("not enough samples") }

let startLs = samples.first!.ls
let endLs = samples.last!.ls
let span = endLs - startLs

func hms(_ ls: Double) -> String {
    let v = Int(ls.rounded())
    return String(format: "%02d:%02d:%02d", v / 3600, (v % 3600) / 60, v % 60)
}
func hm(_ ls: Double) -> String {
    let v = Int(ls.rounded())
    return String(format: "%02d:%02d", v / 3600, (v % 3600) / 60)
}
func sec(_ s: String) -> Double {
    let p = s.split(separator: ":").map { Double($0)! }
    return p[0] * 3600 + p[1] * 60 + p[2]
}

func smooth(_ key: (Sample) -> Double?) -> [Double?] {
    var out: [Double?] = []
    for i in samples.indices {
        if key(samples[i]) == nil { out.append(nil); continue }
        var vals: [Double] = []
        for j in max(0, i - 4)...i { if let v = key(samples[j]) { vals.append(v) } }
        out.append(vals.isEmpty ? nil : vals.reduce(0, +) / Double(vals.count))
    }
    return out
}
func valid(_ key: (Sample) -> Double?) -> [Double] { samples.compactMap { key($0) } }
func avg(_ xs: [Double]) -> Double { xs.isEmpty ? 0 : xs.reduce(0, +) / Double(xs.count) }
func peak(_ xs: [Double]) -> Double { xs.max() ?? 0 }

let c0s = smooth { $0.c0 }, c1s = smooth { $0.c1 }, c2s = smooth { $0.c2 }
let lxRaw: [Double?] = samples.map { $0.lx }
let c0v = valid { $0.c0 }, c1v = valid { $0.c1 }, c2v = valid { $0.c2 }, lxv = valid { $0.lx }

// ---------- drawing ----------
let W: CGFloat = 1600, H: CGFloat = 1280
let cs = CGColorSpaceCreateDeviceRGB()
guard let cg = CGContext(data: nil, width: Int(W), height: Int(H), bitsPerComponent: 8, bytesPerRow: 0,
                         space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { fatalError("ctx") }
cg.translateBy(x: 0, y: H)
cg.scaleBy(x: 1, y: -1)
let nsctx = NSGraphicsContext(cgContext: cg, flipped: true)
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = nsctx
cg.interpolationQuality = .high
cg.setShouldAntialias(true)

func rgb(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> NSColor {
    NSColor(calibratedRed: r, green: g, blue: b, alpha: a)
}
let bg = rgb(0.957, 0.965, 0.980)
let ink = rgb(0.063, 0.094, 0.161)
let ink2 = rgb(0.18, 0.24, 0.33)
let sub = rgb(0.39, 0.45, 0.55)
let border = rgb(0.886, 0.910, 0.941)
let gridC = rgb(0.906, 0.925, 0.949)
let amber = rgb(0.85, 0.47, 0.02)
let blue = rgb(0.15, 0.39, 0.92)
let purple = rgb(0.49, 0.23, 0.93)
let green = rgb(0.02, 0.59, 0.41)
let phaseColors: [NSColor] = [amber, rgb(0.39, 0.45, 0.55), rgb(0.39, 0.40, 0.95), purple, rgb(0.58, 0.64, 0.72)]
let phaseTints: [NSColor] = [rgb(0.996, 0.95, 0.86, 0.55), rgb(0.89, 0.92, 0.95, 0.5),
                             rgb(0.88, 0.91, 1.0, 0.55), rgb(0.93, 0.91, 1.0, 0.6), rgb(0.94, 0.96, 0.98, 0.5)]

func fillRect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ color: NSColor, radius: CGFloat = 0) {
    color.setFill()
    if radius > 0 {
        NSBezierPath(roundedRect: CGRect(x: x, y: y, width: w, height: h), xRadius: radius, yRadius: radius).fill()
    } else {
        NSBezierPath(rect: CGRect(x: x, y: y, width: w, height: h)).fill()
    }
}
func strokeRect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ color: NSColor, radius: CGFloat = 0, width: CGFloat = 1) {
    color.setStroke()
    let p = radius > 0 ? NSBezierPath(roundedRect: CGRect(x: x, y: y, width: w, height: h), xRadius: radius, yRadius: radius)
                       : NSBezierPath(rect: CGRect(x: x, y: y, width: w, height: h))
    p.lineWidth = width
    p.stroke()
}
func stroke(_ pts: [(CGFloat, CGFloat)], _ color: NSColor, width: CGFloat, dash: [CGFloat] = []) {
    guard pts.count > 1 else { return }
    let p = NSBezierPath()
    p.move(to: CGPoint(x: pts[0].0, y: pts[0].1))
    for q in pts.dropFirst() { p.line(to: CGPoint(x: q.0, y: q.1)) }
    p.lineWidth = width
    p.lineJoinStyle = .round
    p.lineCapStyle = .round
    if !dash.isEmpty { p.setLineDash(dash, count: dash.count, phase: 0) }
    color.setStroke()
    p.stroke()
}
func circle(_ x: CGFloat, _ y: CGFloat, _ d: CGFloat, _ color: NSColor) {
    color.setFill()
    NSBezierPath(ovalIn: CGRect(x: x, y: y, width: d, height: d)).fill()
}
func lineHeight(_ s: String, size: CGFloat, weight: NSFont.Weight = .regular, width: CGFloat) -> CGFloat {
    let ps = NSMutableParagraphStyle()
    ps.lineBreakMode = .byWordWrapping
    ps.lineSpacing = 3
    let a = NSAttributedString(string: s, attributes: [.font: NSFont.systemFont(ofSize: size, weight: weight), .paragraphStyle: ps])
    return ceil(a.boundingRect(with: CGSize(width: width, height: .greatestFiniteMagnitude),
                               options: [.usesLineFragmentOrigin, .usesFontLeading]).height)
}
@discardableResult
func txt(_ s: String, x: CGFloat, y: CGFloat, w: CGFloat? = nil, size: CGFloat, weight: NSFont.Weight = .regular,
         color: NSColor = ink, align: NSTextAlignment = .left) -> CGFloat {
    let ps = NSMutableParagraphStyle()
    ps.alignment = align
    ps.lineBreakMode = .byWordWrapping
    ps.lineSpacing = 3
    let font = NSFont.systemFont(ofSize: size, weight: weight)
    let attr = NSAttributedString(string: s, attributes: [.font: font, .foregroundColor: color, .paragraphStyle: ps])
    let width = w ?? ceil(attr.size().width) + 2
    let h = ceil(attr.boundingRect(with: CGSize(width: width, height: .greatestFiniteMagnitude),
                                   options: [.usesLineFragmentOrigin, .usesFontLeading]).height) + 2
    attr.draw(with: CGRect(x: x, y: y, width: width, height: h), options: [.usesLineFragmentOrigin, .usesFontLeading])
    return h
}
@discardableResult
func rich(_ parts: [(String, NSColor)], x: CGFloat, y: CGFloat, size: CGFloat = 12.5) -> CGFloat {
    let m = NSMutableAttributedString()
    let ps = NSMutableParagraphStyle()
    ps.lineBreakMode = .byClipping
    for (s, c) in parts {
        m.append(NSAttributedString(string: s, attributes: [.font: NSFont.systemFont(ofSize: size, weight: .semibold),
                                                            .foregroundColor: c, .paragraphStyle: ps]))
    }
    let sz = m.size()
    m.draw(with: CGRect(x: x, y: y, width: sz.width + 4, height: ceil(sz.height) + 4), options: [.usesLineFragmentOrigin])
    return sz.width
}

// background
fillRect(0, 0, W, H, bg)

// header
txt("DC-S5M2X · RTOS 实时负载 · 2026-12-17", x: 70, y: 36, size: 13, weight: .semibold, color: sub)
txt("20:24–20:33 负载复盘：CPU2 最忙，CPU1 跟着它一起升", x: 70, y: 58, size: 34, weight: .bold, color: ink)
txt("528 条 1 秒采样 · 共 8.8 分钟（20:24:35–20:33:42）· RTOS 曲线为 5 秒滑动平均 · 内存平均 35.8%",
    x: 70, y: 112, size: 14.5, color: sub)

// stat cards
let cards: [(String, String, String, String, NSColor)] = [
    ("CPU0", "峰值 68.6%", String(format: "%.1f%%", avg(c0v)), "主控/帧循环基线", amber),
    ("CPU1", "峰值 55.8%", String(format: "%.1f%%", avg(c1v)), "多数时间跟随 CPU2 升降", blue),
    ("CPU2（最忙）", "峰值 93.4%", String(format: "%.1f%%", avg(c2v)), "长期 70–90%", purple),
    ("Linux CPU3", "峰值 64.8%（偶发尖峰）", String(format: "%.1f%%", avg(lxv)), "平时约 5–9%", green),
]
let cardTop: CGFloat = 154, cardH: CGFloat = 78
let cardGap: CGFloat = 16
let cardW = (W - 140 - cardGap * 3) / 4
for (i, c) in cards.enumerated() {
    let x = 70 + CGFloat(i) * (cardW + cardGap)
    fillRect(x, cardTop, cardW, cardH, .white, radius: 13)
    strokeRect(x, cardTop, cardW, cardH, border, radius: 13)
    fillRect(x + 12, cardTop + 14, 4, cardH - 28, c.4, radius: 2)
    txt(c.0, x: x + 28, y: cardTop + 12, size: 15, weight: .semibold, color: ink)
    txt(c.1, x: x + 28, y: cardTop + 35, size: 11.5, color: sub)
    txt(c.3, x: x + 28, y: cardTop + 54, size: 10.5, color: sub)
    txt("平均", x: x + cardW - 132, y: cardTop + 4, w: 116, size: 10, color: sub, align: .right)
    txt(c.2, x: x + cardW - 132, y: cardTop + 18, w: 116, size: 27, weight: .bold, color: c.4, align: .right)
}

// chart card
let chartCardX: CGFloat = 60, chartCardY: CGFloat = 248, chartCardW: CGFloat = 1480, chartCardH: CGFloat = 552
fillRect(chartCardX, chartCardY, chartCardW, chartCardH, .white, radius: 16)
strokeRect(chartCardX, chartCardY, chartCardW, chartCardH, border, radius: 16)

let chartLeft: CGFloat = 100, chartRight: CGFloat = 1518
let chartTop: CGFloat = 340, chartBottom: CGFloat = 746
let chartW = chartRight - chartLeft
let chartH = chartBottom - chartTop
func xFor(_ ls: Double) -> CGFloat { chartLeft + CGFloat((ls - startLs) / span) * chartW }
func yFor(_ pct: Double) -> CGFloat { chartBottom - CGFloat(min(max(pct, 0), 100) / 100) * chartH }

// legend inside chart card (top-right)
do {
    var lx = chartRight - 335
    let items: [(String, NSColor)] = [("CPU0", amber), ("CPU1", blue), ("CPU2", purple), ("Linux CPU3", green)]
    for (name, color) in items {
        stroke([(lx, 269), (lx + 18, 269)], color, width: 3)
        let w = txt(name, x: lx + 24, y: 260, size: 12, weight: .medium, color: sub)
        lx += 24 + w + 20
    }
}
txt("CPU 忙碌率 (%)", x: 70, y: 312, size: 11.5, color: sub)

// y grid
for p in [0, 25, 50, 75, 100] {
    let y = yFor(Double(p))
    stroke([(chartLeft, y), (chartRight, y)], p == 0 ? rgb(0.82, 0.85, 0.89) : gridC, width: p == 0 ? 1.2 : 1.0)
    txt("\(p)%", x: 60, y: y - 7, w: 32, size: 11.5, color: sub, align: .right)
}

// phases: (start, end, badge text, title, metrics, peaks, description)
struct Phase {
    let a: String, b: String, badge: String, title: String, desc: String
}
let phases: [Phase] = [
    Phase(a: "20:24:35", b: "20:25:51", badge: "① 启动/热身", title: "启动/热身",
          desc: "刚开机：CPU0 被初始化抬到 45%（峰值 68.6%），CPU2 也在爬升；Linux 出现 46.6% 瞬时尖峰。"),
    Phase(a: "20:25:52", b: "20:26:48", badge: "② 短暂空档", title: "短暂空档",
          desc: "启动后最轻的一段：CPU2 降到 35% 左右、短暂接近空载，随后开始下一轮活动。"),
    Phase(a: "20:26:49", b: "20:29:27", badge: "③ 间歇活动（两段高峰）", title: "间歇活动",
          desc: "两段约 40 秒的高峰（20:27:26–20:28:09、20:28:30–20:29:06），中间有短暂回落；像做了两次操作。"),
    Phase(a: "20:29:33", b: "20:33:37", badge: "④ 持续高负载（约 4 分钟）", title: "持续高负载",
          desc: "CPU1 与 CPU2 同时高位，持续约 4 分钟（仅 20:31:51–20:32:15 回落约 25 秒）；最像持续取景/AF/回放。"),
    Phase(a: "20:33:38", b: "20:33:42", badge: "⑤ 收尾", title: "收尾",
          desc: "负载快速回落，紧接着日志停止（CamTop 退出，相机当时仍连着）。"),
]
let phaseSecs: [(Double, Double)] = phases.map { (sec($0.a), sec($0.b)) }

func stats(_ a: String, _ b: String) -> (Double, Double, Double, Double, Double, Double, Double, Double) {
    let A = sec(a), B = sec(b)
    let seg = samples.filter { $0.ls >= A - 0.01 && $0.ls <= B + 0.99 }
    let c0 = seg.compactMap { $0.c0 }, c1 = seg.compactMap { $0.c1 }, c2 = seg.compactMap { $0.c2 }, lx = seg.compactMap { $0.lx }
    return (avg(c0), peak(c0), avg(c1), peak(c1), avg(c2), peak(c2), avg(lx), peak(lx))
}

// phase bands
for (i, ph) in phases.enumerated() {
    let xa = xFor(phaseSecs[i].0), xb = xFor(phaseSecs[i].1)
    if i < 4 {
        fillRect(xa, chartTop, xb - xa, chartH, phaseTints[i])
        stroke([(xa, chartTop), (xa, chartBottom)], rgb(0.82, 0.85, 0.89), width: 1, dash: [4, 4])
    }
}
// badges
for (i, ph) in phases.prefix(4).enumerated() {
    let xa = xFor(phaseSecs[i].0) + 8
    let w = ceil(NSAttributedString(string: ph.badge, attributes: [.font: NSFont.systemFont(ofSize: 12.5, weight: .semibold)]).size().width) + 20
    let color = phaseColors[i]
    fillRect(xa, 286, w, 24, color.withAlphaComponent(0.13), radius: 7)
    strokeRect(xa, 286, w, 24, color.withAlphaComponent(0.35), radius: 7)
    txt(ph.badge, x: xa + 10, y: 290, size: 12.5, weight: .semibold, color: color)
}

// x axis ticks every minute
let firstMin = ceil(startLs / 60) * 60
var tick = firstMin
while tick <= endLs {
    let x = xFor(tick)
    stroke([(x, chartTop), (x, chartBottom)], gridC, width: 1)
    txt(hm(tick), x: x - 24, y: chartBottom + 10, w: 48, size: 11.5, color: sub, align: .center)
    tick += 60
}
txt("20:24:35 开始", x: chartLeft, y: chartBottom + 30, size: 11, color: sub)
txt("20:33:42 结束（CamTop 退出）", x: chartRight - 220, y: chartBottom + 30, w: 220, size: 11, color: sub, align: .right)

// data lines
func path(_ values: [Double?], _ color: NSColor, width: CGFloat) {
    var pts: [(CGFloat, CGFloat)] = []
    for (i, v) in values.enumerated() {
        guard let v = v else {
            if pts.count > 1 { stroke(pts, color, width: width) }
            pts = []
            continue
        }
        pts.append((xFor(samples[i].ls), yFor(v)))
    }
    if pts.count > 1 { stroke(pts, color, width: width) }
}
path(lxRaw, green.withAlphaComponent(0.9), width: 1.4)
path(c2s, purple, width: 3.2)
path(c1s, blue, width: 3.0)
path(c0s, amber, width: 3.0)

// callouts
func callout(_ text: String, boxX: CGFloat, boxY: CGFloat, target: (CGFloat, CGFloat), color: NSColor) {
    let attr = NSAttributedString(string: text, attributes: [.font: NSFont.systemFont(ofSize: 12, weight: .medium), .foregroundColor: ink])
    let tw = ceil(attr.size().width) + 20, th: CGFloat = 26
    let start: (CGFloat, CGFloat) = (boxX + tw / 2, boxY + th)
    stroke([start, target], color.withAlphaComponent(0.55), width: 1.2, dash: [3, 3])
    circle(target.0 - 3.5, target.1 - 3.5, 7, color)
    fillRect(boxX, boxY, tw, th, .white.withAlphaComponent(0.96), radius: 7)
    strokeRect(boxX, boxY, tw, th, color.withAlphaComponent(0.45), radius: 7)
    attr.draw(with: CGRect(x: boxX + 10, y: boxY + 5, width: tw - 18, height: th - 6), options: [.usesLineFragmentOrigin, .usesFontLeading])
}
// 1) boot CPU0 peak at 20:24:58
callout("启动：CPU0 短时冲到 68.6%", boxX: chartLeft + 12, boxY: chartBottom - 76,
        target: (xFor(sec("20:24:58")), yFor(68.58)), color: amber)
// 2) two bursts in phase 3
callout("两段约 40 秒的高峰，CPU2 到 ~86%", boxX: chartLeft + 350, boxY: chartBottom - 76,
        target: (xFor(sec("20:27:42")), yFor(86.0)), color: phaseColors[2])
// 3) sustained high phase 4
callout("CPU1 + CPU2 同时高位，持续约 4 分钟", boxX: chartLeft + 780, boxY: chartBottom - 76,
        target: (xFor(sec("20:31:20")), yFor(88.0)), color: purple)

// ---------------- explanation card ----------------
let exX: CGFloat = 60, exY: CGFloat = 812, exW: CGFloat = 1480, exH: CGFloat = 382
fillRect(exX, exY, exW, exH, .white, radius: 16)
strokeRect(exX, exY, exW, exH, border, radius: 16)
txt("这几段在发生什么？（按负载形态解读）", x: 84, y: 828, size: 19, weight: .bold, color: ink)
txt("日志里没有操作标记；下面“对应什么操作”是按负载形态推断", x: 700, y: 834, w: 820, size: 12, color: sub, align: .right)

let colX1: CGFloat = 84, colX2: CGFloat = 420, colX3: CGFloat = 850
txt("阶段", x: colX1 + 38, y: 862, size: 11.5, weight: .semibold, color: sub)
txt("CPU 平均占用（RTOS 三核 / Linux CPU3）与峰值", x: colX2, y: 862, size: 11.5, weight: .semibold, color: sub)
txt("通俗解读", x: colX3, y: 862, size: 11.5, weight: .semibold, color: sub)

let rowTop0: CGFloat = 886, rowH: CGFloat = 56
for (i, ph) in phases.enumerated() {
    let top = rowTop0 + CGFloat(i) * rowH
    if i == 3 {
        fillRect(84, top, 1432, rowH, purple.withAlphaComponent(0.055), radius: 8)
    }
    let color = phaseColors[i]
    circle(92, top + 15, 24, color)
    txt("\(i + 1)", x: 92, y: top + 20, w: 24, size: 13, weight: .bold, color: .white, align: .center)
    txt(ph.title, x: 126, y: top + 8, size: 15, weight: .semibold, color: ink)
    let dur = Int((phaseSecs[i].1 - phaseSecs[i].0).rounded()) + 1
    txt("\(ph.a)–\(ph.b) · \(dur) 秒", x: 126, y: top + 30, size: 11, color: sub)
    let s = stats(ph.a, ph.b)
    let parts: [(String, NSColor)] = [
        ("CPU0 ", sub), (String(format: "%.1f%%", s.0), amber), ("   ", sub),
        ("CPU1 ", sub), (String(format: "%.1f%%", s.2), blue), ("   ", sub),
        ("CPU2 ", sub), (String(format: "%.1f%%", s.4), purple), ("   ", sub),
        ("Linux ", sub), (String(format: "%.1f%%", s.6), green),
    ]
    rich(parts, x: colX2, y: top + 9, size: 12.5)
    var peakStr = String(format: "峰值：CPU2 %.1f%%", s.5)
    if i == 0 { peakStr = String(format: "峰值：CPU0 %.1f%% · CPU2 %.1f%% · Linux %.1f%%", s.1, s.5, s.7) }
    else if i == 2 { peakStr = String(format: "峰值：CPU2 %.1f%% · Linux %.1f%%", s.5, s.7) }
    else if i == 3 { peakStr = String(format: "峰值：CPU2 %.1f%% · CPU1 %.1f%% · Linux %.1f%%", s.5, s.3, s.7) }
    txt(peakStr, x: colX2, y: top + 30, size: 11, color: sub)
    txt(ph.desc, x: colX3, y: top + 9, w: 660, size: 12.5, color: ink2)
    if i < phases.count - 1 {
        stroke([(84, top + rowH), (1516, top + rowH)], rgb(0.94, 0.955, 0.97), width: 1)
    }
}

// footnote
txt("怎么读：紫线 CPU2 最忙（长期 70–90%）；蓝线 CPU1 与它同步升降，像同一条业务链的搭档；橙线 CPU0 多数时间稳定在 37–40%（启动时除外），是主控/帧循环基线；绿线 Linux 平时 5–9%，偶发 1–3 秒尖峰（最高 64.8%）。",
    x: 70, y: 1208, w: 1460, size: 11.5, color: sub)
txt("注：RTOS 曲线为 5 秒滑动平均，Linux 为原始 1 秒采样；20:29:30–32 有 3 秒同步异常（空白）已按缺失断开；CPU% 为原厂任务计时估算；具体操作类型仅按负载形态推断。",
    x: 70, y: 1228, w: 1460, size: 11.5, color: sub)

NSGraphicsContext.restoreGraphicsState()
guard let cgImage = cg.makeImage() else { fatalError("image") }
let rep = NSBitmapImageRep(cgImage: cgImage)
guard let png = rep.representation(using: .png, properties: [:]) else { fatalError("png") }
try png.write(to: URL(fileURLWithPath: outPath))
print("wrote \(outPath) \(cgImage.width)x\(cgImage.height), samples=\(samples.count)")
