import Cocoa
import WebKit
import os

/// UI state goes to the system log: sizes and flags only, never URLs or video ids.
/// log show --last 1h --predicate 'subsystem == "local.youtubeplayer"'
let uiLog = Logger(subsystem: "local.youtubeplayer", category: "ui")

/// Extracts the video id and optional start time from the common YouTube URL shapes.
func parseYouTube(_ input: String) -> (id: String, start: Int)? {
    var text = input.trimmingCharacters(in: .whitespacesAndNewlines)
    let idPattern = "^[A-Za-z0-9_-]{11}$"
    func isID(_ s: String) -> Bool { s.range(of: idPattern, options: .regularExpression) != nil }
    if isID(text) { return (text, 0) }
    if !text.contains("://") { text = "https://" + text }

    guard let url = URLComponents(string: text), let host = url.host?.lowercased() else { return nil }
    let parts = url.path.split(separator: "/").map(String.init)
    let query = Dictionary((url.queryItems ?? []).map { ($0.name, $0.value ?? "") },
                           uniquingKeysWith: { first, _ in first })
    var id: String?
    if host == "youtu.be" {
        id = parts.first
    } else if ["youtube.com", "youtube-nocookie.com"].contains(where: { host == $0 || host.hasSuffix("." + $0) }) {
        if parts.first == "watch" { id = query["v"] }
        else if parts.count > 1, ["embed", "shorts", "live", "v"].contains(parts[0]) { id = parts[1] }
    }
    guard let video = id, isID(video) else { return nil }
    return (video, seconds(query["t"] ?? query["start"] ?? ""))
}

/// "90", "90s" and "1h2m3s" all become seconds.
func seconds(_ value: String) -> Int {
    var total = 0, number = 0
    for c in value {
        if let d = c.wholeNumberValue { number = min(number * 10 + d, 1_000_000) }
        else {
            total += number * (c == "h" ? 3600 : c == "m" ? 60 : 1)
            number = 0
        }
    }
    return total + number
}

/// Mutes and fast-forwards video ads and clicks "Skip". It relies on YouTube's
/// class names, so check these first if ads start showing again.
let adSkipScript = #"""
(() => {
  if (!/(^|\.)youtube(-nocookie)?\.com$/.test(location.hostname)) return;
  let saved = null;
  setInterval(() => {
    const player = document.querySelector('.html5-video-player');
    const video = player && player.querySelector('video');
    if (!video) return;
    if (player.classList.contains('ad-showing')) {
      if (!saved) saved = { muted: video.muted, rate: video.playbackRate };
      video.muted = true;
      video.playbackRate = 16;
      if (isFinite(video.duration) && video.currentTime < video.duration - 0.5)
        video.currentTime = video.duration - 0.1;
      const skip = document.querySelector('.ytp-ad-skip-button, .ytp-ad-skip-button-modern, .ytp-skip-ad-button');
      if (skip) skip.click();
    } else if (saved) {
      video.muted = saved.muted;
      video.playbackRate = saved.rate;
      saved = null;
    }
  }, 250);
})();
"""#

/// The player page's own origin. The window never leaves it.
let origin = "https://local.youtubeplayer"

typealias Video = (id: String, start: Int, text: String)

func isListID(_ s: String) -> Bool { s.range(of: "^[A-Za-z0-9_-]{2,64}$", options: .regularExpression) != nil }

/// The playlist id of a YouTube link that names one. Mixes ("RD...") are
/// endless auto-generated lists, so those links stay single videos.
func parsePlaylist(_ input: String) -> String? {
    let text = input.contains("://") ? input : "https://" + input
    guard let url = URLComponents(string: text), let host = url.host?.lowercased(),
          host == "youtu.be" || host == "youtube.com" || host.hasSuffix(".youtube.com"),
          let list = url.queryItems?.first(where: { $0.name == "list" })?.value,
          isListID(list), !list.hasPrefix("RD") else { return nil }
    return list
}

enum Entry {
    case video(Video)
    case playlist(String)
}

/// Every video and playlist in a pasted blob: URLs separated by spaces, newlines or commas.
func parseList(_ input: String) -> [Entry] {
    input.components(separatedBy: CharacterSet.whitespacesAndNewlines.union(CharacterSet(charactersIn: ",")))
        .compactMap { word in
            if let list = parsePlaylist(word) { return .playlist(list) }
            return parseYouTube(word).map { .video(($0.id, $0.start, word)) }
        }
}

/// One row of the queue: a video, or a playlist holding videos.
final class Node {
    /// The video id, or the playlist id.
    let id: String
    let start: Int
    let text: String
    let isList: Bool
    var children: [Node] = []
    weak var parent: Node?

    init(_ video: Video) {
        (id, start, text) = video
        isList = false
    }

    init(list: String, videos: [String] = []) {
        id = list
        start = 0
        text = "https://www.youtube.com/playlist?list=" + list
        isList = true
        fill(videos)
    }

    func fill(_ videos: [String]) {
        children = videos.map { Node(($0, 0, "https://www.youtube.com/watch?v=" + $0)) }
        children.forEach { $0.parent = self }
    }

    /// The videos this row plays.
    var leaves: [Node] { isList ? children : [self] }

    /// As saved: a video is its pasted URL, a playlist its id and video ids.
    /// A playlist still loading is not saved.
    var saved: Any? {
        if !isList { return text }
        return children.isEmpty ? nil : ["list": id, "videos": children.map { $0.id }] as [String: Any]
    }

    static func restore(_ value: Any) -> Node? {
        if let text = value as? String { return parseYouTube(text).map { Node(($0.id, $0.start, text)) } }
        guard let dict = value as? [String: Any], let list = dict["list"] as? String,
              let videos = dict["videos"] as? [String], !videos.isEmpty else { return nil }
        return Node(list: list, videos: videos)
    }
}

/// Asks YouTube's embedded player, in a web view that is never shown, which
/// videos a playlist holds. No API key; the player reports at most 200.
final class PlaylistFetcher: NSObject, WKScriptMessageHandler {
    private var web: WKWebView?
    private var done: (([String]) -> Void)?

    init(_ list: String, done: @escaping ([String]) -> Void) {
        super.init()
        self.done = done
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(self, name: "list")
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: 640, height: 360), configuration: config)
        // `list` passed isListID, so it is safe inside the script.
        let html = """
        <!doctype html><meta name="referrer" content="strict-origin-when-cross-origin">
        <div id="player"></div>
        <script src="https://www.youtube.com/iframe_api"></script>
        <script>
        function onYouTubeIframeAPIReady() {
          const player = new YT.Player('player', {
            playerVars: { origin: '\(origin)' },
            events: { onReady: () => {
              player.cuePlaylist({ listType: 'playlist', list: '\(list)' });
              const timer = setInterval(() => {
                const ids = player.getPlaylist();
                if (ids && ids.length) { clearInterval(timer); window.webkit.messageHandlers.list.postMessage(ids); }
              }, 250);
            } }
          });
        }
        </script>
        """
        web?.loadHTMLString(html, baseURL: URL(string: origin))
        // A missing or private playlist never answers.
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { [weak self] in self?.finish([]) }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, let ids = message.body as? [String] else { return }
        finish(ids.filter { parseYouTube($0)?.id == $0 })
    }

    private func finish(_ ids: [String]) {
        guard let callback = done else { return }
        done = nil
        web?.configuration.userContentController.removeScriptMessageHandler(forName: "list")
        web = nil
        callback(ids)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandler,
    NSOutlineViewDataSource, NSOutlineViewDelegate, NSMenuItemValidation {
    var window: NSWindow!
    let field = NSTextField()
    var web: WKWebView!
    let table = NSOutlineView()
    let scroll = NSScrollView()
    var listButton: NSButton!
    /// Video and playlist titles by id, in memory only. A missing entry shows the URL.
    var titles: [String: String] = [:]
    /// Ids whose title was already asked for.
    var requested: Set<String> = []
    var fetchers: [ObjectIdentifier: PlaylistFetcher] = [:]
    let session = URLSession(configuration: .ephemeral)
    /// The user's own names by video or playlist id, shown instead of the YouTube title.
    /// Saved to disk apart from the queue, so a name outlives a removed row.
    var names = UserDefaults.standard.dictionary(forKey: "names") as? [String: String] ?? [:]
    /// Rows start collapsed. Saved after every change.
    var queue: [Node] = []
    var current: Node?
    var finished = false
    var fullscreenWatch: NSKeyValueObservation?
    /// Bumped on every load, so a message from a replaced page is ignored.
    var generation = 0

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()

        let config = WKWebViewConfiguration()
        // Cache, cookies and local storage stay in memory and are gone on quit.
        // Only the queue and the user's own names are saved.
        config.websiteDataStore = .nonPersistent()
        config.mediaTypesRequiringUserActionForPlayback = []
        config.preferences.isElementFullscreenEnabled = true
        // Runs inside the player's frame, which is why it is not main-frame only.
        config.userContentController.addUserScript(
            WKUserScript(source: adSkipScript, injectionTime: .atDocumentEnd, forMainFrameOnly: false))
        config.userContentController.add(self, name: "player")
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self

        field.placeholderString = "Paste YouTube video or playlist URLs and press Return to queue them"
        field.target = self
        field.action = #selector(enqueue)
        field.cell?.sendsActionOnEndEditing = false

        listButton = NSButton(title: "Hide List", target: self, action: #selector(toggleList))
        let bar = NSStackView(views: [
            field,
            NSButton(title: "Add", target: self, action: #selector(enqueue)),
            NSButton(title: "Next", target: self, action: #selector(next)),
            NSButton(title: "Remove", target: self, action: #selector(removeSelected)),
            listButton,
        ])
        bar.edgeInsets = NSEdgeInsets(top: 8, left: 8, bottom: 8, right: 8)
        let column = NSTableColumn(identifier: NSUserInterfaceItemIdentifier("title"))
        column.title = "Queue (double-click to play)"
        table.addTableColumn(column)
        table.outlineTableColumn = column
        table.autoresizesOutlineColumn = false
        table.columnAutoresizingStyle = .lastColumnOnlyAutoresizingStyle
        table.dataSource = self
        table.delegate = self
        table.target = self
        table.doubleAction = #selector(playClicked)
        table.allowsMultipleSelection = true
        let rowMenu = NSMenu()
        rowMenu.addItem(withTitle: "Rename\u{2026}", action: #selector(renameClicked), keyEquivalent: "")
        table.menu = rowMenu
        scroll.documentView = table
        scroll.hasVerticalScroller = true

        // Full screen moves the web view to another window and drops its
        // constraints, so the layout holds this box and the web view just fills it.
        let box = NSView()
        web.autoresizingMask = [.width, .height]
        box.addSubview(web)
        let content = NSStackView(views: [box, scroll])
        content.spacing = 0
        content.distribution = .fill
        let stack = NSStackView(views: [bar, content])
        stack.orientation = .vertical
        stack.spacing = 0

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 600),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "YouTube Player"
        window.contentView = stack
        window.contentMinSize = NSSize(width: 720, height: 320)
        NSLayoutConstraint.activate([
            bar.widthAnchor.constraint(equalTo: stack.widthAnchor),
            content.widthAnchor.constraint(equalTo: stack.widthAnchor),
            scroll.widthAnchor.constraint(equalToConstant: 260),
            scroll.heightAnchor.constraint(equalTo: content.heightAnchor),
            box.heightAnchor.constraint(equalTo: content.heightAnchor),
        ])
        window.center()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(field)
        NSApp.activate(ignoringOtherApps: true)

        fullscreenWatch = web.observe(\.fullscreenState) { [weak self] web, _ in
            let names: [WKWebView.FullscreenState: String] = [
                .notInFullscreen: "off", .enteringFullscreen: "entering",
                .inFullscreen: "on", .exitingFullscreen: "exiting"]
            self?.logState("fullscreen " + (names[web.fullscreenState] ?? "unknown"))
        }
        NotificationCenter.default.addObserver(forName: NSWindow.didEndLiveResizeNotification,
                                               object: window, queue: .main) { [weak self] _ in self?.logState("resized") }
        defer { logState("launched") }

        // The saved queue comes back without starting to play.
        queue = (UserDefaults.standard.array(forKey: "queue") ?? []).compactMap(Node.restore)
        table.reloadData()

        // URLs passed on the command line are queued and played at launch.
        add(parseList(CommandLine.arguments.dropFirst().joined(separator: " ")))
    }

    /// Logs after the current event, once layout has settled.
    func logState(_ event: String) {
        DispatchQueue.main.async { [self] in
            window.layoutIfNeeded()
            func size(_ s: NSSize) -> String { "\(Int(s.width))x\(Int(s.height))" }
            let state = "window=\(size(window.frame.size)) web=\(size(web.frame.size)) "
                + "webInWindow=\(web.window === window) listHidden=\(scroll.isHidden) "
                + "rows=\(queue.count) playing=\(current != nil && !finished)"
            // notice, not info: info messages are not kept on disk.
            uiLog.notice("\(event, privacy: .public): \(state, privacy: .public)")
        }
    }

    @objc func enqueue() {
        let entries = parseList(field.stringValue)
        guard !entries.isEmpty else {
            if field.stringValue.isEmpty { return }
            let alert = NSAlert()
            alert.messageText = "That doesn't look like a YouTube video or playlist URL."
            alert.beginSheetModal(for: window)
            return
        }
        field.stringValue = ""
        add(entries)
    }

    /// Appends to the queue; starts the first new video if nothing is playing.
    func add(_ entries: [Entry]) {
        var video: Node?
        for entry in entries {
            switch entry {
            case .video(let v):
                let node = Node(v)
                queue.append(node)
                video = video ?? node
            case .playlist(let list):
                let node = Node(list: list)
                queue.append(node)
                load(node)
            }
        }
        save()
        table.reloadData()
        if let video = video, current == nil || finished { play(video) }
    }

    /// Fills a new playlist row; the row is dropped if nothing comes back.
    func load(_ node: Node) {
        let key = ObjectIdentifier(node)
        fetchers[key] = PlaylistFetcher(node.id) { [weak self] ids in
            guard let self = self else { return }
            self.fetchers[key] = nil
            // Removed from the queue while it was loading.
            guard self.queue.contains(where: { $0 === node }) else { return }
            if ids.isEmpty {
                self.queue.removeAll { $0 === node }
                self.table.reloadData()
                let alert = NSAlert()
                alert.messageText = "Couldn't read that playlist."
                alert.informativeText = "\(node.text)\nIt may be private or deleted, or the network is down."
                alert.beginSheetModal(for: self.window)
                return
            }
            node.fill(ids)
            self.save()
            self.table.reloadData()
            if self.current == nil || self.finished { self.play(node.children[0]) }
        }
    }

    func save() {
        UserDefaults.standard.set(queue.compactMap { $0.saved }, forKey: "queue")
    }

    /// Asks YouTube's oEmbed endpoint for the title. On failure the URL stays.
    func fetchTitle(_ node: Node) {
        let id = node.id
        guard requested.insert(id).inserted else { return }
        var request = URLComponents(string: "https://www.youtube.com/oembed")!
        let page = node.isList ? node.text : "https://www.youtube.com/watch?v=" + id
        request.queryItems = [URLQueryItem(name: "url", value: page),
                              URLQueryItem(name: "format", value: "json")]
        session.dataTask(with: request.url!) { [weak self] data, _, _ in
            guard let data = data,
                  let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let title = json["title"] as? String else { return }
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.titles[id] = title
                self.redraw(id)
            }
        }.resume()
    }

    /// Redraws only the matching rows, so the selection survives.
    func redraw(_ id: String) {
        let rows = IndexSet((0..<table.numberOfRows).filter { (table.item(atRow: $0) as? Node)?.id == id })
        table.reloadData(forRowIndexes: rows, columnIndexes: IndexSet(integer: 0))
    }

    /// Collapses or restores the queue; the player takes the freed width.
    @objc func toggleList() {
        scroll.isHidden.toggle()
        listButton.title = scroll.isHidden ? "Show List" : "Hide List"
        logState("toggle list")
    }

    /// Every video in playing order, playlists opened up.
    var leaves: [Node] { queue.flatMap { $0.leaves } }

    @objc func next() {
        let all = leaves
        guard let i = all.firstIndex(where: { $0 === current }) else { return }
        if i + 1 < all.count { play(all[i + 1]) } else { finished = true; logState("queue finished") }
    }

    func node(atRow row: Int) -> Node? { row < 0 ? nil : table.item(atRow: row) as? Node }

    /// A playlist row starts at its first video and stays as it is.
    @objc func playClicked() {
        if let video = node(atRow: table.clickedRow)?.leaves.first { play(video) }
    }

    @objc func renameClicked() { rename(table.clickedRow) }
    @objc func renameSelected() { rename(table.selectedRow) }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        if item.action == #selector(renameClicked) { return node(atRow: table.clickedRow) != nil }
        if item.action == #selector(renameSelected) { return node(atRow: table.selectedRow) != nil }
        return true
    }

    /// Asks for the user's own name for a video or playlist. Saving it empty goes back to
    /// the YouTube title.
    func rename(_ row: Int) {
        guard let node = node(atRow: row), window.attachedSheet == nil else { return }
        let id = node.id
        let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 360, height: 24))
        input.stringValue = names[id] ?? titles[id] ?? ""
        let alert = NSAlert()
        alert.messageText = "Your name for this \(node.isList ? "playlist" : "video")"
        alert.informativeText = "YouTube title: \(titles[id] ?? "not available")\nLeave empty to show the YouTube title."
        alert.accessoryView = input
        alert.addButton(withTitle: "Save")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = input
        alert.beginSheetModal(for: window) { [weak self] response in
            guard let self = self, response == .alertFirstButtonReturn else { return }
            let name = input.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            // The unchanged YouTube title is not a name of the user's own.
            self.names[id] = name.isEmpty || name == self.titles[id] ? nil : name
            UserDefaults.standard.set(self.names, forKey: "names")
            self.redraw(id)
        }
    }

    /// Removes videos or whole playlists; a playlist emptied this way goes too.
    @objc func removeSelected() {
        let picked = table.selectedRowIndexes.compactMap { node(atRow: $0) }
        guard !picked.isEmpty else { return }
        let gone = Set(picked.flatMap { [$0] + $0.children }.map { ObjectIdentifier($0) })
        func removed(_ n: Node) -> Bool { gone.contains(ObjectIdentifier(n)) }
        // The first video after the playing one that is staying.
        let all = leaves
        let following = all.firstIndex(where: { $0 === current })
            .flatMap { all[$0...].first { !removed($0) } }
        for list in queue where list.isList && !list.children.isEmpty {
            list.children.removeAll(where: removed)
            if list.children.isEmpty { queue.removeAll { $0 === list } }
        }
        queue.removeAll(where: removed)
        save()
        table.deselectAll(nil)
        table.reloadData()
        if let playing = current, removed(playing) {
            // The playing video was removed: move on to the one that followed it.
            if let video = following { play(video); return }
            current = nil
            generation += 1
            web.loadHTMLString("", baseURL: URL(string: origin))
            table.reloadData()
            logState("player cleared")
        }
    }

    func outlineView(_ view: NSOutlineView, numberOfChildrenOfItem item: Any?) -> Int {
        (item as? Node)?.children.count ?? queue.count
    }

    func outlineView(_ view: NSOutlineView, child index: Int, ofItem item: Any?) -> Any {
        (item as? Node)?.children[index] ?? queue[index]
    }

    func outlineView(_ view: NSOutlineView, isItemExpandable item: Any) -> Bool { (item as! Node).isList }

    /// Titles are asked for as rows come into view, so a collapsed playlist
    /// costs one request, not one per video.
    func outlineView(_ view: NSOutlineView, viewFor column: NSTableColumn?, item: Any) -> NSView? {
        let node = item as! Node
        fetchTitle(node)
        let title = names[node.id] ?? titles[node.id]
        // A collapsed playlist carries the marker for the video inside it.
        let playing = node === current || (current?.parent === node && !view.isItemExpanded(node))
        var text = title ?? node.text
        if node.isList {
            text = node.children.isEmpty ? "Loading playlist\u{2026}" : "(\(node.children.count)) " + text
        }
        if playing { text = "\u{25B6} " + text }
        let label = NSTextField(labelWithString: text)
        label.lineBreakMode = title == nil ? .byTruncatingHead : .byTruncatingTail
        label.toolTip = [names[node.id], titles[node.id], node.text].compactMap { $0 }.joined(separator: "\n")
        return label
    }

    /// The playing marker moves between a playlist row and its video.
    func outlineViewItemDidExpand(_ notification: Notification) { redrawItem(notification) }
    func outlineViewItemDidCollapse(_ notification: Notification) { redrawItem(notification) }
    private func redrawItem(_ notification: Notification) {
        if let node = notification.userInfo?["NSObject"] as? Node { redraw(node.id) }
    }

    /// The player page reports that its video ended or cannot be played.
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        if message.frameInfo.isMainFrame, message.body as? Int == generation { next() }
    }

    func play(_ video: Node) {
        current = video
        finished = false
        generation += 1
        table.reloadData()
        // Playing never expands a playlist; scroll to its row instead.
        var row = table.row(forItem: video)
        if row < 0 { row = table.row(forItem: video.parent) }
        if row >= 0 { table.scrollRowToVisible(row) }
        // YouTube's embedded player needs a Referer (error 153 without one);
        // the base URL supplies it, using the app's bundle id.
        let html = """
        <!doctype html><meta name="referrer" content="strict-origin-when-cross-origin">
        <style>html,body{margin:0;height:100%;background:#000}iframe{width:100%;height:100%;border:0}</style>
        <div id="player"></div>
        <script src="https://www.youtube.com/iframe_api"></script>
        <script>
        function done() { window.webkit.messageHandlers.player.postMessage(\(generation)); }
        function onYouTubeIframeAPIReady() {
          new YT.Player('player', {
            width: '100%', height: '100%', videoId: '\(video.id)',
            playerVars: { autoplay: 1, start: \(video.start), origin: '\(origin)' },
            events: {
              onReady: e => e.target.playVideo(),
              onStateChange: e => { if (e.data === YT.PlayerState.ENDED) done(); },
              onError: () => setTimeout(done, 3000)
            }
          });
        }
        </script>
        """
        web.loadHTMLString(html, baseURL: URL(string: origin))
        logState("play")
    }

    /// Blocks links that would replace the player with another page. Frames inside
    /// the player are left alone; new-window links already open nothing.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let leaving = action.targetFrame?.isMainFrame == true
            && action.request.url?.host != URL(string: origin)?.host
        decisionHandler(leaving ? .cancel : .allow)
    }

    /// Without an Edit menu, Cmd+V does not work in the URL field.
    func buildMenu() {
        let main = NSMenu()
        func submenu(_ title: String, _ items: [(String, Selector, String)]) {
            let menu = NSMenu(title: title)
            for (name, action, key) in items { menu.addItem(withTitle: name, action: action, keyEquivalent: key) }
            let item = NSMenuItem()
            item.submenu = menu
            main.addItem(item)
        }
        submenu("YouTube Player", [("Quit YouTube Player", #selector(NSApplication.terminate(_:)), "q")])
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
