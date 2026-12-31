<div align="center">
<img src="docs/icon.png" width="88" alt="Spona">

# Spona

Send pictures, screenshots and text from Android or iPhone to a Windows gallery over Wi-Fi or Tailscale.

**Windows 0.8.2 · Android 1.0.2 (Android 10+) · iOS 16+**

[Windows installer](https://github.com/spixyy7/spona/releases/latest) · [Android 1.0.2](https://github.com/spixyy7/spona/releases/tag/android-v1.0.2) · [iPhone 1.0.1](https://github.com/spixyy7/spona/releases/download/v0.8.1/Spona-1.0.1.ipa)
</div>

The iPhone package needs device signing before installation.

## Android language

Tap the language button in the top-right corner, before or after pairing. Choose **English**, **Srpski** (Latin script) or **Follow device language**. A Serbian device locale uses Serbian, and other device languages default to English. On Android 13 and newer, the selection is also available in Android’s per-app language settings. Switching languages keeps your pairing and sharing preferences.

## Pair a phone

1. Start Spona on Windows. Choose **Change** to set a save folder, then open **Phones** or press **F5**.
2. Spona automatically detects Wi-Fi, wired LAN and Tailscale. Wait for the network names to appear. At least one route must be reachable from the phone.
3. Click **Show one-time QR code**. Scan it inside Spona on your phone. On Android you can also choose a saved QR image. Use only a code displayed by your own computer.
4. The QR code closes automatically when pairing succeeds. Look for the green **✓ Upareno** (Paired) confirmation. Compare the eight-character ID on both screens and check the matching phone on the PC. Newly paired phones start unchecked.
5. Enable only the kinds of data you want to send on the phone. All three switches start off.

Keep the Windows app running. You can close the Phones panel after pairing. Uncheck a phone to pause receipt, use **Forget** to revoke that device, or use **Disconnect all phones** to revoke every device. To switch computers, disconnect in the mobile app and pair again.

## Automatic network switching

Spona checks Windows adapters every three seconds. It listens on the available networks and stops listening on addresses that disappear. The phone tries the last working route first, then the other known addresses. If Tailscale disconnects while you are on the same Wi-Fi, the next transfer can go directly over Wi-Fi. When you leave home, keep Tailscale connected on both devices. The Phones panel shows the last successful route.

The receiver shares updated addresses with the paired phone after a successful transfer. It remembers the last Tailscale address for future pairing. If the local address changes and saved addresses fail, the app tries local discovery using Bonjour/mDNS and verifies the same pinned certificate. A network change does not approve a new phone or turn on sharing.

For a new Tailscale installation, make one transfer while both routes are available so the phone can learn the new address. If no saved address works and the network blocks local discovery, pair again with a fresh code.

## Sending

| On the phone | What happens |
| --- | --- |
| **Selected photos** / **Odabrane slike** | Pick images on Android and confirm the selection. On iOS the selected image is sent immediately as a JPEG. |
| **Text** / **Tekst** | Type or paste text and tap **Send text** or **Pošalji tekst**. Open **Phones → Copy last text** on Windows to copy it. Spona does not read the mobile clipboard in the background. |
| **New screenshots** / **Novi snimci ekrana** | Allow full photo access to detect screenshots taken after you enable the switch. Screenshots can contain sensitive information. Turn this off before taking a private screenshot. |

Android also accepts images and plain text from the system Share sheet. A share opens Spona for confirmation. The Android picker accepts up to 25 images per selection.

Android watches MediaStore for new screenshots and checks periodically for missed changes. Detection uses screenshot folders and common filenames. Manufacturer-specific naming can cause misses, and files saved in a screenshot folder may be treated as screenshots. Android power management can delay jobs. After a force-stop, reopen the app.

iOS uses the Photos screenshot subtype. It checks while Spona is active and when you return to it. Keep the screenshot in Photos until the transfer finishes. iOS does not guarantee a background check immediately after capture.

Both clients can catch up after a network interruption while automatic sending remains enabled. Screenshots explicitly rejected by the receiver are skipped. Turning the switch off and back on starts a new time window.

## Gallery

Received files appear in the selected Windows folder. Originals stay on the phone. Images are named from their content, so retrying an identical transfer does not create a second file in that folder.

- Use **Select** or **Ctrl+A** to compare images, then **Ctrl+C** to copy as a grid, a row or separate images.
- Press **F11** for fullscreen or **M** to annotate. Save a marked copy alongside the original.
- **Ctrl+O** opens the folder. **Ctrl+L** changes it. **Ctrl+Z** undoes a supported edit or deletion.

The mobile receiver accepts PNG, JPEG and WebP up to 32 MiB and 50 megapixels, and UTF-8 text up to 64 KiB. For an unsupported phone image, export a JPEG or PNG first.

## Connection and privacy

Pairing uses a five-minute single-use invitation containing local connection details, a certificate fingerprint and a random secret. Treat that QR code as private. TLS clients pin the certificate before sending credentials. Each phone receives a separate random credential. The PC keeps its hash and the selection state, and checks access before accepting and again before saving a transfer.

The Windows identity and paired-device state live under `%LOCALAPPDATA%\Spona\Mobile`. Preferences live under `%APPDATA%\Spona`. A new installation generates its own identity. The repository contains no preconfigured receiver. Pairing authenticates possession of a credential and does not attest the installed app binary.

Spona listens on TCP 47616 on detected private Wi-Fi, Ethernet and Tailscale IPv4 addresses. Local discovery advertises an opaque service name and port on the LAN over multicast DNS. No public port forwarding is needed. If pairing fails, check local network permissions, client isolation, firewall rules and Tailscale access. Keep the certificate, device data, QR screenshots and signing files outside source control.

### Moving from 0.7

Phone transfers in 0.8 use the paired apps. Legacy ADB and USB capture, phone unlocking, automatic clipboard mirroring and lending phones to other PCs are inactive in this interface. F5 opens phone sharing. Exit older copies of Spona before pairing. Existing PC-to-PC features have their own controls in Settings.

## Build from source

### Windows

Use Python 3.10 or newer in a virtual environment.

```powershell
python -m pip install -r requirements.txt
python -m spona
python -m unittest discover tests
```

To build the Windows installer with Inno Setup 6 installed, run the following from the repository root.

```powershell
python -m pip install -r packaging/requirements.txt
python packaging/build.py
```

The installer is written to `dist/`.

### Android

Use JDK 17 or 21, Android SDK 36 and Gradle 8.14.3. Set `ANDROID_HOME` to the SDK directory.

```sh
gradle -p android assembleDebug
gradle -p android assembleRelease
```

The debug APK is under `android/build/outputs/apk/debug/`. Sign the unsigned release APK with your own Android signing key before installation. Keep that key for updates.

### iPhone and iPad

On macOS with Xcode installed, run `bash ios/build.sh` from the repository root. Alternatively, run **iOS build** manually in GitHub Actions. The resulting `build/Spona.ipa` is ad hoc signed for packaging. Installation on a physical device requires signing and provisioning for that device.

## License

[MIT](LICENSE)
