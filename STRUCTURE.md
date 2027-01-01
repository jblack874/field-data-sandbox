# Folder structure

```
field-data-sandbox/
  app.py                 API and web server
  gen_data.py            90 days of synthetic data and a hidden answer key
  make_sample.py         7 days of clean sample data
  validate_data.py       data checks
  client_example.py      smallest working API pull
  workbench_client.py    saved calculations as pandas tables
  requirements.txt       run.bat       README.md
  config/                devices.json, tags.json (frozen)
  static/                index.html (trends), workbench.html/.js/.css, vendor/codemirror (the code editor, MIT)
  calc/                  calculation engine, 77 functions, 200 formulas, saved items, web routes
  docs/                  next iteration plan, workbench guide, the original directive, screenshots
  detectors/             baseline detector, settings, engine adapter, example engine, tests/
  connector/             data puller, quality and clock reports, Oracle loader, sql/, tests/
  scoring/               scores detector runs against answer_key/, type aliases, tests/
  tests/                 API, data, workbench and whole-chain tests
```

Made on your computer, never committed or backed up: `data/`, `market_data/`, `answer_key/`, `userdata/`, `store/`, `results/`, `wallet/`, `.env`, `.venv/`.

Keep `answer_key/` away from your engine until you score a run.
