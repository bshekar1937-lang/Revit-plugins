// The add-in's entry points: the ribbon button, and scheduled runs.
using System;
using System.Diagnostics;
using System.Threading;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using Autodesk.Revit.UI.Events;
using Application = Autodesk.Revit.ApplicationServices.Application;

namespace RevitJobs
{
    public class App : IExternalApplication
    {
        private const int SignInSeconds = 60, CloseSeconds = 60;
        private static readonly Mutex OneAtATime = new Mutex(false, "RevitJobs.Scheduled");
        private string _jobId;
        private Job _job;
        private RunResult _result;
        private string _resultPath;
        private Watchdog _watchdog;
        private DateTime _signInDeadline = DateTime.MaxValue;

        public Result OnStartup(UIControlledApplication app)
        {
            var button = new PushButtonData("RevitJobs", "Revit\nJobs",
                typeof(App).Assembly.Location, typeof(OpenWindow).FullName)
            {
                ToolTip = "Export schedules and PDFs or check models, now or on a schedule.",
                AvailabilityClassName = typeof(OpenWindow).FullName,
                LargeImage = Icon(32),
                Image = Icon(16)
            };
            app.CreateRibbonPanel("Revit Jobs").AddItem(button);

            // Only set when Windows started this Revit for a scheduled job.
            _jobId = Environment.GetEnvironmentVariable(Schedule.Variable);
            if (!string.IsNullOrEmpty(_jobId)) StartScheduled(app);
            return Result.Succeeded;
        }

        public Result OnShutdown(UIControlledApplication app) => Result.Succeeded;

        private void StartScheduled(UIControlledApplication app)
        {
            _resultPath = Store.NewResultPath();
            _result = Runner.NewResult(_jobId);
            _result.Current = "starting Revit";
            try
            {
                _job = Store.LoadJob(_jobId);
                _result.Job = _job.Name;
            }
            catch (Exception error)
            {
                _result.Error = "The job could not be read: " + error.Message;
            }
            Store.Write(_resultPath, _result);
            if (_job == null) return;
            // Started now, so a pop-up while Revit starts cannot block for ever.
            _watchdog = new Watchdog(_result, _resultPath, _job.Minutes);
            app.Idling += OnIdling;
        }

        private void OnIdling(object sender, IdlingEventArgs args)
        {
            if (!Ready())
            {
                Thread.Sleep(200);
                args.SetRaiseWithoutDelay();
                return;
            }
            var ui = (UIApplication)sender;
            ui.Idling -= OnIdling;
            try
            {
                _watchdog.Restart(TimeSpan.FromMinutes(_job.Minutes));
                new Runner(ui, _job, _result, _resultPath, true).Run();
            }
            finally
            {
                OneAtATime.ReleaseMutex();
            }
            _watchdog.Restart(TimeSpan.FromSeconds(CloseSeconds));
            var exit = RevitCommandId.LookupPostableCommandId(PostableCommand.ExitRevit);
            if (ui.CanPostCommand(exit)) ui.PostCommand(exit);
        }

        /// <summary>Signed in if needed, and no other scheduled job running.</summary>
        private bool Ready()
        {
            if (_job.Models.Exists(m => m.IsCloud) && !Application.IsLoggedIn)
            {
                // Revit signs in by itself shortly after starting. If it does
                // not, carry on: the runner reports it for each ACC model.
                if (_signInDeadline == DateTime.MaxValue)
                    _signInDeadline = DateTime.Now.AddSeconds(SignInSeconds);
                if (DateTime.Now < _signInDeadline) return false;
            }
            try
            {
                if (OneAtATime.WaitOne(0)) return true;
            }
            catch (AbandonedMutexException)
            {
                return true;        // the other Revit was closed: ours now
            }
            _watchdog.Restart(TimeSpan.FromMinutes(_job.Minutes));
            return false;
        }

        /// <summary>A white tick on a blue tile.</summary>
        private static ImageSource Icon(int size)
        {
            var visual = new DrawingVisual();
            using (var draw = visual.RenderOpen())
            {
                draw.DrawRoundedRectangle(new SolidColorBrush(
                    System.Windows.Media.Color.FromRgb(0x1F, 0x6F, 0xB5)), null,
                    new Rect(0, 0, size, size), size / 6.0, size / 6.0);
                var pen = new Pen(Brushes.White, size / 8.0);
                var middle = new System.Windows.Point(size * 0.43, size * 0.70);
                draw.DrawLine(pen, new System.Windows.Point(size * 0.22, size * 0.50), middle);
                draw.DrawLine(pen, middle, new System.Windows.Point(size * 0.78, size * 0.30));
            }
            var bitmap = new RenderTargetBitmap(size, size, 96, 96, PixelFormats.Pbgra32);
            bitmap.Render(visual);
            bitmap.Freeze();
            return bitmap;
        }
    }

    /// <summary>Closes this Revit when time is up, even behind a pop-up. Only
    /// used in a Revit that was started for a scheduled job.</summary>
    internal class Watchdog
    {
        private readonly Timer _timer;

        public Watchdog(RunResult result, string path, int minutes)
        {
            _timer = new Timer(_ =>
            {
                try
                {
                    if (!result.Finished)
                    {
                        result.Error = "Stopped at the " + minutes + " minute limit. "
                            + "A pop-up in Revit may have been waiting for an answer.";
                        Store.Write(path, result);
                    }
                }
                finally
                {
                    Process.GetCurrentProcess().Kill();
                }
            });
            Restart(TimeSpan.FromMinutes(minutes));
        }

        public void Restart(TimeSpan limit) => _timer.Change(limit, Timeout.InfiniteTimeSpan);
    }

    [Transaction(TransactionMode.Manual)]
    public class OpenWindow : IExternalCommand, IExternalCommandAvailability
    {
        public bool IsCommandAvailable(UIApplication ui, CategorySet selected) => true;

        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            var ui = data.Application;
            var open = Runner.Identify(ui.ActiveUIDocument?.Document,
                ui.Application.VersionNumber);
            for (var history = false; ; history = true)
            {
                using (var window = new JobsWindow(open, ui.Application.VersionNumber,
                    Process.GetCurrentProcess().MainModule.FileName, history))
                {
                    window.ShowDialog(new Owner(ui.MainWindowHandle));
                    if (window.JobToRun == null) return Result.Succeeded;
                    new Runner(ui, window.JobToRun, Runner.NewResult(window.JobToRun.Name),
                        Store.NewResultPath(), false).Run();
                }
            }
        }

        private class Owner : System.Windows.Forms.IWin32Window
        {
            public Owner(IntPtr handle) { Handle = handle; }
            public IntPtr Handle { get; }
        }
    }
}
