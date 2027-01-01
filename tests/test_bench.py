import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

import app
from calc.beta import status_words
from calc.testbench import build, TAGS
from db.load import load, connect


def test_synthetic_times_and_shapes():
    f, meta = build(1780272000000, 672)
    assert len(f.columns)==17 and f.index.freq.nanos==900_000_000_000
    assert all(t["events"] for t in meta["tags"])
    build.cache_clear()
    pd.testing.assert_frame_equal(f,build(1780272000000,672)[0])
    assert f.BT_LOST.isna().sum()==48
    assert (f.BT_STATUS=="SHUT IN").sum()==48
    assert np.count_nonzero(f.BT_HARD_DROP.diff()==-2)==12
    assert set(f.BT_STATUS)=={"SHUT IN","RUNNING"}


def test_precedence_pause_and_return():
    values=[1]+[float("nan")]*4+[2]*13
    down=[0]*4+[1]+[0]*13
    assert status_words(values,down).tolist()==["LIVE","BRIEF_GAP","BRIEF_GAP","NO_SIGNAL","EXPECTED_DOWN"]+["LIVE"]*12+["FROZEN"]


def test_paths(tmp_path,monkeypatch):
    monkeypatch.setattr(app,"USERDATA",tmp_path)
    monkeypatch.setattr(app,"DATA",tmp_path)
    app.load.cache_clear()
    for i in (1,3,25):
        pd.DataFrame({"dateTime":pd.date_range("2026-02-01",periods=672,freq="15min"), "F7":200.0}).to_csv(tmp_path/f"{20000+i}.csv",index=False)
    client=TestClient(app.app)
    client.params={"companyId":"000"}
    url="/sandbox/"
    assert client.get(url+"testbench").status_code==401
    token=client.post("/zdapi/auth/login",params={"username":app.USER,"password":app.PASS}).json()["token"]
    client.headers["Authorization"]="Bearer "+token
    info=client.get(url+"testbench").json()
    assert info["device"]["id"]==90001 and info["count"]==672
    assert all(w["devices"]["TST"]==90001 for w in client.get(url+"workbench").json()["wells"])
    for well in (3,25):
        series=client.get(url+"series",params={"well":well,"tags":",".join(TAGS)}).json()
        assert len(series["series"])==17 and series["series"]["BT_LOST"]["values"].count(None)==48
        assert client.post(url+"formulas/B04/apply",json={"stream":"BT_HARD_DROP","well":well}).json()["ok"]
        result=client.post(url+"calculations/preview",json={"source":'output("word", signal_status(BT_SHUT_IN, BT_STATUS=="SHUT IN"))',"well":well}).json()
        assert result["outputs"][0]["values"].count("EXPECTED_DOWN")==48
    db=connect(tmp_path/"beta.db")
    counts=load(db,app.field,set(TAGS))
    assert counts["tag"]==17 and counts["event_bar"]==672*16
    assert {r[0] for r in db.execute("SELECT DISTINCT signal_status FROM signal_state")}=={"LIVE","FROZEN","NO_SIGNAL","BRIEF_GAP","EXPECTED_DOWN"}
    db.close()
    app.load.cache_clear()


def test_a_stopped_machine_is_not_a_frozen_sensor():
    values,never=[0.]*30,[0]*30
    assert "FROZEN" in status_words(values,never)
    assert set(status_words(values,never,running=[0]*30))=={"LIVE"}
    # The frozen clock starts when the machine starts, not while it was off.
    words=status_words(values,never,running=[0]*15+[1]*15).tolist()
    assert words.index("FROZEN")==15+11


def test_the_database_uses_the_same_rule(tmp_path):
    import numpy as np, pandas as pd
    from types import SimpleNamespace
    from db.load import connect,load
    at=pd.date_range("2026-06-01",periods=200,freq="15min")
    off=np.arange(200)>=100
    frame=pd.DataFrame({"F4":np.where(off,0.,1000+np.arange(200)%7),"S1":np.where(off,"DOWN","RUNNING")},index=at)
    device={"id":30001,"typeCode":"CMP","name":"C"}
    specs={("CMP","F4"):dict(id="F4",title="Engine Speed",unit="RPM",dataType="NUMBER"),("CMP","S1"):dict(id="S1",title="Unit Status",unit="",dataType="STRING")}
    field=SimpleNamespace(devices={30001:device},specs=specs,frame_for=lambda d:frame)
    db=connect(tmp_path/"t.db")
    load(db,field)
    words={w for (w,) in db.execute("SELECT DISTINCT signal_status FROM signal_state")}
    db.close()
    assert words=={"LIVE"}
