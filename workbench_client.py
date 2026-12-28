"""Read saved workbench calculations into pandas.

    from workbench_client import Workbench
    wb = Workbench()
    print(wb.saved())
    df = wb.history("Pressure watch", well=3)      # one column per output
    changes = wb.states("Pressure watch", well=3)  # one row per state interval
    alarms = wb.alarms("Pressure watch", well=3)
"""
import os

import pandas as pd
import requests


class Workbench:
    def __init__(self, base=None, user=None, password=None, company=None):
        self.base = (base or os.getenv("BASE_URL", "http://127.0.0.1:8000")).rstrip("/")
        self.session = requests.Session()
        self.session.params = {"companyId": company or os.getenv("API_COMPANY", "000")}
        reply = self._ask("POST", "/zdapi/auth/login", username=user or os.getenv("API_USER", "demo"), password=password or os.getenv("API_PASS", "demo"))
        self.session.headers["Authorization"] = "Bearer " + reply["token"]

    def _ask(self, method, path, **params):
        reply = self.session.request(method, self.base + path, params={k: v for k, v in params.items() if v is not None}, timeout=60)
        reply.raise_for_status()
        return reply.json()

    def _id(self, name):
        for c in self._ask("GET", "/sandbox/calculations")["calculations"]:
            if c["name"] == name:
                return c["id"]
        raise KeyError(f"No saved calculation called {name!r}")

    def _get(self, name, what, **params):
        return self._ask("GET", f"/sandbox/calculations/{self._id(name)}/{what}", **params)

    def saved(self):
        return pd.DataFrame(self._ask("GET", "/sandbox/calculations")["calculations"], columns=["name", "revision", "updated", "valid", "uses", "usedBy"])

    def history(self, name, well=1, revision=None):
        got = self._get(name, "history", well=well, revision=revision)
        times = pd.to_datetime(got["start"], unit="ms") + pd.to_timedelta(range(got["count"]), unit="s") * (got["step"] // 1000)
        return pd.DataFrame({k: v["values"] for k, v in got["outputs"].items()}, index=pd.DatetimeIndex(times, name="dateTime"))

    def states(self, name, well=1, revision=None):
        got = self._get(name, "events", well=well, revision=revision)["states"]
        return self._times(pd.DataFrame([{"name": k, **i} for k, spans in got.items() for i in spans], columns=["name", "state", "start", "end", "why"]))

    def alarms(self, name, well=1, revision=None):
        got = self._get(name, "events", well=well, revision=revision)["alarms"]
        return self._times(pd.DataFrame(got, columns=["id", "name", "start", "end", "hours", "why", "acknowledged"]))

    @staticmethod
    def _times(frame):
        return frame.assign(start=pd.to_datetime(frame["start"], unit="ms"), end=pd.to_datetime(frame["end"], unit="ms"))


if __name__ == "__main__":
    wb = Workbench()
    print(wb.saved().to_string(index=False) if len(wb.saved()) else "Nothing saved yet. Save a calculation in the workbench first.")
    for saved_name in wb.saved()["name"][:1]:
        print(wb.history(saved_name).tail())
        print(wb.states(saved_name).tail())
