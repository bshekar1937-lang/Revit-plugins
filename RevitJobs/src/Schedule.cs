// Schedules, kept by the Task Scheduler that is part of Windows. At the set time
// it starts Revit with REVIT_JOBS_ID naming the job; App.cs does the rest.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Xml.Linq;

namespace RevitJobs
{
    public static class Schedule
    {
        public const string Variable = "REVIT_JOBS_ID";
        public static readonly string[] Days = { "Monday", "Tuesday", "Wednesday",
            "Thursday", "Friday", "Saturday", "Sunday" };

        public static string TaskName(string jobId) => "RevitJobs\\" + jobId;

        /// <summary>Make Windows match the job: add, change or remove.</summary>
        public static void Apply(Job job, string revitExe)
        {
            if (job.Mode == Job.Off)
            {
                Remove(job.Id);
                return;
            }
            var file = Path.GetTempFileName();
            try
            {
                File.WriteAllText(file, "<?xml version=\"1.0\" encoding=\"UTF-16\"?>\n"
                    + Definition(job, revitExe), Encoding.Unicode);
                if (Run("/create /f /tn \"" + TaskName(job.Id) + "\" /xml \"" + file
                    + "\"", out var message) != 0) throw new Exception(message);
            }
            finally
            {
                File.Delete(file);
            }
        }

        public static bool Exists(string jobId) =>
            Run("/query /tn \"" + TaskName(jobId) + "\"", out _) == 0;

        public static void Remove(string jobId)
        {
            if (!Exists(jobId)) return;
            if (Run("/delete /f /tn \"" + TaskName(jobId) + "\"", out var message) != 0)
                throw new Exception(message);
        }

        /// <summary>Arguments for cmd.exe: set the variable, start Revit, leave.</summary>
        public static string Arguments(string jobId, string revitExe) =>
            "/d /s /c \"set \"" + Variable + "=" + jobId + "\"&&start \"\" \""
            + revitExe + "\" /nosplash\"";

        private static XElement Definition(Job job, string revitExe)
        {
            XNamespace ns = "http://schemas.microsoft.com/windows/2004/02/mit/task";
            XElement E(string name, params object[] content) =>
                new XElement(ns + name, content);
            var repeat = job.Mode == Job.Daily
                ? E("ScheduleByDay", E("DaysInterval", 1))
                : E("ScheduleByWeek", E("WeeksInterval", 1), E("DaysOfWeek",
                    Days.Where(job.Days.Contains).Select(day => E(day))));
            return E("Task", new XAttribute("version", "1.2"),
                E("RegistrationInfo", E("Description", "Revit Jobs: " + job.Name)),
                E("Triggers", E("CalendarTrigger",
                    E("StartBoundary", DateTime.Today.ToString("yyyy-MM-dd")
                        + "T" + job.Time + ":00"),
                    E("Enabled", true), repeat)),
                E("Principals", E("Principal", new XAttribute("id", "Author"),
                    E("UserId", Environment.UserDomainName + "\\" + Environment.UserName),
                    // Revit needs a desktop: only while the user is logged on.
                    E("LogonType", "InteractiveToken"),
                    E("RunLevel", "LeastPrivilege"))),
                E("Settings",
                    E("DisallowStartIfOnBatteries", false),
                    E("StopIfGoingOnBatteries", false)),
                E("Actions", new XAttribute("Context", "Author"),
                    E("Exec", E("Command", "cmd.exe"),
                        E("Arguments", Arguments(job.Id, revitExe)))));
        }

        private static int Run(string arguments, out string message)
        {
            using (var process = Process.Start(new ProcessStartInfo("schtasks.exe", arguments)
            {
                UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true
            }))
            {
                var output = process.StandardOutput.ReadToEndAsync();
                message = process.StandardError.ReadToEnd().Trim();
                if (message.Length == 0) message = output.Result.Trim();
                process.WaitForExit();
                return process.ExitCode;
            }
        }
    }
}
