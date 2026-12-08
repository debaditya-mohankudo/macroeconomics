// Market Signals: the six tiles in a window, with a menu bar count of tiles that are not Fresh.
// Viewing only runs stock_tracker.utils.market_tiles, which owns the staleness rules.
// Built without Xcode, so no @State (its macro plugin ships only with Xcode).
import SwiftUI

struct Tile: Decodable, Identifiable {
    let id, label, skill, state, pill, problem, dir, arrow, signal, big, chg, watch, meta, headline, extra: String
    let stats: [[String]]
    var color: Color { state == "Fresh" ? .green : state == "Stale" ? .orange : .red }
}

struct Payload: Decodable { let tiles: [Tile] }

// Written into Info.plist by build.sh.
func setting(_ key: String) -> String { Bundle.main.object(forInfoDictionaryKey: key) as? String ?? "" }

final class Model: ObservableObject {
    @Published var tiles: [Tile] = []
    @Published var error = ""
    @Published var selected: String?
    @Published var pending: String?  // skill awaiting confirmation
    @Published var launchError = ""
    private var loading = false

    init() {
        selected = UserDefaults.standard.string(forKey: "open")  // `-open <tile id>`
        reload()
        Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in self?.reload() }
        NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification,
                                               object: nil, queue: .main) { [weak self] _ in self?.reload() }
    }

    var notFresh: Int { tiles.filter { $0.state != "Fresh" }.count }
    var badge: String { error.isEmpty ? "\(notFresh)" : "!" }

    func reload() {
        if loading { return }
        loading = true
        DispatchQueue.global().async {
            let result = Result { try Self.read() }
            DispatchQueue.main.async {
                self.loading = false
                switch result {
                case .success(let tiles): self.tiles = tiles; self.error = ""
                // Drop the old tiles: they must not go on saying Fresh.
                case .failure(let e): self.tiles = []; self.error = e.localizedDescription
                }
            }
        }
    }

    static func read() throws -> [Tile] {
        let repo = setting("RepoPath")
        let p = Process(), out = Pipe(), err = Pipe()
        p.executableURL = URL(fileURLWithPath: repo + "/.venv/bin/python")
        p.arguments = ["-m", "stock_tracker.utils.market_tiles"]
        p.currentDirectoryURL = URL(fileURLWithPath: repo)
        p.standardOutput = out
        p.standardError = err
        try p.run()
        let data = out.fileHandleForReading.readDataToEndOfFile()  // stderr stays small
        let errors = err.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        if p.terminationStatus != 0 {
            let last = String(decoding: errors, as: UTF8.self).split(separator: "\n").last ?? "no output"
            throw NSError(domain: "tiles", code: 1, userInfo: [NSLocalizedDescriptionKey: String(last)])
        }
        return try JSONDecoder().decode(Payload.self, from: data).tiles
    }

    // A login shell, because an app started from Finder has a bare PATH.
    func run(_ skill: String) {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        p.arguments = ["-na", "kitty", "--args", "--directory", setting("RepoPath"),
                       "/bin/zsh", "-lic", "exec claude \"$1\"", "zsh", skill]
        do {
            try p.run()
            p.waitUntilExit()
            launchError = p.terminationStatus == 0 ? "" : "Could not open kitty for \(skill)."
        } catch { launchError = error.localizedDescription }
    }
}

struct Card: View {
    let tile: Tile
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(tile.label).font(.headline)
                Spacer()
                Text(tile.pill).font(.caption).foregroundStyle(tile.color)
            }
            if !tile.signal.isEmpty { Text("\(tile.arrow) \(tile.signal)").font(.subheadline).lineLimit(2) }
            Text(tile.big.isEmpty ? tile.headline : tile.big)
                .font(tile.big.isEmpty ? .body : .system(size: 30, weight: .semibold))
                .lineLimit(3)
            if !tile.chg.isEmpty { Text(tile.chg).font(.callout).foregroundStyle(.secondary).lineLimit(2) }
            if !tile.problem.isEmpty { Text(tile.problem).font(.caption).foregroundStyle(.secondary) }
            Spacer(minLength: 0)
        }
        .padding(12)
        .frame(maxWidth: .infinity, minHeight: 150, alignment: .topLeading)
        .background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(tile.color.opacity(0.6)))
        .contentShape(Rectangle())
    }
}

struct Detail: View {
    let tile: Tile
    @ObservedObject var model: Model
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    Text(tile.label).font(.title2)
                    Text(tile.pill).foregroundStyle(tile.color)
                    ForEach([tile.problem, "\(tile.arrow) \(tile.signal)", tile.big, tile.chg]
                        .filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }, id: \.self) { Text($0) }
                    if !tile.headline.isEmpty { Text("Read: \(tile.headline)") }
                    Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 16, verticalSpacing: 4) {
                        ForEach(tile.stats.indices, id: \.self) { i in
                            GridRow {
                                Text(tile.stats[i][0]).foregroundStyle(.secondary)
                                Text(tile.stats[i][1])
                            }
                        }
                    }
                    if !tile.extra.isEmpty { Text(tile.extra) }
                    if !tile.watch.isEmpty { Text("Watch: \(tile.watch)") }
                    if !tile.meta.isEmpty { Text(tile.meta).font(.caption).foregroundStyle(.secondary) }
                }
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(20)
            }
            HStack {
                Button("Run skill…") { model.pending = tile.skill }
                Spacer()
                Button("Close") { model.selected = nil }.keyboardShortcut(.cancelAction)
            }
            .padding(12)
        }
        .frame(width: 560, height: 480)
        .confirm(model)
    }
}

extension View {
    // A run costs money and writes data, so it always asks.
    func confirm(_ model: Model) -> some View {
        alert("Run \(model.pending ?? "") in Claude Code?",
              isPresented: Binding(get: { model.pending != nil }, set: { if !$0 { model.pending = nil } }),
              presenting: model.pending) { skill in
            Button("Run") { model.run(skill) }
            Button("Cancel", role: .cancel) {}
        } message: { _ in Text("It opens in a new kitty window. The run fetches data and writes it.") }
    }
}

struct Board: View {
    @ObservedObject var model: Model
    var body: some View {
        ScrollView {
            if !model.error.isEmpty { Text("Read failed: \(model.error)").foregroundStyle(.red).padding() }
            if !model.launchError.isEmpty { Text(model.launchError).foregroundStyle(.red).padding() }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 270), spacing: 12)], spacing: 12) {
                ForEach(model.tiles) { tile in
                    Button { model.selected = tile.id } label: { Card(tile: tile) }.buttonStyle(.plain)
                }
            }
            .padding(12)
        }
        .toolbar { Button("Reload") { model.reload() }.keyboardShortcut("r") }
        .sheet(isPresented: Binding(get: { model.tiles.contains { $0.id == model.selected } },
                                    set: { if !$0 { model.selected = nil } })) {
            if let tile = model.tiles.first(where: { $0.id == model.selected }) { Detail(tile: tile, model: model) }
        }
    }
}

struct Menu_: View {
    @ObservedObject var model: Model
    @Environment(\.openWindow) private var openWindow
    func show(_ id: String?) {
        model.selected = id
        openWindow(id: "board")
        NSApp.activate(ignoringOtherApps: true)
    }
    var body: some View {
        if !model.error.isEmpty { Text("Read failed") }
        ForEach(model.tiles) { tile in Button("\(tile.label): \(tile.pill)") { show(tile.id) } }
        Divider()
        Button("Open Window") { show(nil) }
        Button("Quit") { NSApp.terminate(nil) }
    }
}

struct MenuLabel: View {
    @ObservedObject var model: Model
    var body: some View {
        Image(systemName: "chart.bar.fill")
        Text(model.badge)
    }
}

@main struct MarketSignals: App {
    @StateObject private var model = Model()
    var body: some Scene {
        Window("Market Signals", id: "board") { Board(model: model) }
            .defaultSize(width: 900, height: 560)
        MenuBarExtra { Menu_(model: model) } label: { MenuLabel(model: model) }
    }
}
