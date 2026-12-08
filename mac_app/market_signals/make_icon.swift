// Draws AppIcon.icns. Run once after changing the artwork: swift make_icon.swift
import Cocoa

let set = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("AppIcon.iconset")
try? FileManager.default.removeItem(at: set)
try FileManager.default.createDirectory(at: set, withIntermediateDirectories: true)

func png(_ px: Int) -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                               samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                               colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let s = CGFloat(px) / 1024
    // Apple's macOS icon grid: an 824pt rounded square on a 1024pt canvas.
    let tile = NSBezierPath(roundedRect: NSRect(x: 100*s, y: 100*s, width: 824*s, height: 824*s),
                            xRadius: 185*s, yRadius: 185*s)
    NSGradient(starting: NSColor(srgbRed: 0.16, green: 0.16, blue: 0.18, alpha: 1),
               ending: NSColor(srgbRed: 0.02, green: 0.02, blue: 0.03, alpha: 1))!.draw(in: tile, angle: -90)
    // A rising green stock curve over faint grid lines.
    let green = NSColor(srgbRed: 0.19, green: 0.82, blue: 0.35, alpha: 1)
    NSColor(white: 1, alpha: 0.08).set()
    for y in [340, 512, 684] as [CGFloat] {
        NSBezierPath(rect: NSRect(x: 200*s, y: (y-4)*s, width: 624*s, height: 8*s)).fill()
    }
    let points = ([(200, 330), (310, 450), (400, 390), (520, 575), (615, 500), (800, 725)] as [(CGFloat, CGFloat)])
        .map { NSPoint(x: $0.0*s, y: $0.1*s) }
    let curve = NSBezierPath()
    curve.move(to: points[0])
    for p in points.dropFirst() { curve.line(to: p) }
    let area = curve.copy() as! NSBezierPath
    area.line(to: NSPoint(x: 800*s, y: 240*s))
    area.line(to: NSPoint(x: 200*s, y: 240*s))
    area.close()
    NSGradient(starting: green.withAlphaComponent(0.45), ending: green.withAlphaComponent(0))!.draw(in: area, angle: -90)
    green.set()
    curve.lineWidth = 46*s
    curve.lineCapStyle = .round
    curve.lineJoinStyle = .round
    curve.stroke()
    NSBezierPath(ovalIn: NSRect(x: (800-42)*s, y: (725-42)*s, width: 84*s, height: 84*s)).fill()
    NSGraphicsContext.current?.flushGraphics()
    return rep.representation(using: .png, properties: [:])!
}

for size in [16, 32, 128, 256, 512] {
    try png(size).write(to: set.appendingPathComponent("icon_\(size)x\(size).png"))
    try png(size * 2).write(to: set.appendingPathComponent("icon_\(size)x\(size)@2x.png"))
}
let iconutil = try Process.run(URL(fileURLWithPath: "/usr/bin/iconutil"),
                               arguments: ["-c", "icns", set.path, "-o", "AppIcon.icns"])
iconutil.waitUntilExit()
exit(iconutil.terminationStatus)
