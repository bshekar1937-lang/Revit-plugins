"""Revit Jobs - desktop window, and the entry point for scheduled runs.

    revit_jobs.py                  open the window
    revit_jobs.py --run-job ID     run one saved job without a window
"""
import copy
import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import core

REFRESH_MS = 2000
MUTED = "#666666"


def open_path(path):
    if not Path(path).exists():
        messagebox.showinfo("Revit Jobs", "This does not exist yet:\n%s" % path)
    elif os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", str(path)])


class AccDialog(tk.Toplevel):
    """Shows the ACC models the user opens in Revit. Result in .chosen."""

    def __init__(self, parent, picker):
        super().__init__(parent)
        self.title("Add models from ACC")
        self.transient(parent)
        self.resizable(False, False)
        self.picker = picker
        self.models, self.chosen = [], []
        box = ttk.Frame(self, padding=16)
        box.pack()
        ttk.Label(box, justify="left", text=(
            "Revit %s is starting.\n\n"
            "1. Sign in if asked. If Revit asks about the add-in "
            '"Revit Jobs", choose Always Load.\n'
            "2. Open each ACC model you want in that Revit window, as you "
            "normally do.\n"
            "3. When a model has opened, it appears below."
            % picker.year)).pack(anchor="w")
        self.list = tk.Listbox(box, height=6, width=80, activestyle="none")
        self.list.pack(fill="x", pady=12)
        self.status = ttk.Label(box, foreground=MUTED)
        self.status.pack(side="left")
        ttk.Button(box, text="Cancel", command=self.finish).pack(side="right")
        self.add = ttk.Button(box, text="Add these models",
                              command=self.accept)
        self.add.pack(side="right", padx=8)
        self.protocol("WM_DELETE_WINDOW", self.finish)
        self.grab_set()
        self.poll()

    def poll(self):
        models = self.picker.models()
        if len(models) > len(self.models):
            self.models = models
            self.list.delete(0, "end")
            self.list.insert("end", *[model["name"] for model in models])
        self.add.state(["!disabled" if self.models else "disabled"])
        self.status.config(text="Waiting for models..."
                           if self.picker.running() else "Revit was closed.")
        self.timer = self.after(1000, self.poll)

    def accept(self):
        self.chosen = self.models
        self.finish()

    def finish(self):
        self.after_cancel(self.timer)
        self.picker.close()
        self.destroy()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Revit Jobs")
        scale = self.winfo_fpixels("1i") / 96
        self.geometry("%dx%d" % (980 * scale, 720 * scale))
        self.minsize(int(860 * scale), int(660 * scale))
        ttk.Style(self).configure("Treeview", rowheight=int(24 * scale))
        self.job = core.new_job()
        self.runs = []
        self.started = []               # (process, job name) started here

        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True, padx=10, pady=10)
        self.jobs_tab = ttk.Frame(self.tabs, padding=10)
        self.history_tab = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(self.jobs_tab, text="Jobs")
        self.tabs.add(self.history_tab, text="History")
        self.build_jobs()
        self.build_history()
        self.reload_jobs()
        jobs = core.list_jobs()
        self.show_job(jobs[0] if jobs else core.new_job())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    # --- jobs tab ------------------------------------------------------------

    def build_jobs(self):
        left = ttk.Frame(self.jobs_tab)
        left.pack(side="left", fill="y", padx=(0, 14))
        self.job_list = ttk.Treeview(left, show="tree", selectmode="browse")
        self.job_list.pack(fill="both", expand=True)
        self.job_list.bind("<<TreeviewSelect>>", self.job_selected)
        ttk.Button(left, text="New job", command=self.new_job).pack(
            fill="x", pady=(8, 0))

        form = ttk.Frame(self.jobs_tab)
        form.pack(side="left", fill="both", expand=True)
        form.columnconfigure(1, weight=1)
        form.rowconfigure(1, weight=1)

        def label(row, text):
            ttk.Label(form, text=text).grid(row=row, column=0, sticky="nw",
                                            padx=(0, 12), pady=7)

        def cell(row):
            frame = ttk.Frame(form)
            frame.grid(row=row, column=1, sticky="nsew", pady=5)
            return frame

        label(0, "Job name")
        self.name = tk.StringVar()
        ttk.Entry(cell(0), textvariable=self.name).pack(fill="x")

        label(1, "Revit models")
        box = cell(1)
        buttons = ttk.Frame(box)
        buttons.pack(side="right", fill="y", padx=(8, 0))
        ttk.Button(buttons, text="Add files...",
                   command=self.add_models).pack(fill="x")
        ttk.Button(buttons, text="Add from ACC...",
                   command=self.add_from_acc).pack(fill="x", pady=4)
        ttk.Button(buttons, text="Remove", command=self.remove_models).pack(
            fill="x")
        bar = ttk.Scrollbar(box)
        bar.pack(side="right", fill="y")
        self.models = tk.Listbox(box, height=4, selectmode="extended",
                                 activestyle="none", yscrollcommand=bar.set)
        self.models.pack(side="left", fill="both", expand=True)
        bar.config(command=self.models.yview)

        label(2, "Revit version")
        box = cell(2)
        self.revit = tk.StringVar()
        ttk.Combobox(box, textvariable=self.revit, values=core.REVIT_YEARS,
                     state="readonly", width=8).pack(side="left")
        ttk.Button(box, text="Find Revit.exe...",
                   command=self.choose_revit).pack(side="right")
        self.revit_text = ttk.Label(box)
        self.revit_text.pack(side="left", padx=10)
        self.revit.trace_add("write", lambda *_: self.show_revit())

        label(3, "Tasks")
        self.tasks_box = cell(3)
        self.task_ticks = {}
        self.build_tasks()

        label(4, "Output folder")
        box = cell(4)
        self.output = tk.StringVar()
        ttk.Button(box, text="Browse...", command=self.choose_output).pack(
            side="right", padx=(8, 0))
        ttk.Entry(box, textvariable=self.output).pack(fill="x", expand=True)

        label(5, "Schedule")
        box = cell(5)
        row = ttk.Frame(box)
        row.pack(fill="x")
        self.mode = tk.StringVar()
        for value, text in (("off", "Off"), ("daily", "Every day"),
                            ("weekly", "Chosen days")):
            ttk.Radiobutton(row, text=text, value=value, variable=self.mode,
                            command=self.show_schedule).pack(side="left",
                                                             padx=(0, 12))
        ttk.Label(row, text="at").pack(side="left", padx=(6, 6))
        self.time = tk.StringVar()
        self.time_entry = ttk.Entry(row, textvariable=self.time, width=7)
        self.time_entry.pack(side="left")
        row = ttk.Frame(box)
        row.pack(fill="x", pady=(6, 0))
        self.days, self.day_buttons = {}, []
        for day in core.DAYS:
            self.days[day] = tk.BooleanVar()
            button = ttk.Checkbutton(row, text=day[:3],
                                     variable=self.days[day])
            button.pack(side="left", padx=(0, 8))
            self.day_buttons.append(button)
        ttk.Label(box, foreground=MUTED, text="The PC must be on and you must "
                  "be logged in at that time.").pack(anchor="w", pady=(6, 0))

        label(6, "Time limit")
        box = cell(6)
        self.timeout = tk.StringVar()
        ttk.Entry(box, textvariable=self.timeout, width=7).pack(side="left")
        ttk.Label(box, text="minutes, then the job is stopped",
                  foreground=MUTED).pack(side="left", padx=8)

        actions = ttk.Frame(form)
        actions.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        ttk.Button(actions, text="Delete job", command=self.delete_job).pack(
            side="left")
        ttk.Button(actions, text="Run now", command=self.run_now).pack(
            side="right")
        ttk.Button(actions, text="Save", command=self.save_job).pack(
            side="right", padx=8)

    def build_tasks(self):
        for task_id, name, description in core.TASKS:
            tick = self.task_ticks[task_id] = tk.BooleanVar()
            row = ttk.Frame(self.tasks_box)
            row.pack(fill="x", pady=1)
            ttk.Checkbutton(row, text=name, variable=tick).pack(side="left")
            ttk.Label(row, foreground=MUTED, text=description).pack(
                side="left", padx=10)

    def show_job(self, job):
        self.job = copy.deepcopy(job)
        self.name.set(job["name"])
        self.set_models(job["models"])
        self.revit.set(job["revit"])
        for task_id, tick in self.task_ticks.items():
            tick.set(task_id in job["tasks"])
        self.output.set(job["output"])
        self.timeout.set(str(job["timeout_minutes"]))
        self.mode.set(job["schedule"]["mode"])
        self.time.set(job["schedule"]["time"])
        for day, tick in self.days.items():
            tick.set(day in job["schedule"]["days"])
        self.show_schedule()
        self.select_job(job["id"])
        self.clean = self.form_job()

    def form_job(self):
        """The job as it stands in the form."""
        timeout = self.timeout.get().strip()
        return {
            "id": self.job["id"], "name": self.name.get().strip(),
            "models": list(self.entries),
            "revit": self.revit.get(),
            "tasks": [t for t, tick in self.task_ticks.items() if tick.get()],
            "output": self.output.get().strip(),
            "timeout_minutes": int(timeout) if timeout.isdecimal() else 0,
            "schedule": {
                "mode": self.mode.get(), "time": self.time.get().strip(),
                "days": [d for d, tick in self.days.items() if tick.get()]},
        }

    def show_schedule(self):
        mode = self.mode.get()
        self.time_entry.state(["disabled" if mode == "off" else "!disabled"])
        for button in self.day_buttons:
            button.state(["!disabled" if mode == "weekly" else "disabled"])

    def reload_jobs(self):
        self.job_list.delete(*self.job_list.get_children())
        for job in core.list_jobs():
            clock = "" if job["schedule"]["mode"] == "off" else \
                "  (%s)" % job["schedule"]["time"]
            self.job_list.insert("", "end", iid=job["id"],
                                 text=job["name"] + clock)

    def select_job(self, job_id):
        if job_id and self.job_list.exists(job_id):
            if self.job_list.selection() != (job_id,):
                self.job_list.selection_set(job_id)
        else:
            self.job_list.selection_set(())

    def job_selected(self, _event):
        chosen = self.job_list.selection()
        if not chosen or chosen[0] == self.job["id"]:
            return
        if self.may_discard():
            self.show_job(core.load_job(chosen[0]))
        else:
            self.select_job(self.job["id"])

    def may_discard(self):
        return self.form_job() == self.clean or messagebox.askyesno(
            "Unsaved changes", "Discard the changes to this job?")

    def new_job(self):
        if self.may_discard():
            self.show_job(core.new_job())

    def save_job(self):
        """Save the form. Returns the job id, or None if it was not valid."""
        job = self.form_job()
        try:
            core.save_job(job)
        except (core.JobError, OSError) as error:
            messagebox.showerror("Revit Jobs", str(error))
            if not (core.data_dir() / "jobs" / (job["id"] + ".json")).is_file() \
                    or core.load_job(job["id"]) != job:
                return None
        self.reload_jobs()
        self.show_job(job)
        return job["id"]

    def delete_job(self):
        if not self.job["id"]:
            self.show_job(core.new_job())
            return
        if not messagebox.askyesno(
                "Delete job", 'Delete "%s" and its schedule?\n\nFiles it has '
                "exported are kept." % self.job["name"]):
            return
        try:
            core.delete_job(self.job["id"])
        except (core.JobError, OSError) as error:
            messagebox.showerror("Revit Jobs", str(error))
            return
        self.reload_jobs()
        self.show_job(core.new_job())

    def run_now(self):
        job_id = self.save_job()
        if not job_id:
            return
        if not core.find_revit(self.job["revit"]):
            messagebox.showerror(
                "Revit Jobs", "Revit %s was not found on this PC. Choose "
                'another version, or use "Find Revit.exe..." if it is '
                "installed in an unusual folder." % self.job["revit"])
            return
        try:
            self.started.append((core.start_job(job_id), self.job["name"]))
        except OSError as error:
            messagebox.showerror("Revit Jobs", str(error))
            return
        self.tabs.select(self.history_tab)

    def add_models(self):
        chosen = filedialog.askopenfilenames(
            title="Add Revit models", filetypes=[("Revit models", "*.rvt")])
        self.set_models(self.entries + [
            core.file_model(os.path.normpath(path)) for path in chosen])

    def add_from_acc(self):
        try:
            picker = core.AccPicker(self.revit.get())
        except (core.JobError, OSError) as error:
            messagebox.showerror("Revit Jobs", str(error))
            return
        dialog = AccDialog(self, picker)
        self.wait_window(dialog)
        self.set_models(self.entries + dialog.chosen)

    def set_models(self, models):
        """Show these models, leaving out any listed twice."""
        self.entries = []
        self.models.delete(0, "end")
        seen = set()
        for model in models:
            key = model["path"].lower() or model["model"]
            if key not in seen:
                seen.add(key)
                self.entries.append(model)
                self.models.insert("end", core.model_label(model))

    def remove_models(self):
        gone = self.models.curselection()
        self.set_models([model for index, model in enumerate(self.entries)
                         if index not in gone])

    def choose_output(self):
        folder = filedialog.askdirectory(title="Output folder")
        if folder:
            self.output.set(os.path.normpath(folder))

    def show_revit(self):
        found = core.find_revit(self.revit.get())
        self.revit_text.config(
            text="Use the version the models are saved in." if found
            else "This version was not found on this PC.",
            foreground=MUTED if found else "#b00020")

    def choose_revit(self):
        path = filedialog.askopenfilename(
            title="Find Revit.exe for Revit " + self.revit.get(),
            filetypes=[("Revit", "Revit.exe")])
        if path:
            core.set_revit_path(self.revit.get(), os.path.normpath(path))
            self.show_revit()

    # --- history tab ---------------------------------------------------------

    def build_history(self):
        tab = self.history_tab
        actions = ttk.Frame(tab)
        actions.pack(side="bottom", fill="x", pady=(8, 0))
        self.stop_button = ttk.Button(actions, text="Stop",
                                      command=self.stop_run)
        self.stop_button.pack(side="left")
        ttk.Button(actions, text="Open output folder", command=self.open_output).pack(side="right")

        self.details = tk.Text(tab, height=13, wrap="word", state="disabled",
                               font="TkDefaultFont", padx=8, pady=6)
        self.details.pack(side="bottom", fill="both", expand=True, pady=(8, 0))
        columns = (("started", "Started", 175), ("job", "Job", 250),
                   ("status", "Status", 170), ("message", "Result", 330))
        self.run_list = ttk.Treeview(tab, columns=[c[0] for c in columns],
                                     show="headings", height=8,
                                     selectmode="browse")
        for key, text, width in columns:
            self.run_list.heading(key, text=text, anchor="w")
            self.run_list.column(key, width=width, stretch=key == "message")
        for status, colour in (("success", "#1b7f3b"), ("problems", "#a35c00"),
                               ("failed", "#b00020"),
                               ("interrupted", "#b00020")):
            self.run_list.tag_configure(status, foreground=colour)
        self.run_list.pack(fill="both", expand=True)
        self.run_list.bind("<<TreeviewSelect>>", lambda _e: self.show_run())

    def refresh(self):
        runs = core.list_runs()
        if runs != self.runs:
            known = {run["id"] for run in self.runs}
            chosen = self.run_list.selection()
            self.runs = runs
            self.run_list.delete(*self.run_list.get_children())
            for run in runs:
                self.run_list.insert(
                    "", "end", iid=run["id"], tags=(run["status"],),
                    values=(run["started"].replace("T", "  "), run["job_name"],
                            core.STATUS_TEXT[run["status"]], run["message"]))
            if runs and (not chosen or runs[0]["id"] not in known):
                chosen = (runs[0]["id"],)       # follow the newest run
            if chosen and self.run_list.exists(chosen[0]):
                self.run_list.selection_set(chosen[0])
        self.show_run()
        for process, name in list(self.started):
            code = process.poll()
            if code is not None:
                self.started.remove((process, name))
                if code:
                    messagebox.showerror("Revit Jobs", '"%s" could not be '
                                         "started (code %s)." % (name, code))
        self.after(REFRESH_MS, self.refresh)

    def selected_run(self):
        chosen = self.run_list.selection()
        return next((r for r in self.runs if chosen and r["id"] == chosen[0]),
                    None)

    def show_run(self):
        run = self.selected_run()
        text = core.describe_run(run) if run else "No jobs have run yet."
        if text != self.details.get("1.0", "end-1c"):
            self.details.config(state="normal")
            self.details.delete("1.0", "end")
            self.details.insert("1.0", text)
            self.details.config(state="disabled")
        active = run and run["status"] in core.ACTIVE
        self.stop_button.state(["!disabled" if active else "disabled"])

    def stop_run(self):
        run = self.selected_run()
        if run and messagebox.askyesno(
                "Stop job", 'Stop "%s"? The Revit it opened will be closed. '
                "Your own Revit windows are not touched." % run["job_name"]):
            core.request_stop(run["id"])

    def open_output(self):
        run = self.selected_run()
        if run and run["output"]:
            open_path(run["output"])

    def close(self):
        if self.may_discard():
            self.destroy()


def main(arguments):
    if arguments[:1] == ["--run-job"] and len(arguments) == 2:
        core.run_job(arguments[1])      # the outcome is kept in the history
        return 0
    if os.name == "nt":
        import ctypes
        try:                            # sharp text on scaled displays
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    App().mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
