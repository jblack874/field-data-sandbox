"""Smallest working pull. Point BASE, USER, PASS and COMPANY elsewhere to change source."""
import json, os
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = os.getenv("BASE_URL", "http://127.0.0.1:8000")
USER, PASS = os.getenv("API_USER", "demo"), os.getenv("API_PASS", "demo")
COMPANY = os.getenv("API_COMPANY", "000")


def call(method, path, params, body=None, token=None):
    head = {"Content-Type": "application/json"}
    if token:
        head["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body else (b"" if method == "POST" else None)
    with urlopen(Request(f"{BASE}{path}?{urlencode(params)}", data, head, method=method)) as r:
        return json.load(r)


tok = call("POST", "/zdapi/auth/login",
           {"username": USER, "password": PASS, "companyId": COMPANY})["token"]
devs = call("GET", "/zdapi/search/device", {"companyId": COMPANY}, token=tok)["devices"]
res = call("POST", "/zdapi/log/logQuery", {"companyId": COMPANY, "exportType": "JSON"}, {
    "deviceSelection": {"deviceIds": [int(devs[0]["id"])]},
    "window": {"latestValues": True},
    "fields": [{"path": "sv/F1", "title": "Diff. Pressure"},
               {"path": "sv/F2", "title": "Static Pressure"}]}, tok)
print(len(devs), "devices")
print(json.dumps(res, indent=2))
