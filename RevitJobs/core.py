"""Revit Jobs - everything except the window.

Stores jobs, starts Revit, records each run and registers schedules with
Windows Task Scheduler. No Revit API is used here: that only works inside
Revit, in the add-in (addin/).
"""
import contextlib
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

REVIT_YEARS = ["2023", "2024", "2025", "2026", "2027"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday",
        "Sunday"]
JOB_ENV = "REVIT_JOBS_FILE"         # tells the add-in which job to do
PICK_ENV = "REVIT_JOBS_PICK"        # tells it to note opened ACC models
ADDIN_ID = "6f0f0c52-6c0e-4b0e-9d55-0c8f3a7f5b21"
# (id, name, description); each id is implemented in addin/Tasks.cs
TASKS = [
    ("export_schedules", "Export schedules to CSV",
     "Every schedule in the model, one CSV file each."),
    ("export_sheets_pdf", "Export sheets to PDF",
     "Every sheet, one PDF each, named by number and name."),
    ("health_report", "Model health report",
     "Warnings, file size, unused views, CAD imports and more."),
]
POLL_SECONDS = 1.0
CLOSE_SECONDS = 60                  # for Revit to close itself when done
STALE_SECONDS = 60                  # no heartbeat for this long = interrupted
ACTIVE = ("waiting", "running")
STATUS_TEXT = {
    "waiting": "Waiting for another job",
    "running": "Running",
    "success": "Success",
    "problems": "Finished with problems",
    "failed": "Failed",
    "stopped": "Stopped",
    "interrupted": "Interrupted",
}


class JobError(Exception):
    """A problem the user can fix; the message is shown as it is."""


# --- folders -----------------------------------------------------------------

def app_dir():
    """Folder holding this app and its addin folder."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def data_dir():
    base = os.environ.get("REVIT_JOBS_DATA")
    if base:
        return Path(base)
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home() / ".local/share") / "RevitJobs"


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex[:6])
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:     # Windows: someone is reading the file
            if attempt == 19:
                raise
            time.sleep(0.05)


# --- Revit and its add-in ----------------------------------------------------

def load_settings():
    return read_json(data_dir() / "settings.json", {}) or {}


def set_revit_path(year, path):
    settings = load_settings()
    settings.setdefault("revit", {})[year] = path
    write_json(data_dir() / "settings.json", settings)


def find_revit(year):
    """Path of Revit.exe for that version, or None."""
    chosen = load_settings().get("revit", {}).get(year)
    if chosen and Path(chosen).is_file():
        return chosen
    usual = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / \
        "Autodesk" / ("Revit " + year) / "Revit.exe"
    return str(usual) if usual.is_file() else None


def addin_dll(year):
    """The add-in build for that version (built by build.bat)."""
    build = "net48" if int(year) < 2025 else "net8"
    return app_dir() / "addin" / build / "RevitJobs.Addin.dll"


@contextlib.contextmanager
def addin_registered(year):
    """Make Revit load the add-in, only for as long as the job runs."""
    dll = addin_dll(year)
    if not dll.is_file():
        raise JobError("The Revit add-in is missing: %s" % dll)
    root = ET.Element("RevitAddIns")
    addin = ET.SubElement(root, "AddIn", Type="Application")
    for tag, text in (("Name", "Revit Jobs"), ("Assembly", str(dll)),
                      ("AddInId", ADDIN_ID), ("FullClassName", "RevitJobs.App"),
                      ("VendorId", "RVTJ"),
                      ("VendorDescription", "Revit Jobs")):
        ET.SubElement(addin, tag).text = text
    appdata = Path(os.environ.get("APPDATA") or data_dir())
    manifest = appdata / "Autodesk/Revit/Addins" / year / "RevitJobs.addin"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_bytes(ET.tostring(root, encoding="utf-8",
                                     xml_declaration=True))
    try:
        yield
    finally:
        # If this fails the file is harmless: without a job the add-in idles.
        with contextlib.suppress(OSError):
            manifest.unlink()


# --- jobs --------------------------------------------------------------------

def new_job():
    years = [year for year in REVIT_YEARS if find_revit(year)]
    return {"id": "", "name": "New job", "models": [],
            "revit": years[-1] if years else "2024", "tasks": [],
            "output": str(Path.home() / "Documents" / "Revit Jobs"),
            "timeout_minutes": 120,
            "schedule": {"mode": "off", "time": "20:00", "days": []}}


def file_model(path):
    return {"name": re.split(r"[\\/]", path)[-1], "path": path}


def model_label(model):
    return model["path"] or model["name"]


def read_job(path):
    job = read_json(path)
    if job:                 # the first version stored files as plain text
        job["models"] = [file_model(m) if isinstance(m, str) else m
                         for m in job["models"]]
    return job


def list_jobs():
    jobs = [read_job(p) for p in (data_dir() / "jobs").glob("*.json")]
    return sorted((j for j in jobs if j), key=lambda j: j["name"].lower())


def load_job(job_id):
    job = read_job(data_dir() / "jobs" / (job_id + ".json"))
    if not job:
        raise JobError('There is no saved job "%s".' % job_id)
    return job


def check_job(job):
    """Raise JobError listing everything that must be fixed before saving."""
    problems = []
    if not job["name"].strip():
        problems.append("Give the job a name.")
    if not job["models"]:
        problems.append("Add at least one Revit model.")
    # Revit only opens cloud models saved in its own version.
    problems += ["%s was added with Revit %s, but the job uses Revit %s."
                 % (model["name"], model["year"], job["revit"])
                 for model in job["models"]
                 if not model["path"] and model["year"] != job["revit"]]
    if not job["tasks"]:
        problems.append("Tick at least one task.")
    if not re.fullmatch(r"20\d\d", job["revit"]):
        problems.append("Choose the Revit version.")
    if not job["output"].strip():
        problems.append("Choose an output folder.")
    if not isinstance(job["timeout_minutes"], int) or \
            job["timeout_minutes"] < 1:
        problems.append("The time limit must be a whole number of minutes.")
    schedule = job["schedule"]
    if schedule["mode"] != "off":
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", schedule["time"]):
            problems.append("Enter the time as HH:MM, for example 20:00.")
        if schedule["mode"] == "weekly" and not schedule["days"]:
            problems.append("Tick at least one day of the week.")
    if problems:
        raise JobError("\n".join(problems))


def save_job(job):
    """Save the job and bring its Windows schedule in line with it."""
    check_job(job)
    if not job["id"]:
        slug = re.sub(r"[^A-Za-z0-9]+", "-", job["name"]).strip("-")[:40]
        job["id"] = "%s-%s" % (slug or "job", uuid.uuid4().hex[:6])
    write_json(data_dir() / "jobs" / (job["id"] + ".json"), job)
    try:
        apply_schedule(job)
    except JobError as error:
        raise JobError("The job is saved, but its schedule was not updated "
                       "in Windows.\n\n%s" % error)
    return job


def delete_job(job_id):
    # Schedule first: a schedule left behind would keep starting a lost job.
    remove_schedule(job_id)
    (data_dir() / "jobs" / (job_id + ".json")).unlink(missing_ok=True)


# --- Windows Task Scheduler --------------------------------------------------

def hidden():
    """Keep console windows from flashing up on Windows."""
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


def run_job_command(job_id):
    """Program and arguments that run a saved job without the window."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--run-job", job_id]
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    return [str(windowless if windowless.is_file() else python),
            str(app_dir() / "revit_jobs.py"), "--run-job", job_id]


def schedule_name(job_id):
    return "RevitJobs\\" + job_id


def schedule_xml(job, today=None):
    """Task Scheduler definition. XML is used rather than schtasks switches
    because those cannot turn off "do not start on battery power"."""
    today = today or dt.date.today()
    command = run_job_command(job["id"])
    root = ET.Element("Task", version="1.2", xmlns="http://schemas.microsoft."
                                                   "com/windows/2004/02/mit/task")

    def add(parent, tag, text=None, **attributes):
        element = ET.SubElement(parent, tag, attributes)
        element.text = text
        return element

    add(add(root, "RegistrationInfo"), "Description",
        "Revit Jobs: " + job["name"])
    trigger = add(add(root, "Triggers"), "CalendarTrigger")
    add(trigger, "StartBoundary",
        "%sT%s:00" % (today.isoformat(), job["schedule"]["time"]))
    add(trigger, "Enabled", "true")
    if job["schedule"]["mode"] == "weekly":
        week = add(trigger, "ScheduleByWeek")
        add(week, "WeeksInterval", "1")
        days = add(week, "DaysOfWeek")
        for day in DAYS:
            if day in job["schedule"]["days"]:
                add(days, day)
    else:
        add(add(trigger, "ScheduleByDay"), "DaysInterval", "1")
    principal = add(add(root, "Principals"), "Principal", id="Author")
    user = os.environ.get("USERNAME")
    if user:
        domain = os.environ.get("USERDOMAIN")
        add(principal, "UserId", domain + "\\" + user if domain else user)
    # Revit needs a desktop, so only run while the user is logged on.
    add(principal, "LogonType", "InteractiveToken")
    add(principal, "RunLevel", "LeastPrivilege")
    settings = add(root, "Settings")
    add(settings, "MultipleInstancesPolicy", "IgnoreNew")
    add(settings, "DisallowStartIfOnBatteries", "false")
    add(settings, "StopIfGoingOnBatteries", "false")
    add(settings, "ExecutionTimeLimit", "PT0S")     # the job has its own limit
    action = add(add(root, "Actions", Context="Author"), "Exec")
    add(action, "Command", command[0])
    add(action, "Arguments", subprocess.list2cmdline(command[1:]))
    return ET.tostring(root, encoding="unicode")


def schtasks(*arguments):
    try:
        return subprocess.run(["schtasks", *arguments], capture_output=True,
                              text=True, errors="replace", **hidden())
    except FileNotFoundError:
        raise JobError("Windows Task Scheduler is not available here.")


def apply_schedule(job):
    if job["schedule"]["mode"] == "off":
        remove_schedule(job["id"])
        return
    path = data_dir() / (job["id"] + ".schedule.xml")
    path.write_text('<?xml version="1.0" encoding="UTF-16"?>\n'
                    + schedule_xml(job), encoding="utf-16")
    try:
        done = schtasks("/create", "/tn", schedule_name(job["id"]),
                        "/xml", str(path), "/f")
    finally:
        path.unlink(missing_ok=True)
    if done.returncode:
        raise JobError((done.stderr or done.stdout).strip())


def remove_schedule(job_id):
    if os.name != "nt" and not shutil.which("schtasks"):
        return                              # nothing can be scheduled there
    if schtasks("/query", "/tn", schedule_name(job_id)).returncode:
        return                              # it was never scheduled
    done = schtasks("/delete", "/tn", schedule_name(job_id), "/f")
    if done.returncode:
        raise JobError((done.stderr or done.stdout).strip())


# --- running -----------------------------------------------------------------

@contextlib.contextmanager
def revit_lock(keep_waiting):
    """Hold the one-job-at-a-time lock. Yields False if keep_waiting() ended
    the wait. The system frees the lock even if this process is killed."""
    data_dir().mkdir(parents=True, exist_ok=True)
    with open(data_dir() / "running.lock", "a+b") as handle:
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if not keep_waiting():
                    yield False
                    return
                time.sleep(POLL_SECONDS)
        yield True


def stop_process(process):
    """Stop the Revit this job started - never any other Revit."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, **hidden())
    else:
        process.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(30)


def judge(result):
    """Turn the add-in's result file into (status, message)."""
    if not result:
        return "failed", ("Revit closed without starting the job. Start "
                          "this Revit version yourself once, answer any "
                          "questions it asks, then try again.")
    if result.get("error"):
        return "failed", result["error"]
    if not result.get("finished"):
        return "failed", "Revit stopped early, while: %s" % (
            result.get("current") or "starting")
    steps = [s for m in result["models"] for s in m["steps"]]
    bad = [s for s in steps if s["status"] != "ok"]
    models_bad = [m for m in result["models"] if m["error"]]
    if not bad and not models_bad:
        return "success", "%d model(s) done." % len(result["models"])
    if not any(s["status"] != "failed" for s in steps):
        return "failed", "No task could be completed."
    affected = sum(1 for m in result["models"] if m["error"]
                   or any(s["status"] != "ok" for s in m["steps"]))
    return "problems", "%d of %d model(s) had problems." % (
        affected, len(result["models"]))


def run_job(job_id):
    """Run a saved job from start to end. Returns the run record."""
    started = dt.datetime.now()
    run_id = "%s-%s" % (started.strftime("%Y%m%d-%H%M%S"), uuid.uuid4().hex[:4])
    folder = data_dir() / "runs" / run_id
    record = {"id": run_id, "job_id": job_id, "job_name": job_id,
              "started": started.isoformat(timespec="seconds"), "ended": None,
              "status": "waiting", "message": "", "output": ""}

    def save(**changes):
        record.update(changes)
        write_json(folder / "run.json", record)

    def alive():
        """Heartbeat; False once the user has pressed Stop."""
        (folder / "heartbeat").touch()
        return not (folder / "stop").exists()

    save()
    alive()
    try:
        job = load_job(job_id)
        save(job_name=job["name"], output=job["output"])
        with revit_lock(alive) as ready:
            if ready:
                save(status="running")
                status, message = run_in_revit(job, folder, alive)
            else:
                status, message = "stopped", "Stopped while waiting."
    except JobError as error:
        status, message = "failed", str(error)
    except Exception as error:      # a scheduled run has no window to show it
        status, message = "failed", "%s: %s" % (type(error).__name__, error)
    save(status=status, message=message,
         ended=dt.datetime.now().isoformat(timespec="seconds"))
    return record


def run_in_revit(job, folder, alive):
    check_job(job)
    revit = find_revit(job["revit"])
    if not revit:
        raise JobError("Revit %s was not found. Choose its Revit.exe in the "
                       "Jobs tab." % job["revit"])
    result_file = folder / "result.json"
    write_json(folder / "job.json", dict(
        job, result_file=str(result_file),
        stamp=dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")))
    environment = dict(os.environ, **{JOB_ENV: str(folder / "job.json")})
    with addin_registered(job["revit"]):
        process = subprocess.Popen([revit, "/nosplash"], env=environment,
                                   cwd=str(Path(revit).parent))
        deadline = time.monotonic() + job["timeout_minutes"] * 60
        finished = False
        try:
            while process.poll() is None:
                time.sleep(POLL_SECONDS)
                result = read_json(result_file) or {}
                if result.get("finished"):
                    if not finished:
                        finished = True
                        deadline = time.monotonic() + CLOSE_SECONDS
                    alive()
                elif not alive():
                    return "stopped", "Stopped by you."
                if time.monotonic() > deadline:
                    if finished:
                        break           # all done; Revit just did not close
                    return "failed", (
                        "Stopped after the %d minute limit, while: %s. A "
                        "pop-up in Revit may have been waiting for an answer."
                        % (job["timeout_minutes"],
                           result.get("current") or "starting Revit"))
        finally:
            stop_process(process)
    return judge(read_json(result_file))


class AccPicker:
    """Starts Revit for the user to open ACC models in, and collects them."""

    def __init__(self, year):
        revit = find_revit(year)
        if not revit:
            raise JobError("Revit %s was not found on this PC." % year)
        self.year = year
        self.file = data_dir() / ("picked-%s.json" % uuid.uuid4().hex[:6])
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.registration = addin_registered(year)
        self.registration.__enter__()
        try:
            self.process = subprocess.Popen(
                [revit], cwd=str(Path(revit).parent),
                env=dict(os.environ, **{PICK_ENV: str(self.file)}))
        except OSError:
            self.close()
            raise

    def models(self):
        return [dict(model, path="", year=self.year)
                for model in read_json(self.file, [])]

    def running(self):
        return self.process.poll() is None

    def close(self):
        """Stop collecting. Revit stays open: the user may be working in it."""
        self.registration.__exit__(None, None, None)
        with contextlib.suppress(OSError):
            self.file.unlink()


def start_job(job_id):
    """Run a job in its own process, so closing the window cannot break it."""
    return subprocess.Popen(run_job_command(job_id), **hidden())


# --- history -----------------------------------------------------------------

def list_runs(limit=200):
    folders = sorted((data_dir() / "runs").glob("*"), reverse=True)[:limit]
    runs = []
    for folder in folders:
        record = read_json(folder / "run.json")
        if not record:
            continue
        if record["status"] in ACTIVE:
            try:
                age = time.time() - (folder / "heartbeat").stat().st_mtime
            except OSError:
                age = 0
            if age > STALE_SECONDS:
                record["status"] = "interrupted"
                record["message"] = "Revit Jobs was closed or the PC shut down."
        runs.append(record)
    return runs


def run_folder(run_id):
    return data_dir() / "runs" / run_id


def request_stop(run_id):
    (run_folder(run_id) / "stop").touch()


def describe_run(record):
    """Plain-text report of one run for the History tab."""
    lines = ["%s - %s" % (record["job_name"], STATUS_TEXT[record["status"]])]
    if record["message"]:
        lines.append(record["message"])
    result = read_json(run_folder(record["id"]) / "result.json") or {}
    names = {task_id: name for task_id, name, _ in TASKS}
    if record["status"] == "running":
        lines.append("Now: %s" % (result.get("current") or "starting Revit"))
    for model in result.get("models", []):
        lines += ["", model["path"]]
        if model["error"]:
            lines.append("  FAILED  " + model["error"])
        for step in model["steps"]:
            label = {"ok": "OK", "failed": "FAILED", "problems": "PROBLEMS"}
            lines.append("  %s  %s: %s" % (label[step["status"]],
                                           names.get(step["task"], step["task"]),
                                           step["message"]))
            lines += ["      - " + text for text in step["problems"]]
        lines += ["  Note: " + text for text in model["notes"]]
        if model["output"]:
            lines.append("  Files: " + model["output"])
    return "\n".join(lines)
