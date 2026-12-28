# Revit Jobs

A Revit add-in that exports schedules and PDFs and checks models, for one or
many models, now or on a schedule. It works with models on Autodesk
Construction Cloud (ACC) and with `.rvt` files.

It needs only Windows and Revit 2023-2027: no other program.

| Task | Result |
|---|---|
| Export schedules to CSV | One CSV per schedule |
| Export sheets to PDF | One PDF per sheet, named `number - name` |
| Model health report | HTML page: warnings, views not on sheets, CAD imports... |

Files go to `output folder\model name\date_time\`, so nothing is overwritten.

**The add-in never saves or syncs your models.** Models it opens are closed
without saving. Workshared files are opened detached; Revit does not allow that
for ACC models, so those are opened normally.

## Install

1. On GitHub open **Actions > Revit Jobs**, choose the newest green run and
   download **RevitJobs** under Artifacts.
2. Right-click the zip file and choose **Extract All**.
3. Close Revit and double-click **Install.bat**.
4. Start Revit. When it asks about "Revit Jobs", choose **Always Load**.
   Do this before scheduling, as nobody will be there to answer at night.

## Use

1. Open your model from ACC as usual.
2. **Add-Ins** tab > **Revit Jobs**. The open model is already in the new job.
   For more models, open each one and press **Add open model**.
3. Tick the tasks and press **Run now**. Revit is busy until the job is done,
   then the History tab shows the result.
4. For a schedule choose **Every day** or **Chosen days** and a time, and press
   **Save**.

## Good to know

- **Schedules:** the Task Scheduler built into Windows starts a second Revit at
  that time, which runs the job and closes. The PC must be on and awake, and you
  must be logged in. A missed time is skipped.
- **ACC:** Revit must stay signed in. Scheduled jobs use the latest *synced*
  version; close the model in your own Revit first. After upgrading a model to a
  newer Revit, remove it from the job and add it again.
- **Run now** uses a model that is already open as it is on screen, including
  work you have not synced.
- In scheduled runs, Revit pop-ups are closed automatically and listed in the
  result. The time limit closes a run that is still blocked.
- For network files in scheduled jobs prefer `\\server\share` paths to mapped
  drive letters.
- Jobs and history are kept in `%LOCALAPPDATA%\RevitJobs`.

## For developers

| Path | Purpose |
|---|---|
| `src/App.cs` | Ribbon button and scheduled runs |
| `src/JobsWindow.cs` | The window |
| `src/Runner.cs`, `src/Tasks.cs` | The work done in Revit |
| `src/Job.cs`, `src/Schedule.cs` | Jobs and results; Windows schedules |
| `tests/` | `dotnet run --project tests -f net8.0-windows` (no Revit needed) |

Build with the .NET SDK 8 or later: `dotnet build src -c Release -p:RevitYear=2023`
covers Revit 2023-2024, and `-p:RevitYear=2025` covers 2025-2027.
