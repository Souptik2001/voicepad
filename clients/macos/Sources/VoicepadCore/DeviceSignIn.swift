import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public struct DeviceCredential: Equatable, Sendable {
    public let token: String
    public let serverURL: URL

    public init(token: String, serverURL: URL) throws {
        guard matchesDeviceValue(token, pattern: #"[A-Za-z0-9_-]{1,256}"#) else { throw VoicepadError.invalidResponse }
        self.token = token
        self.serverURL = serverURL
    }
}

public struct DeviceSignInAttempt: Sendable {
    public let browserURL: URL
    public let userCode: String
    fileprivate let deviceCode: String
    fileprivate let serverURL: URL
    fileprivate let interval: Duration
    fileprivate let deadline: ContinuousClock.Instant
}

private func matchesDeviceValue(_ value: String, pattern: String) -> Bool {
    value.range(of: "\\A" + pattern + "\\z", options: .regularExpression) != nil
}

public enum DeviceSignInError: LocalizedError, Equatable, Sendable {
    case expired
    case serverMismatch
    case browserUnavailable

    public var errorDescription: String? {
        switch self {
        case .expired: return "This sign-in expired. Choose Sign In on This Mac to start again."
        case .serverMismatch: return "The device sign-in belongs to a different Voicepad server."
        case .browserUnavailable: return "Could not open the default browser. Try signing in again."
        }
    }
}

extension VoicepadAPI {
    public func accountsEnabled() async throws -> Bool {
        var request = try request(path: "api/account/config", method: "GET")
        request.timeoutInterval = 10
        do {
            return try await send(request, as: AccountConfiguration.self, showServerError: false).enabled
        } catch VoicepadError.backend(404, _) {
            // Compatibility with pre-account private servers, not a fallback for other errors.
            return false
        }
    }

    public func startDeviceSignIn(challenge: String) async throws -> DeviceSignInAttempt {
        let started = ContinuousClock.now
        let request = try accountPost("device/start", body: ["challenge": challenge])
        let result = try await send(request, as: DeviceStart.self, showServerError: false)
        let interval = result.interval ?? 3
        let lifetime = min(result.expiresIn ?? 600, 600)
        guard matchesDeviceValue(result.deviceCode, pattern: #"[A-Za-z0-9_-]{1,128}"#),
              matchesDeviceValue(result.userCode, pattern: #"[A-F0-9]{10}"#),
              (1...30).contains(interval), lifetime > 0,
              var browser = URLComponents(url: baseURL.appendingPathComponent("login"), resolvingAgainstBaseURL: false)
        else { throw VoicepadError.invalidResponse }
        let deadline = started.advanced(by: .seconds(lifetime))
        guard ContinuousClock.now < deadline else { throw DeviceSignInError.expired }
        browser.queryItems = [URLQueryItem(name: "device", value: result.userCode)]
        guard let browserURL = browser.url else { throw VoicepadError.invalidResponse }
        return DeviceSignInAttempt(browserURL: browserURL, userCode: result.userCode,
                                   deviceCode: result.deviceCode, serverURL: baseURL,
                                   interval: .seconds(interval), deadline: deadline)
    }

    public func pollDeviceSignIn(_ attempt: DeviceSignInAttempt, verifier: String) async throws -> DeviceCredential? {
        guard attempt.serverURL.absoluteString == baseURL.absoluteString else { throw DeviceSignInError.serverMismatch }
        let request = try accountPost("device/token", body: ["device_code": attempt.deviceCode, "verifier": verifier])
        do {
            let result = try await send(request, as: DeviceToken.self, showServerError: false)
            return try DeviceCredential(token: result.token, serverURL: baseURL)
        } catch VoicepadError.backend(409, _), VoicepadError.backend(403, _) {
            return nil
        } catch VoicepadError.backend(410, _) {
            throw DeviceSignInError.expired
        }
    }

    public func waitForDeviceCredential(_ attempt: DeviceSignInAttempt, verifier: String) async throws -> DeviceCredential {
        // A separate wall-clock deadline also bounds a slow or trickling poll response.
        try await withThrowingTaskGroup(of: DeviceCredential.self) { group in
            group.addTask {
                try await ContinuousClock().sleep(until: attempt.deadline)
                throw DeviceSignInError.expired
            }
            group.addTask {
                let clock = ContinuousClock()
                while clock.now < attempt.deadline {
                    try await clock.sleep(until: min(clock.now.advanced(by: attempt.interval), attempt.deadline))
                    try Task.checkCancellation()
                    guard clock.now < attempt.deadline else { break }
                    if let credential = try await pollDeviceSignIn(attempt, verifier: verifier) {
                        try Task.checkCancellation()
                        guard clock.now < attempt.deadline else { break }
                        return credential
                    }
                }
                throw DeviceSignInError.expired
            }
            defer { group.cancelAll() }
            guard let credential = try await group.next() else { throw CancellationError() }
            try Task.checkCancellation()
            return credential
        }
    }

    public func revokeDeviceCredential(_ credential: DeviceCredential) async throws {
        let request = try accountPost("logout", credential: credential)
        do {
            let reply = try await send(request, as: LogoutReply.self, showServerError: false)
            guard reply.ok else { throw VoicepadError.invalidResponse }
        } catch VoicepadError.backend(401, _) {
            // Already expired or revoked.
        }
    }

    private func accountPost(_ path: String, body: [String: String]? = nil,
                             credential: DeviceCredential? = nil) throws -> URLRequest {
        var request = try request(path: "api/account/" + path, method: "POST", credential: credential)
        request.timeoutInterval = 10
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONEncoder().encode(body)
        }
        return request
    }

    private struct AccountConfiguration: Decodable { let enabled: Bool }
    private struct DeviceToken: Decodable { let token: String }
    private struct LogoutReply: Decodable { let ok: Bool }
    private struct DeviceStart: Decodable {
        let deviceCode: String
        let userCode: String
        let expiresIn: Int?
        let interval: Int?

        enum CodingKeys: String, CodingKey {
            case deviceCode = "device_code", userCode = "user_code", expiresIn = "expires_in", interval
        }
    }
}
