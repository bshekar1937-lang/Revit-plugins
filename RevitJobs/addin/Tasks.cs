// The tasks a job can run. To add one: write a method, add it to Run(), and
// add the same id to TASKS in core.py so it appears in the app.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using Autodesk.Revit.DB;

namespace RevitJobs
{
    internal static class Tasks
    {
        public static string Run(string id, Document doc, ModelResult model, Step step)
        {
            switch (id)
            {
                case "export_schedules": return ExportSchedules(doc, model, step);
                case "export_sheets_pdf": return ExportSheets(doc, model, step);
                case "health_report": return HealthReport(doc, model);
                default: throw new Exception("Unknown task: " + id);
            }
        }

        private static List<T> All<T>(Document doc) where T : Element
        {
            return new FilteredElementCollector(doc).OfClass(typeof(T))
                .Cast<T>().ToList();
        }

        private static string Subfolder(ModelResult model, string name)
        {
            return Directory.CreateDirectory(
                Path.Combine(model.Output, name)).FullName;
        }

        private static string ExportSchedules(Document doc, ModelResult model, Step step)
        {
            var folder = Subfolder(model, "Schedules");
            var used = new HashSet<string>();
            var count = 0;
            foreach (var schedule in All<ViewSchedule>(doc))
            {
                // Revision schedules live in title blocks: not exportable.
                if (schedule.IsTemplate || schedule.IsTitleblockRevisionSchedule)
                    continue;
                var options = new ViewScheduleExportOptions
                {
                    FieldDelimiter = ",",
                    Title = false           // first row = column headings
                };
                try
                {
                    schedule.Export(folder,
                        Names.Unique(schedule.Name, used) + ".csv", options);
                    count++;
                }
                catch (Exception error)
                {
                    step.Problems.Add(schedule.Name + ": " + error.Message);
                }
            }
            return count + " schedule(s) exported";
        }

        private static string ExportSheets(Document doc, ModelResult model, Step step)
        {
            var folder = Subfolder(model, "PDF");
            var used = new HashSet<string>();
            var sheets = All<ViewSheet>(doc)
                .Where(s => !s.IsPlaceholder && s.CanBePrinted)
                .OrderBy(s => s.SheetNumber, StringComparer.OrdinalIgnoreCase)
                .ToList();
            var count = 0;
            foreach (var sheet in sheets)
            {
                var title = sheet.SheetNumber + " - " + sheet.Name;
                // Revit only uses FileName when Combine is on.
                var options = new PDFExportOptions
                {
                    Combine = true,
                    FileName = Names.Unique(title, used)
                };
                try
                {
                    if (doc.Export(folder, new List<ElementId> { sheet.Id }, options))
                        count++;
                    else
                        step.Problems.Add(title + ": Revit did not export it");
                }
                catch (Exception error)
                {
                    step.Problems.Add(title + ": " + error.Message);
                }
            }
            return count + " of " + sheets.Count + " sheet(s) exported";
        }

        private static string HealthReport(Document doc, ModelResult model)
        {
            var kinds = new HashSet<ViewType>
            {
                ViewType.FloorPlan, ViewType.CeilingPlan, ViewType.EngineeringPlan,
                ViewType.Elevation, ViewType.Section, ViewType.Detail,
                ViewType.ThreeD, ViewType.DraftingView
            };
            var views = All<View>(doc)
                .Where(v => !v.IsTemplate && kinds.Contains(v.ViewType)).ToList();
            var placed = new HashSet<ElementId>(
                All<Viewport>(doc).Select(v => v.ViewId));
            var imports = All<ImportInstance>(doc);
            var size = model.Model.IsCloud ? "not available for cloud models"
                : (new FileInfo(model.Path).Length / 1048576.0).ToString("0.0");
            var checks = new List<KeyValuePair<string, object>>
            {
                Row("File size (MB)", size),
                Row("Sheets", All<ViewSheet>(doc).Count),
                Row("Views", views.Count),
                Row("Views not on a sheet", views.Count(v => !placed.Contains(v.Id))),
                Row("CAD files imported (better linked)", imports.Count(i => !i.IsLinked)),
                Row("CAD files linked", imports.Count(i => i.IsLinked)),
                Row("Revit links", All<RevitLinkType>(doc).Count),
                Row("In-place families", All<Family>(doc).Count(f => f.IsInPlace)),
                Row("Groups placed", All<Group>(doc).Count)
            };
            var warnings = doc.GetWarnings();
            var grouped = warnings.GroupBy(w => w.GetDescriptionText())
                .OrderByDescending(g => g.Count()).ThenBy(g => g.Key)
                .Select(g => Row(g.Key, g.Count()));

            var name = WebUtility.HtmlEncode(model.Model.Title);
            var html = "<!DOCTYPE html><meta charset='utf-8'><title>" + name
                + "</title><style>body{font:15px Segoe UI,sans-serif;max-width:900px;"
                + "margin:40px auto;padding:0 20px;color:#222}"
                + "table{border-collapse:collapse;width:100%}"
                + "td,th{text-align:left;padding:7px 10px;border-bottom:1px solid #ddd}"
                + "td:last-child,th:last-child{text-align:right}</style><h1>" + name
                + "</h1>" + Table("Check", "Value", checks)
                + "<h2>Warnings: " + warnings.Count + "</h2>"
                + Table("Warning", "Count", grouped);
            File.WriteAllText(Path.Combine(model.Output, "Health report.html"),
                html, Encoding.UTF8);
            return warnings.Count + " warning(s) found";
        }

        private static KeyValuePair<string, object> Row(string name, object value)
        {
            return new KeyValuePair<string, object>(name, value);
        }

        private static string Table(string left, string right,
            IEnumerable<KeyValuePair<string, object>> rows)
        {
            return "<table><tr><th>" + left + "</th><th>" + right + "</th></tr>"
                + string.Concat(rows.Select(row => "<tr><td>"
                    + WebUtility.HtmlEncode(row.Key) + "</td><td>"
                    + WebUtility.HtmlEncode(row.Value.ToString()) + "</td></tr>"))
                + "</table>";
        }
    }
}
