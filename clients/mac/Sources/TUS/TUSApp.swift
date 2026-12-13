import SwiftUI

@main
struct TUSApp: App {
    @State private var failed = false
    @State private var help = false

    var body: some Scene {
        Window("TUS · Executive Desk", id: "desk") {
            Group {
                if failed {
                    VStack(spacing: 18) {
                        Text("Can’t reach the local Desk").font(.title)
                        Text("Start the service on this Mac, then reconnect. Check history for any unconfirmed action.")
                        Button("Reconnect") { failed = false }.keyboardShortcut(.defaultAction)
                        Setup()
                    }.padding()
                } else {
                    DeskView(failed: $failed)
                }
            }
            .frame(minWidth: 760, minHeight: 600)
            .toolbar {
                Button { help = true } label: { Label("Setup and pairing", systemImage: "key") }
                    .labelStyle(.titleAndIcon)
            }
            .sheet(isPresented: $help) {
                VStack {
                    Setup()
                    Button("Done") { help = false }.keyboardShortcut(.defaultAction)
                }.padding()
            }
        }
        .defaultSize(width: 1100, height: 820)
    }
}

private struct Setup: View {
    let checkout = Bundle.main.object(forInfoDictionaryKey: "TUSCheckout") as? String ?? "your TUS checkout"

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Setup and pairing").font(.title2.bold())
            Text("Already paired elsewhere? In that Desk, use Access to issue an Owner code for this app. Enter it in “Pair this browser” within five minutes.")
            Text("For a stopped service, open Terminal in the checkout and run the start command below. Keep the checkout drive mounted.")
            Text(checkout).font(.body.monospaced())
            Text("bash clients/mac/package.sh start").font(.body.monospaced())
            Text("First Owner setup only").font(.headline)
            Text("Before starting, run these commands in that folder. Save the recovery secret offline, set a separate passphrase, then start and enter only the pairing code here.")
            Text("~/.venvs/tus/bin/python -m tus pair\n~/.venvs/tus/bin/python -m tus passphrase").font(.body.monospaced())
            Text("Lost access? Terminal pairing replaces existing sessions. Read docs/first-release.md before recovery.")
            Button("Show setup guide in Finder") {
                NSWorkspace.shared.selectFile(checkout + "/docs/first-release.md", inFileViewerRootedAtPath: "")
            }
        }.frame(width: 540, alignment: .leading).textSelection(.enabled)
    }
}
