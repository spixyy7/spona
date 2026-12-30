import Foundation
import Security
import CryptoKit
import Network

enum Failure: String, Error {
    case invalid = "Neispravan QR kod ili format."
    case offline = "PC nije dostupan. Proveri mrežu i prijemnik."
    case denied = "Proveri izbor telefona na PC-ju ili ponovi uparivanje."
    case large = "Slika je prevelika ili format nije podržan."
    case cancelled = "Slanje je isključeno."
}

struct LinkInfo: Codable {
    let hosts: [String]
    let pin: Data
    var token: Data
    var identifier: String {
        SHA256.hash(data: token).prefix(4).map { String(format: "%02x", $0) }.joined()
    }

    init(_ qr: String) throws {
        let fields = qr.components(separatedBy: "|")
        guard fields.count == 4, fields[0] == "spona1" else { throw Failure.invalid }
        hosts = fields[1].components(separatedBy: ",")
        guard (1...12).contains(hosts.count), hosts.allSatisfy({ host in
            guard let bytes = IPv4Address(host)?.rawValue else { return false }
            return bytes[0] == 10 || (bytes[0] == 172 && (16...31).contains(bytes[1])) ||
                (bytes[0] == 192 && bytes[1] == 168) || (bytes[0] == 100 && (64...127).contains(bytes[1]))
        }) else { throw Failure.invalid }
        func decode(_ value: String) throws -> Data {
            let bytes = Array(value.utf8)
            guard bytes.count == 64 else { throw Failure.invalid }
            return try Data(stride(from: 0, to: 64, by: 2).map { i in
                guard let byte = UInt8(String(decoding: bytes[i...i+1], as: UTF8.self), radix: 16) else {
                    throw Failure.invalid
                }
                return byte
            })
        }
        pin = try decode(fields[2])
        token = try decode(fields[3])
    }

    static var file: URL {
        URL.applicationSupportDirectory.appending(path: "link.json")
    }

    func save() throws {
        var folder = Self.file.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try folder.setResourceValues(values)
        try JSONEncoder().encode(self).write(to: Self.file, options: [.atomic, .completeFileProtection])
    }

    func exchange(_ kind: UInt8, _ data: Data, allowed: @escaping () -> Bool) throws -> Data {
        guard kind == 1 || (!data.isEmpty && data.count <= (kind == 3 ? 65536 : 33554432)) else {
            throw Failure.large
        }
        for host in hosts {
            if !allowed() { throw Failure.cancelled }
            let queue = DispatchQueue(label: "org.spona.tls")
            let tls = NWProtocolTLS.Options()
            sec_protocol_options_set_verify_block(tls.securityProtocolOptions, { _, trust, complete in
                let chain = SecTrustCopyCertificateChain(sec_trust_copy_ref(trust).takeRetainedValue()) as? [SecCertificate]
                guard let cert = chain?.first else { complete(false); return }
                complete(Data(SHA256.hash(data: SecCertificateCopyData(cert) as Data)) == pin)
            }, queue)
            let connection = NWConnection(host: NWEndpoint.Host(host), port: 47616,
                                          using: NWParameters(tls: tls, tcp: NWProtocolTCP.Options()))
            defer { connection.cancel() }
            let ready = DispatchSemaphore(value: 0)
            connection.stateUpdateHandler = { state in
                switch state {
                case .ready, .failed: ready.signal()
                default: break
                }
            }
            connection.start(queue: queue)
            guard ready.wait(timeout: .now() + 4) == .success, case .ready = connection.state else { continue }
            func send(_ bytes: Data, _ count: Int) throws -> Data {
                if !allowed() { throw Failure.cancelled }
                let done = DispatchSemaphore(value: 0)
                var result = Data()
                connection.send(content: bytes, completion: .contentProcessed { error in
                    if error != nil { done.signal(); return }
                    connection.receive(minimumIncompleteLength: 1, maximumLength: 1) { first, _, _, _ in
                        result = first ?? Data()
                        if count > 1 && result.first == 89 {
                            connection.receive(minimumIncompleteLength: count-1, maximumLength: count-1) { tail, _, _, _ in
                                result.append(tail ?? Data())
                                done.signal()
                            }
                        } else { done.signal() }
                    }
                })
                guard done.wait(timeout: .now() + 25) == .success else { throw Failure.offline }
                if result.first == 78 { throw Failure.denied }
                if result.first == 66 { throw Failure.large }
                guard result.count == count, result.first == 89 else { throw Failure.offline }
                return Data(result.dropFirst())
            }
            let response = try send(Data([kind]) + token, kind == 1 ? 33 : 1)
            if kind == 1 { return response }
            var length = UInt32(data.count).bigEndian
            return try send(Data(bytes: &length, count: 4) + data, 1)
        }
        throw Failure.offline
    }
}
