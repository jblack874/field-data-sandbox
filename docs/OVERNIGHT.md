# Overnight run

Plug the laptop in and leave the lid open. Stop any running Beta launcher with Ctrl+C, then run the following in VS Code from the repo folder.

```powershell
.\.venv\Scripts\python.exe overnight.py --hours 9
```

Keep the window open. The program holds a temporary Windows sleep request while running. It does not change your power plan. Every run has its own database and time-stamped folder. The normal duration uses wall time, a separate worker checkpoint, 90-minute worker restarts and 30-minute feed reconnects. The initial database build, pre-warm and final audit take extra time. It stops for less than 5 GB free or a memory reading above 3,000,000,000 bytes. The report gives the reason if the run stops early.

Open **overnight/REPORT.md** for the latest verdict. The time-stamped folder contains the matching report, live.db, minutes.csv and audit.json after a completed run. A minute line measures readings per simulated second. Lag compares completed simulation time with the requested clock. Any missing or extra scheduled records, changed bars, calculation mismatch, missing state, unexpected steady alarm or failed reconnect needs attention.

For a short check use `.\.venv\Scripts\python.exe overnight.py --minutes 10 --speed 60`. The measurement window covers ten simulated minutes in about ten real seconds. Setup and audit are outside that window. The short run also compresses the loss and freeze limits and the restart and reconnect intervals. It cannot establish nine-hour wall-time reliability. A larger worker-only check is available with `.\.venv\Scripts\python.exe -m live.check_worker`.

All notifications are recorded locally. Do not supply company or customer records.

## Check which Python process is measured

The worker runs in the main thread. The web server reports its PID from inside the serving thread. The two must match or the run stops. The first report and the terminal list both and the parent PID. Find the shared PID in Task Manager on the Details tab. A Windows virtual environment may also show a small launcher. The guard measures the interpreter itself and excludes its parent. It never stops unrelated Python sessions.

Windows uses the larger of the current working set and private committed bytes. They overlap, so the run never adds them. Linux reports resident memory. Minutes are samples. The report also records the highest reading from guard checks before and after each worker tick and around setup and the audit. This is a sampled stop, so a brief spike within one operation could be missed. An unreadable Windows counter stops the run.

For a local check of the installed interpreter, run this from the project root.

```powershell
.\.venv\Scripts\python.exe -m pytest -q -s tests/test_overnight.py
```

The test starts its own local worker and server on a free port. Only in that child, the test sets the limit to one byte after the first real transaction. Expect a passing test with the two matching PIDs and the text "Memory stop confirmed". It checks the stopped report, worker close, web and feed exits, and closed port. The test uses a temporary folder, leaves your previous report alone and never tries to allocate 3 GB. A separate boundary test uses simulated values at 3 GB and one byte above.
