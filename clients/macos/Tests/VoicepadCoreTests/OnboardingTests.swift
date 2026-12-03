import XCTest
@testable import VoicepadCore

final class OnboardingTests: XCTestCase {
    func testServerInputPreservesPortAndSubpathAndNormalizesTrailingSlash() throws {
        XCTAssertEqual(try ServerConfiguration.userURL("  https://voice.example.org:10443/voicepad  \n").absoluteString,
                       "https://voice.example.org:10443/voicepad/")
        XCTAssertEqual(try ServerConfiguration.userURL("http://localhost:8791").absoluteString, "http://localhost:8791/")
    }

    func testServerInputRejectsInsecureOrAmbiguousPaths() {
        for value in ["", "voice.example.org", "http://voice.example.org", "https://x.example/a?key=no", "https://x.example/a/../b", "https://x.example/a%2Fb", "https://x.example/a/%2e%2e", "https://user@x.example"] {
            XCTAssertThrowsError(try ServerConfiguration.userURL(value), value)
        }
    }

    func testOnboardingPrefersValidSavedURLAndDoesNotConfirmAnInvalidPreference() {
        let bundle = URL(string: "https://bundled.example/")!
        var choice = ServerConfiguration.setupSelection(saved: "https://custom.example/service", bundleURL: bundle)
        XCTAssertTrue(choice.confirmed)
        XCTAssertEqual(choice.url.absoluteString, "https://custom.example/service/")
        choice = ServerConfiguration.setupSelection(saved: "http://custom.example", bundleURL: bundle)
        XCTAssertFalse(choice.confirmed)
        XCTAssertEqual(choice.url, bundle)
    }

    func testSetupRequiresServerAccountIfEnabledAndMicrophoneOnly() {
        XCTAssertFalse(OnboardingReadiness(serverConfirmed: false, accountUsable: true, microphoneAllowed: true).canFinish)
        XCTAssertFalse(OnboardingReadiness(serverConfirmed: true, accountUsable: false, microphoneAllowed: true).canFinish)
        XCTAssertFalse(OnboardingReadiness(serverConfirmed: true, accountUsable: true, microphoneAllowed: false).canFinish)
        XCTAssertTrue(OnboardingReadiness(serverConfirmed: true, accountUsable: true, microphoneAllowed: true).canFinish)
    }
}
