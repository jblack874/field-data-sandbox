# Folder structure

```
field-data-sandbox/
  app.py                 API and web server
  gen_data.py            90 days of synthetic data and a hidden answer key
  make_sample.py         7 days of clean sample data
  validate_data.py       data checks
  client_example.py      smallest working API pull
  requirements.txt       run.bat       README.md
  config/                devices.json, tags.json (frozen)
  static/                index.html, the whole dashboard in one file
  detectors/             baseline detector, settings, engine adapter, example engine, tests/
  connector/             data puller, quality and clock reports, Oracle loader, sql/, tests/
  scoring/               scores detector runs against answer_key/, type aliases, tests/
  tests/                 API, data and whole-chain tests
```

Made on your computer, never committed or backed up: `data/`, `answer_key/`, `store/`, `results/`, `wallet/`, `.env`, `.venv/`.

Keep `answer_key/` away from your engine until you score a run.
