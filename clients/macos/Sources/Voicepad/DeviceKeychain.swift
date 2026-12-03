#if os(macOS)
import CryptoKit
import Foundation
import Security
import VoicepadCore

struct DeviceProof {
    let verifier: String
    let challenge: String

    init() throws {
        var random = Data(count: 32)
        let status = random.withUnsafeMutableBytes { bytes -> OSStatus in
            guard let address = bytes.baseAddress else { return errSecParam }
            return SecRandomCopyBytes(kSecRandomDefault, bytes.count, address)
        }
        guard status == errSecSuccess else { throw RandomFailure() }
        let verifier = Self.base64URL(random)
        self.verifier = verifier
        challenge = Self.base64URL(Data(SHA256.hash(data: Data(verifier.utf8))))
    }

    private static func base64URL(_ data: Data) -> String {
        data.base64EncodedString().replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }

    private struct RandomFailure: LocalizedError {
        var errorDescription: String? { "macOS could not generate a secure device sign-in code." }
    }
}

/// Use the local, file-based macOS Keychain for ad-hoc builds (no access-group entitlement).
/// Isolate synchronous Security calls from AppKit's main actor.
actor DeviceKeychain {
    let serverURL: URL

    init(serverURL: URL) { self.serverURL = serverURL }

    private var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "dev.voicepad.mac.device",
         kSecAttrAccount as String: serverURL.absoluteString]
    }

    func read() throws -> DeviceCredential? {
        var lookup = query
        lookup[kSecReturnData as String] = true
        lookup[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(lookup as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        try check(status)
        guard let data = result as? Data, let token = String(data: data, encoding: .utf8) else {
            throw Failure()
        }
        return try DeviceCredential(token: token, serverURL: serverURL)
    }

    func save(_ credential: DeviceCredential) throws {
        guard credential.serverURL.absoluteString == serverURL.absoluteString else {
            throw DeviceSignInError.serverMismatch
        }
        var attributes = query
        let data = Data(credential.token.utf8)
        attributes[kSecValueData as String] = data
        let status = SecItemAdd(attributes as CFDictionary, nil)
        if status == errSecDuplicateItem {
            try check(SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary))
        } else {
            try check(status)
        }
    }

    func remove() throws {
        let status = SecItemDelete(query as CFDictionary)
        if status != errSecItemNotFound { try check(status) }
    }

    private func check(_ status: OSStatus) throws {
        guard status == errSecSuccess else { throw Failure() }
    }

    private struct Failure: LocalizedError {
        var errorDescription: String? { "Couldn't access the Voicepad item in macOS Keychain. Unlock Keychain and try again." }
    }
}
#endif
