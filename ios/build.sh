set -eu
app=build/Payload/Spona.app
mkdir -p "$app"
sdk=$(xcrun --sdk iphoneos --show-sdk-path)
xcrun --sdk iphoneos swiftc -swift-version 5 -parse-as-library -O -target arm64-apple-ios16.0 -sdk "$sdk" ios/*.swift -o "$app/Spona"
sips -z 120 120 docs/icon.png --out "$app/AppIcon60x60@2x.png"
sips -z 180 180 docs/icon.png --out "$app/AppIcon60x60@3x.png"
sips -z 152 152 docs/icon.png --out "$app/AppIcon76x76@2x.png"
python3 - <<'PY'
import plistlib
from pathlib import Path

info = dict(CFBundleIdentifier="org.spona.mobile", CFBundleName="Spona", CFBundleDisplayName="Spona",
            CFBundleExecutable="Spona", CFBundleVersion="2", CFBundleShortVersionString="1.0.1",
            CFBundleInfoDictionaryVersion="6.0", CFBundlePackageType="APPL", MinimumOSVersion="16.0",
            CFBundleSupportedPlatforms=["iPhoneOS"], UIDeviceFamily=[1, 2], UILaunchScreen={},
            CFBundleIconFiles=["AppIcon60x60", "AppIcon76x76"], UIRequiresFullScreen=True,
            NSBonjourServices=["_spona._tcp"],
            NSCameraUsageDescription="Scan the one-time pairing code on your computer.",
            NSLocalNetworkUsageDescription="Connect directly to your selected Spona computer.",
            NSPhotoLibraryUsageDescription="Send new screenshots only when you enable screenshot sharing.")
Path("build/Payload/Spona.app/Info.plist").write_bytes(plistlib.dumps(info))
PY
plutil -lint "$app/Info.plist"
codesign --force --sign - "$app"
codesign --verify "$app"
cd build
zip -qr Spona.ipa Payload
