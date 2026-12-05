// Revit entry point: the "JR Tools" ribbon tab and its commands.
using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows.Media.Imaging;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using JRTools.UI;

namespace JRTools
{
    public class App : IExternalApplication
    {
        public const string Tab = "JR Tools";

        public Result OnStartup(UIControlledApplication application)
        {
            try
            {
                application.CreateRibbonTab(Tab);
            }
            catch (Exception)
            {
                // tab already there
            }
            string dll = Assembly.GetExecutingAssembly().Location;
            RibbonPanel export = application.CreateRibbonPanel(Tab, "Export & Print");
            Add(export, "JRBatchExport", "Batch\nExport", typeof(BatchExportCommand), dll,
                "batch_export", "PDF, DWG and print from many models in one go - models open in the "
                + "background (ACC or .rvt), links and sheet sets chosen, file names from parameters, "
                + "live preview.");
            Add(export, "JRQuickPrint", "Quick\nPrint", typeof(QuickPrintCommand), dll,
                "quick_print", "Tick models and print with your last printer, print setting, copies, "
                + "sheet sets and links.");
            RibbonPanel help = application.CreateRibbonPanel(Tab, "JR Tools");
            Add(help, "JRLicence", "Licence", typeof(LicenceCommand), dll, "licence",
                "Product key, days left and this PC's Machine ID.");
            return Result.Succeeded;
        }

        public Result OnShutdown(UIControlledApplication application)
        {
            return Result.Succeeded;
        }

        static void Add(RibbonPanel panel, string name, string text, Type command, string dll,
                        string icon, string tip)
        {
            var data = new PushButtonData(name, text, dll, command.FullName)
            {
                ToolTip = tip,
                LargeImage = Icon(icon, 32),
                Image = Icon(icon, 16)
            };
            panel.AddItem(data);
        }

        static BitmapSource Icon(string name, int size)
        {
            try
            {
                string resource = string.Format("JRTools.Resources.{0}_{1}.png", name, size);
                Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(resource);
                if (stream == null)
                    return null;
                var image = new BitmapImage();
                image.BeginInit();
                image.StreamSource = stream;
                image.CacheOption = BitmapCacheOption.OnLoad;
                image.EndInit();
                image.Freeze();
                return image;
            }
            catch (Exception)
            {
                return null;
            }
        }
    }

    static class Run
    {
        /// <summary>Licence check, error trap and Revit window owner for a command.</summary>
        public static Result Safely(ExternalCommandData data, ref string message, Func<Result> body)
        {
            try
            {
                Ui.RevitWindow = data.Application.MainWindowHandle;
            }
            catch (Exception)
            {
            }
            Quiet.UiApp = data.Application;
            Quiet.Reset();
            try
            {
                if (!LicenceWindow.Ensure())
                    return Result.Cancelled;
                return body();
            }
            catch (Exception error)
            {
                TaskDialog dialog = new TaskDialog("JR Tools")
                {
                    MainInstruction = "JR Tools stopped with an error",
                    MainContent = error.Message,
                    ExpandedContent = error.ToString()
                };
                dialog.Show();
                return Result.Failed;
            }
        }

        public static void Report(System.Collections.Generic.List<ModelResult> results,
                                  ExportSettings settings, string linkText, string revit)
        {
            string text = Sheets.Report(results, settings, linkText, revit);
            string saved = null;
            if (!string.IsNullOrEmpty(settings.Folder))
            {
                try
                {
                    Directory.CreateDirectory(settings.Folder);
                    saved = Path.Combine(settings.Folder, string.Format(
                        "JR Tools report {0:yyyy-MM-dd HHmm}.txt", DateTime.Now));
                    File.WriteAllText(saved, text);
                }
                catch (Exception)
                {
                    saved = null;
                }
            }
            ReportWindow.Show(text, settings.Folder, saved);
        }
    }

    [Transaction(TransactionMode.Manual)]
    public class BatchExportCommand : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            return Run.Safely(data, ref message, () =>
            {
                var app = data.Application.Application;
                var window = new BatchWindow(app);
                if (!window.ShowDialog())
                {
                    window.Opener.CloseAll();
                    return Result.Cancelled;
                }
                BatchResult r = window.Result;
                string linkText = string.Join("; ", window.Docs.Select(p =>
                    ModelRef.Name(p.Key) + ": " + Links.Summary(p.Value, r.Skip)));
                var results = Sheets.Process(r.Models, r.Settings, window.Opener, r.Skip);
                Run.Report(results, r.Settings, linkText,
                           app.VersionName + " (" + app.VersionBuild + ")");
                return Result.Succeeded;
            });
        }
    }

    [Transaction(TransactionMode.Manual)]
    public class QuickPrintCommand : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            return Run.Safely(data, ref message, () =>
            {
                var app = data.Application.Application;
                bool change;
                var models = QuickPrint.Pick(app, out change);
                if (change)
                {
                    string inner = "";
                    return new BatchExportCommand().Execute(data, ref inner, null);
                }
                if (models == null)
                    return Result.Cancelled;
                ExportSettings settings = QuickPrint.LastSettings();
                var skip = Links.Off();
                var results = Sheets.Process(models, settings, new Opener(app), skip);
                Run.Report(results, settings, skip.Count > 0 ? "not loaded: " + string.Join(", ", skip)
                           : "all", app.VersionName + " (" + app.VersionBuild + ")");
                return Result.Succeeded;
            });
        }
    }

    [Transaction(TransactionMode.ReadOnly)]
    public class LicenceCommand : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            try
            {
                Ui.RevitWindow = data.Application.MainWindowHandle;
            }
            catch (Exception)
            {
            }
            LicenceWindow.Show();
            return Result.Succeeded;
        }
    }
}
