import Foundation

func start() throws {
    let options = Array(CommandLine.arguments.dropFirst())
    guard options.isEmpty || options == ["--setup"] || options == ["--check"] else {
        throw Failure("Usage: \(alias)-rdp [--setup | --check]")
    }
    let setup = options == ["--setup"]
    let check = options == ["--check"]
    var saved = setup ? nil : try Credential.load()
    if check && saved == nil { throw Failure("Run \(alias)-rdp --setup first.") }
    let enroll = saved == nil
    var password = try saved ?? Credential.prompt()
    saved = nil
    defer { password.resetBytes(in: 0..<password.count) }
    try withTunnel { socket in
        if enroll || check {
            try runClient(socket, password, verifyOnly: true)
            print("\(domain) RDP authentication succeeded.")
            if enroll {
                try Credential.save(password)
                print("Saved to this Mac’s login keychain.")
            }
        }
        if !setup && !check { try runClient(socket, password, verifyOnly: false) }
    }
}

signal(SIGPIPE, SIG_IGN)
umask(0o077)
do { try start() }
catch {
    FileHandle.standardError.write(Data("\(alias)-rdp: \(error)\n".utf8))
    exit(1)
}
