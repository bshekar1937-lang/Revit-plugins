// The window behind the Revit Jobs button. No Revit API here: it is told which
// model is open, and leaves the job to run in JobToRun.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace RevitJobs
{
    public class JobsWindow : Form
    {
        private readonly Model _open;
        private readonly string _year, _revitExe;
        private readonly TabControl _tabs = new TabControl { Dock = DockStyle.Fill };
        private readonly ListBox _jobs = new ListBox
            { Dock = DockStyle.Fill, IntegralHeight = false, DisplayMember = "Name" };
        private readonly TextBox _name = Wide(new TextBox());
        private readonly ListBox _models = new ListBox
        {
            Dock = DockStyle.Fill, IntegralHeight = false, HorizontalScrollbar = true,
            SelectionMode = SelectionMode.MultiExtended, DisplayMember = "Label"
        };
        private readonly List<CheckBox> _tasks = new List<CheckBox>();
        private readonly TextBox _output = Wide(new TextBox());
        private readonly RadioButton _off = Auto(new RadioButton { Text = "Off" });
        private readonly RadioButton _daily = Auto(new RadioButton { Text = "Every day" });
        private readonly RadioButton _weekly = Auto(new RadioButton { Text = "Chosen days" });
        private readonly DateTimePicker _time = new DateTimePicker
        {
            Format = DateTimePickerFormat.Custom, CustomFormat = "HH:mm",
            ShowUpDown = true, Width = 70
        };
        private readonly List<CheckBox> _days = new List<CheckBox>();
        private readonly NumericUpDown _minutes = new NumericUpDown
            { Minimum = 1, Maximum = 1440, Width = 70 };
        private readonly ListView _runs = new ListView
        {
            Dock = DockStyle.Fill, View = System.Windows.Forms.View.Details,
            FullRowSelect = true, MultiSelect = false, HideSelection = false
        };
        private readonly TextBox _details = new TextBox
        {
            Dock = DockStyle.Fill, Multiline = true, ReadOnly = true,
            ScrollBars = ScrollBars.Both, WordWrap = false, BackColor = SystemColors.Window
        };
        private Job _job;
        private string _clean;
        private bool _loading;

        /// <summary>Set when the user pressed Run now.</summary>
        public Job JobToRun { get; private set; }

        public JobsWindow(Model open, string year, string revitExe, bool showHistory)
        {
            _open = open;
            _year = year;
            _revitExe = revitExe;
            SuspendLayout();
            AutoScaleDimensions = new SizeF(96, 96);
            AutoScaleMode = AutoScaleMode.Dpi;
            Font = SystemFonts.MessageBoxFont;
            Text = "Revit Jobs";
            ClientSize = new Size(960, 680);
            MinimumSize = new Size(820, 640);
            StartPosition = FormStartPosition.CenterScreen;
            ShowInTaskbar = false;
            MinimizeBox = false;
            Padding = new Padding(8);
            var jobs = new TabPage("Jobs") { UseVisualStyleBackColor = true };
            var history = new TabPage("History") { UseVisualStyleBackColor = true };
            jobs.Controls.Add(BuildJobs());
            history.Controls.Add(BuildHistory());
            _tabs.TabPages.AddRange(new[] { jobs, history });
            Controls.Add(_tabs);
            ResumeLayout(true);

            ListJobs(null);
            ShowJob(_jobs.Items.Count > 0 ? (Job)_jobs.Items[0] : NewJob());
            ListRuns();
            if (showHistory) _tabs.SelectedTab = history;
            FormClosing += (s, e) => e.Cancel = JobToRun == null && !MayDiscard();
        }

        // --- layout ----------------------------------------------------------

        private static T Auto<T>(T control) where T : ButtonBase
        {
            control.AutoSize = true;
            control.Margin = new Padding(0, 3, 12, 3);
            return control;
        }

        private static T Wide<T>(T control) where T : Control
        {
            control.Anchor = AnchorStyles.Left | AnchorStyles.Right;
            return control;
        }

        private static Button Button(string text, Action click)
        {
            var button = new Button
            {
                Text = text, AutoSize = true, Padding = new Padding(6, 2, 6, 2),
                AutoSizeMode = AutoSizeMode.GrowAndShrink, UseVisualStyleBackColor = true
            };
            button.Click += (s, e) => click();
            return button;
        }

        private static Label Muted(string text) => new Label
        {
            Text = text, AutoSize = true, ForeColor = SystemColors.GrayText,
            Margin = new Padding(0, 6, 0, 3)
        };

        private static FlowLayoutPanel Row(params Control[] controls)
        {
            var row = new FlowLayoutPanel
                { AutoSize = true, WrapContents = false, Margin = new Padding(0) };
            row.Controls.AddRange(controls);
            return row;
        }

        private static FlowLayoutPanel Stack(params Control[] controls)
        {
            var stack = Row(controls);
            stack.FlowDirection = FlowDirection.TopDown;
            return stack;
        }

        private static TableLayoutPanel Grid(int columns, int stretched)
        {
            var grid = new TableLayoutPanel
            {
                ColumnCount = columns, Dock = DockStyle.Fill, Margin = new Padding(0)
            };
            for (var column = 0; column < columns; column++)
                grid.ColumnStyles.Add(column == stretched
                    ? new ColumnStyle(SizeType.Percent, 100) : new ColumnStyle());
            return grid;
        }

        private Control BuildJobs()
        {
            var left = Grid(1, 0);
            left.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            left.RowStyles.Add(new RowStyle());
            left.Controls.Add(_jobs);
            left.Controls.Add(Wide(Button("New job", () =>
            {
                if (MayDiscard()) ShowJob(NewJob());
            })));
            _jobs.SelectedIndexChanged += (s, e) => JobClicked();

            var form = Grid(2, 1);
            void Add(string label, Control control, bool stretch = false)
            {
                form.RowStyles.Add(stretch ? new RowStyle(SizeType.Percent, 100)
                    : new RowStyle());
                form.Controls.Add(new Label
                {
                    Text = label, AutoSize = true, Margin = new Padding(3, 7, 12, 7)
                });
                form.Controls.Add(control);
            }

            Add("Job name", _name);
            var addOpen = Wide(Button("Add open model", () => AddModels(_open)));
            addOpen.Enabled = _open != null;
            var models = Grid(2, 0);
            models.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            models.Controls.Add(_models);
            models.Controls.Add(Stack(addOpen, Wide(Button("Add files...", AddFiles)),
                Wide(Button("Remove", RemoveModels))));
            Add("Models", models, true);
            Add("", Muted(_open != null ? "Open now: " + _open.Label
                : "For an ACC model: open it in Revit first, then come back here."));

            foreach (var task in TaskInfo.All)
                _tasks.Add(Auto(new CheckBox
                    { Text = task.Name + "  -  " + task.Description, Tag = task.Id }));
            Add("Tasks", Stack(_tasks.ToArray()));

            var output = Grid(2, 0);
            output.AutoSize = true;
            output.Controls.Add(_output);
            output.Controls.Add(Button("Browse...", ChooseOutput));
            Add("Output folder", output);

            foreach (var day in Schedule.Days)
                _days.Add(Auto(new CheckBox { Text = day.Substring(0, 3), Tag = day }));
            foreach (var mode in new[] { _off, _daily, _weekly })
                mode.CheckedChanged += (s, e) => EnableSchedule();
            Add("Schedule", Stack(Row(_off, _daily, _weekly, _time),
                Row(_days.ToArray()), Muted("Windows starts Revit " + _year
                    + " at that time. The PC must be on and you must be logged in.")));
            Add("Time limit", Row(_minutes, Muted("minutes, for scheduled runs")));

            var actions = Grid(4, 1);
            actions.AutoSize = true;
            actions.Controls.Add(Button("Delete job", DeleteJob), 0, 0);
            actions.Controls.Add(Button("Save", () => SaveJob()), 2, 0);
            actions.Controls.Add(Button("Run now", RunNow), 3, 0);
            form.RowStyles.Add(new RowStyle());
            form.Controls.Add(actions);
            form.SetColumnSpan(actions, 2);

            var page = new TableLayoutPanel
                { Dock = DockStyle.Fill, ColumnCount = 2, Padding = new Padding(6) };
            page.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 24));
            page.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 76));
            page.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            page.Controls.Add(left);
            page.Controls.Add(form);
            return page;
        }

        private Control BuildHistory()
        {
            _runs.Columns.Add("Started", 160);
            _runs.Columns.Add("Job", 380);
            _runs.Columns.Add("Result", 200);
            _runs.SelectedIndexChanged += (s, e) => _details.Text =
                (SelectedRun()?.Describe() ?? "").Replace("\r\n", "\n").Replace("\n", "\r\n");
            var page = Grid(1, 0);
            page.Padding = new Padding(6);
            page.RowStyles.Add(new RowStyle(SizeType.Percent, 40));
            page.RowStyles.Add(new RowStyle(SizeType.Percent, 60));
            page.RowStyles.Add(new RowStyle());
            page.Controls.Add(_runs);
            page.Controls.Add(_details);
            page.Controls.Add(Row(Button("Open output folder", OpenOutput),
                Button("Refresh", ListRuns)));
            return page;
        }

        // --- jobs ------------------------------------------------------------

        private Job NewJob()
        {
            var job = new Job();
            if (_open != null) job.Models.Add(_open);
            return job;
        }

        private void ListJobs(string selectedId)
        {
            _loading = true;
            _jobs.Items.Clear();
            foreach (var job in Store.Jobs()) _jobs.Items.Add(job);
            _loading = false;
            SelectJob(selectedId);
        }

        private void SelectJob(string id)
        {
            _loading = true;
            _jobs.SelectedIndex = _jobs.Items.Cast<Job>().ToList().FindIndex(j => j.Id == id);
            _loading = false;
        }

        private void JobClicked()
        {
            if (_loading || !(_jobs.SelectedItem is Job job) || job.Id == _job.Id) return;
            if (MayDiscard()) ShowJob(job);
            else SelectJob(_job.Id);
        }

        private void ShowJob(Job job)
        {
            _job = job;
            _name.Text = job.Name;
            _models.Items.Clear();
            AddModels(job.Models.ToArray());
            foreach (var task in _tasks) task.Checked = job.Tasks.Contains((string)task.Tag);
            _output.Text = job.Output;
            _off.Checked = job.Mode == Job.Off;
            _daily.Checked = job.Mode == Job.Daily;
            _weekly.Checked = job.Mode == Job.Weekly;
            _time.Value = DateTime.Today + TimeSpan.Parse(job.Time);
            foreach (var day in _days) day.Checked = job.Days.Contains((string)day.Tag);
            _minutes.Value = job.Minutes;
            EnableSchedule();
            SelectJob(job.Id);
            _clean = Store.ToText(FormJob());
        }

        private Job FormJob() => new Job
        {
            Id = _job.Id,
            Name = _name.Text.Trim(),
            Models = _models.Items.Cast<Model>().ToList(),
            Tasks = _tasks.Where(t => t.Checked).Select(t => (string)t.Tag).ToList(),
            Output = _output.Text.Trim(),
            Mode = _daily.Checked ? Job.Daily : _weekly.Checked ? Job.Weekly : Job.Off,
            Time = _time.Value.ToString("HH':'mm"),
            Days = _days.Where(d => d.Checked).Select(d => (string)d.Tag).ToList(),
            Minutes = (int)_minutes.Value
        };

        private void EnableSchedule()
        {
            _time.Enabled = !_off.Checked;
            foreach (var day in _days) day.Enabled = _weekly.Checked;
        }

        private bool MayDiscard() => Store.ToText(FormJob()) == _clean
            || MessageBox.Show(this, "Discard the changes to this job?", Text,
                MessageBoxButtons.YesNo) == DialogResult.Yes;

        private void Warn(string text) => MessageBox.Show(this, text, Text,
            MessageBoxButtons.OK, MessageBoxIcon.Warning);

        private bool SaveJob()
        {
            var job = FormJob();
            var problems = job.Problems(_year);
            if (problems.Count > 0)
            {
                Warn(string.Join("\n", problems));
                return false;
            }
            try
            {
                Store.SaveJob(job);
            }
            catch (Exception error)
            {
                Warn("The job could not be saved.\n\n" + error.Message);
                return false;
            }
            ListJobs(job.Id);
            ShowJob(job);
            try
            {
                Schedule.Apply(job, _revitExe);
            }
            catch (Exception error)
            {
                Warn("The job is saved, but Windows did not accept the schedule.\n\n"
                    + error.Message);
            }
            return true;
        }

        private void DeleteJob()
        {
            if (_job.Id.Length > 0)
            {
                if (MessageBox.Show(this, "Delete \"" + _job.Name + "\" and its schedule?"
                    + "\n\nFiles it has exported are kept.", Text,
                    MessageBoxButtons.YesNo) != DialogResult.Yes) return;
                try
                {
                    // Schedule first: left behind, it would start a lost job.
                    Schedule.Remove(_job.Id);
                    Store.DeleteJob(_job.Id);
                }
                catch (Exception error)
                {
                    Warn("The job could not be deleted.\n\n" + error.Message);
                    return;
                }
                ListJobs(null);
            }
            ShowJob(NewJob());
        }

        private void RunNow()
        {
            if (!SaveJob()) return;
            JobToRun = _job;
            Close();
        }

        private void AddModels(params Model[] models)
        {
            foreach (var model in models)
                if (_models.Items.Cast<Model>().All(m => m.Key != model.Key))
                    _models.Items.Add(model);
        }

        private void AddFiles()
        {
            using (var dialog = new OpenFileDialog
                { Filter = "Revit models|*.rvt", Multiselect = true })
                if (dialog.ShowDialog(this) == DialogResult.OK)
                    AddModels(dialog.FileNames.Select(Model.FromFile).ToArray());
        }

        private void RemoveModels()
        {
            foreach (var model in _models.SelectedItems.Cast<Model>().ToList())
                _models.Items.Remove(model);
        }

        private void ChooseOutput()
        {
            using (var dialog = new FolderBrowserDialog())
                if (dialog.ShowDialog(this) == DialogResult.OK)
                    _output.Text = dialog.SelectedPath;
        }

        // --- history ---------------------------------------------------------

        private void ListRuns()
        {
            _runs.Items.Clear();
            foreach (var run in Store.Results())
                _runs.Items.Add(new ListViewItem(
                    new[] { run.Started, run.Job, run.Status }) { Tag = run });
            if (_runs.Items.Count > 0) _runs.Items[0].Selected = true;
            else _details.Text = "No jobs have run yet.";
        }

        private RunResult SelectedRun() => _runs.SelectedItems.Count == 0 ? null
            : (RunResult)_runs.SelectedItems[0].Tag;

        private void OpenOutput()
        {
            var folder = SelectedRun()?.Models.Select(m => m.Output)
                .FirstOrDefault(Directory.Exists);
            if (folder == null) Warn("This run made no files.");
            else Process.Start(new ProcessStartInfo("explorer.exe", "\"" + folder + "\""));
        }
    }
}
