"""Run with:  python -m pytest tests     (no Revit needed; it is faked)"""
import os
import re
import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import core  # noqa: E402

ALL_TASKS = [task[0] for task in core.TASKS]


@pytest.fixture
def make_job(tmp_path, monkeypatch):
    monkeypatch.setenv("REVIT_JOBS_DATA", str(tmp_path / "data"))
    monkeypatch.delenv("FAKE_MODE", raising=False)
    monkeypatch.setattr(core, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(core, "CLOSE_SECONDS", 0.5)
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    dll = tmp_path / "RevitJobs.Addin.dll"
    dll.touch()
    monkeypatch.setattr(core, "addin_dll", lambda year: dll)
    script = ROOT / "tests" / "fake_revit.py"
    if os.name == "nt":
        fake = tmp_path / "Revit.bat"
        fake.write_text('@"%s" "%s" %%*\n' % (sys.executable, script))
    else:
        fake = tmp_path / "Revit"
        fake.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (
            sys.executable, script))
        fake.chmod(0o755)
    core.set_revit_path("2024", str(fake))

    def make(*names, **changes):
        for name in names:
            (tmp_path / name).write_bytes(b"x" * 2048)
        job = dict(core.new_job(), name="Nightly", revit="2024",
                   models=[core.file_model(str(tmp_path / n)) for n in names],
                   tasks=ALL_TASKS, output=str(tmp_path / "out"), **changes)
        return core.save_job(job)["id"]
    return make


def manifest(tmp_path):
    return tmp_path / "appdata/Autodesk/Revit/Addins/2024/RevitJobs.addin"


def test_success_and_addin_is_unregistered(make_job, tmp_path):
    run = core.run_job(make_job("good.rvt"))
    assert run["status"] == "success", core.describe_run(run)
    assert "OK  Export sheets to PDF: done" in core.describe_run(run)
    assert core.list_runs()[0]["status"] == "success"
    assert not manifest(tmp_path).exists()      # fake Revit saw it was there


def test_one_bad_model_does_not_hide_the_others(make_job):
    run = core.run_job(make_job("bad.rvt", "partial.rvt", "good.rvt"))
    assert run["status"] == "problems"
    assert run["message"] == "2 of 3 model(s) had problems."
    text = core.describe_run(run)
    assert "FAILED  Cannot open." in text
    assert "PROBLEMS  Export schedules to CSV: done\n      - Bad row" in text


def test_acc_model_is_picked_saved_and_run(make_job, tmp_path):
    picker = core.AccPicker("2024")
    picker.process.wait(20)
    models = picker.models()
    picker.close()
    assert not manifest(tmp_path).exists() and not picker.file.exists()
    assert models == [{"name": "Autodesk Docs://Tower/MEP.rvt", "path": "",
                       "region": "US", "project": "p-1", "model": "m-1",
                       "year": "2024"}]
    job = dict(core.load_job(make_job("good.rvt")), models=models)
    run = core.run_job(core.save_job(job)["id"])
    assert run["status"] == "success"
    assert "Autodesk Docs://Tower/MEP.rvt" in core.describe_run(run)
    with pytest.raises(core.JobError, match="was added with Revit 2024"):
        core.check_job(dict(job, revit="2025"))


def test_jobs_from_the_first_version_still_load(make_job):
    job = core.load_job(make_job("good.rvt"))
    path = job["models"][0]["path"]
    core.write_json(core.data_dir() / "jobs" / (job["id"] + ".json"),
                    dict(job, models=[path]))
    assert core.load_job(job["id"]) == job


def test_nothing_worked_is_a_failure(make_job):
    assert core.run_job(make_job("bad.rvt"))["status"] == "failed"


def test_revit_that_does_not_close_is_closed(make_job, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "stay")
    start = time.monotonic()
    assert core.run_job(make_job("good.rvt"))["status"] == "success"
    assert time.monotonic() - start < 20


def test_csharp_implements_every_task():
    source = (ROOT / "addin" / "Tasks.cs").read_text("utf-8")
    assert re.findall(r'case "(\w+)"', source) == ALL_TASKS


@pytest.mark.skipif(os.name != "nt", reason="needs Windows")
def test_real_windows_schedule(make_job):
    job_id = make_job("good.rvt", schedule={
        "mode": "weekly", "time": "06:30", "days": ["Monday", "Friday"]})
    name = core.schedule_name(job_id)
    try:
        assert core.schtasks("/query", "/tn", name).returncode == 0
    finally:
        core.delete_job(job_id)
    assert core.schtasks("/query", "/tn", name).returncode != 0


@pytest.mark.parametrize("mode, message", [
    ("silent", "without starting the job"),
    ("crash", "while: opening good.rvt")])
def test_revit_that_stops_early(make_job, monkeypatch, mode, message):
    monkeypatch.setenv("FAKE_MODE", mode)
    run = core.run_job(make_job("good.rvt"))
    assert run["status"] == "failed" and message in run["message"]


def test_time_limit(make_job, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    job_id = make_job("good.rvt")
    job = dict(core.load_job(job_id), timeout_minutes=1)
    core.save_job(job)
    clock = time.monotonic
    monkeypatch.setattr(core.time, "monotonic", lambda: clock() * 100)
    run = core.run_job(job_id)
    assert run["status"] == "failed" and "1 minute limit" in run["message"]


def test_jobs_queue_and_can_be_stopped(make_job, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    job_id = make_job("good.rvt")
    threads = [threading.Thread(target=core.run_job, args=(job_id,))
               for _ in range(2)]
    for thread in threads:
        thread.start()
    deadline = time.time() + 10
    while sorted(r["status"] for r in core.list_runs()) != [
            "running", "waiting"]:
        assert time.time() < deadline
        time.sleep(0.05)
    for run in core.list_runs():
        core.request_stop(run["id"])
    for thread in threads:
        thread.join(10)
    assert [r["status"] for r in core.list_runs()] == ["stopped"] * 2


def test_dead_run_is_shown_as_interrupted(make_job):
    run = core.run_job(make_job("good.rvt"))
    folder = core.run_folder(run["id"])
    core.write_json(folder / "run.json", dict(run, status="running"))
    os.utime(folder / "heartbeat", (1, 1))
    assert core.list_runs()[0]["status"] == "interrupted"


def test_missing_revit_and_deleted_job_are_recorded(make_job, monkeypatch):
    job_id = make_job("good.rvt")
    monkeypatch.setattr(core, "find_revit", lambda year: None)
    assert "Revit 2024 was not found" in core.run_job(job_id)["message"]
    core.delete_job(job_id)
    assert "no saved job" in core.run_job(job_id)["message"]


def test_invalid_job_lists_every_problem():
    job = dict(core.new_job(), name=" ",
               schedule={"mode": "weekly", "time": "25:00", "days": []})
    with pytest.raises(core.JobError) as error:
        core.check_job(job)
    assert len(str(error.value).splitlines()) == 5


def test_schedule_is_registered_and_removed(make_job, monkeypatch):
    calls, xml = [], []

    def schtasks(*arguments):
        calls.append(arguments)
        if "/xml" in arguments:
            xml.append(Path(arguments[4]).read_text("utf-16"))
        return type("Done", (), {"returncode": 0})
    monkeypatch.setattr(core, "schtasks", schtasks)
    monkeypatch.setattr(core.shutil, "which", lambda name: name)
    monkeypatch.setenv("USERNAME", "ann & co")
    job_id = make_job("good.rvt", schedule={
        "mode": "weekly", "time": "06:30", "days": ["Monday", "Friday"]})
    root = ET.fromstring(xml[0].split("\n", 1)[1])
    text = {e.tag.split("}")[1]: e.text for e in root.iter()}
    assert text["StartBoundary"].endswith("T06:30:00")
    assert "Monday" in text and "Friday" in text and "Sunday" not in text
    assert text["Arguments"].endswith("--run-job " + job_id)
    core.delete_job(job_id)
    assert calls[-1] == ("/delete", "/tn", "RevitJobs\\" + job_id, "/f")
    assert core.list_jobs() == []
