# PASS · Synthetic overnight check

Covered 600 of 600 requested seconds at 60×. Completed the full interval: yes. Non-Windows test host. Sleep prevention not exercised.

Run folder `20270101T193818_167885Z`. All 508 field streams and 14 bench streams were scheduled. A simulated null is a recorded slot. A lost row means a scheduled slot was absent.

Worker restarts 3. Requested stream drops 4. HTTP connections 5. Stream updates consumed 108.

Short test. Freeze and signal loss use 30 and 15 seconds. Worker restarts every three minutes and feed drops every two. This tests recovery with a compressed schedule.

## Performance

| Metric | First minute | Last minute | Peak | Change |
|---|---:|---:|---:|---:|
| memory_MB | 123.8 | 127.03 | 127.03 | +3.23 |
| lag_s | 5.882 | 3.949 | 32.029 | -1.93 |
| database_MB | 6.29 | 5.0 | 8.59 | -1.29 |
| slowest_save_ms | 97.643 | 146.447 | 628.378 | +48.80 |
| readings_per_s | 90.0 | 90.0 | 90.0 | +0.00 |

Opened 4 alarm periods and closed 4. Errors recorded 0. Growth is measured from minute one to the last minute. This alone cannot establish a memory leak.

## Reconciliation

Scheduled 54,000, counted 54,000, missing 0, duplicate or excess 0. Live Q17 rebuild and volume check found 0 differences across 627 bars.

Full batch recalculation found 0 differences in 6,270 comparisons at 1e-9 tolerance. 1,045 had numbers, including 40 after the start. The independent warm-up used 43,200 earlier samples and 240 bars.

Steady tag alarms 0.

| Scheduled event | Expected state | Delay from onset |
|---|---|---:|
| hard_drop | LOW | 40 s |
| v_snap | LOW | 40 s |
| frozen | FROZEN | 30 s |
| lost | NO_SIGNAL | 10 s |
| shut_in | EXPECTED_DOWN | 0 s |

## First three follow-ups

1. Repeat at normal speed on the Windows laptop with the lid open.
2. Review peak lag alongside the longest save in minutes.csv.
3. Repeat with longer history to exercise the 30-day rank after warm-up.
