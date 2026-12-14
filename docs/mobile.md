# TUS on phones and tablets

Complete [Owner setup on Coltrane](first-release.md) and the [private HTTPS route](private-access.md) first. Each app needs the approved private network and a certificate its web view trusts. Keep the recovery secret and terminal pairing code on Coltrane.

These development builds ran on iPhone and iPad simulators and Android phone and tablet emulators. Physical devices, VoiceOver, TalkBack and the live network still need verification. Run the commands from the checkout root on a development Mac.

## iPhone and iPad

Use iOS or iPadOS 17 or later. Install Xcode with support for the target device. To check the simulator build and open the project, run

```sh
xcodebuild -project clients/ios/TUS.xcodeproj -scheme TUS -configuration Debug -destination 'generic/platform=iOS Simulator' build
open clients/ios/TUS.xcodeproj
```

In Xcode, select the **TUS** scheme and a simulator, then choose **Product → Run**. For a physical device, connect and trust the Mac and enable Developer Mode on the device. In the TUS target under **Signing & Capabilities**, choose your development team and automatic signing. Supply a unique bundle identifier if required. Select the connected device and run. Keep signing material private.

## Android phones and tablets

Use Android 11 (API 30) or later with Android System WebView supporting multiple profiles. Install JDK 17, Android SDK Platform 35, build tools and platform tools. Set `ANDROID_HOME` to your SDK directory. Start one emulator or connect one trusted device with USB debugging authorized. Verify the target before installing.

```sh
"$ANDROID_HOME/platform-tools/adb" devices
(cd clients/android && ./gradlew :app:assembleDebug)
"$ANDROID_HOME/platform-tools/adb" install -r clients/android/app/build/outputs/apk/debug/app-debug.apk
```

Gradle signs this build with the local debug key. Open **TUS** on the device. Update Android System WebView if the app reports that isolated profiles are unavailable. Turn off USB debugging after installation.

## Pair and retire a device

1. Join the private network. In **Setup and pairing**, enter the exact HTTPS address with a lowercase DNS name and optional port. Omit paths and credentials. Check the address before tapping **Connect to** on iOS or **Connect to Coltrane** on Android. Stop on any certificate error.
2. On a trusted management Desk, open **Access**. Give the app a distinct name. Keep the generated **Machine ID** for new hardware or reuse its registered ID for another client on that device. Select **companion** for inspection and choose the permitted commissions. An empty companion selection includes all commissions. Select **owner** only for full management across all commissions.
3. Enter the Owner confirmation passphrase on the trusted Desk and choose **Create pairing code**. In **Pair this device** on the phone or tablet, enter the single-use code within five minutes and tap **Open Executive Desk**. Verify the role and scope. Each app and browser profile needs its own code.
4. If disconnected, restore the private connection. Use **Retry** on the Desk, **Reconnect** on the iOS failure screen or reconnect through Android setup. Check history and any outstanding receipt before repeating an action. No offline approvals are queued.
5. Before removal or a change of address, open **Access** on another management device. Under **Enrolled clients**, select **Revoke device** for the app and confirm. For lost hardware, use **Mark lost** under **Machines** to revoke every client with that machine ID. Verify the old session can no longer read records. Revocation cannot erase prior downloads.
