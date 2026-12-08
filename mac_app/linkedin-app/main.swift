import Cocoa
import WebKit

let home = URL(string: "https://www.linkedin.com/feed/")!

func isLinkedIn(_ url: URL) -> Bool {
    guard let host = url.host?.lowercased() else { return false }
    return host == "linkedin.com" || host.hasSuffix(".linkedin.com")
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    var window: NSWindow!
    var web: WKWebView!

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()

        let config = WKWebViewConfiguration()
        // Persistent store: sign-in cookies survive a quit. WebKit keeps
        // them under this app's bundle id; the app never sees the password.
        config.websiteDataStore = .default()
        config.applicationNameForUserAgent = "Version/27.2 Safari/605.1.15"
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 820),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "LinkedIn"
        window.collectionBehavior = .fullScreenPrimary
        window.contentView = web
        window.contentMinSize = NSSize(width: 800, height: 500)
        window.center()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(web)
        NSApp.activate(ignoringOtherApps: true)
        clearCache { [weak self] in self?.goHome() }
    }

    @objc func goHome() { web.load(URLRequest(url: home)) }
    @objc func goBack() { web.goBack() }
    @objc func goForward() { web.goForward() }
    @objc func reload() { clearCache { [weak self] in self?.web.reloadFromOrigin() } }

    /// Drops cached responses so pages are fetched again. Cookies and local storage stay,
    /// so the app stays signed in.
    func clearCache(then done: @escaping () -> Void) {
        let types: Set<String> = [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache,
                                  WKWebsiteDataTypeFetchCache, WKWebsiteDataTypeServiceWorkerRegistrations]
        web.configuration.websiteDataStore.removeData(ofTypes: types, modifiedSince: .distantPast,
                                                      completionHandler: done)
    }

    /// Deletes cookies, cache and local storage, which signs this app out.
    @objc func signOut() {
        web.configuration.websiteDataStore.removeData(
            ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast
        ) { [weak self] in self?.goHome() }
    }

    /// Clicked links that leave LinkedIn open in the default browser. Redirects and form
    /// posts stay here, because sign-in and security checks may leave the site.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard action.targetFrame?.isMainFrame == true, let url = action.request.url else {
            return decisionHandler(.allow)
        }
        if url.scheme != "https" && url.scheme != "about" { return decisionHandler(.cancel) }
        if action.navigationType == .linkActivated && !isLinkedIn(url) {
            NSWorkspace.shared.open(url)
            return decisionHandler(.cancel)
        }
        decisionHandler(.allow)
    }

    /// LinkedIn opens some links in a new tab; there is one view, so load them in it.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url, url.scheme == "https" {
            if isLinkedIn(url) { webView.load(action.request) } else { NSWorkspace.shared.open(url) }
        }
        return nil
    }

    /// Without this, "attach" buttons (photo, resume) do nothing in a WKWebView.
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    /// Without an Edit menu, Cmd+V does not work in the sign-in form.
    func buildMenu() {
        let main = NSMenu()
        func submenu(_ title: String, _ items: [(String, Selector, String)]) {
            let menu = NSMenu(title: title)
            for (name, action, key) in items { menu.addItem(withTitle: name, action: action, keyEquivalent: key) }
            let item = NSMenuItem()
            item.submenu = menu
            main.addItem(item)
        }
        submenu("LinkedIn", [("Sign Out and Clear Data", #selector(signOut), ""),
                           ("Quit LinkedIn", #selector(NSApplication.terminate(_:)), "q")])
        submenu("Edit", [("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"),
                         ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")])
        submenu("View", [("Home", #selector(goHome), "H"), ("Back", #selector(goBack), "["),
                         ("Forward", #selector(goForward), "]"), ("Reload", #selector(reload), "r")])
        submenu("Window", [("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
                           ("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f"),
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
