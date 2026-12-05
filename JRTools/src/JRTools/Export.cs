// Sheets, file names, PDF / DWG export and printing for one model, and the
// loop over many models.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using Autodesk.Revit.DB;
using Microsoft.Win32;

namespace JRTools
{
    public sealed class ExportSettings
    {
        public bool Pdf, Dwg, Print;
        public bool PdfPerSet;
        public string DwgSetup = Sheets.DwgDefault;
        public string Printer;
        public string PrintSetting = Sheets.PrintCurrent;
        public int Copies = 1;
        public string Folder;
        public string Pattern = Sheets.DefaultPattern;
        public List<string> Sets = new List<string>();
        /// <summary>Quick Print: a model without the remembered sets prints
        /// all its sheets instead.</summary>
        public bool AllSheetsWhenMissing;
    }

    public sealed class ModelResult
    {
        public string Model;
        public int PdfFiles, DwgFiles, Printed;
        public List<string> LinksLoaded = new List<string>();
        public List<string> Problems = new List<string>();
        /// <summary>seconds per phase: open, links, pdf, dwg, print</summary>
        public Dictionary<string, double> Times = new Dictionary<string, double>();

        public void Clock(string phase, System.Diagnostics.Stopwatch watch)
        {
            double before;
            Times.TryGetValue(phase, out before);
            Times[phase] = before + watch.Elapsed.TotalSeconds;
        }
    }

    public static class Sheets
    {
        public const string AllSheets = "(All sheets in the model)";
        public const string DwgDefault = "(Revit default DWG settings)";
        public const string PrintCurrent = "(Model's current print setting)";
        public const string PdfPerSheet = "One PDF per sheet";
        public const string PdfPerSet = "One combined PDF per sheet set";
        public const string DefaultPattern = "{Sheet Number}-{Current Revision}";
        public static readonly string[] BuiltInFields =
            { "Sheet Number", "Sheet Name", "Current Revision", "Model" };

        public static Dictionary<string, ViewSheetSet> SetsOf(Document doc)
        {
            var found = new Dictionary<string, ViewSheetSet>();
            foreach (ViewSheetSet set in new FilteredElementCollector(doc)
                         .OfClass(typeof(ViewSheetSet)))
                found[set.Name] = set;
            return found;
        }

        public static List<ViewSheet> All(Document doc)
        {
            return new FilteredElementCollector(doc).OfClass(typeof(ViewSheet))
                .Cast<ViewSheet>().Where(s => !s.IsPlaceholder && !s.IsTemplate)
                .OrderBy(s => s.SheetNumber, StringComparer.OrdinalIgnoreCase)
                .ToList();
        }

        /// <summary>Printable views of a set (sheets by number), or null when
        /// the model has no set with that name.</summary>
        public static List<View> OfSet(Document doc, string setName)
        {
            if (setName == AllSheets)
                return All(doc).Cast<View>().ToList();
            ViewSheetSet set;
            if (!SetsOf(doc).TryGetValue(setName, out set))
                return null;
            var views = new List<View>();
            foreach (View view in set.Views)
                views.Add(view);
            return views.OrderBy(v => v is ViewSheet ? 0 : 1)
                .ThenBy(v => v is ViewSheet ? ((ViewSheet)v).SheetNumber : v.Name,
                        StringComparer.OrdinalIgnoreCase).ToList();
        }

        public static List<ViewSheet> SheetsOfSet(Document doc, string setName)
        {
            var views = OfSet(doc, setName);
            return views == null ? null : views.OfType<ViewSheet>().ToList();
        }

        // ---- names ------------------------------------------------------------
        public static string Safe(string text)
        {
            string s = Regex.Replace(text ?? "", "[\\\\/:*?\"<>|]+", "_").Trim();
            return s == "" ? "unnamed" : s;
        }

        static string ParamValue(Element element, string name)
        {
            Parameter param;
            try
            {
                param = element.LookupParameter(name);
            }
            catch (Exception)
            {
                param = null;
            }
            if (param == null || !param.HasValue)
                return null;
            return param.AsString() ?? param.AsValueString();
        }

        public static string Field(ViewSheet sheet, string field)
        {
            string key = field.Trim().ToLowerInvariant();
            if (key == "sheet number") return sheet.SheetNumber;
            if (key == "sheet name") return sheet.Name;
            if (key == "model") return sheet.Document.Title;
            if (key == "current revision")
            {
                try
                {
                    string text = sheet.get_Parameter(
                        BuiltInParameter.SHEET_CURRENT_REVISION).AsString();
                    if (text != null)
                        return text;
                }
                catch (Exception)
                {
                }
            }
            foreach (Element element in new Element[]
                         { sheet, sheet.Document.ProjectInformation })
            {
                string text = ParamValue(element, field.Trim());
                if (text != null)
                    return text;
            }
            return "";
        }

        public static string ApplyPattern(ViewSheet sheet, string pattern)
        {
            string text = Regex.Replace(pattern ?? "", "\\{([^{}]+)\\}",
                m => Field(sheet, m.Groups[1].Value) ?? "");
            text = Regex.Replace(text, "([-_.])[-_. ]*(?=[-_.])", "");
            return text.Trim(' ', '-', '_', '.');
        }

        public static string FileName(View view, string pattern)
        {
            var sheet = view as ViewSheet;
            if (sheet == null)
                return Safe(view.Name);
            string name;
            try
            {
                name = ApplyPattern(sheet, pattern);
            }
            catch (Exception)
            {
                name = "";
            }
            return Safe(name != "" ? name : sheet.SheetNumber + " - " + sheet.Name);
        }

        public static string Unique(string name, HashSet<string> used)
        {
            string final = name;
            int n = 1;
            while (used.Contains(final.ToLowerInvariant()))
                final = string.Format("{0} ({1})", name, ++n);
            used.Add(final.ToLowerInvariant());
            return final;
        }

        /// <summary>(field, label with example value) for the name builder.</summary>
        public static List<KeyValuePair<string, string>> Parameters(
            Document doc, ViewSheet sheet)
        {
            var rows = new List<KeyValuePair<string, string>>();
            foreach (string field in BuiltInFields)
            {
                string v = Field(sheet, field);
                rows.Add(new KeyValuePair<string, string>(field,
                    field + "  =  " + (v == "" ? "(empty)" : v)));
            }
            var seen = new HashSet<string>(BuiltInFields.Select(
                f => f.ToLowerInvariant()));
            foreach (var source in new[]
                     {
                         new KeyValuePair<string, Element>("Sheet", sheet),
                         new KeyValuePair<string, Element>("Project Info",
                             doc.ProjectInformation)
                     })
            {
                var found = new List<KeyValuePair<string, string>>();
                foreach (Parameter param in source.Value.Parameters)
                {
                    string name;
                    try
                    {
                        name = param.Definition.Name;
                    }
                    catch (Exception)
                    {
                        continue;
                    }
                    if (string.IsNullOrEmpty(name) || name.Contains("{")
                        || name.Contains("}") || !seen.Add(name.ToLowerInvariant()))
                        continue;
                    string value = ParamValue(source.Value, name);
                    found.Add(new KeyValuePair<string, string>(name,
                        string.Format("{0}  =  {1}   [{2}]", name,
                            string.IsNullOrEmpty(value) ? "(empty)" : value,
                            source.Key)));
                }
                rows.AddRange(found.OrderBy(r => r.Key,
                                            StringComparer.OrdinalIgnoreCase));
            }
            return rows;
        }

        // ---- export options --------------------------------------------------
        static PDFExportOptions PdfOptions(string fileName)
        {
            var o = new PDFExportOptions
            {
                Combine = true,
                FileName = fileName,
                PaperFormat = ExportPaperFormat.Default,
                ZoomType = ZoomType.Zoom,
                ZoomPercentage = 100,
                ColorDepth = ColorDepthType.Color,
                RasterQuality = RasterQualityType.High,
                HideCropBoundaries = true,
                HideReferencePlane = true,
                HideScopeBoxes = true,
                HideUnreferencedViewTags = true
            };
            return o;
        }

        static DWGExportOptions DwgOptions(Document doc, string setup)
        {
            DWGExportOptions options = null;
            if (!string.IsNullOrEmpty(setup) && setup != DwgDefault)
            {
                try
                {
                    if (BaseExportOptions.GetPredefinedSetupNames(doc)
                        .Contains(setup))
                        options = DWGExportOptions.GetPredefinedOptions(doc, setup);
                }
                catch (Exception)
                {
                    options = null;
                }
            }
            if (options == null)
                options = new DWGExportOptions();
            options.MergedViews = true;     // one DWG per sheet, no xrefs
            return options;
        }

        public static List<string> DwgSetups(Document doc)
        {
            try
            {
                return BaseExportOptions.GetPredefinedSetupNames(doc)
                    .Where(n => ExportDWGSettings.FindByName(doc, n) != null)
                    .OrderBy(n => n, StringComparer.OrdinalIgnoreCase).ToList();
            }
            catch (Exception)
            {
                return new List<string>();
            }
        }

        public static Dictionary<string, PrintSetting> PrintSettings(Document doc)
        {
            var found = new Dictionary<string, PrintSetting>();
            foreach (PrintSetting s in new FilteredElementCollector(doc)
                         .OfClass(typeof(PrintSetting)))
                found[s.Name] = s;
            return found;
        }

        /// <summary>Printers installed for this user, and the default one.</summary>
        public static List<string> Printers(out string defaultPrinter)
        {
            var names = new List<string>();
            defaultPrinter = null;
            try
            {
                using (var key = Registry.CurrentUser.OpenSubKey(
                    @"Software\Microsoft\Windows NT\CurrentVersion\Devices"))
                    if (key != null)
                        names.AddRange(key.GetValueNames());
                using (var key = Registry.CurrentUser.OpenSubKey(
                    @"Software\Microsoft\Windows NT\CurrentVersion\Windows"))
                {
                    string device = key == null ? null
                        : key.GetValue("Device") as string;
                    if (!string.IsNullOrEmpty(device))
                        defaultPrinter = device.Split(',')[0];
                }
            }
            catch (Exception)
            {
            }
            names.Sort(StringComparer.OrdinalIgnoreCase);
            return names;
        }

        static void SetupPrinter(Document doc, ExportSettings settings,
                                 ModelResult result)
        {
            PrintManager manager = doc.PrintManager;
            manager.SelectNewPrintDriver(settings.Printer);
            using (var t = new Transaction(doc, "JR Tools print setup"))
            {
                t.Start();
                if (!string.IsNullOrEmpty(settings.PrintSetting)
                    && settings.PrintSetting != PrintCurrent)
                {
                    PrintSetting found;
                    if (PrintSettings(doc).TryGetValue(settings.PrintSetting,
                                                       out found))
                        manager.PrintSetup.CurrentPrintSetting = found;
                    else
                        result.Problems.Add(string.Format("print setting '{0}' "
                            + "not in this model - model's current setting used",
                            settings.PrintSetting));
                }
                manager.PrintRange = PrintRange.Select;
                manager.PrintToFile = false;
                manager.CombinedFile = false;
                try
                {
                    manager.CopyNumber = Math.Max(1, settings.Copies);
                }
                catch (Exception)
                {
                }
                manager.Apply();
                t.Commit();
            }
        }

        static long IdOf(Element e)
        {
            return e.Id.Value;
        }

        // ---- fast export: one call per set, then renamed ------------------------
        /// <summary>All sheets of a set in ONE PDF / DWG call (into a temporary
        /// folder), then renamed to the file name pattern. Sheets that cannot be
        /// matched to a file are exported one by one as before.</summary>
        public static bool FastExport = true;

        static string Norm(string text)
        {
            return Regex.Replace((text ?? "").ToLowerInvariant(), "[^0-9a-z]", "");
        }

        static string TempFolder(string folder)
        {
            string path = Path.Combine(folder, "_jrtools_" + Guid.NewGuid().ToString("N").Substring(0, 8));
            Directory.CreateDirectory(path);
            return path;
        }

        static void MoveTo(string source, string folder, string name, string ext)
        {
            string target = Path.Combine(folder, name + ext);
            if (File.Exists(target))
                File.Delete(target);
            File.Move(source, target);
        }

        /// <summary>Exported files -> sheets by sheet number.</summary>
        static Dictionary<long, string> SheetFiles(string tmp, string ext, List<ViewSheet> sheets,
                                                   Func<string, IEnumerable<string>> parts)
        {
            var byNorm = new Dictionary<string, List<ViewSheet>>();
            foreach (ViewSheet sheet in sheets)
            {
                string key = Norm(sheet.SheetNumber);
                if (!byNorm.ContainsKey(key)) byNorm[key] = new List<ViewSheet>();
                byNorm[key].Add(sheet);
            }
            var found = new Dictionary<long, string>();
            foreach (string file in Directory.GetFiles(tmp, "*" + ext))
            {
                string stem = Path.GetFileNameWithoutExtension(file);
                List<ViewSheet> hits = null;
                foreach (string part in parts(stem))
                    if (byNorm.TryGetValue(Norm(part), out hits) && hits.Count == 1)
                        break;
                    else
                        hits = null;
                if (hits == null)
                {
                    string text = Norm(stem);
                    string best = byNorm.Keys.Where(k => k != "" && text.Contains(k))
                        .OrderByDescending(k => k.Length).FirstOrDefault();
                    hits = best != null ? byNorm[best] : null;
                }
                if (hits != null && hits.Count == 1 && !found.ContainsKey(IdOf(hits[0])))
                    found[IdOf(hits[0])] = file;
            }
            return found;
        }

        static List<ViewSheet> FastPdf(Document doc, string folder, List<ViewSheet> sheets,
                                       string pattern, HashSet<string> used, ModelResult result)
        {
            string tmp = TempFolder(folder);
            try
            {
                PDFExportOptions options = PdfOptions("sheets");
                options.Combine = false;
                TableCellCombinedParameterData cell = TableCellCombinedParameterData.Create();
                cell.CategoryId = new ElementId(BuiltInCategory.OST_Sheets);
                cell.ParamId = new ElementId(BuiltInParameter.SHEET_NUMBER);
                cell.Prefix = "";
                cell.Suffix = "";
                cell.Separator = "";
                options.SetNamingRule(new List<TableCellCombinedParameterData> { cell });
                doc.Export(tmp, sheets.Select(v => v.Id).ToList(), options);
                var files = SheetFiles(tmp, ".pdf", sheets, stem => new[] { stem });
                var left = new List<ViewSheet>();
                foreach (ViewSheet sheet in sheets)
                {
                    string file;
                    if (!files.TryGetValue(IdOf(sheet), out file)) { left.Add(sheet); continue; }
                    MoveTo(file, folder, Unique(FileName(sheet, pattern), used), ".pdf");
                    result.PdfFiles++;
                }
                return left;
            }
            catch (Exception error)
            {
                result.Problems.Add("fast PDF export not possible (" + error.Message
                                    + ") - sheets exported one by one");
                return sheets;
            }
            finally
            {
                try { Directory.Delete(tmp, true); } catch (Exception) { }
            }
        }

        static List<ViewSheet> FastDwg(Document doc, string folder, List<ViewSheet> sheets,
                                       ExportSettings settings, HashSet<string> used, ModelResult result)
        {
            string tmp = TempFolder(folder);
            try
            {
                doc.Export(tmp, "JRT", sheets.Select(v => v.Id).ToList(), DwgOptions(doc, settings.DwgSetup));
                var files = SheetFiles(tmp, ".dwg", sheets,
                    stem => stem.Split(new[] { " - " }, StringSplitOptions.None));
                var left = new List<ViewSheet>();
                foreach (ViewSheet sheet in sheets)
                {
                    string file;
                    if (!files.TryGetValue(IdOf(sheet), out file)) { left.Add(sheet); continue; }
                    MoveTo(file, folder, Unique(FileName(sheet, settings.Pattern), used), ".dwg");
                    result.DwgFiles++;
                }
                return left;
            }
            catch (Exception error)
            {
                result.Problems.Add("fast DWG export not possible (" + error.Message
                                    + ") - sheets exported one by one");
                return sheets;
            }
            finally
            {
                try { Directory.Delete(tmp, true); } catch (Exception) { }
            }
        }

        // ---- one model ---------------------------------------------------------
        public static void ExportModel(Document doc, string modelName,
                                       ExportSettings settings, ModelResult result)
        {
            string root = Path.Combine(settings.Folder ?? "", Safe(modelName));
            var donePdf = new HashSet<long>();
            var doneDwg = new HashSet<long>();
            var donePrint = new HashSet<long>();
            var usedPdf = new HashSet<string>();
            var usedDwg = new HashSet<string>();
            bool printerReady = false;
            if (settings.Print)
            {
                try
                {
                    SetupPrinter(doc, settings, result);
                    printerReady = true;
                }
                catch (Exception error)
                {
                    result.Problems.Add(string.Format("printer '{0}' could not be "
                        + "set up: {1}", settings.Printer, error.Message));
                }
            }
            var sets = settings.Sets.ToList();
            if (settings.AllSheetsWhenMissing
                && sets.All(s => OfSet(doc, s) == null))
                sets = new List<string> { AllSheets };
            foreach (string setName in sets)
            {
                List<View> views = OfSet(doc, setName);
                if (views == null)
                {
                    result.Problems.Add(string.Format("sheet set '{0}' not in "
                        + "this model", setName));
                    continue;
                }
                if (views.Count == 0)
                {
                    result.Problems.Add(string.Format("sheet set '{0}' is empty",
                                                      setName));
                    continue;
                }
                if (settings.Pdf)
                {
                    var watch = System.Diagnostics.Stopwatch.StartNew();
                    string folder = Path.Combine(root, "PDF");
                    Directory.CreateDirectory(folder);
                    var batches = new List<KeyValuePair<string, List<View>>>();
                    if (settings.PdfPerSet)
                    {
                        string label = setName == AllSheets ? "All sheets" : setName;
                        batches.Add(new KeyValuePair<string, List<View>>(
                            Safe(modelName + " - " + label), views));
                    }
                    else
                    {
                        var todo = views.Where(v => donePdf.Add(IdOf(v))).ToList();
                        var sheets = todo.OfType<ViewSheet>().ToList();
                        if (FastExport && sheets.Count > 1)
                        {
                            var left = new HashSet<long>(FastPdf(doc, folder, sheets,
                                settings.Pattern, usedPdf, result).Select(IdOf));
                            todo = todo.Where(v => !(v is ViewSheet) || left.Contains(IdOf(v))).ToList();
                        }
                        foreach (View v in todo)
                            batches.Add(new KeyValuePair<string, List<View>>(
                                Unique(FileName(v, settings.Pattern), usedPdf),
                                new List<View> { v }));
                    }
                    foreach (var batch in batches)
                    {
                        try
                        {
                            if (doc.Export(folder, batch.Value.Select(v => v.Id)
                                    .ToList(), PdfOptions(batch.Key)))
                                result.PdfFiles++;
                            else
                                result.Problems.Add("PDF not written: " + batch.Key);
                        }
                        catch (Exception error)
                        {
                            result.Problems.Add(string.Format("PDF {0}: {1}",
                                batch.Key, error.Message));
                        }
                    }
                    result.Clock("pdf", watch);
                }
                if (settings.Dwg)
                {
                    var watch = System.Diagnostics.Stopwatch.StartNew();
                    string folder = Path.Combine(root, "DWG");
                    Directory.CreateDirectory(folder);
                    var todo = views.Where(v => doneDwg.Add(IdOf(v))).ToList();
                    var sheets = todo.OfType<ViewSheet>().ToList();
                    if (FastExport && sheets.Count > 1)
                    {
                        var left = new HashSet<long>(FastDwg(doc, folder, sheets, settings,
                            usedDwg, result).Select(IdOf));
                        todo = todo.Where(v => !(v is ViewSheet) || left.Contains(IdOf(v))).ToList();
                    }
                    DWGExportOptions options = DwgOptions(doc, settings.DwgSetup);
                    foreach (View view in todo)
                    {
                        string name = Unique(FileName(view, settings.Pattern),
                                             usedDwg);
                        try
                        {
                            if (doc.Export(folder, name,
                                    new List<ElementId> { view.Id }, options))
                                result.DwgFiles++;
                            else
                                result.Problems.Add("DWG not written: " + name);
                        }
                        catch (Exception error)
                        {
                            result.Problems.Add(string.Format("DWG {0}: {1}",
                                                              name, error.Message));
                        }
                    }
                    result.Clock("dwg", watch);
                }
                if (printerReady)
                {
                    var watch = System.Diagnostics.Stopwatch.StartNew();
                    foreach (View view in views)    // one job per sheet keeps order
                    {
                        if (!donePrint.Add(IdOf(view)))
                            continue;
                        try
                        {
                            var set = new ViewSet();
                            set.Insert(view);
                            doc.Print(set, true);
                            result.Printed++;
                        }
                        catch (Exception error)
                        {
                            result.Problems.Add(string.Format("print {0}: {1}",
                                FileName(view, settings.Pattern), error.Message));
                        }
                    }
                    result.Clock("print", watch);
                }
            }
        }

        // ---- many models -----------------------------------------------------
        public static List<ModelResult> Process(IList<string> entries,
            ExportSettings settings, Opener opener, HashSet<string> skipLinks)
        {
            var results = new List<ModelResult>();
            var progress = new UI.ProgressWindow("JR Tools - working");
            var quiet = new Quiet();
            try
            {
                for (int i = 0; i < entries.Count; i++)
                {
                    string entry = entries[i];
                    var result = new ModelResult { Model = ModelRef.Name(entry) };
                    results.Add(result);
                    if (progress.Cancelled)
                    {
                        result.Problems.Add("cancelled - not done");
                        continue;
                    }
                    progress.Update(i, entries.Count, string.Format(
                        "Model {0} of {1}: {2}", i + 1, entries.Count,
                        result.Model));
                    try
                    {
                        bool ours;
                        Document doc = opener.Get(entry, out ours);
                        result.Times["open"] = opener.Seconds(entry);
                        if (!ours)
                            result.Problems.Add("already open in Revit - used as "
                                + "it is (links not changed)");
                        else
                        {
                            var watch = System.Diagnostics.Stopwatch.StartNew();
                            result.LinksLoaded = Links.Apply(doc, skipLinks, result.Problems);
                            result.Clock("links", watch);
                        }
                        progress.Update(i, entries.Count, string.Format(
                            "Model {0} of {1}: {2} - exporting...", i + 1,
                            entries.Count, result.Model));
                        ExportModel(doc, result.Model, settings, result);
                    }
                    catch (Exception error)
                    {
                        result.Problems.Add("failed: " + error.Message);
                    }
                    finally
                    {
                        opener.Close(entry);
                    }
                }
            }
            finally
            {
                opener.CloseAll();
                quiet.Dispose();
                progress.Close();
            }
            return results;
        }

        static string Duration(double seconds)
        {
            if (seconds <= 0)
                return "-";
            int s = (int)Math.Round(seconds);
            return string.Format("{0}:{1:00}", s / 60, s % 60);
        }

        public static string Report(List<ModelResult> results,
            ExportSettings settings, string linkText, string revit)
        {
            var sb = new StringBuilder();
            sb.AppendLine(string.Format("JR Tools - Batch export  {0:yyyy-MM-dd HH:mm}",
                                        DateTime.Now));
            sb.AppendLine("Revit: " + revit);
            sb.AppendLine("Folder: " + (settings.Folder ?? "-"));
            sb.AppendLine("Sheet sets: " + string.Join(", ", settings.Sets));
            sb.AppendLine("Links: " + linkText);
            string quiet = Quiet.Summary();
            if (quiet != null)
                sb.AppendLine(quiet);
            if (settings.Print)
                sb.AppendLine(string.Format("Printer: {0} - {1} - {2} copy(ies)",
                    settings.Printer, settings.PrintSetting, settings.Copies));
            sb.AppendLine();
            foreach (ModelResult r in results)
            {
                sb.AppendLine(string.Format("{0}:  {1} PDF, {2} DWG, {3} printed",
                    r.Model, r.PdfFiles, r.DwgFiles, r.Printed));
                sb.AppendLine("   links loaded: " + (r.LinksLoaded.Count > 0
                    ? string.Join(", ", r.LinksLoaded) : "-"));
                foreach (string p in r.Problems)
                    sb.AppendLine("   ! " + p);
            }
            sb.AppendLine();
            sb.AppendLine("Where the time went (minutes:seconds):");
            string[] phases = { "open", "links", "pdf", "dwg", "print" };
            sb.AppendLine(string.Format("   {0,-44}{1,7}{2,7}{3,7}{4,7}{5,7}{6,8}", "Model", "Open",
                                        "Links", "PDF", "DWG", "Print", "Total"));
            foreach (ModelResult r in results)
            {
                var cells = phases.Select(k => Duration(r.Times.ContainsKey(k) ? r.Times[k] : 0)).ToList();
                string name = r.Model.Length > 42 ? r.Model.Substring(0, 42) : r.Model;
                sb.AppendLine(string.Format("   {0,-44}{1,7}{2,7}{3,7}{4,7}{5,7}{6,8}", name, cells[0],
                    cells[1], cells[2], cells[3], cells[4], Duration(r.Times.Values.Sum())));
            }
            sb.AppendLine("   (Open includes opening by 'Read links and sheet sets'; '-' = already open)");
            sb.AppendLine();
            sb.AppendLine(string.Format("Total: {0} PDF and {1} DWG file(s), {2} "
                + "sheet(s) printed, {3} model(s), {4} problem(s).",
                results.Sum(r => r.PdfFiles), results.Sum(r => r.DwgFiles),
                results.Sum(r => r.Printed), results.Count,
                results.Sum(r => r.Problems.Count)));
            return sb.ToString();
        }
    }
}
