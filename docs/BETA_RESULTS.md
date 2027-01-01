# Beta shape checks

Recreate with `python -m calc.bench_report`. The same seed drives 40 days of quarter-hour synthetic signals. One step is the expected RMS change in the quiet reference signal. The benchmark includes background noise.

Delay counts readings from the start of the public event to the first probe hit, including zero. For V recovery use the turn, for faster recoveries use the midpoint. A dash means no hit or no timing test. Context only means this shape has no pass target for this measure. A hit is a reading, not an alarm episode.

Directional probes should react to the slide, falls and stairs. The turn, extra decline, faster recovery, freeze and spike have separate probes. Frozen and attention should stay quiet on steady readings, spikes and planned stops. Planned stops are additionally suppressed at the service. The gap test requires missing output at every missing input. These are visual checks, never detection scores.

B03 reached -19.6341 and finished at -15.7376. B04 reached -1.0216 and finished at -1.0216. B06 reached -2.2874 and finished at -2.2874.

## Probes

- B01 uses RSI below 30.
- B02 uses RSI below 40.
- B03 uses delta below −8.
- B04 uses band below −0.3.
- B05 uses speed below −0.5.
- B06 uses product below −0.5.
- B07 uses move outside ±3.
- B08 uses rarity ≥500.
- B09 uses fade is true.
- B10 uses frozen is true.
- B11 uses attention is true.
- B12 uses absolute gap ≥2.
- B13 uses at least half back.
- B14 uses half time recorded.
- B15 uses extra fall ≥25%.
- B16 uses median time ratio below 0.8.
- B17 uses histogram below −0.25.
- B19 uses position below 10.
- B20 uses efficiency above 0.7.
- B21 uses downward sum reached 5.
- B22 uses upward sum reached 5.
- B23 uses slope below −0.4.
- B24 uses score below −30.
- B25 uses position below −1.
- B26 uses new extreme.
- B27 uses short noise twice long.
- B28 uses absolute divergence ≥8.
- B29 uses at least one rare stream.
- B30 uses surprise above 2.
- B31 uses distance outside ±3.
- B32 uses delta below −20.
- B33 uses alarm is true.
- B34 uses position below 30.
- B35 uses room above 5.
- B36 uses partial outside ±0.5.
- B37 uses explained above 50.
- B38 uses leftover below −3.

B28 and B29 use each pressure tag with the steady tag as the second stream. For steady itself, the second stream is bursts. Both streams are absent in the gap test.

## Suggested order for a first review

This order reflects the shape checks and the task each measure serves. It is not a ranking of field performance.

- **Check data first** — B10, B27. A flat or newly noisy source changes how much to trust the rest.
- **Understand the direction** — B04, B05, B03, B07, B23, B24, B20. Read the band and speed together. Use a slope or rank trend to check the direction over more than one reading. Review the missed checks for B07 below.
- **Review a turn** — B13, B14, B16, B15, B09. Recovery share and elapsed time describe different parts of one event. Drift needs repeated completed recoveries.
- **Prioritize a field review** — B33, B31, B08, B11, B28, B29, B30. Attention Alarm is the rule in use, and B11 is the older one. Check the planned status before using attention. Surprise is exactly the log of rarity and adds no independent evidence. Review the missed checks for B33, B11 below.
- **Compare two streams** — B36, B37, B38. Read How Much Is Explained first. A partial and a leftover only mean something when it is high.
- **Inspect alternatives** — B01, B02, B34, B35, B32, B06, B12, B17, B19, B21, B22, B25, B26. Fast and slow RSI underpin both delta and band. The product amplifies band, and both cumulative sums depend on move size. Review the missed checks for B17, B21, B25 below.

## Overlap across wells

The matrix in BETA_CORRELATIONS.csv uses 40 days on each of 25 synthetic wells. Daily falls of different sizes and recovery times were added to tubing pressure to exercise recovery measures. The other 21 streams per well supply the comparison and breadth background. Pearson correlations use paired finite readings. True and false count as 1 and 0. A blank means constant or fewer than 100 paired readings. The cutoff is absolute r above 0.95. Joe's reserved B18 has no implementation or comparison.

- B02 and B34 have r = 0.9972 across 94,650 paired readings.
- B02 and B35 have r = -0.9972 across 94,650 paired readings.
- B03 and B04 have r = 0.9860 across 95,400 paired readings.
- B34 and B35 have r = -1.0000 across 94,650 paired readings.

## Where to be careful

- B07 missed the target on BT_SLOW_SLIDE, BT_HARD_DROP, BT_DOUBLE_DOWN.
- B11 missed the target on BT_SHUT_IN.
- B17 missed the target on BT_SLOW_SLIDE.
- B21 missed the target on BT_STAIRS.
- B25 missed the target on BT_SLOW_SLIDE.
- B33 missed the target on BT_STEADY, BT_SHUT_IN.

## Full results

| Formula | Signal | Observed | Check | Delay |
|---|---|---|---|---:|
| B01 | BT_STEADY | 11 hits, range 25.4 to 75.2 | Context only | 237 |
| B02 | BT_STEADY | 0 hits, range 43.5 to 61 | Context only | — |
| B03 | BT_STEADY | 15 hits, range -10.5 to 11.3 | Context only | 27 |
| B04 | BT_STEADY | 0 hits, range -0.226 to 0.243 | Context only | — |
| B05 | BT_STEADY | 97 hits, range -0.942 to 1.05 | Context only | 42 |
| B06 | BT_STEADY | 0 hits, range -0.393 to 0.35 | Context only | — |
| B07 | BT_STEADY | 13 hits, range -3.39 to 3.57 | Context only | 106 |
| B08 | BT_STEADY | 8 hits, range 1 to 1.44e+03 | Context only | 1555 |
| B09 | BT_STEADY | 689 hits, range 0 to 1 | Context only | 45 |
| B10 | BT_STEADY | 0 hits, range 0 to 0 | Pass | — |
| B11 | BT_STEADY | 0 hits, range 0 to 0 | Pass | — |
| B12 | BT_STEADY | 231 hits, range -4.42 to 3.79 | Context only | 380 |
| B13 | BT_STEADY | No value | Context only | — |
| B14 | BT_STEADY | No value | Context only | — |
| B15 | BT_STEADY | No value | Context only | — |
| B16 | BT_STEADY | No value | Context only | — |
| B17 | BT_STEADY | 0 hits, range -0.215 to 0.234 | Context only | — |
| B19 | BT_STEADY | 443 hits, range 0 to 100 | Context only | 27 |
| B20 | BT_STEADY | 0 hits, range 5.51e-05 to 0.382 | Context only | — |
| B21 | BT_STEADY | 0 hits, range 0 to 2.89 | Context only | — |
| B22 | BT_STEADY | 0 hits, range 0 to 3.07 | Context only | — |
| B23 | BT_STEADY | 221 hits, range -1.04 to 0.883 | Context only | 78 |
| B24 | BT_STEADY | 51 hits, range -46 to 46 | Context only | 32 |
| B25 | BT_STEADY | 69 hits, range -1.47 to 1.48 | Context only | 78 |
| B26 | BT_STEADY | 68 hits, range 0 to 1 | Context only | 191 |
| B27 | BT_STEADY | 0 hits, range 0.722 to 1.39 | Context only | — |
| B28 | BT_STEADY | 136 hits, range -14.4 to 16 | Context only | 27 |
| B29 | BT_STEADY | 48 hits, range 0 to 2 | Context only | 1520 |
| B30 | BT_STEADY | 21 hits, range 0.000302 to 3.16 | Context only | 1555 |
| B31 | BT_STEADY | 0 hits, range -1.96 to 1.67 | Context only | — |
| B32 | BT_STEADY | 0 hits, range -4.76 to 5.72 | Context only | — |
| B33 | BT_STEADY | 4 hits, range 0 to 1 | Unwanted flag | 1783 |
| B34 | BT_STEADY | 0 hits, range 42.2 to 59.2 | Context only | — |
| B35 | BT_STEADY | 0 hits, range 2.91 to 4.13 | Context only | — |
| B36 | BT_STEADY | 0 hits, range -0.0239 to 0.0593 | Context only | — |
| B37 | BT_STEADY | 0 hits, range 9.17e-07 to 1.48 | Context only | — |
| B38 | BT_STEADY | 0 hits, range -2.23 to 2.56 | Context only | — |
| B01 | BT_SLOW_SLIDE | 282 hits, range 2.82e-21 to 47.8 | Pass | 6 |
| B02 | BT_SLOW_SLIDE | 271 hits, range 0.000208 to 49.6 | Pass | 17 |
| B03 | BT_SLOW_SLIDE | 66 hits, range -33.6 to -0.000224 | Pass | 4 |
| B04 | BT_SLOW_SLIDE | 143 hits, range -2.81 to -1.12e-06 | Pass | 7 |
| B05 | BT_SLOW_SLIDE | 228 hits, range -0.928 to -0.0492 | Pass | 60 |
| B06 | BT_SLOW_SLIDE | 143 hits, range -3.82 to -2.16e-06 | Pass | 9 |
| B07 | BT_SLOW_SLIDE | 0 hits, range -1 to 0.25 | Miss | — |
| B08 | BT_SLOW_SLIDE | 39 hits, range 1.04 to 1.16e+03 | Pass | 5 |
| B09 | BT_SLOW_SLIDE | 0 hits, range 0 to 0 | Context only | — |
| B10 | BT_SLOW_SLIDE | 0 hits, range 0 to 0 | Context only | — |
| B11 | BT_SLOW_SLIDE | 37 hits, range 0 to 1 | Pass | 7 |
| B12 | BT_SLOW_SLIDE | 242 hits, range -7.78 to 2.67 | Context only | 4 |
| B13 | BT_SLOW_SLIDE | 0 hits, range -0 to -0 | Context only | — |
| B14 | BT_SLOW_SLIDE | No value | Context only | — |
| B15 | BT_SLOW_SLIDE | 209 hits, range 0 to 15.8 | Context only | 75 |
| B16 | BT_SLOW_SLIDE | No value | Context only | — |
| B17 | BT_SLOW_SLIDE | 0 hits, range -0.197 to -1.4e-09 | Miss | — |
| B19 | BT_SLOW_SLIDE | 285 hits, range 0 to 47.4 | Pass | 3 |
| B20 | BT_SLOW_SLIDE | 278 hits, range 0.0475 to 1 | Pass | 9 |
| B21 | BT_SLOW_SLIDE | 18 hits, range 0 to 5.5 | Pass | 88 |
| B22 | BT_SLOW_SLIDE | 0 hits, range 0 to 0 | Context only | — |
| B23 | BT_SLOW_SLIDE | 285 hits, range -4 to -0.0419 | Pass | 3 |
| B24 | BT_SLOW_SLIDE | 285 hits, range -66 to -4 | Pass | 3 |
| B25 | BT_SLOW_SLIDE | 0 hits, range -0.923 to -0.111 | Miss | — |
| B26 | BT_SLOW_SLIDE | 276 hits, range 0 to 1 | Pass | 12 |
| B27 | BT_SLOW_SLIDE | 0 hits, range 0.184 to 1.03 | Context only | — |
| B28 | BT_SLOW_SLIDE | 66 hits, range -35.2 to 7.2 | Context only | 7 |
| B29 | BT_SLOW_SLIDE | 50 hits, range 0 to 1 | Context only | 4 |
| B30 | BT_SLOW_SLIDE | 47 hits, range 0.0152 to 3.07 | Pass | 4 |
| B31 | BT_SLOW_SLIDE | 272 hits, range -14.7 to -0.246 | Pass | 16 |
| B32 | BT_SLOW_SLIDE | 188 hits, range -40.3 to -0.996 | Pass | 23 |
| B33 | BT_SLOW_SLIDE | 155 hits, range 0 to 1 | Pass | 9 |
| B34 | BT_SLOW_SLIDE | 255 hits, range 3.16e-06 to 49.6 | Pass | 33 |
| B35 | BT_SLOW_SLIDE | 255 hits, range 3.6 to 7.14 | Context only | 33 |
| B36 | BT_SLOW_SLIDE | 0 hits, range 0.0542 to 0.109 | Context only | — |
| B37 | BT_SLOW_SLIDE | 0 hits, range 0.409 to 1.21 | Context only | — |
| B38 | BT_SLOW_SLIDE | 268 hits, range -33.9 to -0.181 | Pass | 20 |
| B01 | BT_HARD_DROP | 11 hits, range 2.13 to 33.7 | Pass | 1 |
| B02 | BT_HARD_DROP | 10 hits, range 16.6 to 44.8 | Pass | 2 |
| B03 | BT_HARD_DROP | 10 hits, range -19.6 to -4.06 | Pass | 2 |
| B04 | BT_HARD_DROP | 9 hits, range -1.02 to -0.0845 | Pass | 3 |
| B05 | BT_HARD_DROP | 11 hits, range -1.82 to -0.454 | Pass | 1 |
| B06 | BT_HARD_DROP | 10 hits, range -2.29 to -0.123 | Pass | 2 |
| B07 | BT_HARD_DROP | 0 hits, range -2.16 to -1.35 | Miss | — |
| B08 | BT_HARD_DROP | 10 hits, range 7.41 to 1.15e+03 | Pass | 2 |
| B09 | BT_HARD_DROP | 0 hits, range 0 to 0 | Context only | — |
| B10 | BT_HARD_DROP | 0 hits, range 0 to 0 | Context only | — |
| B11 | BT_HARD_DROP | 8 hits, range 0 to 1 | Pass | 4 |
| B12 | BT_HARD_DROP | 1 hits, range -1.11 to 2.05 | Context only | 2 |
| B13 | BT_HARD_DROP | 0 hits, range -0 to -0 | Context only | — |
| B14 | BT_HARD_DROP | No value | Context only | — |
| B15 | BT_HARD_DROP | 10 hits, range 0 to 4.71 | Context only | 2 |
| B16 | BT_HARD_DROP | No value | Context only | — |
| B17 | BT_HARD_DROP | 11 hits, range -1.29 to -0.131 | Pass | 1 |
| B19 | BT_HARD_DROP | 12 hits, range 0 to 0 | Pass | 0 |
| B20 | BT_HARD_DROP | 7 hits, range 0.0931 to 0.936 | Pass | 5 |
| B21 | BT_HARD_DROP | 2 hits, range 0.915 to 5.76 | Pass | 3 |
| B22 | BT_HARD_DROP | 0 hits, range 0 to 0 | Context only | — |
| B23 | BT_HARD_DROP | 12 hits, range -5.98 to -0.496 | Pass | 0 |
| B24 | BT_HARD_DROP | 10 hits, range -66 to -30 | Pass | 2 |
| B25 | BT_HARD_DROP | 10 hits, range -1.66 to -0.958 | Pass | 0 |
| B26 | BT_HARD_DROP | 11 hits, range 0 to 1 | Pass | 1 |
| B27 | BT_HARD_DROP | 0 hits, range 0.889 to 1.36 | Context only | — |
| B28 | BT_HARD_DROP | 11 hits, range -23 to -6.65 | Context only | 1 |
| B29 | BT_HARD_DROP | 10 hits, range 0 to 1 | Context only | 2 |
| B30 | BT_HARD_DROP | 10 hits, range 0.87 to 3.06 | Pass | 2 |
| B31 | BT_HARD_DROP | 10 hits, range -29.2 to -1.2 | Pass | 2 |
| B32 | BT_HARD_DROP | 6 hits, range -26.9 to -2.48 | Pass | 6 |
| B33 | BT_HARD_DROP | 10 hits, range 0 to 1 | Pass | 2 |
| B34 | BT_HARD_DROP | 9 hits, range 12.4 to 43.5 | Pass | 3 |
| B35 | BT_HARD_DROP | 9 hits, range 4.04 to 6.25 | Context only | 3 |
| B36 | BT_HARD_DROP | 0 hits, range -0.0285 to 0.0344 | Context only | — |
| B37 | BT_HARD_DROP | 0 hits, range 4.04e-05 to 0.0798 | Context only | — |
| B38 | BT_HARD_DROP | 11 hits, range -23.7 to -1.95 | Pass | 1 |
| B01 | BT_V_SNAP | 13 hits, range 1.94 to 89.7 | Context only | 0 |
| B02 | BT_V_SNAP | 15 hits, range 16.5 to 62 | Context only | 1 |
| B03 | BT_V_SNAP | 12 hits, range -20.4 to 27.9 | Context only | 1 |
| B04 | BT_V_SNAP | 12 hits, range -1.06 to 0.758 | Context only | 2 |
| B05 | BT_V_SNAP | 12 hits, range -1.81 to 1.56 | Context only | 0 |
| B06 | BT_V_SNAP | 13 hits, range -2.39 to 1.55 | Context only | 1 |
| B07 | BT_V_SNAP | 0 hits, range -2.17 to 1.33 | Context only | — |
| B08 | BT_V_SNAP | 19 hits, range 47.5 to 1.15e+03 | Context only | 1 |
| B09 | BT_V_SNAP | 1 hits, range 0 to 1 | Pass | 1 |
| B10 | BT_V_SNAP | 0 hits, range 0 to 0 | Context only | — |
| B11 | BT_V_SNAP | 15 hits, range 0 to 1 | Context only | 3 |
| B12 | BT_V_SNAP | 10 hits, range -3.54 to 3.81 | Context only | 12 |
| B13 | BT_V_SNAP | 6 hits, range 0.0793 to 0.951 | Pass | 6 |
| B14 | BT_V_SNAP | 6 hits, range 7 to 7 | Pass | 6 |
| B15 | BT_V_SNAP | 19 hits, range 0 to 3.82 | Context only | 2 |
| B16 | BT_V_SNAP | No value | Context only | — |
| B17 | BT_V_SNAP | 14 hits, range -1.32 to 1.42 | Context only | 1 |
| B19 | BT_V_SNAP | 13 hits, range 0 to 100 | Context only | 0 |
| B20 | BT_V_SNAP | 10 hits, range 0 to 0.959 | Context only | 5 |
| B21 | BT_V_SNAP | 2 hits, range 0 to 5.8 | Context only | 3 |
| B22 | BT_V_SNAP | 1 hits, range 0 to 5.36 | Context only | 18 |
| B23 | BT_V_SNAP | 16 hits, range -6 to 4.8 | Context only | 1 |
| B24 | BT_V_SNAP | 13 hits, range -66 to 66 | Context only | 2 |
| B25 | BT_V_SNAP | 10 hits, range -1.62 to 0.967 | Context only | 0 |
| B26 | BT_V_SNAP | 12 hits, range 0 to 1 | Context only | 0 |
| B27 | BT_V_SNAP | 0 hits, range 0.836 to 1.46 | Context only | — |
| B28 | BT_V_SNAP | 23 hits, range -23.2 to 30.2 | Context only | 0 |
| B29 | BT_V_SNAP | 22 hits, range 0 to 1 | Context only | 1 |
| B30 | BT_V_SNAP | 22 hits, range 1.68 to 3.06 | Context only | 1 |
| B31 | BT_V_SNAP | 22 hits, range -29.7 to -0.912 | Context only | 2 |
| B32 | BT_V_SNAP | 9 hits, range -27.3 to 15.3 | Context only | 5 |
| B33 | BT_V_SNAP | 22 hits, range 0 to 1 | Context only | 2 |
| B34 | BT_V_SNAP | 11 hits, range 12 to 69.3 | Context only | 3 |
| B35 | BT_V_SNAP | 11 hits, range 2.19 to 6.29 | Context only | 3 |
| B36 | BT_V_SNAP | 0 hits, range -0.0349 to 0.0413 | Context only | — |
| B37 | BT_V_SNAP | 0 hits, range 0.00277 to 0.114 | Context only | — |
| B38 | BT_V_SNAP | 21 hits, range -24 to 0.154 | Context only | 1 |
| B01 | BT_DOUBLE_DOWN | 29 hits, range 0.112 to 33.7 | Pass | 1 |
| B02 | BT_DOUBLE_DOWN | 28 hits, range 7.64 to 45.1 | Pass | 2 |
| B03 | BT_DOUBLE_DOWN | 28 hits, range -19.4 to -1.77 | Pass | 2 |
| B04 | BT_DOUBLE_DOWN | 27 hits, range -2.05 to -0.0365 | Pass | 3 |
| B05 | BT_DOUBLE_DOWN | 24 hits, range -1.66 to 0.223 | Pass | 0 |
| B06 | BT_DOUBLE_DOWN | 28 hits, range -4.31 to -0.0675 | Pass | 2 |
| B07 | BT_DOUBLE_DOWN | 0 hits, range -1.75 to 0 | Miss | — |
| B08 | BT_DOUBLE_DOWN | 26 hits, range 2.2 to 1.16e+03 | Pass | 2 |
| B09 | BT_DOUBLE_DOWN | 3 hits, range 0 to 1 | Context only | 15 |
| B10 | BT_DOUBLE_DOWN | 0 hits, range 0 to 0 | Context only | — |
| B11 | BT_DOUBLE_DOWN | 22 hits, range 0 to 1 | Pass | 4 |
| B12 | BT_DOUBLE_DOWN | 9 hits, range -5.16 to 2.68 | Context only | 0 |
| B13 | BT_DOUBLE_DOWN | 0 hits, range -0 to -0 | Context only | — |
| B14 | BT_DOUBLE_DOWN | No value | Context only | — |
| B15 | BT_DOUBLE_DOWN | 28 hits, range 0 to 7.29 | Pass | 2 |
| B16 | BT_DOUBLE_DOWN | No value | Context only | — |
| B17 | BT_DOUBLE_DOWN | 29 hits, range -1.25 to -0.103 | Pass | 1 |
| B19 | BT_DOUBLE_DOWN | 30 hits, range 0 to 0 | Pass | 0 |
| B20 | BT_DOUBLE_DOWN | 22 hits, range 0.104 to 1 | Pass | 8 |
| B21 | BT_DOUBLE_DOWN | 3 hits, range 0 to 5.4 | Pass | 3 |
| B22 | BT_DOUBLE_DOWN | 0 hits, range 0 to 0 | Context only | — |
| B23 | BT_DOUBLE_DOWN | 29 hits, range -5.51 to 0.273 | Pass | 1 |
| B24 | BT_DOUBLE_DOWN | 26 hits, range -66 to 10 | Pass | 4 |
| B25 | BT_DOUBLE_DOWN | 10 hits, range -1.52 to -0.497 | Pass | 0 |
| B26 | BT_DOUBLE_DOWN | 24 hits, range 0 to 1 | Pass | 0 |
| B27 | BT_DOUBLE_DOWN | 0 hits, range 1.09 to 1.48 | Context only | — |
| B28 | BT_DOUBLE_DOWN | 29 hits, range -24.4 to -4.35 | Context only | 1 |
| B29 | BT_DOUBLE_DOWN | 29 hits, range 0 to 1 | Context only | 1 |
| B30 | BT_DOUBLE_DOWN | 29 hits, range 0.343 to 3.06 | Pass | 1 |
| B31 | BT_DOUBLE_DOWN | 28 hits, range -57.7 to 0.259 | Pass | 2 |
| B32 | BT_DOUBLE_DOWN | 23 hits, range -28.1 to -0.254 | Pass | 7 |
| B33 | BT_DOUBLE_DOWN | 28 hits, range 0 to 1 | Pass | 2 |
| B34 | BT_DOUBLE_DOWN | 26 hits, range 4.59 to 43.6 | Pass | 4 |
| B35 | BT_DOUBLE_DOWN | 26 hits, range 4.03 to 6.81 | Context only | 4 |
| B36 | BT_DOUBLE_DOWN | 0 hits, range -0.0425 to 0.0373 | Context only | — |
| B37 | BT_DOUBLE_DOWN | 0 hits, range 0.000269 to 0.0945 | Context only | — |
| B38 | BT_DOUBLE_DOWN | 29 hits, range -46.8 to -1.87 | Pass | 1 |
| B01 | BT_STAIRS | 60 hits, range 0.00877 to 27.7 | Pass | 0 |
| B02 | BT_STAIRS | 48 hits, range 9.75 to 41.9 | Pass | 12 |
| B03 | BT_STAIRS | 58 hits, range -27.2 to -2.71 | Pass | 2 |
| B04 | BT_STAIRS | 57 hits, range -2.61 to -0.062 | Pass | 3 |
| B05 | BT_STAIRS | 15 hits, range -1.16 to 0.157 | Pass | 0 |
| B06 | BT_STAIRS | 48 hits, range -5.5 to -0.118 | Pass | 12 |
| B07 | BT_STAIRS | 4 hits, range -3.92 to 0 | Pass | 12 |
| B08 | BT_STAIRS | 20 hits, range 4.18 to 1.16e+03 | Pass | 2 |
| B09 | BT_STAIRS | 35 hits, range 0 to 1 | Context only | 5 |
| B10 | BT_STAIRS | 0 hits, range 0 to 0 | Context only | — |
| B11 | BT_STAIRS | 12 hits, range 0 to 1 | Pass | 4 |
| B12 | BT_STAIRS | 42 hits, range -7.64 to 2.64 | Context only | 0 |
| B13 | BT_STAIRS | No value | Context only | — |
| B14 | BT_STAIRS | No value | Context only | — |
| B15 | BT_STAIRS | No value | Context only | — |
| B16 | BT_STAIRS | No value | Context only | — |
| B17 | BT_STAIRS | 11 hits, range -0.355 to 0.208 | Pass | 1 |
| B19 | BT_STAIRS | 60 hits, range 0 to 0 | Pass | 0 |
| B20 | BT_STAIRS | 48 hits, range 0.195 to 1 | Pass | 12 |
| B21 | BT_STAIRS | 0 hits, range 0 to 3.42 | Miss | — |
| B22 | BT_STAIRS | 0 hits, range 0 to 0 | Context only | — |
| B23 | BT_STAIRS | 20 hits, range -1.4 to 0 | Pass | 0 |
| B24 | BT_STAIRS | 26 hits, range -37 to 0 | Pass | 2 |
| B25 | BT_STAIRS | 7 hits, range -1.54 to -0.376 | Pass | 0 |
| B26 | BT_STAIRS | 5 hits, range 0 to 1 | Pass | 0 |
| B27 | BT_STAIRS | 0 hits, range 0.799 to 1.13 | Context only | — |
| B28 | BT_STAIRS | 56 hits, range -28.4 to -5.3 | Context only | 1 |
| B29 | BT_STAIRS | 48 hits, range 0 to 1 | Context only | 2 |
| B30 | BT_STAIRS | 48 hits, range 0.621 to 3.06 | Pass | 2 |
| B31 | BT_STAIRS | 58 hits, range -20.1 to -0.985 | Pass | 2 |
| B32 | BT_STAIRS | 45 hits, range -36.9 to -2.31 | Pass | 15 |
| B33 | BT_STAIRS | 59 hits, range 0 to 1 | Pass | 1 |
| B34 | BT_STAIRS | 36 hits, range 13.5 to 39.8 | Pass | 24 |
| B35 | BT_STAIRS | 36 hits, range 4.3 to 6.18 | Context only | 24 |
| B36 | BT_STAIRS | 0 hits, range 0.0563 to 0.098 | Context only | — |
| B37 | BT_STAIRS | 0 hits, range 0.313 to 0.967 | Context only | — |
| B38 | BT_STAIRS | 52 hits, range -14.5 to -2.92 | Pass | 0 |
| B01 | BT_SPIKE | 0 hits, range 82.6 to 82.6 | Context only | — |
| B02 | BT_SPIKE | 0 hits, range 66.4 to 66.4 | Context only | — |
| B03 | BT_SPIKE | 0 hits, range -0.35 to -0.35 | Context only | — |
| B04 | BT_SPIKE | 0 hits, range 0.0201 to 0.0201 | Context only | — |
| B05 | BT_SPIKE | 0 hits, range 2.42 to 2.42 | Context only | — |
| B06 | BT_SPIKE | 0 hits, range 0.0688 to 0.0688 | Context only | — |
| B07 | BT_SPIKE | 1 hits, range 9.1 to 9.1 | Pass | 0 |
| B08 | BT_SPIKE | 0 hits, range 1.46 to 1.46 | Context only | — |
| B09 | BT_SPIKE | 1 hits, range 1 to 1 | Context only | 0 |
| B10 | BT_SPIKE | 0 hits, range 0 to 0 | Pass | — |
| B11 | BT_SPIKE | 0 hits, range 0 to 0 | Pass | — |
| B12 | BT_SPIKE | 1 hits, range -9.67 to -9.67 | Context only | 0 |
| B13 | BT_SPIKE | 0 hits, range 0 to 0 | Context only | — |
| B14 | BT_SPIKE | No value | Context only | — |
| B15 | BT_SPIKE | 0 hits, range 0 to 0 | Context only | — |
| B16 | BT_SPIKE | No value | Context only | — |
| B17 | BT_SPIKE | 0 hits, range 0.42 to 0.42 | Context only | — |
| B19 | BT_SPIKE | 0 hits, range 100 to 100 | Context only | — |
| B20 | BT_SPIKE | 0 hits, range 0.377 to 0.377 | Context only | — |
| B21 | BT_SPIKE | 0 hits, range 0 to 0 | Context only | — |
| B22 | BT_SPIKE | 1 hits, range 8.6 to 8.6 | Context only | 0 |
| B23 | BT_SPIKE | 1 hits, range -0.428 to -0.428 | Context only | 0 |
| B24 | BT_SPIKE | 0 hits, range -12 to -12 | Context only | — |
| B25 | BT_SPIKE | 0 hits, range 1.98 to 1.98 | Context only | — |
| B26 | BT_SPIKE | 1 hits, range 1 to 1 | Context only | 0 |
| B27 | BT_SPIKE | 0 hits, range 0.911 to 0.911 | Context only | — |
| B28 | BT_SPIKE | 0 hits, range -2.94 to -2.94 | Context only | — |
| B29 | BT_SPIKE | 0 hits, range 0 to 0 | Context only | — |
| B30 | BT_SPIKE | 0 hits, range 0.164 to 0.164 | Context only | — |
| B31 | BT_SPIKE | 0 hits, range 2.55 to 2.55 | Context only | — |
| B32 | BT_SPIKE | 0 hits, range 2.24 to 2.24 | Context only | — |
| B33 | BT_SPIKE | 0 hits, range 0 to 0 | Pass | — |
| B34 | BT_SPIKE | 0 hits, range 72 to 72 | Context only | — |
| B35 | BT_SPIKE | 0 hits, range 2 to 2 | Context only | — |
| B36 | BT_SPIKE | 0 hits, range 0.00873 to 0.00873 | Context only | — |
| B37 | BT_SPIKE | 0 hits, range 0.00777 to 0.00777 | Context only | — |
| B38 | BT_SPIKE | 0 hits, range 7.43 to 7.43 | Context only | — |
| B01 | BT_BURSTS | 27 hits, range 12.8 to 92.2 | Context only | 99 |
| B02 | BT_BURSTS | 21 hits, range 31.2 to 78.3 | Context only | 99 |
| B03 | BT_BURSTS | 12 hits, range -13 to 11.4 | Context only | 290 |
| B04 | BT_BURSTS | 0 hits, range -0.295 to 0.313 | Context only | — |
| B05 | BT_BURSTS | 123 hits, range -2.46 to 4.73 | Context only | 42 |
| B06 | BT_BURSTS | 6 hits, range -0.786 to 1.43 | Context only | 290 |
| B07 | BT_BURSTS | 88 hits, range -10.1 to 16.4 | Context only | 58 |
| B08 | BT_BURSTS | 7 hits, range 1 to 1.44e+03 | Context only | 1520 |
| B09 | BT_BURSTS | 682 hits, range 0 to 1 | Context only | 50 |
| B10 | BT_BURSTS | 0 hits, range 0 to 0 | Context only | — |
| B11 | BT_BURSTS | 0 hits, range 0 to 0 | Context only | — |
| B12 | BT_BURSTS | 213 hits, range -14.7 to 7.75 | Context only | 419 |
| B13 | BT_BURSTS | 295 hits, range -0.578 to 3.02 | Context only | 100 |
| B14 | BT_BURSTS | 452 hits, range 1 to 10 | Context only | 100 |
| B15 | BT_BURSTS | 4 hits, range 0 to 2.08 | Context only | 99 |
| B16 | BT_BURSTS | 1107 hits, range 0.25 to 5.5 | Context only | 482 |
| B17 | BT_BURSTS | 23 hits, range -0.559 to 1.09 | Context only | 99 |
| B19 | BT_BURSTS | 411 hits, range 0 to 100 | Context only | 16 |
| B20 | BT_BURSTS | 2 hits, range 5.78e-05 to 0.77 | Context only | 2594 |
| B21 | BT_BURSTS | 11 hits, range 0 to 9.55 | Context only | 674 |
| B22 | BT_BURSTS | 12 hits, range 0 to 15.9 | Context only | 100 |
| B23 | BT_BURSTS | 189 hits, range -1.3 to 1.24 | Context only | 57 |
| B24 | BT_BURSTS | 52 hits, range -44 to 48 | Context only | 69 |
| B25 | BT_BURSTS | 102 hits, range -2.02 to 2.1 | Context only | 57 |
| B26 | BT_BURSTS | 165 hits, range 0 to 1 | Context only | 98 |
| B27 | BT_BURSTS | 0 hits, range 0.189 to 1.91 | Context only | — |
| B28 | BT_BURSTS | 136 hits, range -16 to 14.4 | Context only | 27 |
| B29 | BT_BURSTS | 48 hits, range 0 to 2 | Context only | 1520 |
| B30 | BT_BURSTS | 28 hits, range 0.000216 to 3.16 | Context only | 1520 |
| B31 | BT_BURSTS | 31 hits, range -5.09 to 5.91 | Context only | 485 |
| B32 | BT_BURSTS | 0 hits, range -9.8 to 11.8 | Context only | — |
| B33 | BT_BURSTS | 53 hits, range 0 to 1 | Context only | 865 |
| B34 | BT_BURSTS | 2 hits, range 27.6 to 84.8 | Context only | 1440 |
| B35 | BT_BURSTS | 2 hits, range 1.08 to 5.17 | Context only | 1440 |
| B36 | BT_BURSTS | 0 hits, range -0.1 to 0.262 | Context only | — |
| B37 | BT_BURSTS | 0 hits, range 9.17e-07 to 1.48 | Context only | — |
| B38 | BT_BURSTS | 154 hits, range -8.88 to 9.34 | Context only | 186 |
| B01 | BT_SNAP_FASTER | 99 hits, range 5.74 to 75.9 | Context only | 60 |
| B02 | BT_SNAP_FASTER | 101 hits, range 24.1 to 58.8 | Context only | 61 |
| B03 | BT_SNAP_FASTER | 100 hits, range -20.2 to 17.3 | Context only | 61 |
| B04 | BT_SNAP_FASTER | 74 hits, range -0.683 to 0.379 | Context only | 62 |
| B05 | BT_SNAP_FASTER | 126 hits, range -2.37 to 1.64 | Context only | 5 |
| B06 | BT_SNAP_FASTER | 74 hits, range -2.3 to 0.726 | Context only | 62 |
| B07 | BT_SNAP_FASTER | 15 hits, range -3.76 to 3.4 | Context only | 156 |
| B08 | BT_SNAP_FASTER | 0 hits, range 1 to 360 | Context only | — |
| B09 | BT_SNAP_FASTER | 349 hits, range 0 to 1 | Context only | 2 |
| B10 | BT_SNAP_FASTER | 0 hits, range 0 to 0 | Context only | — |
| B11 | BT_SNAP_FASTER | 0 hits, range 0 to 0 | Context only | — |
| B12 | BT_SNAP_FASTER | 126 hits, range -2.56 to 3.1 | Context only | 61 |
| B13 | BT_SNAP_FASTER | 423 hits, range -0 to 1.11 | Context only | 67 |
| B14 | BT_SNAP_FASTER | 423 hits, range 3 to 4 | Context only | 67 |
| B15 | BT_SNAP_FASTER | 105 hits, range 0 to 2.3 | Context only | 61 |
| B16 | BT_SNAP_FASTER | 280 hits, range 0.348 to 1.14 | Pass | 75 |
| B17 | BT_SNAP_FASTER | 137 hits, range -0.949 to 0.586 | Context only | 5 |
| B19 | BT_SNAP_FASTER | 238 hits, range 0 to 100 | Context only | 5 |
| B20 | BT_SNAP_FASTER | 9 hits, range 2.86e-05 to 0.843 | Context only | 269 |
| B21 | BT_SNAP_FASTER | 20 hits, range 0 to 6.65 | Context only | 62 |
| B22 | BT_SNAP_FASTER | 0 hits, range 0 to 4.82 | Context only | — |
| B23 | BT_SNAP_FASTER | 219 hits, range -3.3 to 3.46 | Context only | 7 |
| B24 | BT_SNAP_FASTER | 127 hits, range -56 to 58 | Context only | 45 |
| B25 | BT_SNAP_FASTER | 125 hits, range -1.81 to 1.77 | Context only | 33 |
| B26 | BT_SNAP_FASTER | 27 hits, range 0 to 1 | Context only | 168 |
| B27 | BT_SNAP_FASTER | 0 hits, range 0.644 to 1.5 | Context only | — |
| B28 | BT_SNAP_FASTER | 313 hits, range -23.3 to 20.5 | Context only | 7 |
| B29 | BT_SNAP_FASTER | 25 hits, range 0 to 1 | Context only | 78 |
| B30 | BT_SNAP_FASTER | 6 hits, range 0 to 2.56 | Context only | 1119 |
| B31 | BT_SNAP_FASTER | 151 hits, range -12.8 to 1.3 | Context only | 64 |
| B32 | BT_SNAP_FASTER | 5 hits, range -22.2 to 7.55 | Context only | 640 |
| B33 | BT_SNAP_FASTER | 84 hits, range 0 to 1 | Context only | 287 |
| B34 | BT_SNAP_FASTER | 43 hits, range 21.5 to 60.7 | Context only | 62 |
| B35 | BT_SNAP_FASTER | 43 hits, range 2.81 to 5.61 | Context only | 62 |
| B36 | BT_SNAP_FASTER | 0 hits, range -0.0723 to 0.25 | Context only | — |
| B37 | BT_SNAP_FASTER | 0 hits, range 1.35e-08 to 0.814 | Context only | — |
| B38 | BT_SNAP_FASTER | 134 hits, range -12.2 to 3.95 | Context only | 61 |
| B01 | BT_FROZEN | 0 hits, range 48.5 to 48.5 | Context only | — |
| B02 | BT_FROZEN | 0 hits, range 49.6 to 49.6 | Context only | — |
| B03 | BT_FROZEN | 0 hits, range -1.85 to 0.301 | Context only | — |
| B04 | BT_FROZEN | 0 hits, range -0.0372 to 0.00675 | Context only | — |
| B05 | BT_FROZEN | 0 hits, range -0.172 to 0.0276 | Context only | — |
| B06 | BT_FROZEN | 0 hits, range -0.0411 to 0.00791 | Context only | — |
| B07 | BT_FROZEN | 0 hits, range 0 to 0 | Context only | — |
| B08 | BT_FROZEN | 0 hits, range 1.1 to 2.06 | Context only | — |
| B09 | BT_FROZEN | 15 hits, range 0 to 1 | Context only | 4 |
| B10 | BT_FROZEN | 21 hits, range 0 to 1 | Pass | 11 |
| B11 | BT_FROZEN | 0 hits, range 0 to 0 | Context only | — |
| B12 | BT_FROZEN | 0 hits, range -0.492 to 0.751 | Context only | — |
| B13 | BT_FROZEN | No value | Context only | — |
| B14 | BT_FROZEN | No value | Context only | — |
| B15 | BT_FROZEN | No value | Context only | — |
| B16 | BT_FROZEN | No value | Context only | — |
| B17 | BT_FROZEN | 0 hits, range -0.0156 to 0.00882 | Context only | — |
| B19 | BT_FROZEN | 0 hits, range 26.9 to 100 | Context only | — |
| B20 | BT_FROZEN | 1 hits, range 0.0167 to 1 | Context only | 12 |
| B21 | BT_FROZEN | 0 hits, range 0 to 0 | Context only | — |
| B22 | BT_FROZEN | 0 hits, range 0 to 0 | Context only | — |
| B23 | BT_FROZEN | 0 hits, range 0 to 0.214 | Context only | — |
| B24 | BT_FROZEN | 0 hits, range -11 to 13 | Context only | — |
| B25 | BT_FROZEN | 0 hits, range -0.139 to 0.112 | Context only | — |
| B26 | BT_FROZEN | 0 hits, range 0 to 0 | Context only | — |
| B27 | BT_FROZEN | 0 hits, range 0.493 to 1.02 | Context only | — |
| B28 | BT_FROZEN | 1 hits, range -8.33 to 6.44 | Context only | 11 |
| B29 | BT_FROZEN | 0 hits, range 0 to 0 | Context only | — |
| B30 | BT_FROZEN | 0 hits, range 0.0426 to 0.315 | Context only | — |
| B31 | BT_FROZEN | 0 hits, range -0.483 to -0.00444 | Context only | — |
| B32 | BT_FROZEN | 0 hits, range -0.897 to 0.311 | Context only | — |
| B33 | BT_FROZEN | 0 hits, range 0 to 0 | Context only | — |
| B34 | BT_FROZEN | 0 hits, range 49.6 to 49.6 | Context only | — |
| B35 | BT_FROZEN | 0 hits, range 3.6 to 3.6 | Context only | — |
| B36 | BT_FROZEN | 0 hits, range 0.025 to 0.0295 | Context only | — |
| B37 | BT_FROZEN | 0 hits, range 0.0596 to 0.0842 | Context only | — |
| B38 | BT_FROZEN | 0 hits, range -0.279 to -0.199 | Context only | — |
| B01 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B02 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B03 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B04 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B05 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B06 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B07 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B08 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B09 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B10 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B11 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B12 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B13 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B14 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B15 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B16 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B17 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B19 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B20 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B21 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B22 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B23 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B24 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B25 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B26 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B27 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B28 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B29 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B30 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B31 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B32 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B33 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B34 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B35 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B36 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B37 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B38 | BT_GAPS | 0 values in 115 missing slots | Pass | — |
| B01 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B02 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B03 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B04 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B05 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B06 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B07 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B08 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B09 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B10 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B11 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B12 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B13 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B14 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B15 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B16 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B17 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B19 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B20 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B21 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B22 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B23 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B24 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B25 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B26 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B27 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B28 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B29 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B30 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B31 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B32 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B33 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B34 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B35 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B36 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B37 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B38 | BT_LOST | 0 values in 48 missing slots | Pass | — |
| B01 | BT_SHUT_IN | 0 hits, range 58.8 to 100 | Context only | — |
| B02 | BT_SHUT_IN | 0 hits, range 51.3 to 92.4 | Context only | — |
| B03 | BT_SHUT_IN | 0 hits, range -1 to 26.6 | Context only | — |
| B04 | BT_SHUT_IN | 0 hits, range -0.0214 to 2.47 | Context only | — |
| B05 | BT_SHUT_IN | 0 hits, range 0.411 to 0.812 | Context only | — |
| B06 | BT_SHUT_IN | 0 hits, range -0.0302 to 4.35 | Context only | — |
| B07 | BT_SHUT_IN | 0 hits, range 0.496 to 0.875 | Context only | — |
| B08 | BT_SHUT_IN | 36 hits, range 1.47 to 1.16e+03 | Context only | 3 |
| B09 | BT_SHUT_IN | 1 hits, range 0 to 1 | Context only | 0 |
| B10 | BT_SHUT_IN | 0 hits, range 0 to 0 | Pass | — |
| B11 | BT_SHUT_IN | 34 hits, range 0 to 1 | Unwanted flag | 5 |
| B12 | BT_SHUT_IN | 22 hits, range -2 to 5.65 | Context only | 0 |
| B13 | BT_SHUT_IN | 0 hits, range 0 to 0 | Context only | — |
| B14 | BT_SHUT_IN | No value | Context only | — |
| B15 | BT_SHUT_IN | 27 hits, range 0 to 4.67 | Context only | 21 |
| B16 | BT_SHUT_IN | No value | Context only | — |
| B17 | BT_SHUT_IN | 0 hits, range -0.00362 to 0.623 | Context only | — |
| B19 | BT_SHUT_IN | 0 hits, range 66.7 to 100 | Context only | — |
| B20 | BT_SHUT_IN | 38 hits, range 0.079 to 1 | Context only | 10 |
| B21 | BT_SHUT_IN | 0 hits, range 0 to 0 | Context only | — |
| B22 | BT_SHUT_IN | 1 hits, range 0.286 to 5.15 | Context only | 32 |
| B23 | BT_SHUT_IN | 2 hits, range -0.418 to 3.5 | Context only | 0 |
| B24 | BT_SHUT_IN | 0 hits, range -16 to 66 | Context only | — |
| B25 | BT_SHUT_IN | 0 hits, range 0.384 to 1.11 | Context only | — |
| B26 | BT_SHUT_IN | 45 hits, range 0 to 1 | Context only | 3 |
| B27 | BT_SHUT_IN | 0 hits, range 0.59 to 1.01 | Context only | — |
| B28 | BT_SHUT_IN | 42 hits, range -3.59 to 28.8 | Context only | 2 |
| B29 | BT_SHUT_IN | 43 hits, range 0 to 1 | Context only | 2 |
| B30 | BT_SHUT_IN | 43 hits, range 0.167 to 3.06 | Context only | 2 |
| B31 | BT_SHUT_IN | 43 hits, range -0.36 to 28.4 | Context only | 5 |
| B32 | BT_SHUT_IN | 0 hits, range -1.26 to 34.2 | Context only | — |
| B33 | BT_SHUT_IN | 44 hits, range 0 to 1 | Unwanted flag | 4 |
| B34 | BT_SHUT_IN | 0 hits, range 51.6 to 95.4 | Context only | — |
| B35 | BT_SHUT_IN | 0 hits, range 0.326 to 3.45 | Context only | — |
| B36 | BT_SHUT_IN | 0 hits, range -0.0209 to 0.00192 | Context only | — |
| B37 | BT_SHUT_IN | 0 hits, range 1.4e-06 to 0.0434 | Context only | — |
| B38 | BT_SHUT_IN | 0 hits, range 0.53 to 23.2 | Context only | — |
| B01 | BT_STATUS | Text input | Correct rejection | — |
| B02 | BT_STATUS | Text input | Correct rejection | — |
| B03 | BT_STATUS | Text input | Correct rejection | — |
| B04 | BT_STATUS | Text input | Correct rejection | — |
| B05 | BT_STATUS | Text input | Correct rejection | — |
| B06 | BT_STATUS | Text input | Correct rejection | — |
| B07 | BT_STATUS | Text input | Correct rejection | — |
| B08 | BT_STATUS | Text input | Correct rejection | — |
| B09 | BT_STATUS | Text input | Correct rejection | — |
| B10 | BT_STATUS | Text input | Correct rejection | — |
| B11 | BT_STATUS | Text input | Correct rejection | — |
| B12 | BT_STATUS | Text input | Correct rejection | — |
| B13 | BT_STATUS | Text input | Correct rejection | — |
| B14 | BT_STATUS | Text input | Correct rejection | — |
| B15 | BT_STATUS | Text input | Correct rejection | — |
| B16 | BT_STATUS | Text input | Correct rejection | — |
| B17 | BT_STATUS | Text input | Correct rejection | — |
| B19 | BT_STATUS | Text input | Correct rejection | — |
| B20 | BT_STATUS | Text input | Correct rejection | — |
| B21 | BT_STATUS | Text input | Correct rejection | — |
| B22 | BT_STATUS | Text input | Correct rejection | — |
| B23 | BT_STATUS | Text input | Correct rejection | — |
| B24 | BT_STATUS | Text input | Correct rejection | — |
| B25 | BT_STATUS | Text input | Correct rejection | — |
| B26 | BT_STATUS | Text input | Correct rejection | — |
| B27 | BT_STATUS | Text input | Correct rejection | — |
| B28 | BT_STATUS | Text input | Correct rejection | — |
| B29 | BT_STATUS | Text input | Correct rejection | — |
| B30 | BT_STATUS | Text input | Correct rejection | — |
| B31 | BT_STATUS | Text input | Correct rejection | — |
| B32 | BT_STATUS | Text input | Correct rejection | — |
| B33 | BT_STATUS | Text input | Correct rejection | — |
| B34 | BT_STATUS | Text input | Correct rejection | — |
| B35 | BT_STATUS | Text input | Correct rejection | — |
| B36 | BT_STATUS | Text input | Correct rejection | — |
| B37 | BT_STATUS | Text input | Correct rejection | — |
| B38 | BT_STATUS | Text input | Correct rejection | — |
| B01 | BT_SLUG_CP | 567 hits, range 11.4 to 94.1 | Context only | 21 |
| B02 | BT_SLUG_CP | 82 hits, range 34.9 to 64.5 | Context only | 128 |
| B03 | BT_SLUG_CP | 974 hits, range -25.1 to 29.2 | Context only | 24 |
| B04 | BT_SLUG_CP | 405 hits, range -0.629 to 0.794 | Context only | 24 |
| B05 | BT_SLUG_CP | 1152 hits, range -2.04 to 1.72 | Context only | 41 |
| B06 | BT_SLUG_CP | 433 hits, range -1.39 to 1.24 | Context only | 66 |
| B07 | BT_SLUG_CP | 17 hits, range -4.58 to 2.17 | Context only | 208 |
| B08 | BT_SLUG_CP | 2 hits, range 1 to 615 | Context only | 2163 |
| B09 | BT_SLUG_CP | 634 hits, range 0 to 1 | Context only | 46 |
| B10 | BT_SLUG_CP | 0 hits, range 0 to 0 | Context only | — |
| B11 | BT_SLUG_CP | 0 hits, range 0 to 0 | Context only | — |
| B12 | BT_SLUG_CP | 51 hits, range -1.98 to 2.38 | Context only | 482 |
| B13 | BT_SLUG_CP | 1034 hits, range -0.753 to 1.39 | Context only | 47 |
| B14 | BT_SLUG_CP | 2893 hits, range 1 to 9 | Context only | 47 |
| B15 | BT_SLUG_CP | 383 hits, range 0 to 1.56 | Context only | 140 |
| B16 | BT_SLUG_CP | 1293 hits, range 0.4 to 2.75 | Context only | 554 |
| B17 | BT_SLUG_CP | 754 hits, range -0.657 to 0.722 | Context only | 66 |
| B19 | BT_SLUG_CP | 533 hits, range 0 to 100 | Context only | 21 |
| B20 | BT_SLUG_CP | 17 hits, range 6.29e-05 to 0.999 | Context only | 107 |
| B21 | BT_SLUG_CP | 29 hits, range 0 to 5.83 | Context only | 141 |
| B22 | BT_SLUG_CP | 1 hits, range 0 to 5.58 | Context only | 2185 |
| B23 | BT_SLUG_CP | 1407 hits, range -3.14 to 3.62 | Context only | 46 |
| B24 | BT_SLUG_CP | 324 hits, range -56 to 66 | Context only | 83 |
| B25 | BT_SLUG_CP | 33 hits, range -1.24 to 1.21 | Context only | 22 |
| B26 | BT_SLUG_CP | 117 hits, range 0 to 1 | Context only | 140 |
| B27 | BT_SLUG_CP | 0 hits, range 0.644 to 1.63 | Context only | — |
| B28 | BT_SLUG_CP | 2333 hits, range -29 to 34.2 | Context only | 24 |
| B29 | BT_SLUG_CP | 40 hits, range 0 to 1 | Context only | 1555 |
| B30 | BT_SLUG_CP | 19 hits, range 0.00026 to 2.79 | Context only | 1646 |
| B31 | BT_SLUG_CP | 0 hits, range -2.15 to 2.65 | Context only | — |
| B32 | BT_SLUG_CP | 0 hits, range -14.5 to 16.9 | Context only | — |
| B33 | BT_SLUG_CP | 4 hits, range 0 to 1 | Context only | 2370 |
| B34 | BT_SLUG_CP | 0 hits, range 31.3 to 67.1 | Context only | — |
| B35 | BT_SLUG_CP | 0 hits, range 2.35 to 4.91 | Context only | — |
| B36 | BT_SLUG_CP | 2344 hits, range -1.55 to 1.38 | Context only | 189 |
| B37 | BT_SLUG_CP | 0 hits, range 1.49e-08 to 1.26 | Context only | — |
| B38 | BT_SLUG_CP | 1440 hits, range -25 to 26.2 | Context only | 172 |
| B01 | BT_SLUG_Q | 693 hits, range 9.28 to 92.6 | Context only | 6 |
| B02 | BT_SLUG_Q | 185 hits, range 30.5 to 68.6 | Context only | 24 |
| B03 | BT_SLUG_Q | 1160 hits, range -24.8 to 27.2 | Context only | 39 |
| B04 | BT_SLUG_Q | 571 hits, range -0.713 to 0.796 | Context only | 72 |
| B05 | BT_SLUG_Q | 1236 hits, range -1.7 to 2.01 | Context only | 47 |
| B06 | BT_SLUG_Q | 456 hits, range -1.48 to 1.69 | Context only | 72 |
| B07 | BT_SLUG_Q | 16 hits, range -2.62 to 3.8 | Context only | 252 |
| B08 | BT_SLUG_Q | 3 hits, range 1 to 1.2e+03 | Context only | 2431 |
| B09 | BT_SLUG_Q | 587 hits, range 0 to 1 | Context only | 41 |
| B10 | BT_SLUG_Q | 0 hits, range 0 to 0 | Context only | — |
| B11 | BT_SLUG_Q | 1 hits, range 0 to 1 | Context only | 2433 |
| B12 | BT_SLUG_Q | 63 hits, range -2.64 to 2.27 | Context only | 422 |
| B13 | BT_SLUG_Q | 923 hits, range -1.2 to 1.32 | Context only | 48 |
| B14 | BT_SLUG_Q | 2697 hits, range 1 to 21 | Context only | 48 |
| B15 | BT_SLUG_Q | 603 hits, range 0 to 1.43 | Context only | 44 |
| B16 | BT_SLUG_Q | 1168 hits, range 0.333 to 3.5 | Context only | 383 |
| B17 | BT_SLUG_Q | 807 hits, range -1.06 to 0.87 | Context only | 41 |
| B19 | BT_SLUG_Q | 717 hits, range 0 to 100 | Context only | 15 |
| B20 | BT_SLUG_Q | 17 hits, range 2.75e-05 to 0.87 | Context only | 1087 |
| B21 | BT_SLUG_Q | 4 hits, range 0 to 5.74 | Context only | 1096 |
| B22 | BT_SLUG_Q | 15 hits, range 0 to 5.83 | Context only | 155 |
| B23 | BT_SLUG_Q | 1663 hits, range -4.21 to 3.45 | Context only | 41 |
| B24 | BT_SLUG_Q | 972 hits, range -66 to 62 | Context only | 17 |
| B25 | BT_SLUG_Q | 78 hits, range -1.52 to 1.44 | Context only | 27 |
| B26 | BT_SLUG_Q | 141 hits, range 0 to 1 | Context only | 111 |
| B27 | BT_SLUG_Q | 0 hits, range 0.646 to 1.49 | Context only | — |
| B28 | BT_SLUG_Q | 2074 hits, range -28.5 to 29.7 | Context only | 24 |
| B29 | BT_SLUG_Q | 41 hits, range 0 to 1 | Context only | 1555 |
| B30 | BT_SLUG_Q | 20 hits, range 0 to 3.08 | Context only | 1775 |
| B31 | BT_SLUG_Q | 5 hits, range -3.11 to 3.19 | Context only | 1333 |
| B32 | BT_SLUG_Q | 0 hits, range -19.4 to 20.6 | Context only | — |
| B33 | BT_SLUG_Q | 13 hits, range 0 to 1 | Context only | 1087 |
| B34 | BT_SLUG_Q | 4 hits, range 27.7 to 71 | Context only | 1098 |
| B35 | BT_SLUG_Q | 4 hits, range 2.07 to 5.17 | Context only | 1098 |
| B36 | BT_SLUG_Q | 2537 hits, range -3.26 to 2.53 | Context only | 171 |
| B37 | BT_SLUG_Q | 0 hits, range 2.88e-10 to 1.59 | Context only | — |
| B38 | BT_SLUG_Q | 1632 hits, range -90.9 to 89.1 | Context only | 225 |
| B01 | BT_SLUG_TP | 4 hits, range 20.7 to 75.5 | Context only | 9 |
| B02 | BT_SLUG_TP | 1 hits, range 37.1 to 55.5 | Context only | 10 |
| B03 | BT_SLUG_TP | 6 hits, range -12.7 to 15.7 | Context only | 10 |
| B04 | BT_SLUG_TP | 0 hits, range -0.284 to 0.338 | Context only | — |
| B05 | BT_SLUG_TP | 14 hits, range -1.68 to 1.28 | Context only | 8 |
| B06 | BT_SLUG_TP | 2 hits, range -0.644 to 0.573 | Context only | 10 |
| B07 | BT_SLUG_TP | 1 hits, range -3.17 to 1.49 | Context only | 0 |
| B08 | BT_SLUG_TP | 0 hits, range 1.02 to 3.95 | Context only | — |
| B09 | BT_SLUG_TP | 7 hits, range 0 to 1 | Context only | 2 |
| B10 | BT_SLUG_TP | 0 hits, range 0 to 0 | Context only | — |
| B11 | BT_SLUG_TP | 0 hits, range 0 to 0 | Context only | — |
| B12 | BT_SLUG_TP | 0 hits, range -1.21 to 1.72 | Context only | — |
| B13 | BT_SLUG_TP | 12 hits, range -0.43 to 1.01 | Context only | 5 |
| B14 | BT_SLUG_TP | 36 hits, range 2 to 8 | Context only | 0 |
| B15 | BT_SLUG_TP | 4 hits, range 0 to 0.43 | Context only | 10 |
| B16 | BT_SLUG_TP | 7 hits, range 0.333 to 1.17 | Context only | 41 |
| B17 | BT_SLUG_TP | 7 hits, range -0.373 to 0.387 | Context only | 0 |
| B19 | BT_SLUG_TP | 5 hits, range 0 to 100 | Context only | 0 |
| B20 | BT_SLUG_TP | 0 hits, range 0.00204 to 0.347 | Context only | — |
| B21 | BT_SLUG_TP | 0 hits, range 0 to 4.73 | Context only | — |
| B22 | BT_SLUG_TP | 0 hits, range 0 to 2.49 | Context only | — |
| B23 | BT_SLUG_TP | 14 hits, range -2.24 to 1.98 | Context only | 0 |
| B24 | BT_SLUG_TP | 2 hits, range -38 to 50 | Context only | 0 |
| B25 | BT_SLUG_TP | 1 hits, range -1.2 to 0.795 | Context only | 10 |
| B26 | BT_SLUG_TP | 3 hits, range 0 to 1 | Context only | 9 |
| B27 | BT_SLUG_TP | 0 hits, range 0.794 to 1.22 | Context only | — |
| B28 | BT_SLUG_TP | 24 hits, range -18.4 to 17.5 | Context only | 4 |
| B29 | BT_SLUG_TP | 0 hits, range 0 to 0 | Context only | — |
| B30 | BT_SLUG_TP | 0 hits, range 0.01 to 0.596 | Context only | — |
| B31 | BT_SLUG_TP | 0 hits, range -2.36 to 0.0626 | Context only | — |
| B32 | BT_SLUG_TP | 0 hits, range -9.22 to 6.61 | Context only | — |
| B33 | BT_SLUG_TP | 0 hits, range 0 to 0 | Context only | — |
| B34 | BT_SLUG_TP | 0 hits, range 34.3 to 56.8 | Context only | — |
| B35 | BT_SLUG_TP | 0 hits, range 3.09 to 4.69 | Context only | — |
| B36 | BT_SLUG_TP | 0 hits, range -0.475 to -0.235 | Context only | — |
| B37 | BT_SLUG_TP | 0 hits, range 0.0485 to 0.197 | Context only | — |
| B38 | BT_SLUG_TP | 38 hits, range -22.1 to 3.24 | Context only | 0 |
