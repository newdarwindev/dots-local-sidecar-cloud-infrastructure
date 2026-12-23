import Foundation
import Security

func install(_ password: Data, onStrix: Bool) throws {
    let ssh = Process()
    ssh.executableURL = URL(fileURLWithPath: "/usr/bin/ssh")
    let target = onStrix ? "/var/lib/strix-rdp/credentials" : ".config/credstore.encrypted"
    let host = onStrix ? "strix" : alias
    let encryption = onStrix ? "host" : "host+tpm2"
    let destination = "\(target)/\(alias)-rdp"
    let command = "umask 077 && test ! -e \(destination) && systemd-creds --user --with-key=\(encryption) --name=\(alias)-rdp encrypt - \(destination)"
    ssh.arguments = ["-T", "-S", "none", "-o", "StrictHostKeyChecking=yes",
                     "-o", "PreferredAuthentications=publickey", "-o", "BatchMode=yes",
                     "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no",
                     "-o", "ConnectTimeout=8", host, onStrix ? "cd / && " + command : command]
    let input = Pipe()
    ssh.standardInput = input
    try ssh.run()
    try input.fileHandleForWriting.write(contentsOf: password)
    try input.fileHandleForWriting.close()
    ssh.waitUntilExit()
    guard ssh.terminationStatus == 0 else { throw Failure("Provisioning failed or the destination already exists.") }
    print("Encrypted \(title) RDP credential installed on \(host).")
}

func main() throws {
    let options = Array(CommandLine.arguments.dropFirst())
    guard options.isEmpty || options == ["--check"] || options == ["--provision"] || options == ["--enroll-strix"] else {
        throw Failure("Usage: \(alias)-rdp [--check | --provision | --enroll-strix]")
    }
    var item = try Credential.load()
    if item == nil && options == ["--provision"] {
        var bytes = [UInt8](repeating: 0, count: 24)
        guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else {
            throw Failure("Unable to generate credential.")
        }
        item = Data(bytes.map { String(format: "%02x", $0) }.joined().utf8)
        try Credential.save(item!)
    }
    guard var secret = item else { throw Failure("\(title) RDP is not enrolled in this Mac's Keychain.") }
    item = nil
    defer { secret.resetBytes(in: 0..<secret.count) }
    if options == ["--provision"] || options == ["--enroll-strix"] {
        return try install(secret, onStrix: options == ["--enroll-strix"])
    }
    try withTunnel { socket in
        try runClient(socket, secret, verifyOnly: !options.isEmpty)
        if !options.isEmpty { print("\(title) RDP authentication succeeded.") }
    }
}
signal(SIGPIPE, SIG_IGN)
umask(0o077)
do { try main() }
catch {
    FileHandle.standardError.write(Data("\(alias)-rdp: \(error)\n".utf8))
    exit(1)
}
