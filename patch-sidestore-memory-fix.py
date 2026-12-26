#!/usr/bin/env python3
"""Port the SideStore #1616 Increased Memory Limit fix onto pinned LiveContainer SideStore."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-sidestore-memory-fix.py <SideStore source>")
root = Path(sys.argv[1]).resolve()


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    source = path.read_text()
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count} in {path}")
    path.write_text(source.replace(old, new, 1))
    print(f"Patched SideStore: {label}")


# Apple exposes Increased Memory Limit through the modern developer-services
# v1 bundleIdCapabilities relationship. The legacy updateAppID request alone
# does not enable this capability for free Apple Developer teams.
capability_source = root / "SideStore/Core/Auth/IncreasedMemoryLimitCapability.swift"
if capability_source.exists():
    raise SystemExit(f"Refusing to overwrite existing capability implementation: {capability_source}")
capability_source.write_text(r'''import Foundation

enum IncreasedMemoryLimitCapability {
    static let entitlement = "com.apple.developer.kernel.increased-memory-limit"

    static func isRequested(original: [String: any Sendable], custom: [String: any Sendable]?,
                            additionalValue: (any Sendable)?) -> Bool {
        (additionalValue as? Bool) ?? (custom?[entitlement] as? Bool)
            ?? (original[entitlement] as? Bool) ?? false
    }

    static func makeRequest(baseURL: URL, appID: String, name: String, bundleIdentifier: String,
                            teamID: String, headers: [String: String]) throws -> URLRequest {
        let capability: [String: Any] = [
            "type": "bundleIdCapabilities",
            "attributes": ["enabled": true, "settings": []],
            "relationships": [
                "capability": ["data": ["id": "INCREASED_MEMORY_LIMIT", "type": "capabilities"]]
            ]
        ]
        let body: [String: Any] = ["data": [
            "id": appID,
            "type": "bundleIds",
            "attributes": [
                "name": name,
                "identifier": bundleIdentifier,
                "teamId": teamID,
                "seedId": teamID,
                "bundleType": "bundle",
                "hasExclusiveManagedCapabilities": false
            ],
            "relationships": ["bundleIdCapabilities": ["data": [capability]]]
        ]]

        let url = baseURL.appendingPathComponent("bundleIds").appendingPathComponent(appID)
        var request = URLRequest(url: url)
        request.httpMethod = "PATCH"
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        for (key, value) in headers {
            request.setValue(value, forHTTPHeaderField: key)
        }
        request.setValue("application/vnd.api+json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/vnd.api+json", forHTTPHeaderField: "Accept")
        return request
    }

    static func enable(using request: URLRequest, session: URLSession = .shared) async throws {
        let (data, response) = try await session.data(for: request)
        guard let response = response as? HTTPURLResponse else {
            throw CapabilityError.invalidResponse
        }
        let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        let errors = json?["errors"] as? [[String: Any]] ?? []
        if !(200..<300).contains(response.statusCode) || !errors.isEmpty {
            let reason = errors.first?["detail"] as? String
                ?? errors.first?["title"] as? String
                ?? HTTPURLResponse.localizedString(forStatusCode: response.statusCode)
            throw CapabilityError.rejected(status: response.statusCode, reason: reason)
        }
        guard let resource = json?["data"] as? [String: Any],
              resource["id"] as? String == request.url?.lastPathComponent,
              resource["type"] as? String == "bundleIds" else {
            throw CapabilityError.invalidResponse
        }
    }

    private enum CapabilityError: LocalizedError {
        case invalidResponse
        case rejected(status: Int, reason: String)

        var errorDescription: String? {
            switch self {
            case .invalidResponse:
                return "Apple returned an invalid response while enabling Increased Memory Limit."
            case .rejected(let status, let reason):
                return "Could not enable Increased Memory Limit (HTTP \(status)): \(reason)"
            }
        }
    }
}
''')

proxy = root / "SideStore/Core/Auth/DeveloperPortalProxy.swift"
replace_once(
    proxy,
    '''    @discardableResult
    public func deleteAppID(_ appID: ALTAppID, team: ALTTeam? = nil) async throws -> Bool {''',
    '''    public func enableIncreasedMemoryLimit(for appID: ALTAppID, team: ALTTeam) async throws {
        let session = try await self.getSession()
        let api = ALTAppleAPI.shared
        let headers = api.customHeaders
        let anisette = session.anisetteData
        let request = try IncreasedMemoryLimitCapability.makeRequest(
            baseURL: api.servicesBaseURL,
            appID: appID.identifier,
            name: appID.name,
            bundleIdentifier: appID.bundleIdentifier,
            teamID: team.identifier,
            headers: [
                "User-Agent": headers.developerServices.userAgent,
                "Accept-Language": "en-us",
                "X-Apple-App-Info": headers.grandSlam.authApp,
                "X-Xcode-Version": session.xcodeVersion,
                "X-Apple-I-Identity-Id": session.dsid,
                "X-Apple-GS-Token": session.authToken,
                "X-Apple-I-MD-M": anisette.machineID,
                "X-Apple-I-MD": anisette.oneTimePassword,
                "X-Apple-I-MD-LU": anisette.localUserID,
                "X-Apple-I-MD-RINFO": anisette.routingInfo,
                "X-Mme-Device-Id": anisette.deviceID,
                "X-MMe-Client-Info": anisette.clientInfo,
                "X-Apple-I-Client-Time": anisette.clientTime,
                "X-Apple-Locale": anisette.locale,
                "X-Apple-I-Locale": anisette.locale,
                "X-Apple-I-TimeZone": anisette.timeZone
            ]
        )
        try await IncreasedMemoryLimitCapability.enable(using: request)
    }

    @discardableResult
    public func deleteAppID(_ appID: ALTAppID, team: ALTTeam? = nil) async throws -> Bool {''',
    "add modern Apple API request for Increased Memory Limit"
)

entitlements = root / "SideStore/Core/Operations/OperationEntitlements.swift"
replace_once(
    entitlements,
    "        .increasedMemoryLimit           : ALTEntitlement.increasedMemoryLimit,\n",
    "",
    "avoid treating Increased Memory Limit as a legacy App ID feature"
)

profiles = root / "SideStore/Core/Operations/PipelineOperations/FetchProvisioningProfilesOperation.swift"
replace_once(
    profiles,
    '''        let groupAppID = try await self.updateAppGroups(for: updatedAppID, targetAppBundle: targetAppBundle, team: team)
        
        verboseLog(targetAppBundle.dumpMachOInfo())''',
    '''        let groupAppID = try await self.updateAppGroups(for: updatedAppID, targetAppBundle: targetAppBundle, team: team)

        let requiresIncreasedMemoryLimit = IncreasedMemoryLimitCapability.isRequested(
            original: targetAppBundle.entitlements,
            custom: self.context.customEntitlementsByBundleID[targetAppBundle.bundleIdentifier],
            additionalValue: parentAppBundle == nil
                ? self.context.additionalEntitlements[.increasedMemoryLimit] : nil
        )
        if requiresIncreasedMemoryLimit {
            // Reassert after legacy updates, even when their features did not change.
            try await DeveloperPortalProxy.shared.enableIncreasedMemoryLimit(for: groupAppID, team: team)
        }
        
        verboseLog(targetAppBundle.dumpMachOInfo())''',
    "request Increased Memory Limit before downloading provisioning profile"
)

replace_once(
    profiles,
    '''        let profile = try await DeveloperPortalProxy.shared.downloadProvisioningProfile(for: groupAppID, deviceType: DeveloperPortalProxy.currentDeviceType, team: team)
        self.debugLog("[FetchProvisioningProfiles] Provisioning profile fetched for \\(groupAppID.bundleIdentifier) (Name: \\(profile.name), Expiration: \\(String(describing: profile.expirationDate)))")''',
    '''        let profile = try await DeveloperPortalProxy.shared.downloadProvisioningProfile(for: groupAppID, deviceType: DeveloperPortalProxy.currentDeviceType, team: team)
        if requiresIncreasedMemoryLimit,
           profile.entitlements[.increasedMemoryLimit] as? Bool != true {
            throw OperationError.invalidApp(reason: "Apple's provisioning profile for '\\(groupAppID.bundleIdentifier)' does not authorize Increased Memory Limit. Signing would drop the requested entitlement.")
        }
        self.debugLog("[FetchProvisioningProfiles] Provisioning profile fetched for \\(groupAppID.bundleIdentifier) (Name: \\(profile.name), Expiration: \\(String(describing: profile.expirationDate)))")''',
    "reject provisioning profiles that do not authorize Increased Memory Limit"
)

replace_once(
    profiles,
    '''        for (key, value) in entitlements {
            guard let feature = ALTFeature(entitlement: ALTEntitlement(rawValue: key)) else {''',
    '''        for (key, value) in entitlements {
            // This capability uses the modern JSON API after all legacy updates.
            if key == ALTEntitlement.increasedMemoryLimit.rawValue { continue }
            guard let feature = ALTFeature(entitlement: ALTEntitlement(rawValue: key)) else {''',
    "exclude Increased Memory Limit from the legacy App ID feature API"
)

print("SideStore Increased Memory Limit provisioning fix applied.")
