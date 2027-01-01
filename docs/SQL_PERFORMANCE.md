# SQLite history measurements at WP3

Run `python -m db.benchmark` with the project interpreter. This is a Linux measurement of a reproducible in-memory input fixture, including frame generation and disk database creation. It covers the original eleven Beta formulas. It excludes reading external CSVs, later formulas and the live worker. A 90-day load missed 180 seconds by 9.8 seconds. All 18 fixed query examples met the latency goals in the final timing run. The example windows are the same on each database to allow direct comparison. Full-range Q17 was also run independently of the web cap. Timings vary with concurrent work.

Q06 regressed to 120.88 ms on the preceding 90-day trial. The final query materializes its two tag IDs before scanning raw readings. The arrival predicate prevents using later knowledge. The same join equality was moved to WHERE for DuckDB portability. The time index on raw data was unnecessary for these questions. The partial index on late arrivals cut the seven-day Q16 pilot from 8.64–16.52 ms to 1.44–5.59 ms. The remaining ranking index supports latest and rarest lookups. Extra plan files are static SQL, each with the same named parameters as its catalog counterpart.

## 90 days

189.80 seconds to load, 1283.22 MB. 4,509,787 stored readings including the bench.

| Query | Rows | Slowest of 3, ms | Target, ms | Result |
|---|---:|---:|---:|---|
| Q01 | 44 | 3.35 | 50 | Pass |
| Q02 | 672 | 5.41 | 50 | Pass |
| Q03 | 672 | 8.76 | 50 | Pass |
| Q04 | 1 | 2.09 | 300 | Pass |
| Q05 | 0 | 10.75 | 300 | Pass |
| Q06 | 672 | 8.87 | 50 | Pass |
| Q07 | 0 | 1.93 | 50 | Pass |
| Q08 | 0 | 10.42 | 300 | Pass |
| Q09 | 308 | 16.13 | 50 | Pass |
| Q10 | 0 | 4.59 | 50 | Pass |
| Q11 | 0 | 4.02 | 50 | Pass |
| Q12 | 1 | 1.79 | 50 | Pass |
| Q13 | 25 | 2.73 | 300 | Pass |
| Q14 | 0 | 2.09 | 300 | Pass |
| Q15 | 168 | 4.28 | 50 | Pass |
| Q16 | 0 | 1.58 | 50 | Pass |
| Q17 | 0 | 26.54 | 300 | Pass |
| Q18 | 9 | 0.55 | 300 | Pass |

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

### Q05 

```
SEARCH s USING INDEX ix_signal_rare (model_ver=? AND bar_type=? AND close_ts=?)
SCALAR SUBQUERY 1
SEARCH signal_state USING COVERING INDEX ix_signal_rare (model_ver=? AND bar_type=?)
SEARCH t USING INTEGER PRIMARY KEY (rowid=?)
SEARCH d USING INTEGER PRIMARY KEY (rowid=?)
USE TEMP B-TREE FOR LAST TERM OF ORDER BY
```

Full Q17 offline audit of 90 days found zero differences in 44.88 seconds.
## 7 days

24.01 seconds to load, 95.12 MB. 350,711 stored readings including the bench.

| Query | Rows | Slowest of 3, ms | Target, ms | Result |
|---|---:|---:|---:|---|
| Q01 | 44 | 9.22 | 50 | Pass |
| Q02 | 672 | 17.33 | 50 | Pass |
| Q03 | 672 | 16.87 | 50 | Pass |
| Q04 | 0 | 7.56 | 300 | Pass |
| Q05 | 0 | 18.73 | 300 | Pass |
| Q06 | 672 | 16.99 | 50 | Pass |
| Q07 | 0 | 7.59 | 50 | Pass |
| Q08 | 0 | 63.82 | 300 | Pass |
| Q09 | 308 | 17.76 | 50 | Pass |
| Q10 | 0 | 4.11 | 50 | Pass |
| Q11 | 0 | 3.30 | 50 | Pass |
| Q12 | 1 | 3.89 | 50 | Pass |
| Q13 | 25 | 2.73 | 300 | Pass |
| Q14 | 0 | 1.53 | 300 | Pass |
| Q15 | 168 | 6.30 | 50 | Pass |
| Q16 | 0 | 3.82 | 50 | Pass |
| Q17 | 0 | 22.69 | 300 | Pass |
| Q18 | 9 | 1.02 | 300 | Pass |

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

Full Q17 offline audit of 7 days found zero differences in 1.37 seconds.
