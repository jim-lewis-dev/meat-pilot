# Meat Pilot for Android

Install the APK from the repository's [GitHub Releases](https://github.com/jim-lewis-dev/meat-pilot/releases). Select the Android preview, download **meat-pilot-android-preview.apk**, and open it on your phone. If Android asks, allow installation from the browser or file manager you used. The preview supports Android 17 (API 37) on 64-bit ARM and x86 devices. Version 2.2 installs as **Meat Pilot** alongside the older **Meat Pilot Preview**. To carry over an app-private log from the older preview, use its **Workbook → Save a copy**, then **Open workbook** in Meat Pilot.

<img src="../docs/screenshots/android-scorecard.png" width="280" alt="Meat Pilot scorecard on a phone"> <img src="../docs/screenshots/android-test-log.png" width="280" alt="Test log with Latest Result and Latest Score columns">

## First use

Open the **Workbook** menu and choose the demo to try all six screens with fictional measurements. To start your own log, choose **New workbook** and save the ODS in Documents. To use a desktop log, copy its ODS to your phone or open it from a document provider. Keep the same selected document for subsequent edits.

| View | On the phone |
| --- | --- |
| Scorecard | Current body, category, left and right scores, recorded coverage and recent results |
| Test log | Latest result and latest score, protocol, timestamped entries, corrections and deletion |
| Trends | Raw measurements, individual grades, categories and body score, with time windows, summary statistics and version comparisons |
| Changes | How much each change contributed between two timestamps |
| What if? | One-unit improvements, custom targets, weaker-side effects and assisted pull-up scenarios |
| Models | Inspect curves and weights, create tests or versions and import or export model JSON |

The phone executes the desktop Python scoring engine locally. Android's file picker grants access to the ODS you select. The app checks that document for changes and writes edits back to it. An external spreadsheet editor must save its changes before Android makes them available to Meat Pilot. Open the workbook there via the Workbook menu. For the initial app-private log or demo, you will first be asked where to save a shared copy.

The preview APK uses a debug signature. Before uninstalling or changing preview builds, use **Save a copy** for any app-private logs you want to keep. ODS documents saved through the system picker remain in the location you chose.

## Use the same fitness log at the gym and at home

1. Open **Workbook → Device sync → Turn on device sync** on the phone and allow nearby device access when Android asks. On your computer, open the desktop app’s device-sync window. Put both devices on the same Wi-Fi or local network.
2. Open **Pair a device** on both devices. Select the other device, compare the displayed numbers, and approve the incoming request. If discovery misses the computer, enter the address shown in its sync window. Pairing is a one-time step.
3. Share the workbook on the device that already has your log. On the other device choose **Find shared workbooks → Join workbook**. The joined workbook opens automatically. Sharing an ODS selected through Android’s file picker offers **Share a phone copy**. This opens an independent, app-private ODS for ongoing edits and keeps the selected document as a snapshot.
4. Log normally at the gym, even without Wi-Fi. The phone reopens the same local workbook after a restart. When both apps are open and reachable again, they exchange changes automatically. Android also schedules background checks on Wi-Fi after edits and at periodic intervals. Battery management and network availability can delay a background check. Open both apps for an immediate retry or tap **Sync now**.
5. Open **Device sync** to see the last sync in your local time, pending changes and any competing edits. The pending count appears after another device joins. If the same result was edited differently on two devices, choose the version you want to keep. Use **Phone copies** to reopen a prior local replica, including after turning sync off or declining network access.

**Save a copy** exports the active shared ODS for Calc or backup and keeps the paired phone copy open. Changes made to that export belong to the exported file. **Stop sharing** keeps the local workbook, and **Turn off device sync** also cancels Android’s background checks. Paired devices connect directly using TLS over local TCP port 47631. Automatic discovery also uses UDP port 47632.

## Build and test

From the repository root with JDK 17, Gradle 9.3.1, Android SDK 37 and Python 3.13 installed:

```sh
gradle -p android assembleDebug
adb install -r android/build/outputs/apk/debug/*.apk
gradle -p android connectedDebugAndroidTest
```

The device tests exercise all six screens, both Test log headings, Android document-provider edits, and the lifecycle of a shared phone copy. The cross-device test uses a Linux peer to verify pairing, joining a workbook, offline logging, and automatic catch-up on reconnect. The Android preview GitHub Actions workflow builds the APK, runs the tests on an Android 17 emulator, verifies the APK signature and can publish a prerelease. The downloadable release includes a SHA-256 checksum.
