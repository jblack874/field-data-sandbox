# PASS · Synthetic overnight check

Covered 600 of 600 requested seconds at 60×. Completed the full interval: yes. Non-Windows test host. Sleep prevention not exercised.

Run folder `20270101T194820_521322Z`. All 508 field streams and 14 bench streams were scheduled. A simulated null is a recorded slot. A lost row means a scheduled slot was absent.

Worker restarts 3. Requested stream drops 4. HTTP connections 5. Stream updates consumed 120.

Worker PID 5, web PID 5, parent PID 2. The worker and web server share one interpreter. Its memory is counted once. The parent is excluded.

Highest sampled resident memory was 238.31 MB. Stop above 3,000,000,000 bytes. The table shows minute samples only.

Short test. Freeze and signal loss use 30 and 15 seconds. Worker restarts every three minutes and feed drops every two. This tests recovery with a compressed schedule.

## Performance

| Metric | First minute | Last minute | Peak | Change |
|---|---:|---:|---:|---:|
| memory_MB | 236.74 | 238.31 | 238.31 | +1.57 |
| lag_s | 4.658 | 0.576 | 6.391 | -4.08 |
| database_MB | 6.3 | 8.82 | 8.82 | +2.52 |
| slowest_save_ms | 75.894 | 138.061 | 165.317 | +62.17 |
| readings_per_s | 90.0 | 90.0 | 90.0 | +0.00 |

Opened 4 alarm periods and closed 4. Errors recorded 0. Growth is measured from minute one to the last minute. This alone cannot establish a memory leak.

## Reconciliation

Scheduled 54,000, counted 54,000, missing 0, duplicate or excess 0. Live Q17 rebuild and volume check found 0 differences across 627 bars.

Full batch recalculation found 0 differences in 6,270 comparisons at 1e-9 tolerance. 1,045 had numbers, including 40 after the start. The independent warm-up used 43,200 earlier samples and 240 bars.

Steady tag alarms 0.

| Scheduled event | Expected state | Delay from onset |
|---|---|---:|
| hard_drop | LOW | 40 s |
| v_snap | LOW | 35 s |
| frozen | FROZEN | 30 s |
| lost | NO_SIGNAL | 10 s |
| shut_in | EXPECTED_DOWN | 0 s |

## First three follow-ups

1. Repeat at normal speed on the Windows laptop with the lid open.
2. Review peak lag alongside the longest save in minutes.csv.
3. Repeat with longer history to exercise the 30-day rank after warm-up.
