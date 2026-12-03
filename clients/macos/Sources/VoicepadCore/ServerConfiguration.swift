import Foundation

public enum ServerConfiguration {
    public static let defaultURL = URL(string: "http://localhost:8791/")!
    public static let preferenceKey = "voicepad.setup.serverURL"

    public static func userURL(_ text: String) throws -> URL {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let url = try self.url(infoDictionary: ["VoicepadServerURL": trimmed])
        guard let path = URLComponents(url: url, resolvingAgainstBaseURL: false)?.percentEncodedPath,
              path.split(separator: "/", omittingEmptySubsequences: false).dropFirst().dropLast().allSatisfy({ segment in
                  guard let decoded = String(segment).removingPercentEncoding else { return false }
                  return !decoded.isEmpty && decoded != "." && decoded != ".." &&
                      !decoded.contains("/") && !decoded.contains("\\") && !decoded.contains("%") &&
                      decoded.unicodeScalars.allSatisfy { $0.value > 32 && $0.value != 127 }
              }) else { throw ConfigurationError.invalidURL }
        return url
    }

    public static func setupSelection(saved: String?, bundleURL: URL) -> (url: URL, confirmed: Bool) {
        if let saved, let url = try? userURL(saved) { return (url, true) }
        return (bundleURL, false)
    }

    public enum ConfigurationError: LocalizedError {
        case invalidURL
        public var errorDescription: String? {
            "Enter the full HTTPS server URL, including any port or path. HTTP is allowed only for a server on this Mac. Do not include credentials, a query, or a fragment."
        }
    }

    /// A missing bundle key selects loopback. An invalid present key is never silently ignored.
    public static func url(infoDictionary: [String: Any]?) throws -> URL {
        guard let value = infoDictionary?["VoicepadServerURL"] else { return defaultURL }
        guard let string = value as? String,
              string.unicodeScalars.allSatisfy({ $0.value > 32 && $0.value < 127 }),
              !string.contains("\\"),
              string.range(of: "%(?![0-9A-Fa-f]{2})", options: .regularExpression) == nil,
              var components = URLComponents(string: string),
              let scheme = components.scheme, ["http", "https"].contains(scheme),
              let host = components.host, !host.isEmpty,
              components.user == nil, components.password == nil,
              components.query == nil, components.fragment == nil,
              let authority = string.components(separatedBy: "://").dropFirst().first?.components(separatedBy: "/").first,
              authority.range(of: "^(?:[A-Za-z0-9.-]+|\\[[0-9A-Fa-f:]+\\])(?::[0-9]+)?$", options: .regularExpression) != nil,
              components.port.map({ (1...65535).contains($0) }) ?? true else {
            throw ConfigurationError.invalidURL
        }
        let octets = host.split(separator: ".", omittingEmptySubsequences: false)
        let ipv4Loopback = octets.count == 4 && octets.first == "127" && octets.allSatisfy {
            guard let number = Int($0), (0...255).contains(number) else { return false }
            return String(number) == $0
        }
        let loopback = host.lowercased() == "localhost" || host == "[::1]" || host == "::1" || ipv4Loopback
        guard scheme == "https" || loopback else { throw ConfigurationError.invalidURL }
        if !components.percentEncodedPath.hasSuffix("/") { components.percentEncodedPath += "/" }
        guard let url = components.url else { throw ConfigurationError.invalidURL }
        return url
    }
}

public struct OnboardingReadiness {
    public let serverConfirmed: Bool
    public let accountUsable: Bool
    public let microphoneAllowed: Bool

    public init(serverConfirmed: Bool, accountUsable: Bool, microphoneAllowed: Bool) {
        self.serverConfirmed = serverConfirmed
        self.accountUsable = accountUsable
        self.microphoneAllowed = microphoneAllowed
    }

    public var canFinish: Bool { serverConfirmed && accountUsable && microphoneAllowed }
}
