# Meat Pilot for Android

Install the APK from the repository's [GitHub Releases](https://github.com/jim-lewis-dev/meat-pilot/releases). Select the Android preview, download **meat-pilot-android-preview.apk**, and open it on your phone. If Android asks, allow installation from the browser or file manager you used. The preview supports Android 17 (API 37) on 64-bit ARM and x86 devices.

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

## Build and test

From the repository root with JDK 17, Gradle 9.3.1, Android SDK 37 and Python 3.13 installed:

```sh
gradle -p android assembleDebug
adb install -r android/build/outputs/apk/debug/*.apk
gradle -p android connectedDebugAndroidTest
```

The device tests exercise the six screens, both Test log headings and a round trip through Android's document provider. The Android preview GitHub Actions workflow builds the APK, runs the tests on an Android 17 emulator, verifies the APK signature and can publish a prerelease. The downloadable release includes a SHA-256 checksum.
