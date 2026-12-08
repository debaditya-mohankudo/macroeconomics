import Cocoa

/// Extensions picked up when a folder is added. A file added by itself is always tried.
let videoExtensions: Set<String> = [
    "mp4", "m4v", "mov", "mkv", "webm", "avi", "flv", "f4v", "wmv", "asf", "mpg", "mpeg", "m2v",
    "ts", "mts", "m2ts", "vob", "ogv", "ogm", "3gp", "3g2", "rm", "rmvb", "divx", "mxf", "gif",
]

/// The text as a link the player will stream, or nil. Only http and https are accepted.
func webLink(_ text: String) -> URL? {
    guard let url = URL(string: text.trimmingCharacters(in: .whitespacesAndNewlines)),
          ["http", "https"].contains(url.scheme?.lowercased() ?? ""), url.host?.isEmpty == false else { return nil }
    return url
}

/// What mpv loads, and the key a video's custom name is saved under.
func location(_ url: URL) -> String { url.isFileURL ? url.path : url.absoluteString }

func clock(_ seconds: Double) -> String {
    let s = Int(max(0, seconds.isFinite ? seconds : 0))
    return s >= 3600 ? String(format: "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60)
                     : String(format: "%d:%02d", s / 60, s % 60)
}

/// Draws mpv's frames into an OpenGL view through libmpv's render API.
final class VideoView: NSOpenGLView {
    var context: OpaquePointer?
    var onClick: ((Int) -> Void)?

    init() {
        let attributes: [NSOpenGLPixelFormatAttribute] = [
            UInt32(NSOpenGLPFAOpenGLProfile), UInt32(NSOpenGLProfileVersion3_2Core),
            UInt32(NSOpenGLPFADoubleBuffer), UInt32(NSOpenGLPFAAccelerated),
            UInt32(NSOpenGLPFAAllowOfflineRenderers), 0,
        ]
        super.init(frame: .zero, pixelFormat: NSOpenGLPixelFormat(attributes: attributes))!
        wantsBestResolutionOpenGLSurface = true
    }
    required init?(coder: NSCoder) { nil }

    func attach(_ mpv: OpaquePointer) {
        openGLContext!.makeCurrentContext()
        var gl = mpv_opengl_init_params(
            get_proc_address: { _, name in
                let bundle = CFBundleGetBundleWithIdentifier("com.apple.opengl" as CFString)
                return CFBundleGetFunctionPointerForName(bundle, String(cString: name!) as CFString)
            },
            get_proc_address_ctx: nil)
        let api = strdup(MPV_RENDER_API_TYPE_OPENGL)!
        defer { free(api) }
        withUnsafeMutablePointer(to: &gl) { gl in
            var params = [
                mpv_render_param(type: MPV_RENDER_PARAM_API_TYPE, data: UnsafeMutableRawPointer(api)),
                mpv_render_param(type: MPV_RENDER_PARAM_OPENGL_INIT_PARAMS, data: UnsafeMutableRawPointer(gl)),
                mpv_render_param(),
            ]
            guard mpv_render_context_create(&context, mpv, &params) >= 0 else { fatalError("mpv render context") }
        }
        mpv_render_context_set_update_callback(context, { me in
            let view = Unmanaged<VideoView>.fromOpaque(me!).takeUnretainedValue()
            DispatchQueue.main.async { view.needsDisplay = true }
        }, Unmanaged.passUnretained(self).toOpaque())
    }

    override func draw(_ dirtyRect: NSRect) {
        guard let gl = openGLContext else { return }
        gl.makeCurrentContext()
        guard let context = context else {
            glClearColor(0, 0, 0, 1)
            glClear(GLbitfield(GL_COLOR_BUFFER_BIT))
            gl.flushBuffer()
            return
        }
        _ = mpv_render_context_update(context)
        let size = convertToBacking(bounds).size
        var target: GLint = 0
        glGetIntegerv(GLenum(GL_FRAMEBUFFER_BINDING), &target)
        var fbo = mpv_opengl_fbo(fbo: target, w: Int32(size.width), h: Int32(size.height), internal_format: 0)
        var flip: Int32 = 1
        var block: Int32 = 0  // never stall the main thread waiting for a frame's time
        withUnsafeMutablePointer(to: &fbo) { fbo in
            withUnsafeMutablePointer(to: &flip) { flip in
                withUnsafeMutablePointer(to: &block) { block in
                    var params = [
                        mpv_render_param(type: MPV_RENDER_PARAM_OPENGL_FBO, data: UnsafeMutableRawPointer(fbo)),
                        mpv_render_param(type: MPV_RENDER_PARAM_FLIP_Y, data: UnsafeMutableRawPointer(flip)),
                        mpv_render_param(type: MPV_RENDER_PARAM_BLOCK_FOR_TARGET_TIME, data: UnsafeMutableRawPointer(block)),
                        mpv_render_param(),
                    ]
                    _ = mpv_render_context_render(context, &params)
                }
            }
        }
        gl.flushBuffer()
        mpv_render_context_report_swap(context)
    }

    override func mouseDown(with event: NSEvent) { onClick?(event.clickCount) }
}

/// The window's root view: accepts dropped files and folders, and reports mouse movement.
final class DropView: NSView {
    var onDrop: (([URL]) -> Void)?
    var onMove: (() -> Void)?

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: bounds, options: [.mouseMoved, .activeInKeyWindow, .inVisibleRect],
                                       owner: self, userInfo: nil))
    }
    override func mouseMoved(with event: NSEvent) { onMove?() }
    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation { .copy }
    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let urls = sender.draggingPasteboard.readObjects(forClasses: [NSURL.self],
                                                         options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        onDrop?(urls)
        return !urls.isEmpty
    }
}

struct Track: Decodable {
    let id: Int
    let type: String
    let title: String?
    let lang: String?
    let selected: Bool
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSTableViewDataSource,
    NSTableViewDelegate, NSMenuItemValidation {
    var window: NSWindow!
    let video = VideoView()
    let table = NSTableView()
    let scroll = NSScrollView()
    var topBar: NSStackView!
    var controls: NSStackView!
    var listButton: NSButton!
    let playButton = NSButton()
    let seek = NSSlider(value: 0, minValue: 0, maxValue: 1, target: nil, action: nil)
    let timeLabel = NSTextField(labelWithString: "0:00 / 0:00")
    let volume = NSSlider(value: 100, minValue: 0, maxValue: 100, target: nil, action: nil)
    let speed = NSPopUpButton()
    let audioMenu = NSPopUpButton()
    let subMenu = NSPopUpButton()
    let speeds = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 3]

    var mpv: OpaquePointer!
    /// Saved on every change: files as security-scoped bookmarks (so the sandbox can reopen
    /// them), links as their text, with an empty bookmark in memory.
    var queue: [(url: URL, bookmark: Data)] = [] {
        didSet {
            let saved: [Any] = queue.map { $0.url.isFileURL ? $0.bookmark as Any : $0.url.absoluteString as Any }
            UserDefaults.standard.set(saved, forKey: "queue")
        }
    }
    /// The user's own names by file path or link, shown instead of the file name.
    var names = UserDefaults.standard.dictionary(forKey: "names") as? [String: String] ?? [:]
    var current: Int?
    var finished = false
    /// mpv's id for the file now loading, so events from a replaced file are ignored.
    var entry: Int64 = -1
    var position = 0.0, duration = 0.0
    var ready = false
    /// Files handed over by Finder before the window existed.
    var pending: [URL] = []
    var hideTimer: Timer?

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        buildWindow()
        startPlayer()

        // The saved queue comes back without starting to play. Missing files are dropped.
        queue = (UserDefaults.standard.array(forKey: "queue") ?? []).compactMap { saved -> (url: URL, bookmark: Data)? in
            if let text = saved as? String { return webLink(text).map { ($0, Data()) } }
            guard let data = saved as? Data else { return nil }
            var stale = false
            guard let url = try? URL(resolvingBookmarkData: data, options: .withSecurityScope,
                                     relativeTo: nil, bookmarkDataIsStale: &stale) else { return nil }
            _ = url.startAccessingSecurityScopedResource()
            guard FileManager.default.fileExists(atPath: url.path) else { return nil }
            return (url, stale ? bookmark(url) ?? data : data)
        }
        table.reloadData()
        ready = true
        add(pending)
        pending = []

        NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            self?.handleKey(event) == true ? nil : event
        }
    }

    func buildWindow() {
        func button(_ symbol: String, _ tip: String, _ action: Selector, into b: NSButton = NSButton()) -> NSButton {
            b.image = NSImage(systemSymbolName: symbol, accessibilityDescription: tip)
            b.toolTip = tip
            b.bezelStyle = .rounded
            b.target = self
            b.action = action
            b.refusesFirstResponder = true
            return b
        }
        listButton = NSButton(title: "Hide List", target: self, action: #selector(toggleList))
        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow - 1, for: .horizontal)
        topBar = NSStackView(views: [
            NSButton(title: "Open\u{2026}", target: self, action: #selector(openFiles)),
            NSButton(title: "Open URL\u{2026}", target: self, action: #selector(openLink)),
            NSButton(title: "Subtitles File\u{2026}", target: self, action: #selector(openSubtitles)),
            spacer,
            NSButton(title: "Remove", target: self, action: #selector(removeSelected)),
            listButton,
        ])
        topBar.edgeInsets = NSEdgeInsets(top: 8, left: 8, bottom: 8, right: 8)

        seek.target = self
        seek.action = #selector(seekMoved)
        seek.setContentHuggingPriority(.defaultLow - 1, for: .horizontal)
        volume.target = self
        volume.action = #selector(volumeMoved)
        volume.widthAnchor.constraint(equalToConstant: 80).isActive = true
        timeLabel.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        speed.addItems(withTitles: speeds.map { String(format: "%g\u{00D7}", $0) })
        speed.selectItem(at: speeds.firstIndex(of: 1)!)
        speed.target = self
        speed.action = #selector(speedPicked)
        for menu in [audioMenu, subMenu] {
            menu.target = self
            menu.widthAnchor.constraint(equalToConstant: 100).isActive = true
        }
        audioMenu.action = #selector(audioPicked)
        subMenu.action = #selector(subPicked)
        updateTracks([])
        controls = NSStackView(views: [
            button("backward.end.fill", "Previous", #selector(previous)),
            button("play.fill", "Play/Pause (Space)", #selector(togglePause), into: playButton),
            button("forward.end.fill", "Next (N)", #selector(next)),
            seek, timeLabel, volume, speed, audioMenu, subMenu,
            button("arrow.up.left.and.arrow.down.right", "Full Screen (F)", #selector(fullScreen)),
        ])
        controls.edgeInsets = NSEdgeInsets(top: 6, left: 8, bottom: 6, right: 8)
        [seek, volume, speed, audioMenu, subMenu].forEach { ($0 as NSControl).refusesFirstResponder = true }

        let column = NSTableColumn(identifier: NSUserInterfaceItemIdentifier("title"))
        column.title = "Queue (double-click to play)"
        table.addTableColumn(column)
        table.dataSource = self
        table.delegate = self
        table.target = self
        table.doubleAction = #selector(playClicked)
        table.allowsMultipleSelection = true
        let rowMenu = NSMenu()
        rowMenu.addItem(withTitle: "Rename\u{2026}", action: #selector(renameClicked), keyEquivalent: "")
        rowMenu.addItem(withTitle: "Show in Finder", action: #selector(revealClicked), keyEquivalent: "")
        table.menu = rowMenu
        scroll.documentView = table
        scroll.hasVerticalScroller = true

        video.onClick = { [weak self] clicks in
            // A double-click undoes the first click's pause, then goes full screen.
            self?.togglePause()
            if clicks == 2 { self?.fullScreen() }
        }
        video.setContentHuggingPriority(.defaultLow, for: .horizontal)
        let content = NSStackView(views: [video, scroll])
        content.spacing = 0
        content.distribution = .fill
        let stack = NSStackView(views: [topBar, content, controls])
        stack.orientation = .vertical
        stack.spacing = 0
        stack.translatesAutoresizingMaskIntoConstraints = false

        let root = DropView()
        root.registerForDraggedTypes([.fileURL])
        root.onDrop = { [weak self] in self?.add($0) }
        root.onMove = { [weak self] in self?.showControls() }
        root.addSubview(stack)

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 640),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Video Player"
        window.collectionBehavior = .fullScreenPrimary
        window.delegate = self
        window.contentView = root
        window.contentMinSize = NSSize(width: 900, height: 360)
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: root.topAnchor),
            stack.bottomAnchor.constraint(equalTo: root.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: root.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: root.trailingAnchor),
            topBar.widthAnchor.constraint(equalTo: stack.widthAnchor),
            content.widthAnchor.constraint(equalTo: stack.widthAnchor),
            controls.widthAnchor.constraint(equalTo: stack.widthAnchor),
            scroll.widthAnchor.constraint(equalToConstant: 260),
            scroll.heightAnchor.constraint(equalTo: content.heightAnchor),
            video.heightAnchor.constraint(equalTo: content.heightAnchor),
        ])
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    // MARK: mpv

    func startPlayer() {
        setlocale(LC_NUMERIC, "C")  // libmpv refuses to start otherwise
        mpv = mpv_create()
        // No user config, scripts or youtube-dl: the app only plays the files and direct links
        // it is given. mpv does not check HTTPS certificates unless told to.
        for (name, value) in ["config": "no", "load-scripts": "no", "ytdl": "no", "osc": "no",
                              "input-default-bindings": "no", "vo": "libmpv", "hwdec": "auto-safe",
                              "idle": "yes", "video-timing-offset": "0",
                              "tls-verify": "yes"] {
            mpv_set_option_string(mpv, name, value)
        }
        guard mpv_initialize(mpv) >= 0 else { fatalError("mpv failed to start") }
        video.attach(mpv)
        mpv_observe_property(mpv, 0, "time-pos", MPV_FORMAT_DOUBLE)
        mpv_observe_property(mpv, 0, "duration", MPV_FORMAT_DOUBLE)
        mpv_observe_property(mpv, 0, "pause", MPV_FORMAT_FLAG)
        mpv_observe_property(mpv, 0, "track-list", MPV_FORMAT_STRING)
        mpv_set_wakeup_callback(mpv, { me in
            let delegate = Unmanaged<AppDelegate>.fromOpaque(me!).takeUnretainedValue()
            DispatchQueue.main.async { delegate.drainEvents() }
        }, Unmanaged.passUnretained(self).toOpaque())
    }

    /// Asynchronous, so the main thread (which also renders) never waits on mpv.
    func command(_ args: [String]) {
        var pointers: [UnsafePointer<CChar>?] = args.map { UnsafePointer(strdup($0)) } + [nil]
        mpv_command_async(mpv, 0, &pointers)
        pointers.forEach { free(UnsafeMutablePointer(mutating: $0)) }
    }

    func set(_ property: String, _ value: String) { command(["set", property, value]) }

    func drainEvents() {
        while let event = mpv_wait_event(mpv, 0), event.pointee.event_id != MPV_EVENT_NONE {
            let data = event.pointee.data
            switch event.pointee.event_id {
            case MPV_EVENT_PROPERTY_CHANGE:
                let property = data!.assumingMemoryBound(to: mpv_event_property.self).pointee
                propertyChanged(String(cString: property.name), property)
            case MPV_EVENT_START_FILE:
                entry = data!.assumingMemoryBound(to: mpv_event_start_file.self).pointee.playlist_entry_id
            case MPV_EVENT_END_FILE:
                let end = data!.assumingMemoryBound(to: mpv_event_end_file.self).pointee
                guard end.playlist_entry_id == entry else { break }
                if end.reason == MPV_END_FILE_REASON_EOF { next() }
                if end.reason == MPV_END_FILE_REASON_ERROR {
                    let why = String(cString: mpv_error_string(end.error))
                    NSLog("cannot play: %@", why)
                    window.title = "Cannot play this video (\(why))"
                    // Skips on after a moment, unless the user picked something else.
                    let failed = entry
                    DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in
                        if self?.entry == failed { self?.next() }
                    }
                }
            default:
                break
            }
        }
    }

    func propertyChanged(_ name: String, _ property: mpv_event_property) {
        let data = property.format == MPV_FORMAT_NONE ? nil : property.data
        switch name {
        case "time-pos":
            position = data?.load(as: Double.self) ?? 0
            updateTime()
        case "duration":
            duration = data?.load(as: Double.self) ?? 0
            seek.maxValue = max(duration, 1)
            updateTime()
        case "pause":
            showPlaying((data?.load(as: Int32.self) ?? 0) == 0 && current != nil && !finished)
        case "track-list":
            guard let text = data?.load(as: UnsafeMutablePointer<CChar>?.self) else { return updateTracks([]) }
            let json = Data(String(cString: text).utf8)
            updateTracks((try? JSONDecoder().decode([Track].self, from: json)) ?? [])
        default:
            break
        }
    }

    func showPlaying(_ playing: Bool) {
        playButton.image = NSImage(systemSymbolName: playing ? "pause.fill" : "play.fill",
                                   accessibilityDescription: "Play/Pause")
    }

    func updateTime() {
        // Leaves the knob alone while the user is dragging it.
        if NSEvent.pressedMouseButtons == 0 { seek.doubleValue = position }
        timeLabel.stringValue = "\(clock(position)) / \(clock(duration))"
    }

    func updateTracks(_ tracks: [Track]) {
        for (menu, type, label) in [(audioMenu, "audio", "Audio"), (subMenu, "sub", "Subtitles")] {
            menu.removeAllItems()
            menu.menu?.addItem(withTitle: "\(label): off", action: nil, keyEquivalent: "")
            for track in tracks where track.type == type {
                let name = [track.lang, track.title].compactMap { $0 }.joined(separator: " ")
                let item = NSMenuItem(title: "\(label) \(track.id) \(name)", action: nil, keyEquivalent: "")
                item.tag = track.id
                menu.menu?.addItem(item)
                if track.selected { menu.select(item) }
            }
        }
    }

    @objc func audioPicked() { pickTrack("aid", audioMenu) }
    @objc func subPicked() { pickTrack("sid", subMenu) }
    func pickTrack(_ property: String, _ menu: NSPopUpButton) {
        let id = menu.selectedItem?.tag ?? 0
        set(property, id == 0 ? "no" : String(id))
    }

    @objc func seekMoved() { command(["seek", String(seek.doubleValue), "absolute"]) }
    @objc func volumeMoved() { set("volume", String(volume.doubleValue)); set("mute", "no") }
    @objc func speedPicked() { set("speed", String(speeds[speed.indexOfSelectedItem])) }

    func skip(_ seconds: Int) { command(["seek", String(seconds), "relative"]) }

    func changeSpeed(_ step: Int) {
        speed.selectItem(at: min(max(speed.indexOfSelectedItem + step, 0), speeds.count - 1))
        speedPicked()
    }

    func changeVolume(_ step: Double) {
        volume.doubleValue += step
        volumeMoved()
    }

    // MARK: queue

    @objc func togglePause() {
        // With nothing loaded, Play starts the selected (or first) video.
        if current == nil || finished {
            let row = table.selectedRow >= 0 ? table.selectedRow : current ?? 0
            if queue.indices.contains(row) { play(row) }
            return
        }
        command(["cycle", "pause"])
    }

    func play(_ index: Int) {
        current = index
        finished = false
        entry = -1
        position = 0
        duration = 0
        command(["loadfile", location(queue[index].url)])
        set("pause", "no")
        showPlaying(true)
        window.title = title(queue[index].url)
        table.reloadData()
        table.scrollRowToVisible(index)
    }

    @objc func next() {
        guard let i = current else { return }
        if i + 1 < queue.count { play(i + 1); return }
        finished = true
        command(["stop"])
        showPlaying(false)
    }

    @objc func previous() {
        guard let i = current else { return }
        // Like most players: restart first, go back only near the start.
        if position > 3 || i == 0 { play(i) } else { play(i - 1) }
    }

    func bookmark(_ url: URL) -> Data? {
        try? url.bookmarkData(options: [.withSecurityScope, .securityScopeAllowOnlyReadAccess],
                              includingResourceValuesForKeys: nil, relativeTo: nil)
    }

    /// Folders are searched for video files, in name order.
    func expand(_ url: URL) -> [URL] {
        var isFolder: ObjCBool = false
        guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isFolder) else { return [] }
        guard isFolder.boolValue else { return [url] }
        let found = FileManager.default.enumerator(at: url, includingPropertiesForKeys: nil,
                                                   options: [.skipsHiddenFiles, .skipsPackageDescendants])
        return (found?.allObjects as? [URL] ?? [])
            .filter { videoExtensions.contains($0.pathExtension.lowercased()) }
            .sorted { $0.path.localizedStandardCompare($1.path) == .orderedAscending }
    }

    /// Appends to the queue; starts the first new video if nothing is playing.
    func add(_ urls: [URL]) {
        let videos: [(url: URL, bookmark: Data)] = urls.flatMap { $0.isFileURL ? expand($0) : [$0] }.compactMap { url in
            guard url.isFileURL else { return (url, Data()) }
            guard let data = bookmark(url) else { NSLog("no bookmark for %@", url.path); return nil }
            return (url, data)
        }
        guard !videos.isEmpty else { return }
        let first = queue.count
        queue += videos
        table.reloadData()
        if current == nil || finished { play(first) }
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        let files = urls.filter { $0.isFileURL }
        if ready { add(files) } else { pending += files }
    }

    @objc func openFiles() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = true
        panel.message = "Choose videos or folders to add to the queue"
        panel.beginSheetModal(for: window) { [weak self] response in
            if response == .OK { self?.add(panel.urls) }
        }
    }

    @objc func openLink() {
        guard window.attachedSheet == nil else { return }
        let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 420, height: 24))
        input.placeholderString = "https://example.com/video.mp4"
        input.usesSingleLineMode = true
        input.cell?.isScrollable = true
        if let copied = NSPasteboard.general.string(forType: .string), let url = webLink(copied) {
            input.stringValue = url.absoluteString
        }
        let alert = NSAlert()
        alert.messageText = "Open a video link"
        alert.informativeText = "A direct http or https link to a video or stream (.mp4, .mkv, .m3u8, \u{2026}). Web pages such as YouTube do not play."
        alert.accessoryView = input
        alert.addButton(withTitle: "Open")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = input
        alert.beginSheetModal(for: window) { [weak self] response in
            guard let self = self, response == .alertFirstButtonReturn else { return }
            guard let url = webLink(input.stringValue) else { return NSSound.beep() }
            // A link is asked for to be watched, so it plays even if something else is playing.
            self.add([url])
            self.play(self.queue.count - 1)
        }
    }

    /// The sandbox only lets the app read a subtitle file the user picked, or one
    /// inside an added folder.
    @objc func openSubtitles() {
        guard current != nil else { return }
        let panel = NSOpenPanel()
        panel.message = "Choose a subtitle file"
        panel.beginSheetModal(for: window) { [weak self] response in
            if response == .OK, let url = panel.url { self?.command(["sub-add", url.path]) }
        }
    }

    @objc func removeSelected() {
        let rows = table.selectedRowIndexes
        guard !rows.isEmpty else { return }
        for row in rows.reversed() { queue.remove(at: row) }
        table.deselectAll(nil)
        if let i = current {
            let before = rows.filter { $0 < i }.count
            if rows.contains(i) {
                // The playing video was removed: move on to the one that followed it.
                let following = i - before
                if following < queue.count { play(following); return }
                current = nil
                entry = -1
                command(["stop"])
                window.title = "Video Player"
                showPlaying(false)
            } else {
                current = i - before
            }
        }
        table.reloadData()
    }

    @objc func playClicked() {
        if queue.indices.contains(table.clickedRow) { play(table.clickedRow) }
    }

    /// The file name, or for a link with no path the host.
    func defaultName(_ url: URL) -> String {
        ["", "/"].contains(url.lastPathComponent) ? url.host ?? location(url) : url.lastPathComponent
    }

    func title(_ url: URL) -> String { names[location(url)] ?? defaultName(url) }

    func numberOfRows(in tableView: NSTableView) -> Int { queue.count }

    func tableView(_ tableView: NSTableView, viewFor column: NSTableColumn?, row: Int) -> NSView? {
        let url = queue[row].url
        let label = NSTextField(labelWithString: (row == current ? "\u{25B6} " : "") + title(url))
        label.lineBreakMode = .byTruncatingMiddle
        label.toolTip = location(url)
        return label
    }

    @objc func renameClicked() { rename(table.clickedRow) }
    @objc func renameSelected() { rename(table.selectedRow) }
    @objc func revealClicked() {
        if queue.indices.contains(table.clickedRow) {
            NSWorkspace.shared.activateFileViewerSelecting([queue[table.clickedRow].url])
        }
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        if item.action == #selector(revealClicked) {
            return queue.indices.contains(table.clickedRow) && queue[table.clickedRow].url.isFileURL
        }
        if item.action == #selector(renameClicked) {
            return queue.indices.contains(table.clickedRow)
        }
        if item.action == #selector(renameSelected) { return queue.indices.contains(table.selectedRow) }
        return true
    }

    /// The name is only the app's label; the file on disk is not renamed.
    func rename(_ row: Int) {
        guard queue.indices.contains(row), window.attachedSheet == nil else { return }
        let url = queue[row].url
        let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 360, height: 24))
        input.stringValue = title(url)
        let alert = NSAlert()
        alert.messageText = "Your name for this video"
        alert.informativeText = "\(url.isFileURL ? "File" : "Link"): \(defaultName(url))\nLeave empty to show that name."
        alert.accessoryView = input
        alert.addButton(withTitle: "Save")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = input
        alert.beginSheetModal(for: window) { [weak self] response in
            guard let self = self, response == .alertFirstButtonReturn else { return }
            let name = input.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            self.names[location(url)] = name.isEmpty || name == self.defaultName(url) ? nil : name
            UserDefaults.standard.set(self.names, forKey: "names")
            if row == self.current { self.window.title = self.title(url) }
            self.table.reloadData()
        }
    }

    // MARK: keys, list, full screen

    /// YouTube's keyboard shortcuts.
    func handleKey(_ event: NSEvent) -> Bool {
        guard event.window === window, window.attachedSheet == nil,
              event.modifierFlags.intersection([.command, .control, .option]).isEmpty else { return false }
        let inList = window.firstResponder === table
        switch event.keyCode {
        case 49: togglePause()                        // space
        case 123: skip(-5)                            // left
        case 124: skip(5)                             // right
        case 126: if inList { return false }; changeVolume(5)
        case 125: if inList { return false }; changeVolume(-5)
        case 36: guard inList, queue.indices.contains(table.selectedRow) else { return false }
            play(table.selectedRow)                   // return
        case 51: guard inList else { return false }; removeSelected()
        case 53: guard window.styleMask.contains(.fullScreen) else { return false }; fullScreen()
        default:
            switch event.charactersIgnoringModifiers?.lowercased() {
            case "k": togglePause()
            case "j": skip(-10)
            case "l": skip(10)
            case "f": fullScreen()
            case "m": command(["cycle", "mute"])
            case "n": next()
            case "p": previous()
            case "<": changeSpeed(-1)
            case ">": changeSpeed(1)
            case ",": command(["frame-back-step"])
            case ".": command(["frame-step"])
            default: return false
            }
        }
        return true
    }

    /// Collapses or restores the queue; the player takes the freed width.
    @objc func toggleList() {
        scroll.isHidden.toggle()
        listButton.title = scroll.isHidden ? "Show List" : "Hide List"
    }

    @objc func fullScreen() { window.toggleFullScreen(nil) }

    /// Full screen shows the video alone; the controls return while the mouse moves.
    var listWasHidden = false
    func windowWillEnterFullScreen(_ notification: Notification) {
        listWasHidden = scroll.isHidden
        topBar.isHidden = true
        scroll.isHidden = true
        controls.isHidden = true
    }

    func windowWillExitFullScreen(_ notification: Notification) {
        hideTimer?.invalidate()
        topBar.isHidden = false
        scroll.isHidden = listWasHidden
        controls.isHidden = false
    }

    func showControls() {
        guard window.styleMask.contains(.fullScreen) else { return }
        controls.isHidden = false
        hideTimer?.invalidate()
        hideTimer = Timer.scheduledTimer(withTimeInterval: 2.5, repeats: false) { [weak self] _ in
            guard let self = self, self.window.styleMask.contains(.fullScreen) else { return }
            self.controls.isHidden = true
            NSCursor.setHiddenUntilMouseMoves(true)
        }
    }

    func buildMenu() {
        let main = NSMenu()
        func submenu(_ title: String, _ items: [(String, Selector, String)]) {
            let menu = NSMenu(title: title)
            for (name, action, key) in items { menu.addItem(withTitle: name, action: action, keyEquivalent: key) }
            let item = NSMenuItem()
            item.submenu = menu
            main.addItem(item)
        }
        submenu("Video Player", [("Quit Video Player", #selector(NSApplication.terminate(_:)), "q")])
        submenu("File", [("Open\u{2026}", #selector(openFiles), "o"),
                         ("Open URL\u{2026}", #selector(openLink), "u"),
                         ("Load Subtitles\u{2026}", #selector(openSubtitles), "O")])
        submenu("Edit", [("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"),
                         ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")])
        submenu("View", [("Show/Hide List", #selector(toggleList), "b"),
                         ("Rename\u{2026}", #selector(renameSelected), "e")])
        submenu("Window", [("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
                           ("Close", #selector(NSWindow.performClose(_:)), "w")])
        NSApp.mainMenu = main
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
