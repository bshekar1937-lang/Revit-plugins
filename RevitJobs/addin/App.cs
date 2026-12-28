// Runs inside Revit. Does nothing at all unless Revit was started by the
// Revit Jobs app, which sets one of two environment variables:
//
// REVIT_JOBS_FILE  Run this job. Each model is opened, the ticked tasks are run
//                  on it, and it is closed WITHOUT SAVING OR SYNCING. Workshared
//                  files are opened detached from the central file; Revit does
//                  not allow that for cloud models.
// REVIT_JOBS_PICK  Note every ACC model the user opens in this file, so the app
//                  learns the ids needed to open it again.
using System;
using System.Collections.Generic;
using System.IO;
using Autodesk.Revit.ApplicationServices;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Events;
using Autodesk.Revit.UI;
using Autodesk.Revit.UI.Events;

namespace RevitJobs
{
    public class App : IExternalApplication
    {
        private const int SignInSeconds = 60;
        private readonly List<Model> _picked = new List<Model>();
        private string _jobFile;
        private string _pickFile;
        private DateTime _signInDeadline = DateTime.MaxValue;

        public Autodesk.Revit.UI.Result OnStartup(UIControlledApplication app)
        {
            _jobFile = Environment.GetEnvironmentVariable("REVIT_JOBS_FILE");
            if (!string.IsNullOrEmpty(_jobFile))
                app.Idling += OnIdling;     // first moment Revit is ready
            _pickFile = Environment.GetEnvironmentVariable("REVIT_JOBS_PICK");
            if (!string.IsNullOrEmpty(_pickFile))
                app.ControlledApplication.DocumentOpened += OnOpened;
            return Autodesk.Revit.UI.Result.Succeeded;
        }

        public Autodesk.Revit.UI.Result OnShutdown(UIControlledApplication app)
        {
            return Autodesk.Revit.UI.Result.Succeeded;
        }

        private void OnIdling(object sender, IdlingEventArgs args)
        {
            var ui = (UIApplication)sender;
            if (_jobFile == null) return;
            var job = Job.Load(_jobFile);
            if (job.Models.Exists(m => m.IsCloud) && !Application.IsLoggedIn)
            {
                // Revit signs in by itself shortly after starting.
                if (_signInDeadline == DateTime.MaxValue)
                    _signInDeadline = DateTime.Now.AddSeconds(SignInSeconds);
                if (DateTime.Now < _signInDeadline)
                {
                    System.Threading.Thread.Sleep(200);
                    args.SetRaiseWithoutDelay();
                    return;
                }
            }
            ui.Idling -= OnIdling;
            _jobFile = null;                // never run it twice
            new Runner(ui, job).Run();
            // If Revit does not close by itself, the app closes it.
            var exit = RevitCommandId.LookupPostableCommandId(
                PostableCommand.ExitRevit);
            if (ui.CanPostCommand(exit)) ui.PostCommand(exit);
        }

        private void OnOpened(object sender, DocumentOpenedEventArgs args)
        {
            var doc = args.Document;
            if (doc == null || doc.IsLinked || !doc.IsModelInCloud) return;
            try
            {
                var path = doc.GetCloudModelPath();
                var model = new Model
                {
                    Name = ModelPathUtils.ConvertModelPathToUserVisiblePath(path),
                    Region = path.Region,
                    Project = path.GetProjectGUID().ToString(),
                    Id = path.GetModelGUID().ToString()
                };
                if (string.IsNullOrEmpty(model.Name)) model.Name = doc.Title;
                if (_picked.Exists(m => m.Id == model.Id)) return;
                _picked.Add(model);
                JsonFile.Save(_pickFile, _picked);
            }
            catch (Exception error)
            {
                TaskDialog.Show("Revit Jobs",
                    "This model could not be added: " + error.Message);
            }
        }
    }

    internal class Runner
    {
        private readonly UIApplication _ui;
        private readonly Job _job;
        private readonly Result _result = new Result();
        private ModelResult _model;

        public Runner(UIApplication ui, Job job)
        {
            _ui = ui;
            _job = job;
        }

        public void Run()
        {
            _ui.DialogBoxShowing += OnDialog;
            _ui.Application.FailuresProcessing += OnFailures;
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
                _ui.DialogBoxShowing -= OnDialog;
                _ui.Application.FailuresProcessing -= OnFailures;
            }
            _result.Finished = true;
            Save("");
        }

        private void Save(string current)
        {
            _result.Current = current;
            _result.Save(_job.ResultFile);
        }

        private static string FirstLine(Exception error)
        {
            var text = error.Message.Trim();
            return text.Length == 0 ? error.GetType().Name
                : text.Split('\r', '\n')[0];
        }

        private void RunModel(Model model)
        {
            _model = new ModelResult { Model = model, Path = model.Label };
            _result.Models.Add(_model);
            Save("opening " + model.Title);
            Document doc = null;
            try
            {
                doc = model.IsCloud ? OpenCloud(model) : OpenFile(model.Path);
                _model.Output = _job.CreateOutputFolder(model);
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
                    doc?.Close(false);      // false = do not save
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
            _model.Steps.Add(step);
            Save(_model.Model.Title + " - " + id);
            try
            {
                step.Message = Tasks.Run(id, doc, _model, step);
                if (step.Problems.Count > 0) step.Status = "problems";
            }
            catch (Exception error)
            {
                step.Status = "failed";
                step.Message = FirstLine(error);
            }
        }

        private Document OpenCloud(Model model)
        {
            if (!Application.IsLoggedIn)
                throw new Exception("Revit is not signed in to Autodesk. Start "
                    + "Revit, sign in, close it and run the job again.");
            // Cloud models cannot be opened detached (Revit refuses it).
            // Nothing is changed, synced or saved, so the model stays as it is.
            var options = new OpenOptions();
            options.SetOpenWorksetsConfiguration(new WorksetConfiguration(
                WorksetConfigurationOption.OpenAllWorksets));
            return _ui.Application.OpenDocumentFile(
                ModelPathUtils.ConvertCloudGUIDsToCloudPath(model.Region,
                    new Guid(model.Project), new Guid(model.Id)), options);
        }

        private Document OpenFile(string path)
        {
            if (!File.Exists(path)) throw new Exception("The file was not found.");
            var info = BasicFileInfo.Extract(path);
            var running = _ui.Application.VersionNumber;
            if (int.TryParse(info.Format, out var savedIn)
                && int.TryParse(running, out var year) && savedIn != year)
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
                options.SetOpenWorksetsConfiguration(new WorksetConfiguration(
                    WorksetConfigurationOption.OpenAllWorksets));
            }
            return _ui.Application.OpenDocumentFile(
                ModelPathUtils.ConvertUserVisiblePathToModelPath(path), options);
        }

        // Nobody is there to answer pop-ups. Answering is safe because models
        // are never saved; every answered pop-up is listed in the result.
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
