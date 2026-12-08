import Cocoa
import WebKit

let home = URL(string: "https://www.netflix.com/browse")!

/// The window stays on Netflix; anything else would replace the player.
func isNetflix(_ url: URL?) -> Bool {
    guard let url, url.scheme == "https", let host = url.host?.lowercased() else { return false }
    return host == "netflix.com" || host.hasSuffix(".netflix.com")
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()

        let config = WKWebViewConfiguration()
        // Persistent store: the Netflix sign-in cookies survive a quit. WebKit keeps
        // them under this app's bundle id; the app never sees the password.
        config.websiteDataStore = .default()
        config.mediaTypesRequiringUserActionForPlayback = []
        config.preferences.isElementFullscreenEnabled = true
        // Netflix rejects WebKit's bare user agent; this completes it to Safari's.
        config.applicationNameForUserAgent = "Version/27.2 Safari/605.1.15"
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.allowsBackForwardNavigationGestures = true

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 750),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Netflix Player"
        window.collectionBehavior = .fullScreenPrimary
        // Full screen moves the web view out and it comes back without following the
        // window's size, so the window holds this box and the web view just fills it.
        let box = NSView(frame: window.contentRect(forFrameRect: window.frame))
        web.frame = box.bounds
        web.autoresizingMask = [.width, .height]
        box.addSubview(web)
        window.contentView = box
        window.contentMinSize = NSSize(width: 720, height: 450)
        window.center()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(web)
        NSApp.activate(ignoringOtherApps: true)
        goHome()
    }

    @objc func goHome() { web.load(URLRequest(url: home)) }
    @objc func goBack() { web.goBack() }
    @objc func reload() { web.reload() }

    /// Deletes cookies, cache and local storage, which signs this app out.
    @objc func signOut() {
        web.configuration.websiteDataStore.removeData(
            ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast
        ) { [weak self] in self?.goHome() }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let leaving = action.targetFrame?.isMainFrame == true && !isNetflix(action.request.url)
        decisionHandler(leaving ? .cancel : .allow)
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
        submenu("Netflix Player", [("Sign Out and Clear Data", #selector(signOut), ""),
                                   ("Quit Netflix Player", #selector(NSApplication.terminate(_:)), "q")])
        submenu("Edit", [("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"),
                         ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")])
        submenu("View", [("Home", #selector(goHome), "H"), ("Back", #selector(goBack), "["),
                         ("Reload", #selector(reload), "r")])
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
