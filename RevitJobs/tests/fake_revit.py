"""Stand-in for Revit.exe with the add-in loaded: reads the job file and writes
the result file the way addin/App.cs does. Words in a model's name, and
FAKE_MODE, choose what goes wrong."""
import json
import os
import sys
import time
from pathlib import Path

mode = os.environ.get("FAKE_MODE")
assert (Path(os.environ["APPDATA"]) /
        "Autodesk/Revit/Addins/2024/RevitJobs.addin").is_file()
if mode == "silent":
    sys.exit(0)
if mode == "hang":
    time.sleep(60)
if "REVIT_JOBS_PICK" in os.environ:
    Path(os.environ["REVIT_JOBS_PICK"]).write_text(json.dumps([{
        "name": "Autodesk Docs://Tower/MEP.rvt", "path": "", "region": "US",
        "project": "p-1", "model": "m-1"}]), "utf-8")
    sys.exit(0)
job = json.loads(Path(os.environ["REVIT_JOBS_FILE"]).read_text("utf-8"))
result = {"finished": False, "error": "", "current": "", "models": []}


def save(current):
    result["current"] = current
    Path(job["result_file"]).write_text(json.dumps(result), "utf-8")


for entry in job["models"]:
    path = entry["path"] or entry["name"]
    name = entry["name"]
    model = {"path": path, "error": "", "output": "", "steps": [], "notes": []}
    result["models"].append(model)
    save("opening " + name)
    if mode == "crash":
        sys.exit(0)
    if "bad" in name:
        model["error"] = "Cannot open."
        continue
    partial = "partial" in name
    model["steps"] = [{"task": task, "message": "done",
                       "status": "problems" if partial else "ok",
                       "problems": ["Bad row"] if partial else []}
                      for task in job["tasks"]]
result["finished"] = True
save("")
if mode == "stay":
    time.sleep(60)
