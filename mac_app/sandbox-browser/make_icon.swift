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
    NSGradient(starting: NSColor(srgbRed: 1, green: 0.22, blue: 0.18, alpha: 1),
               ending: NSColor(srgbRed: 0.76, green: 0, blue: 0.04, alpha: 1))!.draw(in: tile, angle: -90)
    NSColor.white.set()
    for rect in [NSRect(x: 272, y: 272, width: 480, height: 480), NSRect(x: 402, y: 272, width: 220, height: 480)] {
        let oval = NSBezierPath(ovalIn: NSRect(x: rect.minX*s, y: rect.minY*s, width: rect.width*s, height: rect.height*s))
        oval.lineWidth = 36*s
        oval.stroke()
    }
    let equator = NSBezierPath()
    equator.move(to: NSPoint(x: 272*s, y: 512*s))
    equator.line(to: NSPoint(x: 752*s, y: 512*s))
    equator.lineWidth = 36*s
    equator.stroke()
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
