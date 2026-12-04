# What a point means

In Body performance 2.0, a 15-minute mile earns 500 and a seven-minute mile earns 1,000. Three strict pull-ups earn 500 and twelve earn 1,000. The five design benchmarks are **0 at the floor, 250 developing, 500 reference, 750 good, 1,000 outstanding**. Each test has its own raw thresholds. The 500-point mark is a design estimate for a moderately active adult man.

## What counts toward the body score

| Ability | Share of body score | Event weights within the ability |
|---|---:|---|
| Conditioning and recovery | 25% | 5K 45%, mile 30%, swim 20%, rowing heart-rate recovery 5% |
| Muscular strength | 23% | Eight-rep dumbbell Romanian deadlift 45%, strict pull-ups 35%, one-leg seat rise 20% |
| Muscular endurance | 18% | Push-ups 25%, front plank 16%, side plank 15%, wall sit 12%, hanging knee raises 9%, two-hand hang 8%, captain's chair 8%, one-arm hang 7% |
| Explosive power | 10% | Standing jump 38%, rotational throw 25%, running jump 22%, seated forward throw 15% |
| Speed and change of direction | 9% | 100 m sprint 55%, shuttle 45% |
| Mobility and flexibility | 9% | Ankle 32%, shoulder 25%, trunk rotation 20%, standing toe touch 15%, seated toe touch 8% |
| Balance and coordination | 6% | Jump rope 45%, eyes-closed stance 40%, eyes-open stance 15% |

Conditioning, strength and endurance have 66% of the total category weight. Between them they sample sustained movement, moving an external load, moving your own body, and repeating or holding an effort. Tests sharing mechanics get smaller allocations. For example, a front plank has a larger share than hanging knee raises, which share grip demands with several other tests. A paired event uses its allocation once across both sides.

## How a measurement becomes points

1. **Grade the raw result.** Each event defines at least two ordered anchor points. Between anchors the score changes continuously. Timed races interpolate on speed (one divided by seconds), so an improvement from 9:00 to 8:00 covers more speed than one from 15:00 to 14:00. Holds, repetitions, jumps and throws interpolate directly on the measurement. Lower seats use decreasing inches. A rotational throw of 36 inches or less scores zero. Above each final anchor, open-ended tests earn further points at a diminishing rate. Range-of-motion tests, heart-rate recovery, single-leg stances and seat rises reach a ceiling. These ceilings keep extreme ranges or very long static holds from dominating the score.
2. **Combine sides.** Two thirds of a paired event grade comes from the lower side and one third from the higher. Side grades of 400 and 700 give 500 combined. Add 90 to the lower side and the event gains 60. Add that 90 to the higher side and it gains 30. This relationship holds until the sides trade places. The left and right body views use the corresponding side of each paired event, along with all one-result tests.
3. **Combine events and abilities.** For event grades $x_i$ and positive importance weights $w_i$, the weighted power mean is $(\sum_i w_i x_i^p / \sum_i w_i)^{1/p}$. Version 2.0 uses *p* = 0.70 within categories and 0.75 across categories. The weights set relative priorities. With equal weights, improving the lower of two grades has the larger effect up to the point where the grades meet. Every event at 500 gives a body score of 500. Every event at 1,000 gives 1,000, and the body score can exceed it.
4. **Use the latest dated result for each required test.** A first entry can raise the score because it adds coverage. Enter a numeric zero when the measurement really is zero, including a reach exactly to the toes. Enter U for unable. U scores zero and counts as a completed assessment. An untested metric contributes zero in version 2.0 and lowers the coverage count. Results carry forward until measured again. Compare coverage and measurement ages alongside the number.
5. **Trace a change.** The Changes view replays observations between the two specified dates and times. Changes from a first measurement are distinguished from later performance changes. For tests measured at exactly the same second, it averages their contributions when applied in ascending and descending test-ID order. This allocates the interaction between simultaneous changes reproducibly. The contributions add up to the total change under the selected model.

A zero-strict-rep entry can also record six-rep pull-up assistance and body weight from the same session. Version 2.0 gives $200(1 - \mathrm{assistance}/\mathrm{bodyweight})^2$ points. For example, a 200 lb athlete using 100 lb of assistance earns **50 points**. One strict rep earns 250. Use the same machine and technique for these comparisons.

## What would one more rep buy?

The forward-looking view changes one raw result by exactly one unit in the better direction, holds every other result fixed, then regrades the test, its pair, its category and the whole body. For a 15:00 mile the scenario is 14:59. For a zero-inch toe touch it is one inch past toe level. A plateau can give zero additional points, and a weaker side can give more points than the stronger side for the same improvement. These are exact changes under the selected model and the chosen date and time. One second, one inch and one repetition can require very different amounts of training.

Enter an absolute target to explore a larger gain or a decline. For an existing zero-strict-rep pull-up entry with assistance, you can also vary the six-rep assistance at the same body weight. At 200 lb body weight, reducing assistance from 100 lb to 80 lb raises the pull-up grade from 50.00 to 72.00. For untested or unable results, the default scenario uses the first attainable positive benchmark and labels it as a first measurement or first numeric result. Each displayed gain describes its own independent scenario. Simultaneously achieving several targets would require recomputing the overall score.

## Build a new model

Choose **Models > Create version** to change a model in the app. Choose **Models > Export model** to obtain an editable JSON copy. Keep the original export. In your working copy, give the model a unique ID and name, then change event membership, weights, curve anchors or exponents. Use **Import model** to load the new definition and compare it against the original on the same log. A new protocol or unit gets a new catalog test ID, so a protocol change cannot silently reinterpret measured history.

- Each model defines seven categories. Positive category weights are relative to other categories. Positive event weights are relative to events in their own category. Writing percentages that sum to 100 makes both levels easy to review.
- Each event lists one catalog ID, or two with the left first. Each ID participates in at most one event per model. Preserve side meanings and the units that were measured.
- An event's `knots` are ordered pairs of raw value and grade, from weakest to strongest. Raw race durations are seconds. Choose `identity` for bigger-is-better, `negate` for smaller-is-better or `speed` for timed races. The first grade is zero, later grades cannot decrease, and a `log` tail needs a rising final segment. A `cap` tail holds the last grade.
- Legacy version 1.1 retains the original categories, anchors and completeness rules to reproduce its scores. Apply one selected version to every date when comparing progress over time.

## Where the calibration comes from

The balance anchors have a close published comparison. In a healthy-adult study using best-of-three eyes-closed trials, male means across younger and middle adult age bands were approximately 9 to 17 seconds. The 2.0 reference is 12 seconds. Many participants reached the study's 45-second eyes-open ceiling, so higher targets here are design choices. [Shirley Ryan AbilityLab, Single Leg Stance](https://www.sralab.org/rehabilitation-measures/single-leg-stance-or-one-legged-stance-test)

The Mayo Clinic gives 16 push-ups as a good fitness target for men at age 45 under its protocol. Published prone-bridge data found a mean near 124 seconds among college-aged men. Our protocol and reference population differ. Those comparisons informed the design marks of 16 push-ups and a 75-second plank for 500 points. [Mayo Clinic fitness assessments](https://www.mayoclinic.org/healthy-lifestyle/fitness/in-depth/fitness/art-20046433) / [Prone bridge performance study](https://pmc.ncbi.nlm.nih.gov/articles/PMC4096102/)

The weights, aggregation exponents, rower targets, and most raw anchors are design choices. Body proportions, technique, equipment and test conditions affect raw performances. The catalog protocols specify how to reproduce each test, and raw observations remain available for alternative calibrations.
