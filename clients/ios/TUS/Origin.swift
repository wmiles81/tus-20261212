import CryptoKit
import Foundation

// Keep setup in step with tus/remote.py. Validate before URL performs any normalization.
func privateOrigin(_ text: String) -> URL? {
    let pattern = #"\Ahttps://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::[1-9][0-9]{0,4})?/?\z"#
    guard text.utf8.count <= 268, text.range(of: pattern, options: .regularExpression) != nil,
          let url = URL(string: text), let host = url.host, host.count <= 253,
          !host.hasSuffix(".localhost"), (1...65535).contains(url.port ?? 443) else { return nil }
    let port = url.port ?? 443
    return URL(string: "https://" + host + (port == 443 ? "" : ":\(port)") + "/")
}

func allows(_ url: URL, origin: URL) -> Bool {
    guard let approved = privateOrigin(origin.absoluteString) else { return false }
    return url.scheme == "https" && url.host == approved.host && (url.port ?? 443) == (approved.port ?? 443)
        && url.user == nil && url.password == nil
}

func canReveal(active: Bool, sessionStatus: Int) -> Bool {
    active && sessionStatus == 200
}

// WebKit cookies are shared across ports. Use a separate persistent profile for each authority.
func profileID(_ origin: URL) -> UUID {
    let digest = SHA256.hash(data: Data(origin.absoluteString.utf8))
    return digest.withUnsafeBytes { UUID(uuid: $0.loadUnaligned(as: uuid_t.self)) }
}

func resourceRules(_ origin: URL) -> String? {
    guard let approved = privateOrigin(origin.absoluteString) else { return nil }
    let prefix = approved.absoluteString.replacingOccurrences(of: ".", with: "[.]")
    return """
    [
      {"trigger":{"url-filter":".*"},"action":{"type":"block"}},
      {"trigger":{"url-filter":"^\(prefix)"},"action":{"type":"ignore-previous-rules"}},
      {"trigger":{"url-filter":"^blob:\(prefix)"},"action":{"type":"ignore-previous-rules"}}
    ]
    """
}
