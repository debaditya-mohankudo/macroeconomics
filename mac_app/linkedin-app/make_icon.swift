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
    NSColor(srgbRed: 0.04, green: 0.40, blue: 0.76, alpha: 1).setFill()
    tile.fill()
    // A white "in" on the blue tile.
    let text = NSAttributedString(string: "in", attributes: [
        .font: NSFont.systemFont(ofSize: 560*s, weight: .heavy), .foregroundColor: NSColor.white])
    let size = text.size()
    text.draw(at: NSPoint(x: (1024*s - size.width) / 2, y: (1024*s - size.height) / 2 + 20*s))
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
