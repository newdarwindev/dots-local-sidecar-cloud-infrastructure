import AppKit

func enroll() throws {
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    let dialog = NSAlert()
    dialog.messageText = "Set up \(domain) on Strix"
    dialog.informativeText = "Enter the Windows password for \(domain)\\\(login). FreeRDP will verify it on this Mac and send it through SSH for encrypted storage on the Strix relay."
    let field = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 360, height: 27))
    field.placeholderString = "Windows password"
    dialog.accessoryView = field
    dialog.addButton(withTitle: "Verify and Enroll Strix")
    dialog.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
    dialog.window.initialFirstResponder = field
    dialog.window.level = .floating
    app.activate(ignoringOtherApps: true)
    guard dialog.runModal() == .alertFirstButtonReturn else { throw Failure("Cancelled.") }
    var secret = Data(field.stringValue.utf8)
    field.stringValue = ""
    dialog.window.orderOut(nil)
    defer { secret.resetBytes(in: 0..<secret.count) }
    guard !secret.isEmpty, secret.count < 511, !secret.contains(10), !secret.contains(13), !secret.contains(0)
        else { throw Failure("Invalid input.") }
    try withTunnel { try runClient($0, secret, verifyOnly: true) }
    let ssh = Process()
    ssh.executableURL = URL(fileURLWithPath: "/usr/bin/ssh")
    ssh.arguments = ["-T","-S","none","-o","PreferredAuthentications=publickey",
                     "-o","StrictHostKeyChecking=yes","-o","BatchMode=yes","-o","ForwardAgent=no",
                     "-o","ClearAllForwardings=yes","-o","ConnectTimeout=10","strix",
                     "cd /var/lib/strix-rdp/credentials && umask 077 && systemd-creds --user --with-key=host --name=\(alias)-rdp encrypt - \(alias)-rdp.new && mv -f \(alias)-rdp.new \(alias)-rdp"]
    let input = Pipe()
    ssh.standardInput = input
    try ssh.run()
    try input.fileHandleForWriting.write(contentsOf: secret)
    try input.fileHandleForWriting.close()
    ssh.waitUntilExit()
    guard ssh.terminationStatus == 0 else { throw Failure("Strix enrollment failed.") }
    print("\(domain) authenticated. Encrypted credential installed on Strix.")
}
signal(SIGPIPE, SIG_IGN)
umask(0o077)
do { try enroll() } catch {
    FileHandle.standardError.write(Data("Enrollment: \(error)\n".utf8))
    exit(1)
}
