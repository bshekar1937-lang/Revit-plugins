# Revit Jobs

A Windows desktop app that runs Revit tasks for you, now or on a schedule. It
starts your installed Revit, runs the ticked tasks on each model, closes Revit
and shows what worked and what did not. pyRevit is not needed.

It works with `.rvt` files and with models on Autodesk Construction Cloud (ACC).

**Your models are never saved or synced.** Workshared files are opened detached
from the central file. Revit does not allow that for ACC models, so those are
opened normally and closed without saving or syncing.

## Included tasks

| Task | Result |
|---|---|
| Export schedules to CSV | One CSV per schedule |
| Export sheets to PDF | One PDF per sheet, named `number - name` |
| Model health report | HTML page: warnings, file size, views not on sheets, CAD imports, in-place families... |

Files go to `output folder\model name\date_time\`, so nothing is overwritten.

## Install

You need Windows and Revit 2023-2027 with a licence. Nothing else.

1. On GitHub open **Actions > Revit Jobs**, choose the newest green run and
   download **RevitJobs** under Artifacts.
2. Unzip it somewhere permanent, for example `C:\RevitJobs`.
3. Start `RevitJobs.exe`. The app is not code-signed, so Windows may warn
   about an unknown publisher.

Schedules remember where the app is. If you move it, open each scheduled job
and press **Save** again.

## ACC models

1. Choose the Revit version your ACC models use, then **Add from ACC...**
2. Revit starts. Open each model as you normally do; it appears in the list.
3. Press **Add these models**. You only do this once per model.

For the job to run, Revit must stay signed in to your Autodesk account, and
the PC needs internet. The job uses the latest **synced** version. Close the
model in your own Revit before the job starts. If a model is upgraded to a
newer Revit version, remove it and add it again.

## First test

1. Make a **copy** of a small model (for ACC, a copy in a test folder).
2. New job: add the copy, choose its Revit version, tick one task, **Run now**.
3. Watch Revit. It asks once per Revit version whether to load the unsigned
   add-in "Revit Jobs": choose **Always Load**. Do this before scheduling, as
   nobody will be there to answer at night.
4. Check the History tab and the files. Then set the schedule.

## Good to know

- Scheduled jobs need the PC on and you logged in (a locked screen is meant to
  be fine; sleep is not). A time missed while the PC was off is skipped.
- Jobs run one at a time; others wait their turn.
- Common Revit pop-ups are closed automatically and listed in the result. If
  one still blocks the job, the time limit stops it. Only the Revit that the
  job opened is closed, never your own.
- For scheduled jobs on network files, prefer `\\server\share` paths to mapped drive letters.
- The add-in is registered only while a job runs. Revit you start yourself is
  not changed.
- Jobs and history are kept in `%LOCALAPPDATA%\RevitJobs`.

## For developers

| File | Purpose |
|---|---|
| `revit_jobs.py` | The window; `--run-job ID` runs a job without it |
| `core.py` | Jobs, schedules, starting Revit, history |
| `addin/` | C# add-in that does the work inside Revit |
| `build.bat` | Builds `dist\RevitJobs` on Windows |
| `tests/` | `python -m pytest tests`, against a fake Revit |

To add a task, write it in `addin/Tasks.cs` and list it in `TASKS` in
`core.py`. Tasks cannot show dialogs or ask you to pick elements.
