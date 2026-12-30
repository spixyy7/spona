import Combine
import SwiftUI
import PhotosUI
import AVFoundation

struct Scanner: UIViewControllerRepresentable {
    let received: (String) -> Void
    func makeUIViewController(context: Context) -> Camera { Camera(received) }
    func updateUIViewController(_ controller: Camera, context: Context) {}

    final class Camera: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
        let session = AVCaptureSession()
        var handler: ((String) -> Void)?
        var preview: AVCaptureVideoPreviewLayer?
        init(_ receive: @escaping (String) -> Void) {
            handler = receive
            super.init(nibName: nil, bundle: nil)
        }
        required init?(coder: NSCoder) { nil }
        override func viewDidLoad() {
            super.viewDidLoad()
            AVCaptureDevice.requestAccess(for: .video) { granted in
                DispatchQueue.main.async {
                    guard granted, let camera = AVCaptureDevice.default(for: .video),
                          let input = try? AVCaptureDeviceInput(device: camera),
                          self.session.canAddInput(input) else { self.handler?(""); return }
                    self.session.addInput(input)
                    let output = AVCaptureMetadataOutput()
                    guard self.session.canAddOutput(output) else { self.handler?(""); return }
                    self.session.addOutput(output)
                    output.setMetadataObjectsDelegate(self, queue: .main)
                    output.metadataObjectTypes = [.qr]
                    let layer = AVCaptureVideoPreviewLayer(session: self.session)
                    layer.videoGravity = .resizeAspectFill
                    layer.frame = self.view.bounds
                    self.view.layer.addSublayer(layer)
                    self.preview = layer
                    DispatchQueue.global().async { self.session.startRunning() }
                }
            }
        }
        override func viewDidLayoutSubviews() {
            super.viewDidLayoutSubviews()
            preview?.frame = view.bounds
        }
        override func viewDidDisappear(_ animated: Bool) {
            super.viewDidDisappear(animated)
            session.stopRunning()
        }
        func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput items: [AVMetadataObject],
                            from connection: AVCaptureConnection) {
            if let code = (items.first as? AVMetadataMachineReadableCodeObject)?.stringValue {
                handler?(code)
                handler = nil
            }
        }
    }
}

@main
struct SponaApp: App {
    var body: some Scene { WindowGroup { Home().preferredColorScheme(.dark) } }
}

struct Home: View {
    @Environment(\.scenePhase) var phase
    @State private var link = try? JSONDecoder().decode(LinkInfo.self, from: Data(contentsOf: LinkInfo.file))
    @State private var scanner = false
    @State private var busy = false
    @State private var status = "Prikaži QR kod u Sponi na računaru."
    @State private var item: PhotosPickerItem?
    @State private var text = ""
    @AppStorage("photos") private var photos = false
    @AppStorage("messages") private var messages = false
    @AppStorage("shots") private var shots = false
    @AppStorage("since") private var since = 0.0
    @AppStorage("seen") private var seen = ""
    let timer = Timer.publish(every: 8, on: .main, in: .common).autoconnect()

    var body: some View {
        NavigationStack {
            Form {
                Section("Računar") {
                    if let link {
                        Label("Telefon  " + link.identifier, systemImage: "iphone")
                        Button("Prekini vezu", role: .destructive) {
                            photos = false
                            messages = false
                            shots = false
                            UserDefaults.standard.removeObject(forKey: link.routeKey)
                            self.link = nil
                            text = ""
                            try? FileManager.default.removeItem(at: LinkInfo.file)
                            status = "Veza je prekinuta."
                        }
                    } else {
                        Button("Skeniraj QR kod") { scanner = true }.disabled(busy)
                    }
                    if busy { ProgressView() }
                    Text(status).foregroundStyle(.secondary)
                }
                if link != nil {
                    Section("Dozvoli slanje na ovaj računar") {
                        Toggle("Odabrane slike", isOn: $photos)
                        Toggle("Tekst", isOn: $messages)
                        Toggle("Novi snimci ekrana", isOn: Binding(get: { shots }, set: { enabled in
                            shots = false
                            if enabled {
                                PHPhotoLibrary.requestAuthorization(for: .readWrite) { access in
                                    DispatchQueue.main.async {
                                        guard access == .authorized, link != nil else {
                                            status = "Za snimke ekrana odobri pun pristup slikama."
                                            return
                                        }
                                        since = Date().timeIntervalSince1970
                                        seen = ""
                                        shots = true
                                    }
                                }
                            }
                        }))
                        if shots { Text("Spona proverava nove snimke dok je otvorena i kada se vratiš u aplikaciju.").font(.footnote) }
                    }
                    if photos {
                        PhotosPicker(selection: $item, matching: .images) {
                            Label("Izaberi i pošalji sliku", systemImage: "photo")
                        }.disabled(busy)
                    }
                    if messages {
                        Section("Tekst") {
                            TextField("Unesi ili nalepi tekst", text: $text, axis: .vertical)
                            Button("Pošalji tekst") { send(3, Data(text.utf8)) }.disabled(text.isEmpty || busy)
                        }
                    }
                }
            }
            .navigationTitle("Spona")
            .tint(.mint)
            .sheet(isPresented: $scanner) {
                Scanner { qr in
                    scanner = false
                    if let info = try? LinkInfo(qr) { transfer(info, 1, Data(), nil) }
                    else { status = "Proveri dozvolu kamere i QR kod." }
                }
            }
            .onChange(of: item) { value in
                guard let value else { return }
                busy = true
                Task {
                    let raw = try? await value.loadTransferable(type: Data.self)
                    item = nil
                    busy = false
                    if let raw, let image = UIImage(data: raw), let bytes = image.jpegData(compressionQuality: 0.95) {
                        send(2, bytes)
                    } else { status = "Slika nije dostupna." }
                }
            }
            .onReceive(timer) { _ in checkShots() }
            .onChange(of: phase) { if $0 == .active { checkShots() } }
        }
    }

    func send(_ kind: UInt8, _ bytes: Data) {
        if let link, !busy { transfer(link, kind, bytes, nil) }
    }

    func transfer(_ info: LinkInfo, _ kind: UInt8, _ bytes: Data, _ asset: PHAsset?) {
        busy = true
        status = "Povezivanje…"
        let key = [1: "", 2: "photos", 3: "messages", 4: "shots"][Int(kind)]!
        let start = since
        DispatchQueue.global().async {
            do {
                let result = try info.exchange(kind, bytes) {
                    kind == 1 || (UserDefaults.standard.bool(forKey: key) &&
                        (kind != 4 || UserDefaults.standard.double(forKey: "since") == start))
                }
                DispatchQueue.main.async {
                    busy = false
                    if kind == 1 {
                        var paired = info
                        paired.token = result
                        do {
                            try paired.save()
                            photos = false
                            messages = false
                            shots = false
                            link = paired
                            status = "Označi isti broj telefona na računaru."
                        } catch { status = "Čuvanje veze nije uspelo." }
                    } else if link?.token == info.token {
                        if let asset, shots, start == since, let date = asset.creationDate {
                            let time = date.timeIntervalSince1970
                            seen = (time == since ? seen : "") + "|" + asset.localIdentifier + "|"
                            since = time
                        }
                        if kind == 3 { text = "" }
                        status = "Poslato na PC."
                    }
                }
            } catch {
                DispatchQueue.main.async {
                    busy = false
                    if let reason = error as? Failure, reason == .denied || reason == .large,
                       let asset, let date = asset.creationDate, shots, since == start, link?.token == info.token {
                        let time = date.timeIntervalSince1970
                        seen = (time == since ? seen : "") + "|" + asset.localIdentifier + "|"
                        since = time
                    }
                    status = (error as? Failure)?.rawValue ?? "Prenos nije uspeo."
                }
            }
        }
    }

    func checkShots() {
        guard phase == .active, shots, !busy, let link,
              PHPhotoLibrary.authorizationStatus(for: .readWrite) == .authorized else { return }
        let options = PHFetchOptions()
        options.predicate = NSPredicate(format: "creationDate >= %@ AND (mediaSubtype & %d) != 0",
            Date(timeIntervalSince1970: since) as NSDate, PHAssetMediaSubtype.photoScreenshot.rawValue)
        options.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: true)]
        let assets = PHAsset.fetchAssets(with: .image, options: options)
        for i in 0..<assets.count {
            let asset = assets.object(at: i)
            if seen.contains("|" + asset.localIdentifier + "|") { continue }
            busy = true
            let start = since
            PHImageManager.default().requestImageDataAndOrientation(for: asset, options: nil) { bytes, _, _, _ in
                DispatchQueue.main.async {
                    guard shots, since == start, let bytes, self.link?.token == link.token else {
                        busy = false
                        return
                    }
                    transfer(link, 4, bytes, asset)
                }
            }
            break
        }
    }
}
