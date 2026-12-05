// No pop-ups while models are processed. Revit warnings (e.g. "tag host
// missing" after links load / unload) are deleted before Revit shows its
// Messages dialog, errors take Revit's default fix, and any other dialog
// gets its OK / Close / Continue answer. Only switched on while models are
// opened, exported, printed and closed - never while JR Tools' own windows
// or messages are up. Models are closed without saving.
using System;
using System.Collections.Generic;
using System.Linq;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Events;
using Autodesk.Revit.UI;
using Autodesk.Revit.UI.Events;

namespace JRTools
{
    public sealed class Quiet : IDisposable
    {
        public static UIApplication UiApp;
        static int _depth;
        static bool _failures, _dialogs;
        public static int Warnings, Errors;
        public static readonly Dictionary<string, int> Dialogs = new Dictionary<string, int>();

        public static void Reset()
        {
            Warnings = 0;
            Errors = 0;
            Dialogs.Clear();
        }

        public Quiet()
        {
            if (_depth++ > 0 || UiApp == null)
                return;
            try
            {
                UiApp.Application.FailuresProcessing += OnFailures;
                _failures = true;
            }
            catch (Exception)
            {
                _failures = false;
            }
            try
            {
                UiApp.DialogBoxShowing += OnDialog;
                _dialogs = true;
            }
            catch (Exception)
            {
                _dialogs = false;
            }
        }

        public void Dispose()
        {
            if (--_depth > 0 || UiApp == null)
                return;
            if (_failures)
                try { UiApp.Application.FailuresProcessing -= OnFailures; } catch (Exception) { }
            if (_dialogs)
                try { UiApp.DialogBoxShowing -= OnDialog; } catch (Exception) { }
            _failures = _dialogs = false;
        }

        static void OnFailures(object sender, FailuresProcessingEventArgs args)
        {
            try
            {
                FailuresAccessor accessor = args.GetFailuresAccessor();
                var messages = accessor.GetFailureMessages().ToList();
                if (messages.Count == 0)
                    return;
                bool resolved = false;
                foreach (FailureMessageAccessor message in messages)
                {
                    if (message.GetSeverity() == FailureSeverity.Warning)
                    {
                        accessor.DeleteWarning(message);
                        Warnings++;
                    }
                    else if (message.HasResolutions())
                    {
                        accessor.ResolveFailure(message);
                        Errors++;
                        resolved = true;
                    }
                }
                args.SetProcessingResult(resolved ? FailureProcessingResult.ProceedWithCommit
                                                  : FailureProcessingResult.Continue);
            }
            catch (Exception)
            {
            }
        }

        static void OnDialog(object sender, DialogBoxShowingEventArgs args)
        {
            try
            {
                string id = string.IsNullOrEmpty(args.DialogId) ? "dialog" : args.DialogId;
                string text = (args as TaskDialogShowingEventArgs)?.Message
                              ?? (args as MessageBoxShowingEventArgs)?.Message ?? "";
                text = text.Replace("\r", " ").Replace("\n", " ");
                string key = id + (text != "" ? ": " + (text.Length > 90 ? text.Substring(0, 90) : text) : "");
                Dialogs[key] = (Dialogs.ContainsKey(key) ? Dialogs[key] : 0) + 1;
                if (id == "TaskDialog_Unresolved_References")
                {
                    args.OverrideResult(1002);      // ignore and continue opening
                    return;
                }
                foreach (int code in new[] { 1, 8, 6, 1001 })   // OK, Close, Yes, first choice
                    if (args.OverrideResult(code))
                        return;
            }
            catch (Exception)
            {
            }
        }

        public static string Summary()
        {
            if (Warnings == 0 && Errors == 0 && Dialogs.Count == 0)
                return null;
            var lines = new List<string>
            {
                string.Format("Closed automatically (no pop-ups): {0} Revit warning(s), {1} error(s) "
                    + "fixed with Revit's default, {2} other dialog(s).", Warnings, Errors, Dialogs.Values.Sum())
            };
            lines.AddRange(Dialogs.OrderBy(p => p.Key).Select(p => string.Format("   - {0}  (x{1})", p.Key, p.Value)));
            return string.Join(Environment.NewLine, lines);
        }
    }
}
