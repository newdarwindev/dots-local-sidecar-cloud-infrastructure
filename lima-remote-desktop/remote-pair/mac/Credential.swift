import AppKit
import Security

struct Failure: Error, CustomStringConvertible {
    let description: String
    init(_ message: String) { description = message }
}

enum Credential {
    private static let item: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "local.\(alias).rdp",
        kSecAttrAccount as String: account,
        kSecAttrSynchronizable as String: false
    ]

    private static func check(_ status: OSStatus) throws {
        if status != errSecSuccess {
            let message = SecCopyErrorMessageString(status, nil) as String? ?? "\(status)"
            throw Failure("Keychain error — \(message)")
        }
    }

    static func load() throws -> Data? {
        var query = item
        query[kSecReturnData as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        try check(status)
        guard let data = result as? Data else { throw Failure("Unreadable Keychain item.") }
        return data
    }

    static func save(_ data: Data) throws {
        var new = item
        new[kSecAttrLabel as String] = "\(title) Remote Desktop (\(login))"
        new[kSecValueData as String] = data
        let status = SecItemAdd(new as CFDictionary, nil)
        if status == errSecDuplicateItem {
            try check(SecItemUpdate(item as CFDictionary, [kSecValueData as String: data] as CFDictionary))
        } else {
            try check(status)
        }
    }

    static func prompt() throws -> Data {
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let alert = NSAlert()
        alert.messageText = "Connect to \(domain)"
        alert.informativeText = "Enter the Windows password for \(domain)\\\(login). FreeRDP will verify it before saving it to this Mac’s login keychain."
        let field = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 330, height: 26))
        field.placeholderString = "Windows password"
        alert.accessoryView = field
        alert.addButton(withTitle: "Verify and Save")
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        alert.window.initialFirstResponder = field
        alert.window.level = .floating
        app.activate(ignoringOtherApps: true)
        defer { field.stringValue = ""; alert.window.orderOut(nil) }
        guard alert.runModal() == .alertFirstButtonReturn else { throw Failure("Cancelled.") }
        let value = Data(field.stringValue.utf8)
        guard !value.isEmpty, value.count < 511, !value.contains(10), !value.contains(13), !value.contains(0)
            else { throw Failure("Enter a nonempty, single-line password.") }
        return value
    }
}
