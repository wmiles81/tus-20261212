import SwiftUI

@main
struct TUSApp: App {
    @State private var failed = false
    @State private var help = false

    @AppStorage("privateOrigin") private var address = ""
    private let host = Bundle.main.bundleIdentifier == "local.tus.desk"
        && Bundle.main.object(forInfoDictionaryKey: "TUSCheckout") is String

    private var origin: URL? { host ? DeskView.desk : DeskView.privateOrigin(address) }

    @ViewBuilder private var setup: some View {
        if host {
            Setup()
        } else {
            PrivateSetup(address: address) { value in
                address = value
                failed = false
                help = false
            }
        }
    }

    var body: some Scene {
        Window("TUS · Executive Desk", id: "desk") {
            Group {
                if origin == nil {
                    setup.padding()
                } else if failed {
                    VStack(spacing: 18) {
                        Text(host ? "Can’t reach the local Desk" : "Can’t reach the private Desk").font(.title)
                        Text(host ? "Start the service on this Mac, then reconnect." :
                             "Check your private connection and the service on Coltrane.")
                        Text("Check history for any unconfirmed action.")
                        Button("Reconnect") { failed = false }.keyboardShortcut(.defaultAction)
                        setup
                    }.padding()
                } else if let origin {
                    DeskView(failed: $failed, origin: origin).id(origin)
                }
            }
            .frame(minWidth: 760, minHeight: 600)
            .toolbar {
                Button { help = true } label: { Label("Setup and pairing", systemImage: "key") }
                    .labelStyle(.titleAndIcon)
            }
            .sheet(isPresented: $help) {
                VStack {
                    setup
                    Button("Done") { help = false }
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

private struct PrivateSetup: View {
    @State var address: String
    let connect: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Connect to Coltrane").font(.title2.bold())
            Text("Join the private network. Verify this exact HTTPS address with the Owner before entering a pairing code.")
            TextField("https://desk.example.test", text: $address)
                .textFieldStyle(.roundedBorder)
            if let origin = DeskView.privateOrigin(address) {
                Button("Connect to " + origin.absoluteString) { connect(origin.absoluteString) }
            } else {
                Text("Use a lowercase DNS name and optional port. Leave out credentials and paths.")
            }
            Text("On a trusted management device, open Access. Issue a separate code for this app, then pair within five minutes. Start with companion access for inspection.")
            Text("Changing the address keeps sessions separate. Revoke the old enrollment in Access management before moving to another service.")
        }.frame(width: 500, alignment: .leading)
    }
}
