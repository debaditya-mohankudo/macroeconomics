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
    // A red "N" on the dark tile.
    func bar(_ points: [(CGFloat, CGFloat)], _ color: NSColor) {
        let path = NSBezierPath()
        path.move(to: NSPoint(x: points[0].0*s, y: points[0].1*s))
        for p in points.dropFirst() { path.line(to: NSPoint(x: p.0*s, y: p.1*s)) }
        path.close()
        color.set()
        path.fill()
    }
    let dark = NSColor(srgbRed: 0.69, green: 0.02, blue: 0.06, alpha: 1)
    bar([(322, 232), (442, 232), (442, 792), (322, 792)], dark)
    bar([(582, 232), (702, 232), (702, 792), (582, 792)], dark)
    bar([(322, 792), (442, 792), (702, 232), (582, 232)], NSColor(srgbRed: 0.9, green: 0.04, blue: 0.08, alpha: 1))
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
