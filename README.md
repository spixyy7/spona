<div align="center">
<img src="docs/icon.png" width="88" alt="Spona">

# Spona

Send pictures, screenshots and text from Android or iPhone to a Windows gallery over Wi-Fi or Tailscale.

**Windows 0.8.0 · Android 10+ · iOS 16+**
</div>

## Pair a phone

1. Start Spona on Windows. Choose **Change** to set a save folder, then open **Phones** or press **F5**.
2. Check the network you want to use. Select Wi-Fi for a local connection or Tailscale for a connection across networks. The phone must be able to reach the PC on that network.
3. Click **Show one-time QR code**. Scan it inside Spona on your phone. On Android you can also choose a saved QR image. Use only a code displayed by your own computer.
4. Compare the eight-character phone ID on both screens. Check that phone on the PC. A newly paired phone starts unchecked.
5. Enable only the kinds of data you want to send on the phone. All three switches start off.

Keep the Windows app running. You can close the Phones panel after pairing. Uncheck a phone to pause receipt, use **Forget** to revoke that device, or use **Disconnect all phones** to revoke every device. To switch computers, disconnect in the mobile app and pair again.

## Sending

| On the phone | What happens |
| --- | --- |
| **Odabrane slike** | Pick images on Android and confirm the selection. On iOS the selected image is sent immediately as a JPEG. |
| **Tekst** | Type or paste text and tap **Pošalji tekst**. Open **Phones → Copy last text** on Windows to copy it. Spona does not read the mobile clipboard in the background. |
| **Novi snimci ekrana** | Allow full photo access to detect screenshots taken after you enable the switch. Screenshots can contain sensitive information. Turn this off before taking a private screenshot. |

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

Only selected local IPv4 interfaces listen on TCP 47616. No public port forwarding is needed. If pairing fails, check the selected interface, local firewall rules and Tailscale access. If addresses have changed, reopen Spona and pair with a fresh code. Keep the certificate, device data, QR screenshots and signing files outside source control.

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
