# Expanded Beta history measurements

This supplements the WP3 numbers in SQL_PERFORMANCE.md. These runs include all 29 shipped Beta calculations, including 18 later additions. The per-well pair and breadth outputs are anchored on TP. Each full 90-day fixture includes 508 field tags and the 14 public bench tags. The time includes making frames, filling the history and checking in the write-ahead log. It excludes reading a user's CSVs and building the optional Default examples.

The isolated 90-day load took 169.98 seconds and used 1,730.79 MB. It met the 180-second target. Seven days took 24.67 seconds and used 124.86 MB. A separate concurrent run took 282.56 seconds for 90 days. Slow examples in the isolated run were Q11 at 99.83 ms. Both offline Q17 scans returned zero differences. These are temporary synthetic fixtures on Linux, with frame generation included. No laptop speed claim.

For each query the same example parameters are run three times on each database. The table reports the slowest wall time, including opening a new read-only connection. The full offline comparison is separate and intentionally not subject to the web timeout. All plans are checked-in files using the same bind variables. The history store uses the primary key for tag and time, a partial index for late arrivals, and a model and time index for current ranks. The loader writes regular bars directly from raw readings, avoids a dictionary per result row, and constructs the large ranking index after the initial load. The 90-day test is deliberately larger than the seven-day startup sample.

Run from the repo root with `python -m db.benchmark --days 90 7`.

# Isolated run

## 90 days

169.98 seconds to load, 1730.79 MB. 4,509,787 stored readings including the bench.

| Query | Rows | Slowest of 3, ms | Target, ms | Result |
|---|---:|---:|---:|---|
| Q01 | 44 | 10.72 | 50 | Pass |
| Q02 | 672 | 4.71 | 50 | Pass |
| Q03 | 672 | 5.92 | 50 | Pass |
| Q04 | 1 | 1.63 | 300 | Pass |
| Q05 | 0 | 13.43 | 300 | Pass |
| Q06 | 672 | 5.96 | 50 | Pass |
| Q07 | 0 | 3.40 | 50 | Pass |
| Q08 | 0 | 7.60 | 300 | Pass |
| Q09 | 308 | 9.41 | 50 | Pass |
| Q10 | 0 | 2.43 | 50 | Pass |
| Q11 | 0 | 1.71 | 50 | Pass |
| Q12 | 1 | 2.64 | 50 | Pass |
| Q13 | 25 | 2.52 | 300 | Pass |
| Q14 | 0 | 0.45 | 300 | Pass |
| Q15 | 168 | 3.38 | 50 | Pass |
| Q16 | 0 | 1.00 | 50 | Pass |
| Q17 | 0 | 25.62 | 300 | Pass |
| Q18 | 10 | 2.03 | 300 | Pass |

### Q17 

```
CO-ROUTINE rebuilt
MATERIALIZE slots
SETUP
SCAN CONSTANT ROW
RECURSIVE STEP
SCAN slots
SCAN t
SCAN g
SEARCH r USING PRIMARY KEY (tag_id=? AND event_ts>? AND event_ts<?) LEFT-JOIN
USE TEMP B-TREE FOR GROUP BY
SCAN a
SEARCH b USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?) LEFT-JOIN
SEARCH first_read USING PRIMARY KEY (tag_id=? AND event_ts=?) LEFT-JOIN
SEARCH last_read USING PRIMARY KEY (tag_id=? AND event_ts=?) LEFT-JOIN
USE TEMP B-TREE FOR ORDER BY
```

### Q05 

```
SEARCH s USING INDEX ix_signal_rare (model_ver=? AND bar_type=? AND close_ts=?)
SCALAR SUBQUERY 1
SEARCH signal_state USING COVERING INDEX ix_signal_rare (model_ver=? AND bar_type=?)
SEARCH t USING INTEGER PRIMARY KEY (rowid=?)
SEARCH d USING INTEGER PRIMARY KEY (rowid=?)
USE TEMP B-TREE FOR LAST TERM OF ORDER BY
```

### Q01 

```
CO-ROUTINE w
SCAN device
SCAN t USING INDEX sqlite_autoindex_tag_1
SEARCH d USING INTEGER PRIMARY KEY (rowid=?)
BLOOM FILTER ON w (well=?)
SEARCH w USING AUTOMATIC PARTIAL COVERING INDEX (well=?)
SEARCH r USING PRIMARY KEY (tag_id=? AND event_ts=?) LEFT-JOIN
CORRELATED SCALAR SUBQUERY 1
SEARCH v USING PRIMARY KEY (tag_id=? AND event_ts<?)
USE TEMP B-TREE FOR LAST TERM OF ORDER BY
```

Full Q17 offline audit of 90 days found zero differences in 21.83 seconds.
## 7 days

24.67 seconds to load, 124.86 MB. 350,711 stored readings including the bench.

| Query | Rows | Slowest of 3, ms | Target, ms | Result |
|---|---:|---:|---:|---|
| Q01 | 44 | 5.68 | 50 | Pass |
| Q02 | 672 | 6.46 | 50 | Pass |
| Q03 | 672 | 5.36 | 50 | Pass |
| Q04 | 0 | 3.10 | 300 | Pass |
| Q05 | 0 | 5.40 | 300 | Pass |
| Q06 | 672 | 16.11 | 50 | Pass |
| Q07 | 0 | 11.16 | 50 | Pass |
| Q08 | 0 | 8.03 | 300 | Pass |
| Q09 | 308 | 10.31 | 50 | Pass |
| Q10 | 0 | 6.50 | 50 | Pass |
| Q11 | 0 | 99.83 | 50 | Slow |
| Q12 | 1 | 4.03 | 50 | Pass |
| Q13 | 25 | 4.75 | 300 | Pass |
| Q14 | 0 | 1.80 | 300 | Pass |
| Q15 | 168 | 10.88 | 50 | Pass |
| Q16 | 0 | 1.97 | 50 | Pass |
| Q17 | 0 | 39.27 | 300 | Pass |
| Q18 | 10 | 3.79 | 300 | Pass |

### Q11 

```
SEARCH s USING PRIMARY KEY (tag_id=? AND bar_type=? AND model_ver=? AND close_ts>? AND close_ts<?)
SCALAR SUBQUERY 1
CO-ROUTINE w
SCAN device
SCAN t
SEARCH d USING INTEGER PRIMARY KEY (rowid=?)
BLOOM FILTER ON w (well=?)
SEARCH w USING AUTOMATIC PARTIAL COVERING INDEX (well=?)
SEARCH b USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?)
REUSE SUBQUERY 1
SEARCH p USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?)
SEARCH b USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?) LEFT-JOIN
CORRELATED SCALAR SUBQUERY 3
SEARCH v USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts>? AND close_ts<?)
USE TEMP B-TREE FOR GROUP BY
```

### Q17 

```
CO-ROUTINE rebuilt
MATERIALIZE slots
SETUP
SCAN CONSTANT ROW
RECURSIVE STEP
SCAN slots
SCAN t
SCAN g
SEARCH r USING PRIMARY KEY (tag_id=? AND event_ts>? AND event_ts<?) LEFT-JOIN
USE TEMP B-TREE FOR GROUP BY
SCAN a
SEARCH b USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?) LEFT-JOIN
SEARCH first_read USING PRIMARY KEY (tag_id=? AND event_ts=?) LEFT-JOIN
SEARCH last_read USING PRIMARY KEY (tag_id=? AND event_ts=?) LEFT-JOIN
USE TEMP B-TREE FOR ORDER BY
```

### Q06 

```
MATERIALIZE pair
CO-ROUTINE w
SCAN device
MATERIALIZE w
SCAN device
SCAN t
SEARCH d USING INTEGER PRIMARY KEY (rowid=?)
BLOOM FILTER ON w (well=?)
SEARCH w USING AUTOMATIC PARTIAL COVERING INDEX (well=?)
BLOOM FILTER ON t (short_name=?)
SEARCH t USING AUTOMATIC PARTIAL COVERING INDEX (short_name=?)
SEARCH d USING INTEGER PRIMARY KEY (rowid=?)
BLOOM FILTER ON w (well=?)
SEARCH w USING AUTOMATIC PARTIAL COVERING INDEX (well=?)
SCAN p
SEARCH a USING PRIMARY KEY (tag_id=? AND event_ts>? AND event_ts<?)
SEARCH b USING PRIMARY KEY (tag_id=? AND event_ts=?) LEFT-JOIN
CORRELATED SCALAR SUBQUERY 2
SEARCH r USING PRIMARY KEY (tag_id=? AND event_ts>? AND event_ts<?)
USE TEMP B-TREE FOR ORDER BY
```

Full Q17 offline audit of 7 days found zero differences in 1.14 seconds.

# Run alongside other test jobs

## 90 days

282.56 seconds to load, 1730.79 MB. 4,509,787 stored readings including the bench.

| Query | Rows | Slowest of 3, ms | Target, ms | Result |
|---|---:|---:|---:|---|
| Q01 | 44 | 6.06 | 50 | Pass |
| Q02 | 672 | 5.18 | 50 | Pass |
| Q03 | 672 | 7.43 | 50 | Pass |
| Q04 | 1 | 1.92 | 300 | Pass |
| Q05 | 0 | 10.49 | 300 | Pass |
| Q06 | 672 | 9.59 | 50 | Pass |
| Q07 | 0 | 6.41 | 50 | Pass |
| Q08 | 0 | 13.41 | 300 | Pass |
| Q09 | 308 | 28.98 | 50 | Pass |
| Q10 | 0 | 7.83 | 50 | Pass |
| Q11 | 0 | 7.47 | 50 | Pass |
| Q12 | 1 | 5.44 | 50 | Pass |
| Q13 | 25 | 10.00 | 300 | Pass |
| Q14 | 0 | 3.99 | 300 | Pass |
| Q15 | 168 | 8.47 | 50 | Pass |
| Q16 | 0 | 11.57 | 50 | Pass |
| Q17 | 0 | 235.02 | 300 | Pass |
| Q18 | 10 | 7.82 | 300 | Pass |

### Q17 

```
CO-ROUTINE rebuilt
MATERIALIZE slots
SETUP
SCAN CONSTANT ROW
RECURSIVE STEP
SCAN slots
SCAN t
SCAN g
SEARCH r USING PRIMARY KEY (tag_id=? AND event_ts>? AND event_ts<?) LEFT-JOIN
USE TEMP B-TREE FOR GROUP BY
SCAN a
SEARCH b USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?) LEFT-JOIN
SEARCH first_read USING PRIMARY KEY (tag_id=? AND event_ts=?) LEFT-JOIN
SEARCH last_read USING PRIMARY KEY (tag_id=? AND event_ts=?) LEFT-JOIN
USE TEMP B-TREE FOR ORDER BY
```

### Q09 

```
MATERIALIZE counts
CO-ROUTINE w
SCAN device
MATERIALIZE days
SETUP
SCAN CONSTANT ROW
RECURSIVE STEP
SCAN days
SCAN t
SEARCH d USING INTEGER PRIMARY KEY (rowid=?)
BLOOM FILTER ON w (well=?)
SEARCH w USING AUTOMATIC PARTIAL COVERING INDEX (well=?)
SCAN days
CORRELATED SCALAR SUBQUERY 4
USE TEMP B-TREE FOR count(DISTINCT)
SEARCH r USING PRIMARY KEY (tag_id=? AND event_ts>? AND event_ts<?)
SCAN counts
USE TEMP B-TREE FOR ORDER BY
```

### Q08 

```
SEARCH s USING INDEX ix_signal_rare (model_ver=? AND bar_type=? AND close_ts=?)
SCALAR SUBQUERY 1
SEARCH signal_state USING COVERING INDEX ix_signal_rare (model_ver=? AND bar_type=?)
SEARCH t USING INTEGER PRIMARY KEY (rowid=?)
SEARCH b USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?)
REUSE SUBQUERY 1
SEARCH d USING INTEGER PRIMARY KEY (rowid=?)
USE TEMP B-TREE FOR ORDER BY
```

Full Q17 offline audit of 90 days found zero differences in 32.72 seconds.
## 7 days

47.17 seconds to load, 124.86 MB. 350,711 stored readings including the bench.

| Query | Rows | Slowest of 3, ms | Target, ms | Result |
|---|---:|---:|---:|---|
| Q01 | 44 | 7.69 | 50 | Pass |
| Q02 | 672 | 5.22 | 50 | Pass |
| Q03 | 672 | 8.87 | 50 | Pass |
| Q04 | 0 | 2.66 | 300 | Pass |
| Q05 | 0 | 7.82 | 300 | Pass |
| Q06 | 672 | 8.43 | 50 | Pass |
| Q07 | 0 | 10.17 | 50 | Pass |
| Q08 | 0 | 10.69 | 300 | Pass |
| Q09 | 308 | 16.97 | 50 | Pass |
| Q10 | 0 | 11.30 | 50 | Pass |
| Q11 | 0 | 5.83 | 50 | Pass |
| Q12 | 1 | 3.92 | 50 | Pass |
| Q13 | 25 | 7.05 | 300 | Pass |
| Q14 | 0 | 2.35 | 300 | Pass |
| Q15 | 168 | 8.00 | 50 | Pass |
| Q16 | 0 | 5.21 | 50 | Pass |
| Q17 | 0 | 39.19 | 300 | Pass |
| Q18 | 10 | 1.95 | 300 | Pass |

### Q17 

```
CO-ROUTINE rebuilt
MATERIALIZE slots
SETUP
SCAN CONSTANT ROW
RECURSIVE STEP
SCAN slots
SCAN t
SCAN g
SEARCH r USING PRIMARY KEY (tag_id=? AND event_ts>? AND event_ts<?) LEFT-JOIN
USE TEMP B-TREE FOR GROUP BY
SCAN a
SEARCH b USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?) LEFT-JOIN
SEARCH first_read USING PRIMARY KEY (tag_id=? AND event_ts=?) LEFT-JOIN
SEARCH last_read USING PRIMARY KEY (tag_id=? AND event_ts=?) LEFT-JOIN
USE TEMP B-TREE FOR ORDER BY
```

### Q09 

```
MATERIALIZE counts
CO-ROUTINE w
SCAN device
MATERIALIZE days
SETUP
SCAN CONSTANT ROW
RECURSIVE STEP
SCAN days
SCAN t
SEARCH d USING INTEGER PRIMARY KEY (rowid=?)
BLOOM FILTER ON w (well=?)
SEARCH w USING AUTOMATIC PARTIAL COVERING INDEX (well=?)
SCAN days
CORRELATED SCALAR SUBQUERY 4
USE TEMP B-TREE FOR count(DISTINCT)
SEARCH r USING PRIMARY KEY (tag_id=? AND event_ts>? AND event_ts<?)
SCAN counts
USE TEMP B-TREE FOR ORDER BY
```

### Q10 

```
SEARCH s USING PRIMARY KEY (tag_id=? AND bar_type=? AND model_ver=? AND close_ts>? AND close_ts<?)
SCALAR SUBQUERY 1
CO-ROUTINE w
SCAN device
SCAN t
SEARCH d USING INTEGER PRIMARY KEY (rowid=?)
BLOOM FILTER ON w (well=?)
SEARCH w USING AUTOMATIC PARTIAL COVERING INDEX (well=?)
SEARCH b USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?)
REUSE SUBQUERY 1
SEARCH p USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?)
SEARCH b USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts=?) LEFT-JOIN
CORRELATED SCALAR SUBQUERY 3
SEARCH v USING PRIMARY KEY (tag_id=? AND bar_type=? AND close_ts>? AND close_ts<?)
```

Full Q17 offline audit of 7 days found zero differences in 2.39 seconds.
