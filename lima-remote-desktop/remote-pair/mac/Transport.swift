import Foundation

func withTunnel(_ body: (String) throws -> Void) throws {
    let folder = "/tmp/\(alias)-" + UUID().uuidString
    let socket = folder + "/rdp"
    let files = FileManager.default
    try files.createDirectory(atPath: folder, withIntermediateDirectories: false,
                              attributes: [.posixPermissions: 0o700])
    defer { try? files.removeItem(atPath: folder) }
    // The remote read sees EOF even if the launcher exits unexpectedly.
    let lifetime = Pipe()
    let tunnel = Process()
    tunnel.executableURL = URL(fileURLWithPath: "/usr/bin/ssh")
    tunnel.arguments = ["-T", "-S", "none", "-o", "BatchMode=yes",
                        "-o", "PreferredAuthentications=publickey", "-o", "StrictHostKeyChecking=yes",
                        "-o", "ForwardAgent=no", "-o", "ForwardX11=no", "-o", "ExitOnForwardFailure=yes",
                        "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=3",
                        "-L", socket + ":127.0.0.1:3389", alias,
                        domain.isEmpty ? "exec cat >/dev/null" :
                        "powershell.exe -NoProfile -NonInteractive -Command \"[Console]::ReadLine() | Out-Null\""]
    tunnel.standardInput = lifetime
    tunnel.standardOutput = FileHandle.nullDevice
    try tunnel.run()
    defer {
        try? lifetime.fileHandleForWriting.close()
        if tunnel.isRunning { tunnel.terminate() }
        tunnel.waitUntilExit()
    }
    for _ in 0..<150 {
        if !tunnel.isRunning { break }
        if files.fileExists(atPath: socket) {
            try body(socket)
            return
        }
        Thread.sleep(forTimeInterval: 0.1)
    }
    throw Failure("The SSH key tunnel to \(title) could not start.")
}

func runClient(_ socket: String, _ password: Data, verifyOnly: Bool) throws {
    let client = Process()
    client.executableURL = URL(fileURLWithPath: "/opt/homebrew/bin/sdl-freerdp")
    var args = ["/v:" + socket, "/u:\(login)", "/proxy:ignore",
                "/sec:nla", "/cert:deny,fingerprint:sha256:" + fingerprint,
                "/from-stdin:force", "+force-console-callbacks", "-sdl-connection-dialog",
                "/timeout:12000", "-clipboard", "/log-level:ERROR"]
    if !domain.isEmpty { args.append("/d:" + domain) }
    if verifyOnly { args += ["+auth-only"] }
    else { args += ["/t:\(title)", "+dynamic-resolution", "/size:1440x900"] }
    client.arguments = args
    let input = Pipe()
    client.standardInput = input
    let diagnostics = Pipe()
    if verifyOnly { client.standardError = diagnostics }
    try client.run()
    do {
        try input.fileHandleForWriting.write(contentsOf: password)
        try input.fileHandleForWriting.write(contentsOf: Data([10]))
        try input.fileHandleForWriting.close()
    } catch {
        try? input.fileHandleForWriting.close()
        if client.isRunning { client.terminate() }
        throw error
    }
    let report = verifyOnly ? String(decoding: diagnostics.fileHandleForReading.readDataToEndOfFile(),
                                     as: UTF8.self) : ""
    client.waitUntilExit()
    if verifyOnly {
        // SDL 3.35 returns 1 for a successful auth-only call on macOS.
        // A status code alone is ambiguous, so require the explicit result.
        guard client.terminationReason == .exit, [0, 1].contains(client.terminationStatus),
              report.contains("Authentication only, ERRBASE_SUCCESS [0x00000000]") else {
            let result = report.split(separator: "\n").last { $0.contains("Authentication only, ERR") }
            let reason = result.map { String($0.suffix(150)) } ?? "FreeRDP status \(client.terminationStatus)"
            throw Failure("RDP sign-in could not be verified. " + reason)
        }
        return
    }
    guard client.terminationReason == .exit, client.terminationStatus == 0 else {
        throw Failure("FreeRDP exited with status \(client.terminationStatus). Run \(alias)-rdp --check for diagnostics.")
    }
}
