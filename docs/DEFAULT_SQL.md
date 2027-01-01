# Use a Default card with SQLite

Run Beta once to load the synthetic readings. The 53 one-stream cards each include a Workbench example, a standalone Python function, an API call and a SQL query. Only the SQL examples need this extra step.

From the project folder, prepare tubing pressure for well 3.

```powershell
.\.venv\Scripts\python.exe -m db.defaults --well 3 --stream TP
```

To use another well or numeric tag, change both arguments. Use the short tag name, such as `CP`, `Q` or `BT_HARD_DROP`. Use `--db` to select an existing SQLite file other than `userdata/beta.db`.

The command calculates all 53 shipped examples through the checked formula language and saves them in `default_value`. It uses each formula’s starting settings. Repeating the command replaces only that well and tag. Run it again after reloading the readings. Missing results stay blank, except when the formula itself measures missing data or can use earlier readings in a window.

Open the same database and copy the SQL from the card. Bind `well` and `tag` to the two choices above. Bind `start` and `end` to UTC milliseconds at the **close** of each 15-minute bar, inclusive. The API labels a slot by its start, so its timestamp is 900,000 milliseconds earlier. Use 0 and 4,102,444,800,000 to cover the entire sample. The fourth column is the formula result. For a condition, 1 means true, 0 means false and NULL means unknown.
