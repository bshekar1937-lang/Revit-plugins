// Runs one job inside Revit. Models it opens are closed WITHOUT SAVING OR
// SYNCING. A model the user already has open is used as it is and left open.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using Autodesk.Revit.ApplicationServices;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Events;
using Autodesk.Revit.UI;
using Autodesk.Revit.UI.Events;

namespace RevitJobs
{
    internal class Runner
    {
        private readonly UIApplication _ui;
        private readonly Job _job;
        private readonly RunResult _result;
        private readonly string _resultPath;
        private readonly bool _unattended;
        private readonly DateTime _started = DateTime.Now;
        private ModelResult _model;

        public Runner(UIApplication ui, Job job, RunResult result, string resultPath,
            bool unattended)
        {
            _ui = ui;
            _job = job;
            _result = result;
            _resultPath = resultPath;
            _unattended = unattended;
        }

        public static RunResult NewResult(string jobName) => new RunResult
        {
            Job = jobName,
            Started = DateTime.Now.ToString(Store.TimeFormat),
            ProcessId = Process.GetCurrentProcess().Id
        };

        /// <summary>How to find this document again, or null if it is not saved
        /// anywhere, is a family or is detached.</summary>
        public static Model Identify(Document doc, string year)
        {
            if (doc == null || doc.IsFamilyDocument || doc.IsLinked) return null;
            if (doc.IsModelInCloud)
            {
                var cloud = doc.GetCloudModelPath();
                var name = ModelPathUtils.ConvertModelPathToUserVisiblePath(cloud);
                return new Model
                {
                    Name = string.IsNullOrEmpty(name) ? doc.Title : name,
                    Region = cloud.Region,
                    Project = cloud.GetProjectGUID().ToString(),
                    Id = cloud.GetModelGUID().ToString(),
                    Year = year
                };
            }
            if (string.IsNullOrEmpty(doc.PathName)) return null;
            // A local copy goes stale, so a job uses the central file instead.
            var central = doc.IsWorkshared && !doc.IsDetached
                ? doc.GetWorksharingCentralModelPath() : null;
            return Model.FromFile(central == null || central.Empty ? doc.PathName
                : ModelPathUtils.ConvertModelPathToUserVisiblePath(central));
        }

        public void Run()
        {
            if (_unattended)
            {
                _ui.DialogBoxShowing += OnDialog;
                _ui.Application.FailuresProcessing += OnFailures;
            }
            try
            {
                foreach (var model in _job.Models) RunModel(model);
            }
            catch (Exception error)
            {
                _result.Error = FirstLine(error);
            }
            finally
            {
                if (_unattended)
                {
                    _ui.DialogBoxShowing -= OnDialog;
                    _ui.Application.FailuresProcessing -= OnFailures;
                }
            }
            _result.Finished = true;
            Save("");
        }

        private void Save(string current)
        {
            _result.Current = current;
            Store.Write(_resultPath, _result);
        }

        private static string FirstLine(Exception error)
        {
            var text = error.Message.Trim();
            return text.Length == 0 ? error.GetType().Name : text.Split('\r', '\n')[0];
        }

        private void RunModel(Model model)
        {
            _model = new ModelResult { Model = model, Path = model.Label };
            _result.Models.Add(_model);
            Save("opening " + model.Title);
            Document opened = null;
            try
            {
                var doc = _ui.Application.Documents.Cast<Document>().FirstOrDefault(d =>
                    Identify(d, _ui.Application.VersionNumber)?.Key == model.Key);
                if (doc != null)
                    _model.Notes.Add("Used the model open in Revit, as it was on screen.");
                else
                    doc = opened = model.IsCloud ? OpenCloud(model) : OpenFile(model.Path);
                _model.Output = _job.CreateOutputFolder(model, _started);
                foreach (var id in _job.Tasks) RunTask(doc, id);
            }
            catch (Exception error)
            {
                _model.Error = FirstLine(error);
            }
            finally
            {
                try
                {
                    opened?.Close(false);       // false = do not save
                }
                catch (Exception error)
                {
                    _model.Notes.Add("Closing: " + FirstLine(error));
                }
            }
            Save("");
        }

        private void RunTask(Document doc, string id)
        {
            var step = new Step { Task = id };
            Save(_model.Model.Title + " - " + TaskInfo.NameOf(id));
            try
            {
                step.Message = Tasks.Run(id, doc, _model, step);
                if (step.Problems.Count > 0) step.Status = Step.Partial;
            }
            catch (Exception error)
            {
                step.Status = Step.Failed;
                step.Message = FirstLine(error);
            }
            _model.Steps.Add(step);
        }

        private static WorksetConfiguration AllWorksets() =>
            new WorksetConfiguration(WorksetConfigurationOption.OpenAllWorksets);

        private Document OpenCloud(Model model)
        {
            if (!Application.IsLoggedIn)
                throw new Exception("Revit is not signed in to Autodesk. Sign in to "
                    + "Revit, then run the job again.");
            // Revit refuses to open cloud models detached. Nothing is changed,
            // synced or saved, so the model on ACC stays as it is.
            var options = new OpenOptions();
            options.SetOpenWorksetsConfiguration(AllWorksets());
            return _ui.Application.OpenDocumentFile(
                ModelPathUtils.ConvertCloudGUIDsToCloudPath(model.Region,
                    new Guid(model.Project), new Guid(model.Id)), options);
        }

        private Document OpenFile(string path)
        {
            if (!File.Exists(path)) throw new Exception("The file was not found.");
            var info = BasicFileInfo.Extract(path);
            if (int.TryParse(info.Format, out var savedIn)
                && int.TryParse(_ui.Application.VersionNumber, out var year)
                && savedIn != year)
            {
                if (savedIn > year)
                    throw new Exception("Saved in Revit " + savedIn
                        + ", but the job uses Revit " + year + ".");
                _model.Notes.Add("Saved in Revit " + savedIn + "; upgraded to "
                    + year + " in memory only. The file itself is unchanged.");
            }
            var options = new OpenOptions();
            if (info.IsWorkshared)
            {
                options.DetachFromCentralOption =
                    DetachFromCentralOption.DetachAndPreserveWorksets;
                options.SetOpenWorksetsConfiguration(AllWorksets());
            }
            return _ui.Application.OpenDocumentFile(
                ModelPathUtils.ConvertUserVisiblePathToModelPath(path), options);
        }

        // In a scheduled run nobody is there to answer pop-ups. Answering is safe
        // because nothing is saved; each one is listed in the result.
        private void OnDialog(object sender, DialogBoxShowingEventArgs args)
        {
            // 1002 = "Ignore and continue opening the project", 1 = OK
            args.OverrideResult(
                args.DialogId == "TaskDialog_Unresolved_References" ? 1002 : 1);
            _model?.Notes.Add("Revit pop-up closed automatically: "
                + (string.IsNullOrEmpty(args.DialogId) ? "unknown" : args.DialogId));
        }

        private static void OnFailures(object sender, FailuresProcessingEventArgs args)
        {
            args.GetFailuresAccessor().DeleteAllWarnings();
        }
    }
}
