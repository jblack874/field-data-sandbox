# Run the synthetic Beta

## Start in three steps

1. Extract the final ZIP over a **copy** of the kit's repo. In VS Code open the folder containing app.py and start_beta.py. Keep the project virtual environment you already use. Save any existing database before replacing an older Beta build.
2. From that folder run `.\.venv\Scripts\python.exe start_beta.py`. Leave the window open while it prepares SQLite. The launcher makes a seven-day sample only in an empty data folder. No PowerShell activation is needed.
3. Open [Workbench](http://127.0.0.1:8001/workbench). Sign in with the local demo username and password, both **demo**, and company **000**, unless you changed them. Only use synthetic data.

## Five checks

- **Well 3** — Select TP. A pressure trace should appear with blank spaces for missing readings.
- **Formula library** — Open Resistance Band. On the matching Beta page you will see a drop and a recovery in its example picture.
- **Beta test bench** — Select BT_V_SNAP. The hard fall reverses after twelve steps. On the seven-day sample, rarity still needs more history.
- **Preview** — Run `output("Speed", kalman_speed(BT_V_SNAP))`. Check that speed turns upward through the recovery.
- **Signal state** — Preview `output("Quality", signal_status(BT_SHUT_IN, BT_STATUS == "SHUT IN"))`. Expect EXPECTED_DOWN through the planned stop.

The kit's older page may lack Beta controls. The backend ZIP leaves page work to Claude. Use the editor for the two examples or follow API.md. The signed feed supports worker mode and historical replay. No commands go to equipment.

## Finish or troubleshoot

In another terminal run `.\.venv\Scripts\python.exe smoke_test.py`. It exercises the server and watches the feed for at least 30 seconds. Stop the app with Ctrl+C before starting an overnight run. If a check fails, send the first FAIL line, the current port, the Python version and the last ten sanitized server lines. Remove credentials, tokens and private paths. Do not send a database or field data.
