& {
$code = @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Xml.Linq;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Events;
using Autodesk.Revit.UI;
using Autodesk.Revit.UI.Events;
using WF = System.Windows.Forms;
using RevitApp = Autodesk.Revit.ApplicationServices.Application;

namespace QuickExport
{
    public class App : IExternalApplication
    {
        public Result OnStartup(UIControlledApplication app)
        {
            RibbonPanel panel = app.CreateRibbonPanel("Quick Export");
            string dll = typeof(App).Assembly.Location;
            panel.AddItem(new PushButtonData("QESchedules", "Schedules\nto CSV", dll, "QuickExport.Schedules"));
            panel.AddItem(new PushButtonData("QESheets", "Sheets\nto PDF", dll, "QuickExport.Sheets"));
            panel.AddItem(new PushButtonData("QEHealth", "Health\nReport", dll, "QuickExport.Health"));
            panel.AddItem(new PushButtonData("QEAuto", "Auto\nSchedule", dll, "QuickExport.AutoSchedule"));
            // Only set when Windows started this Revit for a scheduled export.
            string id = Environment.GetEnvironmentVariable(Job.Variable);
            if (!string.IsNullOrEmpty(id)) new ScheduledRun(id).Start(app);
            return Result.Succeeded;
        }
        public Result OnShutdown(UIControlledApplication app) { return Result.Succeeded; }
    }

    // The exports. They never change, save or sync the model.
    public class Exporter
    {
        public string Folder;
        public List<string> Problems = new List<string>();
        Document doc;
        HashSet<string> used = new HashSet<string>();

        public string Run(Document document, string kind)
        {
            doc = document;
            Folder = Path.Combine(Names.Root, Names.Unique(doc.Title, new HashSet<string>()),
                DateTime.Now.ToString("yyyy-MM-dd_HHmmss") + " " + kind);
            Directory.CreateDirectory(Folder);
            string text = kind == "Schedules" ? Schedules() : kind == "Sheets" ? Sheets() : Health();
            if (Problems.Count > 0)
                text += "\n\nProblems: " + Problems.Count + "\n" + string.Join("\n", Problems.Take(15));
            return text + "\n\n" + Folder;
        }

        List<T> All<T>() where T : Element
        {
            return new FilteredElementCollector(doc).OfClass(typeof(T)).Cast<T>().ToList();
        }

        string Schedules()
        {
            int count = 0;
            foreach (ViewSchedule view in All<ViewSchedule>())
            {
                if (view.IsTemplate || view.IsTitleblockRevisionSchedule) continue;
                ViewScheduleExportOptions options = new ViewScheduleExportOptions();
                options.FieldDelimiter = ",";
                options.Title = false;
                try { view.Export(Folder, Names.Unique(view.Name, used) + ".csv", options); count++; }
                catch (Exception error) { Problems.Add(view.Name + ": " + error.Message); }
            }
            return count + " schedule(s) exported.";
        }

        string Sheets()
        {
            int count = 0;
            foreach (ViewSheet sheet in All<ViewSheet>().OrderBy(s => s.SheetNumber))
            {
                if (sheet.IsPlaceholder || !sheet.CanBePrinted) continue;
                string title = sheet.SheetNumber + " - " + sheet.Name;
                PDFExportOptions options = new PDFExportOptions();
                options.Combine = true;     // needed for FileName to be used
                options.FileName = Names.Unique(title, used);
                try
                {
                    if (doc.Export(Folder, new List<ElementId> { sheet.Id }, options)) count++;
                    else Problems.Add(title + ": not exported");
                }
                catch (Exception error) { Problems.Add(title + ": " + error.Message); }
            }
            return count + " sheet(s) exported.";
        }

        string Health()
        {
            IList<FailureMessage> warnings = doc.GetWarnings();
            StringBuilder csv = new StringBuilder("Check,Count\r\n");
            Add(csv, "Sheets", All<ViewSheet>().Count);
            Add(csv, "CAD files imported (better linked)", All<ImportInstance>().Count(i => !i.IsLinked));
            Add(csv, "Revit links", All<RevitLinkType>().Count);
            Add(csv, "In-place families", All<Family>().Count(f => f.IsInPlace));
            Add(csv, "Groups placed", All<Group>().Count);
            Add(csv, "Warnings", warnings.Count);
            foreach (IGrouping<string, FailureMessage> g in warnings.GroupBy(w => w.GetDescriptionText()).OrderByDescending(g => g.Count()))
                Add(csv, "Warning: " + g.Key, g.Count());
            File.WriteAllText(Path.Combine(Folder, "Health report.csv"), csv.ToString(), Encoding.UTF8);
            return warnings.Count + " warning(s) found.";
        }

        static void Add(StringBuilder csv, string name, int count)
        {
            csv.Append("\"" + name.Replace("\"", "\"\"") + "\"," + count + "\r\n");
        }
    }

    public abstract class ExportCommand : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            try
            {
                Exporter exporter = new Exporter();
                TaskDialog.Show("Quick Export", exporter.Run(data.Application.ActiveUIDocument.Document, GetType().Name));
                Process.Start("explorer.exe", "\"" + exporter.Folder + "\"");
                return Result.Succeeded;
            }
            catch (Exception error) { message = error.Message; return Result.Failed; }
        }
    }
    [Transaction(TransactionMode.Manual)] public class Schedules : ExportCommand { }
    [Transaction(TransactionMode.Manual)] public class Sheets : ExportCommand { }
    [Transaction(TransactionMode.Manual)] public class Health : ExportCommand { }

    [Transaction(TransactionMode.Manual)]
    public class AutoSchedule : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            try
            {
                Document doc = data.Application.ActiveUIDocument.Document;
                Job job = new Job();
                if (doc.IsModelInCloud)
                {
                    ModelPath cloud = doc.GetCloudModelPath();
                    job.Region = cloud.Region;
                    job.Project = cloud.GetProjectGUID().ToString();
                    job.Model = cloud.GetModelGUID().ToString();
                }
                else
                {
                    // For a local copy, use its central file: that stays up to date.
                    ModelPath central = doc.IsWorkshared && !doc.IsDetached ? doc.GetWorksharingCentralModelPath() : null;
                    job.Model = central == null || central.Empty ? doc.PathName : ModelPathUtils.ConvertModelPathToUserVisiblePath(central);
                }
                if (doc.IsFamilyDocument || job.Model.Length == 0)
                {
                    message = "Open a saved project model first.";
                    return Result.Failed;
                }
                job.Name = doc.Title;
                using (ScheduleForm form = new ScheduleForm(job.LoadSaved(), Process.GetCurrentProcess().MainModule.FileName))
                    form.ShowDialog();
                return Result.Succeeded;
            }
            catch (Exception error) { message = error.Message; return Result.Failed; }
        }
    }

    // One scheduled model, kept as a small text file and a Windows task.
    public class Job
    {
        public const string Variable = "QUICK_EXPORT_JOB";
        public static readonly string[] AllKinds = { "Schedules", "Sheets", "Health" };
        public static readonly string[] AllDays = { "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday" };
        public string Name = "", Region = "", Project = "", Model = "", Time = "20:00";
        public List<string> Kinds = new List<string> { "Schedules" };
        public List<string> Days = new List<string>(AllDays.Take(5));

        public bool IsCloud { get { return Project.Length > 0; } }
        public string Id
        {
            get
            {
                ulong hash = 14695981039346656037;      // FNV-1a: same id every time
                foreach (char c in Model.ToLowerInvariant()) hash = unchecked((hash ^ c) * 1099511628211);
                return hash.ToString("x16");
            }
        }
        public string TaskName { get { return "QuickExport\\" + Id; } }
        static string FileOf(string id)
        {
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "QuickExport", id + ".txt");
        }

        public static Job Load(string id)
        {
            string[] v = File.ReadAllLines(FileOf(id));
            Job job = new Job();
            job.Name = v[0]; job.Region = v[1]; job.Project = v[2]; job.Model = v[3]; job.Time = v[4];
            job.Kinds = v[5].Split(',').ToList();
            job.Days = v[6].Split(',').ToList();
            return job;
        }
        public Job LoadSaved() { return File.Exists(FileOf(Id)) ? Load(Id) : this; }
        public bool IsOn { get { string ignored; return Schtasks("/query /tn \"" + TaskName + "\"", out ignored); } }

        public void TurnOn(string revitExe)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(FileOf(Id)));
            File.WriteAllLines(FileOf(Id), new[] { Name, Region, Project, Model, Time, string.Join(",", Kinds), string.Join(",", Days) });
            string xml = Path.GetTempFileName(), message;
            try
            {
                File.WriteAllText(xml, "<?xml version=\"1.0\" encoding=\"UTF-16\"?>\n" + Definition(revitExe), Encoding.Unicode);
                if (!Schtasks("/create /f /tn \"" + TaskName + "\" /xml \"" + xml + "\"", out message)) throw new Exception(message);
            }
            finally { File.Delete(xml); }
        }
        public void TurnOff()
        {
            string message;
            if (IsOn && !Schtasks("/delete /f /tn \"" + TaskName + "\"", out message)) throw new Exception(message);
            File.Delete(FileOf(Id));
        }

        // Sets the variable, starts Revit and leaves.
        public string Arguments(string revitExe)
        {
            return "/d /s /c \"set \"" + Variable + "=" + Id + "\"&&start \"\" \"" + revitExe + "\" /nosplash\"";
        }
        static XElement E(string name, params object[] content)
        {
            return new XElement(XName.Get(name, "http://schemas.microsoft.com/windows/2004/02/mit/task"), content);
        }
        XElement Definition(string revitExe)
        {
            return E("Task", new XAttribute("version", "1.2"),
                E("RegistrationInfo", E("Description", "Quick Export: " + Name)),
                E("Triggers", E("CalendarTrigger",
                    E("StartBoundary", DateTime.Today.ToString("yyyy-MM-dd") + "T" + Time + ":00"), E("Enabled", true),
                    E("ScheduleByWeek", E("WeeksInterval", 1), E("DaysOfWeek", AllDays.Where(Days.Contains).Select(d => E(d)))))),
                E("Principals", E("Principal", new XAttribute("id", "Author"),
                    E("UserId", Environment.UserDomainName + "\\" + Environment.UserName),
                    E("LogonType", "InteractiveToken"), E("RunLevel", "LeastPrivilege"))),
                E("Settings", E("DisallowStartIfOnBatteries", false), E("StopIfGoingOnBatteries", false)),
                E("Actions", new XAttribute("Context", "Author"),
                    E("Exec", E("Command", "cmd.exe"), E("Arguments", Arguments(revitExe)))));
        }
        static bool Schtasks(string arguments, out string message)
        {
            ProcessStartInfo info = new ProcessStartInfo("schtasks.exe", arguments);
            info.UseShellExecute = false; info.CreateNoWindow = true;
            info.RedirectStandardOutput = info.RedirectStandardError = true;
            using (Process process = Process.Start(info))
            {
                System.Threading.Tasks.Task<string> output = process.StandardOutput.ReadToEndAsync();
                message = process.StandardError.ReadToEnd() + output.Result;
                process.WaitForExit();
                return process.ExitCode == 0;
            }
        }
    }

    public class ScheduleForm : WF.Form
    {
        public ScheduleForm(Job job, string revitExe)
        {
            Text = "Auto Schedule";
            Font = System.Drawing.SystemFonts.MessageBoxFont;
            AutoSize = true;
            AutoSizeMode = WF.AutoSizeMode.GrowAndShrink;
            FormBorderStyle = WF.FormBorderStyle.FixedDialog;
            StartPosition = WF.FormStartPosition.CenterScreen;
            MaximizeBox = MinimizeBox = false;
            WF.FlowLayoutPanel page = Row();
            page.FlowDirection = WF.FlowDirection.TopDown;
            page.Padding = new WF.Padding(12);
            Controls.Add(page);

            bool on = job.IsOn;
            page.Controls.Add(Label("Model:  " + job.Name));
            page.Controls.Add(Label(on ? "Automatic export is ON." : "Automatic export is off."));
            List<WF.CheckBox> kinds = Boxes(page, Job.AllKinds, new[] { "Schedules to CSV", "Sheets to PDF", "Health report" }, job.Kinds);
            List<WF.CheckBox> days = Boxes(page, Job.AllDays, Job.AllDays.Select(d => d.Substring(0, 3)).ToArray(), job.Days);
            WF.DateTimePicker time = new WF.DateTimePicker();
            time.Format = WF.DateTimePickerFormat.Custom;
            time.CustomFormat = "HH:mm";
            time.ShowUpDown = true;
            time.Width = 80;
            time.Value = DateTime.Today + TimeSpan.Parse(job.Time);
            WF.FlowLayoutPanel row = Row();
            row.Controls.Add(Label("Time"));
            row.Controls.Add(time);
            page.Controls.Add(row);
            page.Controls.Add(Label("The PC must be on and awake, with you logged in to Windows and Revit signed in.\n"
                + "Sync and close this model in your own Revit before that time."));

            row = Row();
            row.Controls.Add(Button("Save schedule", delegate
            {
                job.Kinds = Ticked(kinds);
                job.Days = Ticked(days);
                job.Time = time.Value.ToString("HH':'mm");
                if (job.Kinds.Count == 0 || job.Days.Count == 0) throw new Exception("Tick at least one export and one day.");
                job.TurnOn(revitExe);
            }));
            WF.Button off = Button("Turn off", delegate { job.TurnOff(); });
            off.Enabled = on;
            row.Controls.Add(off);
            row.Controls.Add(Button("Cancel", delegate { }));
            page.Controls.Add(row);
        }

        static WF.FlowLayoutPanel Row()
        {
            WF.FlowLayoutPanel row = new WF.FlowLayoutPanel();
            row.AutoSize = true;
            row.WrapContents = false;
            return row;
        }
        static WF.Label Label(string text)
        {
            WF.Label label = new WF.Label();
            label.Text = text;
            label.AutoSize = true;
            label.UseMnemonic = false;
            label.Margin = new WF.Padding(3, 6, 3, 6);
            return label;
        }
        static List<WF.CheckBox> Boxes(WF.Control page, string[] values, string[] texts, List<string> ticked)
        {
            WF.FlowLayoutPanel row = Row();
            List<WF.CheckBox> boxes = values.Select((value, i) => new WF.CheckBox
                { Text = texts[i], Tag = value, AutoSize = true, Checked = ticked.Contains(value) }).ToList();
            row.Controls.AddRange(boxes.ToArray());
            page.Controls.Add(row);
            return boxes;
        }
        static List<string> Ticked(List<WF.CheckBox> boxes)
        {
            return boxes.Where(b => b.Checked).Select(b => (string)b.Tag).ToList();
        }
        WF.Button Button(string text, Action action)
        {
            WF.Button button = new WF.Button();
            button.Text = text;
            button.AutoSize = true;
            button.Click += delegate
            {
                try { action(); Close(); }
                catch (Exception error) { WF.MessageBox.Show(this, error.Message, Text); }
            };
            return button;
        }
    }

    // Runs in the Revit that Windows started: open, export, close unsaved, quit.
    public class ScheduledRun
    {
        const int LimitMinutes = 120;
        static readonly Mutex OneAtATime = new Mutex(false, "QuickExport.Scheduled");
        readonly string id;
        Job job;
        string current = "starting Revit";
        System.Threading.Timer watchdog;
        DateTime signInUntil = DateTime.MaxValue;
        public ScheduledRun(string id) { this.id = id; }

        public void Start(UIControlledApplication app)
        {
            // Closes this Revit when time is up, even if a pop-up blocks it.
            watchdog = new System.Threading.Timer(delegate
            {
                try { if (current != null) Names.Log("STOPPED after " + LimitMinutes + " minutes, while " + current); }
                finally { Process.GetCurrentProcess().Kill(); }
            });
            Limit(LimitMinutes);
            app.Idling += OnIdling;
        }
        void Limit(int minutes) { watchdog.Change(TimeSpan.FromMinutes(minutes), Timeout.InfiniteTimeSpan); }

        void OnIdling(object sender, IdlingEventArgs args)
        {
            UIApplication ui = (UIApplication)sender;
            try
            {
                if (job == null) job = Job.Load(id);
                if (!Ready()) { Thread.Sleep(200); args.SetRaiseWithoutDelay(); return; }
                ui.Idling -= OnIdling;
                ui.DialogBoxShowing += OnDialog;
                ui.Application.FailuresProcessing += OnFailures;
                try { Export(ui.Application); }
                finally { OneAtATime.ReleaseMutex(); }
            }
            catch (Exception error)
            {
                ui.Idling -= OnIdling;
                Names.Log("FAILED " + (job == null ? id : job.Name) + ", while " + current + ": " + error.Message);
            }
            current = null;
            Limit(1);       // if Revit does not close by itself
            RevitCommandId exit = RevitCommandId.LookupPostableCommandId(PostableCommand.ExitRevit);
            if (ui.CanPostCommand(exit)) ui.PostCommand(exit);
        }

        bool Ready()
        {
            if (job.IsCloud && !RevitApp.IsLoggedIn)
            {
                // Revit signs in by itself shortly after it starts.
                if (signInUntil == DateTime.MaxValue) signInUntil = DateTime.Now.AddMinutes(1);
                if (DateTime.Now < signInUntil) return false;
                throw new Exception("Revit is not signed in to Autodesk. Start Revit and sign in.");
            }
            try { if (OneAtATime.WaitOne(0)) { Limit(LimitMinutes); return true; } }
            catch (AbandonedMutexException) { Limit(LimitMinutes); return true; }
            Limit(LimitMinutes);        // another scheduled export is still running
            return false;
        }

        void Export(RevitApp app)
        {
            current = "opening the model";
            OpenOptions options = new OpenOptions();
            ModelPath path;
            // Revit cannot open cloud models detached; they are just never saved.
            if (job.IsCloud) path = ModelPathUtils.ConvertCloudGUIDsToCloudPath(job.Region, new Guid(job.Project), new Guid(job.Model));
            else
            {
                if (!File.Exists(job.Model)) throw new Exception("File not found: " + job.Model);
                path = ModelPathUtils.ConvertUserVisiblePathToModelPath(job.Model);
                if (BasicFileInfo.Extract(job.Model).IsWorkshared)
                    options.DetachFromCentralOption = DetachFromCentralOption.DetachAndPreserveWorksets;
            }
            options.SetOpenWorksetsConfiguration(new WorksetConfiguration(WorksetConfigurationOption.OpenAllWorksets));
            Document doc = app.OpenDocumentFile(path, options);
            try
            {
                foreach (string kind in job.Kinds)
                {
                    current = "exporting " + kind;
                    try { Names.Log("OK " + job.Name + ": " + new Exporter().Run(doc, kind)); }
                    catch (Exception error) { Names.Log("FAILED " + job.Name + ", " + kind + ": " + error.Message); }
                }
            }
            finally { current = "closing the model"; doc.Close(false); }     // false = do not save
        }

        // Nobody is there to answer. 1002 = ignore missing links, 1 = OK.
        static void OnDialog(object sender, DialogBoxShowingEventArgs args)
        {
            args.OverrideResult(args.DialogId == "TaskDialog_Unresolved_References" ? 1002 : 1);
            Names.Log("Closed a Revit pop-up: " + args.DialogId);
        }
        static void OnFailures(object sender, FailuresProcessingEventArgs args)
        {
            args.GetFailuresAccessor().DeleteAllWarnings();
        }
    }

    public static class Names
    {
        public static string Root
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Revit Exports"); }
        }
        public static void Log(string text)
        {
            Directory.CreateDirectory(Root);
            File.AppendAllText(Path.Combine(Root, "Schedule log.txt"), DateTime.Now.ToString("yyyy-MM-dd HH:mm") + "  "
                + text.Replace("\n\n", "\n").Replace("\n", "\r\n    ") + "\r\n");
        }
        // Text that Windows accepts as a file name, never the same one twice.
        public static string Unique(string text, HashSet<string> used)
        {
            string start = new string(text.Select(c => c < 32 || "\\/:*?\"<>|".IndexOf(c) >= 0 ? '_' : c).ToArray());
            if (start.Length > 80) start = start.Substring(0, 80);
            start = start.Trim(' ', '.');
            if (start.Length == 0) start = "unnamed";
            string name = start;
            for (int n = 2; !used.Add(name.ToLowerInvariant()); n++) name = start + " (" + n + ")";
            return name;
        }
    }
}
'@
$manifest = @'
<?xml version="1.0" encoding="utf-8"?>
<RevitAddIns>
  <AddIn Type="Application">
    <Name>Quick Export</Name>
    <Assembly>QuickExport\QuickExport.dll</Assembly>
    <AddInId>b3a1c7de-52f4-4c1e-8a86-2f9d0e6b7c44</AddInId>
    <FullClassName>QuickExport.App</FullClassName>
    <VendorId>QEXP</VendorId>
  </AddIn>
</RevitAddIns>
'@
$net = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$found = $false
foreach ($year in 2023..2027) {
    $revit = "$env:ProgramFiles\Autodesk\Revit $year"
    if (-not (Test-Path "$revit\RevitAPI.dll")) { continue }
    $found = $true
    $lines = @('/nologo', '/target:library', '/platform:x64', '/nowarn:1701,1702')
    if ($year -lt 2025) {
        $refs = 'System.dll', 'System.Core.dll', 'System.Xml.dll', 'System.Xml.Linq.dll', 'System.Drawing.dll', 'System.Windows.Forms.dll', 'WPF\PresentationCore.dll', 'WPF\WindowsBase.dll' | ForEach-Object { "$net\$_" }
    } else {
        # Revit 2025 and later run on the newer .NET that Revit itself installs.
        $major = if ($year -ge 2027) { 10 } else { 8 }
        $lines += '/nostdlib'
        $refs = foreach ($part in 'NETCore', 'WindowsDesktop') {
            $dir = Get-ChildItem "$env:ProgramFiles\dotnet\shared\Microsoft.$part.App" -Directory -Filter "$major.*" -ErrorAction SilentlyContinue |
                Sort-Object { [version]($_.Name -replace '-.*') } | Select-Object -Last 1
            if ($dir) { Get-ChildItem $dir.FullName -Filter *.dll | Where-Object {
                try { [void][Reflection.AssemblyName]::GetAssemblyName($_.FullName); $true } catch { $false } } |
                ForEach-Object { $_.FullName } }
        }
    }
    $addins = "$env:APPDATA\Autodesk\Revit\Addins\$year"
    $work = Join-Path $env:TEMP "QuickExport$year"
    New-Item -ItemType Directory -Force $work, "$addins\QuickExport" | Out-Null
    $lines += "/out:`"$work\QuickExport.dll`""
    $lines += @($refs) + "$revit\RevitAPI.dll" + "$revit\RevitAPIUI.dll" | ForEach-Object { "/reference:`"$_`"" }
    $lines += "`"$work\QuickExport.cs`""
    Set-Content "$work\QuickExport.cs" $code -Encoding UTF8
    Set-Content "$work\build.rsp" $lines -Encoding UTF8
    & "$net\csc.exe" /noconfig "@$work\build.rsp"
    if ($LASTEXITCODE -ne 0) { Write-Host "Revit ${year}: could NOT be built. Copy the red or error text above." -ForegroundColor Red; continue }
    try {
        Copy-Item "$work\QuickExport.dll" "$addins\QuickExport\" -Force -ErrorAction Stop
        Set-Content "$addins\QuickExport.addin" $manifest -Encoding UTF8 -ErrorAction Stop
        Write-Host "Revit ${year}: Quick Export is installed. Start Revit and choose Always Load." -ForegroundColor Green
    } catch { Write-Host "Revit ${year}: close Revit, then paste this again. $_" -ForegroundColor Red }
}
if (-not $found) { Write-Host "No Revit 2023-2027 was found in $env:ProgramFiles\Autodesk." -ForegroundColor Red }
}
