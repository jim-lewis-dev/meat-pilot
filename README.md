# Meat Pilot

Meat Pilot is a Linux desktop fitness tracker built around one LibreOffice Calc workbook. Record a mile time, a jump height, or a set of pull-ups. See how your result changes your score, which tests account for this month's gains, and what one more rep would be worth.

The default model covers 39 measurements across seven abilities. The screenshots below use the fictional history in the [demo workbook](examples/demo.ods).

[![Meat Pilot scorecard with the body score, category breakdown, side-to-side grades and recent results](docs/screenshots/scorecard.png)](docs/screenshots/scorecard.png)

## Use the same training log on Android and Linux

**Moving from the 2.2 sharing preview?** Before updating the desktop, open the old **Meat Pilot** phone app and the old desktop app on the same network. Tap **Sync now** and check your latest phone entries on the desktop. In the old phone app choose **Workbook → Device sync → Turn off device sync**. On the desktop **Pair devices** tab, select the old phone under **Paired devices** and choose **Forget selected device**. This clears its sync queue. The new **Meat Pilot Sync** installs alongside the old phone app, which keeps its data.

On your desktop, close Meat Pilot, run `git pull --ff-only` and `python3 install.py` in your checkout, then reopen your usual workbook. On Android 17, install **Meat Pilot Sync** from [GitHub Releases](https://github.com/jim-lewis-dev/meat-pilot/releases).

1. At home, put both devices on the same network. On desktop open **File → Device sync → Pair devices**. On the phone open **Workbook → Device sync → Turn on device sync**, allow local-network access, then tap **Pair a device**.
2. Select the other device on one screen. Compare the number on both screens and approve the request on the receiving device.
3. On the desktop **Workbooks** tab, choose **Share this workbook** if your workbook is local. A previously shared workbook is already available. On the phone, tap **Find shared workbooks** and then **Join workbook**. Your recorded results and scoring models are ready for use offline.

At the gym, log your results on the phone as usual. At home, open Meat Pilot on both devices on the same network. The phone exchanges edits automatically while the app is visible and stops its sync listener when you leave it. **Device sync** shows the last exchange and how many local changes are waiting.

**The latest edit wins for each field.** Suppose you correct yesterday’s pull-up count on the phone and add a note to that same entry in Calc. Both changes appear on both devices. If you also correct the count in Calc, the later correction wins automatically. A deletion follows the same rule. Your **Date/Time** column still records when you did the exercise. Meat Pilot tracks edit times separately. Save direct Calc edits before closing it. If Meat Pilot was closed, it uses the workbook’s last save time for the changes it finds. Keep automatic date and time enabled on your devices so their offline edits can be ordered accurately.

The desktop workbook stays in its original location and remains editable in Calc. The devices exchange training records and scoring definitions over an encrypted paired connection. Each installation keeps private device keys and sync history locally. If discovery fails, use **Find by address** with the address shown on the other device. Guest Wi-Fi can isolate devices; home LAN firewalls must allow TCP 47631 and UDP 47632 for automatic discovery. See the [Android guide](android/README.md) for phone copies and exports.

## Install and run

On an Ubuntu or Debian desktop with Git and Python 3.10 or newer, run these commands as your regular user.

```sh
mkdir -p ~/projects
git clone https://github.com/jim-lewis-dev/meat-pilot.git ~/projects/meat-pilot
cd ~/projects/meat-pilot
python3 install.py
```

Launch **Meat Pilot** from the applications menu, or run `~/.local/bin/meat-pilot`. The short command `meat-pilot` also works when `~/.local/bin` is on your PATH. The installer uses the system Python and installs any missing Calc, Tk, and Python UNO packages through APT. The launcher runs the code in your checkout.

To explore the screenshots' data, open your own copy of the demo. These commands go in the same terminal after installation.

```sh
mkdir -p ~/Documents
cp -n examples/demo.ods ~/Documents/meat-pilot-demo.ods
~/.local/bin/meat-pilot ~/Documents/meat-pilot-demo.ods
```

## Record your first result

1. Choose **File > New workbook** for your own log. A first launch with no workbook argument creates `~/Documents/fitness_index.ods` when there is no previous selection. Later launches reopen the last workbook.
2. In **Test log**, choose **Strict pull-ups** and read the protocol beneath the entry form. Enter your result and local **Date/Time**, then choose **Save**. A date alone means midnight. Use **New** for a second attempt and give it a different time.
3. Open **What if?**, select the same test and try a target. The app shows the changes in pull-up, strength, and whole-body points. Targets stay in this view. After another actual test, **Changes** explains the gain or loss between the two times.

The active filename appears beside the model selector. **As of** reconstructs a score at a particular moment. **Latest** returns to the present. Close the window or use **File > Quit** to finish.

## Explore the app

Click an image for a full-size view.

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
cd ~/projects/meat-pilot
git pull --ff-only
```

Restart the app after pulling. If you move the checkout, run `python3 install.py` again to point the launcher at its new location. With dependencies installed, these commands exercise the code directly from the repository root.

```sh
/usr/bin/python3 -m unittest discover -s tests -v
/usr/bin/python3 app/fitness.py ~/Documents/fitness_index.ods
```

For the live Calc integration test, run `MEAT_PILOT_TEST_CALC=1 /usr/bin/python3 -m unittest discover -s tests -v`. It starts a headless Calc instance with a temporary profile and checks that edits made in either application persist.

Published under the [MIT license](LICENSE).
