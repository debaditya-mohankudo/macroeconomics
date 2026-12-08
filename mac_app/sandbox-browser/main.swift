import Cocoa
import WebKit

/// One in-memory store shared by all tabs: cookies, cache and storage are gone on quit.
let store = WKWebsiteDataStore.nonPersistent()

/// A typed address becomes a URL; anything else becomes a search.
func address(_ input: String) -> URL? {
    let text = input.trimmingCharacters(in: .whitespacesAndNewlines)
    if text.isEmpty { return nil }
    let lower = text.lowercased()
    if lower.hasPrefix("https://") || lower.hasPrefix("http://") { return URL(string: text) }
    if !text.contains(" "), text.contains(".") || text.hasPrefix("localhost") {
        return URL(string: "https://" + text)
    }
    var search = URLComponents(string: "https://duckduckgo.com/")!
    search.queryItems = [URLQueryItem(name: "q", value: text)]
    return search.url
}

/// Same host, or one is a subdomain of the other. Deliberately narrower than "same
/// registered domain", which cannot be judged without the public suffix list.
func sameSite(_ url: URL?, _ page: String) -> Bool {
    guard var url else { return false }
    // blob:https://host/id carries its origin inside.
    if url.scheme == "blob", let inner = URL(string: String(url.absoluteString.dropFirst(5))) { url = inner }
    func bare(_ host: String) -> String { host.hasPrefix("www.") ? String(host.dropFirst(4)) : host }
    let a = bare(url.host?.lowercased() ?? ""), b = bare(page.lowercased())
    return !a.isEmpty && !b.isEmpty && (a == b || a.hasSuffix("." + b) || b.hasSuffix("." + a))
}

/// Whether a click or key press caused this. WebKit has no public property for it;
/// if the private one goes away, this answers no and only same-site pop-ups open.
func userInitiated(_ action: WKNavigationAction) -> Bool {
    action.responds(to: NSSelectorFromString("_isUserInitiated"))
        && (action.value(forKey: "_isUserInitiated") as? Bool ?? false)
}

/// One tab: a native window tab holding its own web view.
final class Tab: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    static var open: [Tab] = []
    let window: NSWindow
    let web: WKWebView
    let field = NSTextField()
    var observers: [NSKeyValueObservation] = []
    /// Host of the page on screen (or of the opener, in a tab that has shown none).
    var site = ""
    var saving: [WKDownload: URL] = [:]

    /// `config` is WebKit's own when a page opens a popup, otherwise a fresh one.
    init(config: WKWebViewConfiguration? = nil) {
        let configuration = config ?? {
            let fresh = WKWebViewConfiguration()
            fresh.websiteDataStore = store
            // Every window request reaches createWebViewWith, which decides.
            fresh.preferences.javaScriptCanOpenWindowsAutomatically = true
            fresh.preferences.isElementFullscreenEnabled = true
            fresh.applicationNameForUserAgent = "Version/27.2 Safari/605.1.15"
            return fresh
        }()
        web = WKWebView(frame: .zero, configuration: configuration)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 800),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        super.init()

        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        field.placeholderString = "Search or enter address"
        field.target = self
        field.action = #selector(go)
        field.cell?.sendsActionOnEndEditing = false

        let bar = NSStackView(views: [
            NSButton(title: "\u{25C0}", target: web, action: #selector(WKWebView.goBack(_:))),
            NSButton(title: "\u{25B6}", target: web, action: #selector(WKWebView.goForward(_:))),
            NSButton(title: "Reload", target: web, action: #selector(WKWebView.reload(_:))),
            field,
        ])
        bar.edgeInsets = NSEdgeInsets(top: 8, left: 8, bottom: 8, right: 8)
        let stack = NSStackView(views: [bar, web])
        stack.orientation = .vertical
        stack.spacing = 0

        window.isReleasedWhenClosed = false
        window.delegate = self
        window.tabbingMode = .preferred
        window.tabbingIdentifier = "browser"
        window.title = "New Tab"
        window.contentView = stack
        window.contentMinSize = NSSize(width: 600, height: 400)
        NSLayoutConstraint.activate([
            bar.widthAnchor.constraint(equalTo: stack.widthAnchor),
            web.widthAnchor.constraint(equalTo: stack.widthAnchor),
        ])

        observers = [
            web.observe(\.title) { [weak self] web, _ in
                self?.window.title = web.title.flatMap { $0.isEmpty ? nil : $0 } ?? "New Tab"
            },
            // The address bar shows where the page really is, not what was typed.
            web.observe(\.url) { [weak self] web, _ in
                if let url = web.url { self?.field.stringValue = url.absoluteString }
            },
        ]

        if let front = NSApp.keyWindow ?? Tab.open.last?.window {
            front.addTabbedWindow(window, ordered: .above)
        } else {
            window.center()
        }
        Tab.open.append(self)
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(field)
    }

    func load(_ url: URL) { web.load(URLRequest(url: url)) }

    @objc func go() {
        guard let url = address(field.stringValue) else { return }
        window.makeFirstResponder(web)
        load(url)
    }

    func windowWillClose(_ notification: Notification) {
        // Stops media and scripts in a closed tab.
        web.loadHTMLString("", baseURL: nil)
        Tab.open.removeAll { $0 === self }
    }

    /// Web pages only: no mailto:, file: or other apps' URL schemes. A download is
    /// kept only when the file comes from the site that asked for it.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let scheme = action.request.url?.scheme?.lowercased() ?? ""
        if !["https", "http", "about", "blob", "data"].contains(scheme) { return decisionHandler(.cancel) }
        if !action.shouldPerformDownload { return decisionHandler(.allow) }
        let from = action.sourceFrame.securityOrigin.host
        // data: is content the page already holds.
        let own = from == site || sameSite(URL(string: "https://" + from), site)
        decisionHandler(own && (scheme == "data" || sameSite(action.request.url, from)) ? .download : .cancel)
    }

    /// Attachments, and content the view cannot display, are downloads.
    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let header = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition")
        let attachment = header?.lowercased().hasPrefix("attachment") ?? false
        if response.canShowMIMEType && !attachment { return decisionHandler(.allow) }
        decisionHandler(sameSite(response.response.url, site) ? .download : .cancel)
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        if let host = webView.url?.host { site = host }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let files = FileManager.default
        let folder = files.urls(for: .downloadsDirectory, in: .userDomainMask)[0].resolvingSymlinksInPath()
        // No directories and no hidden files from a server-chosen name; never overwrite.
        var name = (suggestedFilename as NSString).lastPathComponent
        name = String(name.drop { $0 == "." })
        if name.isEmpty || name == "/" { name = "download" }
        let stem = (name as NSString).deletingPathExtension, ext = (name as NSString).pathExtension
        var target = folder.appendingPathComponent(name), n = 1
        while files.fileExists(atPath: target.path) {
            n += 1
            target = folder.appendingPathComponent(ext.isEmpty ? "\(stem) \(n)" : "\(stem) \(n).\(ext)")
        }
        saving[download] = target
        completionHandler(target)
    }

    func download(_ download: WKDownload, willPerformHTTPRedirection response: HTTPURLResponse,
                  newRequest request: URLRequest,
                  decisionHandler: @escaping (WKDownload.RedirectPolicy) -> Void) {
        decisionHandler(sameSite(request.url, site) ? .allow : .cancel)
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let file = saving.removeValue(forKey: download) else { return }
        report("Saved to Downloads", file.lastPathComponent)
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        saving[download] = nil
        report("Download failed", error.localizedDescription)
    }

    private func report(_ title: String, _ detail: String) {
        // A tab opened only to fetch the file has closed itself; use another window.
        guard let host = window.isVisible ? window : Tab.open.last?.window else { return }
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.beginSheetModal(for: host)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) {
        let failure = error as NSError
        // Cancelled loads (a newer one, or a blocked one) are not errors.
        if failure.code == NSURLErrorCancelled || failure.domain == "WebKitErrorDomain" { return }
        window.title = "Could not load"
        let alert = NSAlert()
        alert.messageText = "Could not load the page"
        alert.informativeText = error.localizedDescription
        alert.beginSheetModal(for: window)
    }

    /// A click may open any site in a new tab; a script on its own, only its own site.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        let from = action.sourceFrame.securityOrigin.host
        // The frame asking must belong to the page too, so an embedded third party cannot.
        let own = sameSite(action.request.url, from) && sameSite(action.request.url, site)
        guard userInitiated(action) || own else { return nil }
        let tab = Tab(config: configuration)
        tab.site = site
        return tab.web
    }

    func webViewDidClose(_ webView: WKWebView) { window.close() }

    @available(macOS 12.0, *)
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        decisionHandler(.deny)
    }

    /// JavaScript dialogs, labelled with the site that raised them.
    private func dialog(_ message: String, _ frame: WKFrameInfo) -> NSAlert {
        let alert = NSAlert()
        alert.messageText = "\(frame.securityOrigin.host) says"
        alert.informativeText = message
        return alert
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        dialog(message, frame).beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = dialog(message, frame)
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        let tab = Tab()
        // A URL passed on the command line is loaded at launch.
        if let first = CommandLine.arguments.dropFirst().first, let url = address(first) { tab.load(url) }
        NSApp.activate(ignoringOtherApps: true)
    }

    var current: Tab? { Tab.open.first { $0.window === NSApp.keyWindow } }

    @objc func newTab() { _ = Tab() }
    @objc func openLocation() { current.map { $0.field.selectText(nil) } }
    @objc func reload() { current?.web.reload() }
    @objc func back() { current?.web.goBack() }
    @objc func forward() { current?.web.goForward() }
    @objc func zoomIn() { current?.web.pageZoom *= 1.1 }
    @objc func zoomOut() { current?.web.pageZoom /= 1.1 }
    @objc func actualSize() { current?.web.pageZoom = 1 }

    func buildMenu() {
        let main = NSMenu()
        func submenu(_ title: String, _ items: [(String, Selector, String)]) {
            let menu = NSMenu(title: title)
            for (name, action, key) in items { menu.addItem(withTitle: name, action: action, keyEquivalent: key) }
            let item = NSMenuItem()
            item.submenu = menu
            main.addItem(item)
        }
        submenu("Sandbox Browser", [("Quit Sandbox Browser", #selector(NSApplication.terminate(_:)), "q")])
        submenu("File", [("New Tab", #selector(newTab), "t"), ("Open Location", #selector(openLocation), "l"),
                         ("Close Tab", #selector(NSWindow.performClose(_:)), "w")])
        submenu("Edit", [("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"),
                         ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")])
        submenu("View", [("Reload", #selector(reload), "r"), ("Back", #selector(back), "["),
                         ("Forward", #selector(forward), "]"), ("Zoom In", #selector(zoomIn), "="),
                         ("Zoom Out", #selector(zoomOut), "-"), ("Actual Size", #selector(actualSize), "0")])
        submenu("Window", [("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m")])
        NSApp.mainMenu = main
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
