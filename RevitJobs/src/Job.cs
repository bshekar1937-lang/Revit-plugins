// Jobs, their results and where both are kept. No Revit API here.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Text;

namespace RevitJobs
{
    /// <summary>A task as shown in the window; the work is in Tasks.cs.</summary>
    public class TaskInfo
    {
        public string Id, Name, Description;

        public static readonly TaskInfo[] All =
        {
            new TaskInfo { Id = "export_schedules", Name = "Export schedules to CSV",
                Description = "One CSV file per schedule" },
            new TaskInfo { Id = "export_sheets_pdf", Name = "Export sheets to PDF",
                Description = "One PDF per sheet, named by number and name" },
            new TaskInfo { Id = "health_report", Name = "Model health report",
                Description = "Warnings, unused views, CAD imports and more" }
        };

        public static string NameOf(string id) =>
            All.FirstOrDefault(t => t.Id == id)?.Name ?? id;
    }

    /// <summary>A file (Path) or an ACC cloud model (the ids).</summary>
    [DataContract]
    public class Model
    {
        [DataMember(Name = "name")] public string Name;
        [DataMember(Name = "path")] public string Path;
        [DataMember(Name = "region")] public string Region;
        [DataMember(Name = "project")] public string Project;
        [DataMember(Name = "model")] public string Id;
        [DataMember(Name = "year")] public string Year;

        public bool IsCloud => !string.IsNullOrEmpty(Id);
        public string Key => (IsCloud ? Id : Path ?? "").ToLowerInvariant();
        public string Label => IsCloud ? Name : Path;
        public string Title => System.IO.Path.GetFileNameWithoutExtension(
            Label.Substring(Label.LastIndexOfAny(new[] { '/', '\\' }) + 1));

        public static Model FromFile(string path) =>
            new Model { Name = System.IO.Path.GetFileName(path), Path = path };
    }

    [DataContract]
    public class Job
    {
        public const string Off = "off", Daily = "daily", Weekly = "weekly";

        [DataMember(Name = "id")] public string Id = "";
        [DataMember(Name = "name")] public string Name = "New job";
        [DataMember(Name = "models")] public List<Model> Models = new List<Model>();
        [DataMember(Name = "tasks")] public List<string> Tasks = new List<string>();
        [DataMember(Name = "output")] public string Output = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Revit Jobs");
        [DataMember(Name = "minutes")] public int Minutes = 120;
        [DataMember(Name = "mode")] public string Mode = Off;
        [DataMember(Name = "time")] public string Time = "20:00";
        [DataMember(Name = "days")] public List<string> Days = new List<string>();

        /// <summary>Shown in the list of jobs.</summary>
        public override string ToString() =>
            Mode == Off ? Name : Name + "  (" + Time + ")";

        /// <summary>What must be fixed before the job can be saved.</summary>
        public List<string> Problems(string year)
        {
            var problems = new List<string>();
            if (Name.Trim().Length == 0) problems.Add("Give the job a name.");
            if (Models.Count == 0) problems.Add("Add at least one model.");
            if (Tasks.Count == 0) problems.Add("Tick at least one task.");
            if (Output.Trim().Length == 0) problems.Add("Choose an output folder.");
            if (Mode == Weekly && Days.Count == 0)
                problems.Add("Tick at least one day of the week.");
            // Revit only opens cloud models saved in its own version.
            foreach (var model in Models.Where(m => m.IsCloud && m.Year != year))
                problems.Add(model.Name + " was added with Revit " + model.Year
                    + ", but this is Revit " + year + ".");
            return problems;
        }

        /// <summary>New folder per model and run: nothing is overwritten.</summary>
        public string CreateOutputFolder(Model model, DateTime time)
        {
            var start = Path.Combine(Output, Names.Safe(model.Title),
                time.ToString("yyyy-MM-dd_HHmmss"));
            var folder = start;
            for (var number = 2; Directory.Exists(folder); number++)
                folder = start + " (" + number + ")";
            Directory.CreateDirectory(folder);
            return folder;
        }
    }

    [DataContract]
    public class RunResult
    {
        [DataMember(Name = "job")] public string Job;
        [DataMember(Name = "started")] public string Started;
        [DataMember(Name = "process")] public int ProcessId;
        [DataMember(Name = "finished")] public bool Finished;
        [DataMember(Name = "error")] public string Error = "";
        [DataMember(Name = "current")] public string Current = "";
        [DataMember(Name = "models")]
        public List<ModelResult> Models = new List<ModelResult>();

        public string Status
        {
            get
            {
                if (Error.Length > 0) return "Failed";
                if (!Finished) return IsRunning() ? "Running" : "Interrupted";
                var steps = Models.SelectMany(m => m.Steps).ToList();
                if (steps.All(s => s.Status == Step.Failed)) return "Failed";
                return Models.Any(m => m.Error.Length > 0)
                    || steps.Any(s => s.Status != Step.Ok)
                    ? "Finished with problems" : "Success";
            }
        }

        private bool IsRunning()
        {
            try
            {
                using (var process = Process.GetProcessById(ProcessId))
                    return !process.HasExited && process.StartTime
                        <= DateTime.ParseExact(Started, Store.TimeFormat, null).AddSeconds(1);
            }
            catch (Exception)
            {
                return false;       // no such process any more
            }
        }

        public string Describe()
        {
            var text = new StringBuilder();
            text.AppendLine(Job + " - " + Status);
            if (Error.Length > 0) text.AppendLine(Error);
            if (!Finished && Current.Length > 0)
                text.AppendLine((Error.Length > 0 || Status != "Running"
                    ? "Stopped while: " : "Now: ") + Current);
            foreach (var model in Models)
            {
                text.AppendLine().AppendLine(model.Path);
                if (model.Error.Length > 0) text.AppendLine("  FAILED  " + model.Error);
                foreach (var step in model.Steps)
                {
                    text.AppendLine("  " + step.Status.ToUpperInvariant() + "  "
                        + TaskInfo.NameOf(step.Task) + ": " + step.Message);
                    foreach (var problem in step.Problems)
                        text.AppendLine("      - " + problem);
                }
                foreach (var note in model.Notes) text.AppendLine("  Note: " + note);
                if (model.Output.Length > 0) text.AppendLine("  Files: " + model.Output);
            }
            return text.ToString().TrimEnd();
        }
    }

    [DataContract]
    public class ModelResult
    {
        public Model Model;         // not written to the file
        [DataMember(Name = "path")] public string Path;
        [DataMember(Name = "error")] public string Error = "";
        [DataMember(Name = "output")] public string Output = "";
        [DataMember(Name = "steps")] public List<Step> Steps = new List<Step>();
        [DataMember(Name = "notes")] public List<string> Notes = new List<string>();
    }

    [DataContract]
    public class Step
    {
        public const string Ok = "ok", Failed = "failed", Partial = "problems";

        [DataMember(Name = "task")] public string Task;
        [DataMember(Name = "status")] public string Status = Ok;
        [DataMember(Name = "message")] public string Message = "";
        [DataMember(Name = "problems")]
        public List<string> Problems = new List<string>();
    }

    /// <summary>Jobs and results as files in %LOCALAPPDATA%\RevitJobs.</summary>
    public static class Store
    {
        public const string TimeFormat = "yyyy-MM-dd HH:mm:ss";

        public static string Folder = Path.Combine(Environment.GetFolderPath(
            Environment.SpecialFolder.LocalApplicationData), "RevitJobs");

        private static string Sub(string name) =>
            Directory.CreateDirectory(Path.Combine(Folder, name)).FullName;

        private static string JobPath(string id) =>
            Path.Combine(Sub("addin-jobs"), id + ".json");

        public static List<Job> Jobs() => ReadAll<Job>(Sub("addin-jobs"))
            .OrderBy(j => j.Name, StringComparer.CurrentCultureIgnoreCase).ToList();

        public static Job LoadJob(string id) => Read<Job>(JobPath(id));

        public static void SaveJob(Job job)
        {
            if (job.Id.Length == 0)
            {
                // Used in a command line, so plain letters and digits only.
                var slug = new string(job.Name.Select(c => c < 128
                    && char.IsLetterOrDigit(c) ? c : '-').Take(30).ToArray()).Trim('-');
                job.Id = slug + "-" + Guid.NewGuid().ToString("N").Substring(0, 6);
            }
            Write(JobPath(job.Id), job);
        }

        public static void DeleteJob(string id) => File.Delete(JobPath(id));

        /// <summary>Path for a new result; names sort by time.</summary>
        public static string NewResultPath() => Path.Combine(Sub("addin-runs"),
            DateTime.Now.ToString("yyyyMMdd-HHmmss-fff") + ".json");

        public static List<RunResult> Results() =>
            ReadAll<RunResult>(Sub("addin-runs")).Take(200).ToList();

        private static IEnumerable<T> ReadAll<T>(string folder) where T : class =>
            Directory.GetFiles(folder, "*.json").OrderByDescending(p => p)
                .Select(path =>
                {
                    try { return Read<T>(path); }
                    catch (Exception) { return null; }  // damaged, or being written
                }).Where(value => value != null);

        public static T Read<T>(string path)
        {
            using (var stream = new MemoryStream(File.ReadAllBytes(path)))
                return (T)new DataContractJsonSerializer(typeof(T)).ReadObject(stream);
        }

        public static string ToText<T>(T value)
        {
            using (var stream = new MemoryStream())
            {
                new DataContractJsonSerializer(typeof(T)).WriteObject(stream, value);
                return Encoding.UTF8.GetString(stream.ToArray());
            }
        }

        public static void Write<T>(string path, T value)
        {
            // Written beside the old file and swapped in, so nobody reads half a
            // file. Someone may be reading it right now: then try again shortly.
            for (var attempt = 0; ; attempt++)
            {
                try
                {
                    File.WriteAllText(path + ".tmp", ToText(value));
                    if (File.Exists(path)) File.Replace(path + ".tmp", path, null);
                    else File.Move(path + ".tmp", path);
                    return;
                }
                catch (IOException) when (attempt < 40)
                {
                    System.Threading.Thread.Sleep(50);
                }
            }
        }
    }

    public static class Names
    {
        // Listed here because the .NET list differs between systems.
        private const string Forbidden = "\\/:*?\"<>|";

        /// <summary>Text usable as a Windows file or folder name.</summary>
        public static string Safe(string text)
        {
            var name = new string(text.Select(c =>
                c < 32 || Forbidden.IndexOf(c) >= 0 ? '_' : c).ToArray());
            name = name.Trim(' ', '.');
            if (name.Length > 80) name = name.Substring(0, 80).Trim(' ', '.');
            return name.Length == 0 ? "unnamed" : name;
        }

        /// <summary>As Safe, but never the same name twice.</summary>
        public static string Unique(string text, HashSet<string> used)
        {
            var start = Safe(text);
            var name = start;
            for (var number = 2; !used.Add(name.ToLowerInvariant()); number++)
                name = start + " (" + number + ")";
            return name;
        }
    }
}
