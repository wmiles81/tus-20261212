import SwiftUI

@main
struct TUSApp: App {
    @AppStorage("privateOrigin") private var address = ""
    @State private var editing = false

    var body: some Scene {
        WindowGroup {
            NavigationStack {
                if let origin = privateOrigin(address), !editing {
                    DeskView(origin: origin).id(origin)
                        .toolbar {
                            Button("Setup and pairing", systemImage: "key") { editing = true }
                                .labelStyle(.titleAndIcon)
                        }
                } else {
                    Setup(address: address) { approved in
                        address = approved.absoluteString
                        editing = false
                    }
                }
            }
        }
    }
}

private struct Setup: View {
    @State var address: String
    let connect: (URL) -> Void

    var body: some View {
        Form {
            Section {
                Label("Connect to Coltrane", systemImage: "lock.shield")
                    .font(.title2.bold()).foregroundStyle(.teal)
                Text("Join the private network and verify the exact HTTPS address with the Owner.")
                TextField("https://desk.example.test", text: $address)
                    .accessibilityLabel("Private Desk address")
                    .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                if let origin = privateOrigin(address) {
                    Button("Connect to " + origin.absoluteString) { connect(origin) }
                } else {
                    Text("Use a lowercase DNS name and optional port. Leave out credentials and paths.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
            Section("Pair this app") {
                Text("On a trusted management device, open Access and issue a code for this app. Start with companion access for inspection.")
                Text("Enter the code on the Desk within five minutes. Keep terminal and recovery codes on Coltrane.")
                Text("Changing services? Revoke the old enrollment in Access first. Each address requires its own pairing.")
            }
        }
        .navigationTitle("Setup and pairing")
        .navigationBarTitleDisplayMode(.inline)
    }
}
