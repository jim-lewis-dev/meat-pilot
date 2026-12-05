# Meat Pilot for Android

Install the APK from the repository's [GitHub Releases](https://github.com/jim-lewis-dev/meat-pilot/releases). Select the Android preview, download **meat-pilot-android-preview.apk**, and open it on your phone. If Android asks, allow installation from the browser or file manager you used. The preview supports Android 17 (API 37) on 64-bit ARM and x86 devices. The launcher calls this version **Meat Pilot Sync**.

**Moving from the 2.2 sharing preview**

1. Before updating the desktop, connect both devices to your home network and open the old **Meat Pilot** phone app and the old desktop app. Tap **Sync now**. Check the desktop Test log for your latest phone entries and corrections.
2. On the old phone app, choose **Workbook → Device sync → Turn off device sync**. This releases the local sharing port. On the desktop **Pair devices** tab, select the old phone under **Paired devices** and choose **Forget selected device** to clear its sync queue.
3. Update and reopen the desktop app. Install **Meat Pilot Sync** on the phone. The two apps can coexist and the old one keeps its private workbooks.
4. Pair the new app with the desktop and join the existing shared workbook using the steps below. The phone receives the full history. For a log that only lives in the old phone app, its **Workbook → Save a copy** command exports an ODS you can open in the new app.

<img src="../docs/screenshots/android-scorecard.png" width="280" alt="Meat Pilot scorecard on a phone"> <img src="../docs/screenshots/android-test-log.png" width="280" alt="Test log with Latest Result and Latest Score columns">

## First use

Open the **Workbook** menu and choose the demo to try all six screens with fictional measurements. To start your own log, choose **New workbook** and save the ODS in Documents. To use the same training log on your desktop and phone, follow the pairing steps below. You can also use **Open workbook** to edit an ODS in Documents.

| View | On the phone |
| --- | --- |
| Scorecard | Current body, category, left and right scores, recorded coverage and recent results |
| Test log | Latest result and latest score, protocol, timestamped entries, corrections and deletion |
| Trends | Raw measurements, individual grades, categories and body score, with time windows, summary statistics and version comparisons |
| Changes | How much each change contributed between two timestamps |
| What if? | One-unit improvements, custom targets, weaker-side effects and assisted pull-up scenarios |
| Models | Inspect curves and weights, create tests or versions and import or export model JSON |

The phone executes the desktop Python scoring engine locally. Android's file picker grants access to the ODS you select. The app checks that document for changes and writes edits back to it. An external spreadsheet editor must save its changes before Android makes them available to Meat Pilot. Open the workbook there via the Workbook menu. For the initial app-private log or demo, you will first be asked where to save a shared copy.

## Use the same fitness log at the gym and at home

Update both devices to the latest sharing build.

1. Open **Workbook → Device sync → Turn on device sync** on the phone and allow nearby device access when Android asks. On your computer, open the desktop app’s device-sync window. Put both devices on the same Wi-Fi or local network.
2. Open **Pair a device** on both devices. Select the other device, compare the displayed numbers, and approve the incoming request. If discovery misses the computer, enter the address shown in its sync window. Pairing is a one-time step.
3. Share the workbook on the device that already has your log, or keep using the workbook you previously shared. On the other device choose **Find shared workbooks → Join workbook**. The joined workbook opens automatically. Sharing an ODS selected through Android’s file picker offers **Share a phone copy**. This opens an independent, app-private ODS for ongoing edits and keeps the selected document as a snapshot.
4. Log normally at the gym, even without Wi-Fi. The phone reopens the same local workbook after a restart. When both apps are open and reachable again, they exchange changes automatically. Android also schedules background checks on Wi-Fi after edits and at periodic intervals. Battery management and network availability can delay a background check. Open both apps for an immediate retry or tap **Sync now**.
5. Open **Device sync** to see the last sync in local time and how many local changes are waiting. The count appears after another device joins. When both devices edit the same value, the later edit wins automatically. Separate fields keep their own changes, so a corrected rep count and a new note both survive. Your workout’s **Date/Time** stays independent of its edit time. Keep automatic date and time enabled on both devices. Use **Phone copies** to reopen a prior local workbook.

**Save a copy** exports the active shared ODS for Calc or backup and keeps the paired phone copy open. Changes made to that export belong to the exported file. **Stop sharing** keeps the local workbook, and **Turn off device sync** also cancels Android’s background checks. Paired devices connect directly using TLS over local TCP port 47631. Automatic discovery also uses UDP port 47632.

## Build and test

From the repository root with JDK 17, Gradle 9.3.1, Android SDK 37 and Python 3.13 installed:

```sh
gradle -p android assembleDebug
adb install -r android/build/outputs/apk/debug/*.apk
gradle -p android connectedDebugAndroidTest
```

The device tests exercise all six screens, both Test log headings, Android document-provider edits, and the lifecycle of a shared phone copy. The cross-device test pairs a Linux peer with an Android emulator and checks the ODS values on both. It exercises offline logging, same-entry corrections in both directions, preservation of an independent note, and catch-up through foreground sync and Android’s scheduled background job. The Android preview GitHub Actions workflow builds the APK, runs the tests on an Android 17 emulator, verifies the APK signature and can publish a prerelease. The downloadable release includes a SHA-256 checksum.
