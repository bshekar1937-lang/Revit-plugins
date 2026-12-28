// Run with:  dotnet run --project tests -f net8.0-windows   (or -f net48)
// On Windows it also creates and deletes a real schedule and drives the window,
// saving pictures of it when a folder is given as argument.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows.Forms;
using RevitJobs;

static class Tests
{
    static readonly string Temp = Path.Combine(Path.GetTempPath(),
        "revit jobs & test " + Guid.NewGuid().ToString("N").Substring(0, 6));
    static readonly Model Cloud = new Model { Name = "Autodesk Docs://Töwer/MEP v1.2.rvt",
        Region = "US", Project = "p", Id = "M-1", Year = "2024" };

    static string _pictures;

    [STAThread]
    static int Main(string[] args)
    {
        var job = Environment.GetEnvironmentVariable(Schedule.Variable);
        if (job != null)                // started by TestCommandLine
        {
            File.WriteAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,
                "seen.txt"), job + " " + string.Join(" ", args));
            return 0;
        }
        Store.Folder = Path.Combine(Temp, "data");
        var tests = new List<Action> { TestNames, TestStore, TestProblems, TestStatus };
        if (Path.DirectorySeparatorChar == '\\')
            tests.AddRange(new Action[] { TestSchedule, TestCommandLine,
                TestWindow });
        _pictures = args.FirstOrDefault();
        var failed = 0;
        foreach (var test in tests)
        {
            try
            {
                test();
                Console.WriteLine("ok      " + test.Method.Name);
            }
            catch (Exception error)
            {
                failed++;
                Console.WriteLine("FAILED  " + test.Method.Name + ": " + error);
            }
        }
        Directory.Delete(Temp, true);
        Console.WriteLine(failed == 0 ? "All passed" : failed + " failed");
        return failed;
    }

    public static void Same(object expected, object actual)
    {
        if (!Equals(expected, actual))
            throw new Exception("expected <" + expected + "> but got <" + actual + ">");
    }

    public static Job NewJob() => new Job
    {
        Name = "Nightly / é", Models = { Cloud, Model.FromFile("C:\\a\\Tower.rvt") },
        Tasks = { "export_schedules" }, Output = Path.Combine(Temp, "out"),
        Mode = Job.Weekly, Time = "06:30", Days = { "Monday", "Friday" }
    };

    static void TestNames()
    {
        var used = new HashSet<string>();
        Same("Trays_ 1_2", Names.Unique("Trays: 1/2", used));
        Same("trays_ 1_2 (2)", Names.Unique("trays* 1/2", used));
        Same("unnamed", Names.Safe(" .. "));
        Same("MEP v1.2", Cloud.Title);
        Same("Tower", Model.FromFile("C:\\a\\Tower.rvt").Title);
    }

    static void TestStore()
    {
        var job = NewJob();
        Store.SaveJob(job);
        Same(true, job.Id.All(c => c == '-' || c < 128 && char.IsLetterOrDigit(c)));
        Same(Store.ToText(job), Store.ToText(Store.LoadJob(job.Id)));
        File.WriteAllText(Path.Combine(Store.Folder, "addin-jobs", "x.json"), "{damaged");
        Same(1, Store.Jobs().Count);
        var time = new DateTime(2026, 1, 2, 3, 4, 5);
        var first = job.CreateOutputFolder(Cloud, time);
        Same(Path.Combine(job.Output, "MEP v1.2", "2026-01-02_030405"), first);
        Same(first + " (2)", job.CreateOutputFolder(Cloud, time));
        Store.DeleteJob(job.Id);
        Same(0, Store.Jobs().Count);
    }

    static void TestProblems()
    {
        Same(0, NewJob().Problems("2024").Count);
        Same(1, NewJob().Problems("2025").Count);       // ACC model from 2024
        Same(4, new Job { Name = " ", Mode = Job.Weekly }.Problems("2024").Count);
    }

    static void TestStatus()
    {
        var run = new RunResult { Job = "J", ProcessId = Process.GetCurrentProcess().Id,
            Started = DateTime.Now.AddSeconds(1).ToString(Store.TimeFormat) };
        Same("Running", run.Status);
        run.Started = "2001-01-01 00:00:00";            // the id now belongs to another
        Same("Interrupted", run.Status);
        run.Finished = true;
        run.Models.Add(new ModelResult { Path = "A", Steps = { new Step { Task = "health_report" } } });
        Same("Success", run.Status);
        run.Models.Add(new ModelResult { Path = "B", Error = "gone" });
        Same("Finished with problems", run.Status);
        Same(true, run.Describe().Contains("OK  Model health report"));
        run.Models.RemoveAt(0);
        Same("Failed", run.Status);
    }

    static void TestSchedule()
    {
        var job = NewJob();
        Store.SaveJob(job);
        Schedule.Apply(job, "C:\\Program Files\\Autodesk\\Revit 2024\\Revit.exe");
        Same(true, Schedule.Exists(job.Id));
        job.Mode = Job.Daily;
        Schedule.Apply(job, "C:\\Revit.exe");           // replace
        Same(true, Schedule.Exists(job.Id));
        job.Mode = Job.Off;
        Schedule.Apply(job, "C:\\Revit.exe");           // remove
        Same(false, Schedule.Exists(job.Id));
        Store.DeleteJob(job.Id);
    }

    static void TestCommandLine()
    {
        // What Windows will run, with a copy of this program in place of Revit
        // (see the start of Main), in a folder with a difficult name.
        var folder = Directory.CreateDirectory(Path.Combine(Temp, "Revit 2024")).FullName;
        foreach (var file in Directory.GetFiles(AppDomain.CurrentDomain.BaseDirectory))
            File.Copy(file, Path.Combine(folder, Path.GetFileName(file)));
        Process.Start(new ProcessStartInfo("cmd.exe",
            Schedule.Arguments("my-job-1", Path.Combine(folder, "Tests.exe")))
            { UseShellExecute = false }).WaitForExit();
        var seen = Path.Combine(folder, "seen.txt");
        for (var i = 0; i < 150 && !File.Exists(seen); i++)
            System.Threading.Thread.Sleep(100);
        System.Threading.Thread.Sleep(1000);            // let the copy end
        Same("my-job-1 /nosplash", File.ReadAllText(seen));
    }

    static void TestWindow() => WindowTest.Run(_pictures);

    static class WindowTest
    {
        static object Call(object target, string name) => target.GetType().GetMethod(name,
            BindingFlags.NonPublic | BindingFlags.Instance).Invoke(target, null);

        static T Field<T>(object target, string name) => (T)target.GetType().GetField(name,
            BindingFlags.NonPublic | BindingFlags.Instance).GetValue(target);

        public static void Run(string pictures)
        {
            Application.EnableVisualStyles();
            using (var window = new JobsWindow(Cloud, "2024", "C:\\Revit.exe", false))
            {
                window.Show();
                Field<List<CheckBox>>(window, "_tasks").ForEach(t => t.Checked = true);
                Field<TextBox>(window, "_name").Text = "Nightly exports";
                Same(true, Call(window, "SaveJob"));
                var list = Field<ListBox>(window, "_jobs");
                Same("Nightly exports", list.GetItemText(list.Items[0]));
                Picture(window, pictures, "jobs");
                var job = Store.Jobs().Single();
                Same("M-1", job.Models.Single().Id);
                Same(3, job.Tasks.Count);
                Same(false, Schedule.Exists(job.Id));
                Call(window, "RunNow");
                Same(job.Id, window.JobToRun.Id);
                Same(false, window.Visible);
            }
            var run = new RunResult { Job = "Nightly exports", Finished = true,
                Started = DateTime.Now.ToString(Store.TimeFormat) };
            run.Models.Add(new ModelResult { Path = Cloud.Name, Output = "C:\\out",
                Steps = { new Step { Task = "export_schedules", Message = "12 schedule(s) exported" } } });
            Store.Write(Store.NewResultPath(), run);
            using (var window = new JobsWindow(null, "2024", "C:\\Revit.exe", true))
            {
                window.Show();
                Same(true, Field<TextBox>(window, "_details").Text.Contains("12 schedule(s)"));
                Picture(window, pictures, "history");
                window.Close();
                Same(false, window.Visible);            // nothing changed: no question
            }
        }

        static void Picture(Form window, string folder, string name)
        {
            Application.DoEvents();
            if (folder == null) return;
            Directory.CreateDirectory(folder);
            using (var bitmap = new Bitmap(window.Width, window.Height))
            {
                window.DrawToBitmap(bitmap, new Rectangle(Point.Empty, window.Size));
                bitmap.Save(Path.Combine(folder, name + ".png"));
            }
        }
    }
}
