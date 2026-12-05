# Track Meat

Track Meat is a Linux desktop fitness tracker built around one LibreOffice Calc workbook. Record a mile time, a jump height, or a set of pull-ups. See how your result changes your score, which tests account for this month's gains, and what one more rep would be worth.

The default model covers 39 measurements across seven abilities. The screenshots below use the fictional history in the [demo workbook](examples/demo.ods).

[![Track Meat scorecard with the body score, category breakdown, side-to-side grades and recent results](docs/screenshots/scorecard.png)](docs/screenshots/scorecard.png)

## Install Track Meat on your desktop

On Ubuntu or Debian with Git and Python 3.10 or newer, run these commands as your regular user.

```sh
mkdir -p ~/projects
git clone https://github.com/jim-lewis-dev/track-meat.git ~/projects/track-meat
cd ~/projects/track-meat
python3 install.py
```

Open **Track Meat** from the applications menu, or run `~/.local/bin/track-meat`. The installer adds the launcher and installs any missing system dependencies. The launcher runs the copy in `~/projects/track-meat`.

## Bring your first desktop log forward

If you entered results in the original **Fitness Index 1.1** desktop app, those records are in a database. The blank workbook supplied with that version was a template.

1. Close Fitness Index and open **Track Meat → File → Migrate previous log**.
2. Open the preselected `fitness.sqlite3`. Its usual location is `~/.local/share/fitness-index/fitness.sqlite3`. If you set `XDG_DATA_HOME`, look in its `fitness-index` folder. You can also choose an exported 1.1 ODS or XLSX.
3. Save the new workbook as `~/Documents/track_meat_training.ods`, or choose another unused filename. Track Meat opens it and reports how many entries it imported. Check a familiar result in **Test log** before sharing it. Your original database stays in place.

If you already used a later desktop version that saved directly into a workbook, choose **File → Open workbook** and select your existing ODS.

## Install on Android and sync the imported log

1. On a 64-bit Android 17 phone, download the [Track Meat Android installer](https://github.com/jim-lewis-dev/track-meat/releases/download/android-2.4.10-preview/track-meat-android-preview.apk). Open the download and choose **Install**. If Android prompts, allow that browser or file manager to install the APK.
2. Put the phone and computer on the same Wi-Fi. With your training log open on the desktop, choose **File → Device sync → Pair devices**. On the phone open **Track Meat → Workbook → Device sync → Turn on device sync**, allow local-network access, and tap **Pair a device**.
3. Select the other device on either screen. Compare the numbers and approve the request on the receiving device.
4. On the desktop’s **Workbooks** tab, click **Share this workbook**. On the phone tap **Find shared workbooks → Join workbook** next to your desktop log. The joined log opens automatically. Check the same result in **Test log** on the phone.

At the gym, enter results on the phone as usual. They are saved on the phone. When Track Meat is open on both devices on the same local network, changes sync automatically. Leaving the phone app stops its sync listener. Check **Device sync** for the last exchange and the number of waiting changes.

**The latest edit wins for each field.** If you correct a pull-up count on the phone and add a note to that entry in Calc, both changes survive. If you correct the count on both devices, the later correction wins. The workout’s **Date/Time** still records when you did the exercise. Save direct Calc edits before closing it. If Track Meat was closed, it uses the workbook’s last save time for changes it finds. Automatic date and time on both devices helps order edits made while they were apart.

The paired devices connect directly over the local network. If discovery fails, use **Find by address** with the address shown on the other device. Guest Wi-Fi can isolate devices. Automatic discovery uses UDP 47632 and the connection uses TCP 47631. See the [Android guide](android/README.md) for exports and earlier phone previews.

## Record your first result

1. Choose **File > New workbook** for your own log. A first launch with no workbook argument creates `~/Documents/track_meat.ods` when there is no previous selection. Later launches reopen the last workbook.
2. In **Test log**, choose **Strict pull-ups** and read the protocol beneath the entry form. Enter your result and local **Date/Time**, then choose **Save**. A date alone means midnight. Use **New** for a second attempt and give it a different time.
3. Open **What if?**, select the same test and try a target. The app shows the changes in pull-up, strength, and whole-body points. Targets stay in this view. After another actual test, **Changes** explains the gain or loss between the two times.

The active filename appears beside the model selector. **As of** reconstructs a score at a particular moment. **Latest** returns to the present. Close the window or use **File > Quit** to finish.

## Explore the app

The images show the [demo workbook](examples/demo.ods). To try its fictional data, copy the file to your Documents folder and choose **File → Open workbook**.

| Trends | Changes |
| --- | --- |
| [![Trends chart with a historical series and summary statistics](docs/screenshots/trends.png)](docs/screenshots/trends.png) | [![Changes report showing score contributions by test](docs/screenshots/changes.png)](docs/screenshots/changes.png) |
| Follow a test in its original units, graph a category, or replay the same history under two models. | Pick two timestamps to see which tests moved the body score and how many points each contributed. |

| What if? | Test log |
| --- | --- |
| [![What if projections ranked by their impact on the body score](docs/screenshots/what-if.png)](docs/screenshots/what-if.png) | [![Test log with a measurement form and dated history](docs/screenshots/test-log.png)](docs/screenshots/test-log.png) |
| Try one more rep, a faster time, or a different assistance load. Each row holds the other results fixed. | Read the protocol, record a result, or double-click a past attempt to correct its value or timestamp. |

<details>
<summary><strong>Models</strong> &mdash; inspect the benchmarks or publish your own version</summary>

[![Models view with category weights, test benchmarks and scoring curve](docs/screenshots/models.png)](docs/screenshots/models.png)

Choose **Create version** to change weights or benchmarks. Use **Import model** and **Export model** to exchange definitions. Each version can score the same original observations.

</details>

## How the score works

Each test maps its raw result to a grade. In version 2.0, a 15:00 mile earns 500 points and a 7:00 mile earns 1,000. These are fixed design benchmarks for a moderately active adult male reference. Scores can exceed 1,000. The model combines tests within each category and then combines the seven categories, using importance weights and a power mean at both levels. For paired tests, the weaker side supplies two thirds of the combined grade.

For example, take a profile where every test is exactly at its 500-point benchmark. Increasing strict pull-ups from three to four changes the scores as follows.

| | Before | After | Gain |
| --- | ---: | ---: | ---: |
| Strict pull-ups | 500.00 | 562.50 | +62.50 |
| Muscular strength | 500.00 | 521.62 | +21.62 |
| Body | 500.00 | 504.95 | +4.95 |

The score uses the most recent result for each test at the selected time. An unmeasured test contributes zero in version 2.0. A first measurement can add points even when your fitness hasn't changed, so the scorecard also shows coverage. An actual zero or a recorded `U` for unable counts as a measured test. The formulas, all seven category weights, and instructions for creating a version are in the [scoring guide](docs/SCORING.md).

## Use the same data in Calc

The ODS contains the observation log, catalog, model definitions, and formula-driven score sheets. **File > Open this workbook in Calc** opens the active file. When the app and Calc are both open, the app writes through the open Calc document.

| In Calc | What to enter |
| --- | --- |
| **Log** | Starting on row 7, enter a native date/time, numeric test ID from **Catalog**, and raw result. Optional fields hold body weight, assistance, and notes. Each test ID and timestamp together identify one attempt. |
| **Timed results** | Use seconds in Calc, so a seven-minute mile is `420`. The desktop also accepts `7:00`. |
| **Scorecard** | Cell B5 selects the scoring version. B6 takes a historical cutoff. Clear B6 to return to the latest score. |

To work entirely in Calc, copy the [blank workbook](app/fitness_template.ods) to a writable folder. Close the workbook and copy the ODS to back up or move your full history. **File > Migrate previous log** brings a Fitness Index 1.1 ODS, XLSX or app database into a new workbook.

## Update and develop

```sh
cd ~/projects/track-meat
git pull --ff-only
```

Restart the app after pulling. If you move the checkout, run `python3 install.py` again to point the launcher at its new location. With dependencies installed, these commands exercise the code directly from the repository root.

```sh
/usr/bin/python3 -m unittest discover -s tests -v
/usr/bin/python3 app/fitness.py ~/Documents/track_meat.ods
```

For the live Calc integration test, run `TRACK_MEAT_TEST_CALC=1 /usr/bin/python3 -m unittest discover -s tests -v`. It starts a headless Calc instance with a temporary profile and checks that edits made in either application persist.

Published under the [MIT license](LICENSE).
