import sqlite3
import sys

import pytest

import app
import start_beta as beta


def test_busy_port():
    with beta.reserve(0) as first:
        port=first.getsockname()[1]
        with pytest.raises(RuntimeError, match="busy"):
            beta.reserve(port)


def test_existing_data_untouched(tmp_path, monkeypatch):
    monkeypatch.setattr(beta,"ROOT",tmp_path)
    data=tmp_path/"data"
    data.mkdir()
    example=data/"sample.csv"
    example.write_text("keep")
    beta.ensure_sample()
    assert example.read_text()=="keep"
    example.rename(data/"notes.txt")
    with pytest.raises(RuntimeError,match="Nothing was changed"):
        beta.ensure_sample()
    assert (data/"notes.txt").read_text()=="keep"


def test_empty_only(tmp_path, monkeypatch):
    monkeypatch.setattr(beta,"ROOT",tmp_path)
    calls=[]
    monkeypatch.setattr(beta.subprocess,"run",lambda cmd,**kwargs:calls.append(cmd))
    beta.ensure_sample()
    assert calls==[[sys.executable,str(tmp_path/"make_sample.py")]]


def test_check_missing_package(tmp_path,monkeypatch):
    monkeypatch.setattr(beta,"ROOT",tmp_path)
    (tmp_path/"requirements.txt").write_text("demo_missing_module_for_tests")
    with pytest.raises(RuntimeError,match="demo_missing_module_for_tests"):
        beta.check()


def test_old_database_preserved(tmp_path,monkeypatch):
    monkeypatch.setattr(beta,"ensure_sample",lambda:None)
    monkeypatch.setattr(app,"USERDATA",tmp_path)
    path=tmp_path/"beta.db"
    db=sqlite3.connect(path)
    db.execute("CREATE TABLE older (name TEXT)")
    db.close()
    before=path.read_bytes()
    with pytest.raises(RuntimeError,match="Old or unreadable"):
        beta.prepare()
    assert before==path.read_bytes()
