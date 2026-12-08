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
    // An orange shopping cart on the dark tile.
    NSColor(srgbRed: 1.0, green: 0.6, blue: 0.0, alpha: 1).set()
    let cart = NSBezierPath()
    cart.lineWidth = 52*s
    cart.lineCapStyle = .round
    cart.lineJoinStyle = .round
    cart.move(to: NSPoint(x: 240*s, y: 710*s))
    for (x, y) in [(335, 710), (420, 405), (710, 405), (775, 615), (365, 615)] as [(CGFloat, CGFloat)] {
        cart.line(to: NSPoint(x: x*s, y: y*s))
    }
    cart.stroke()
    for x in [455, 675] as [CGFloat] {
        NSBezierPath(ovalIn: NSRect(x: (x-45)*s, y: 250*s, width: 90*s, height: 90*s)).fill()
    }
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
