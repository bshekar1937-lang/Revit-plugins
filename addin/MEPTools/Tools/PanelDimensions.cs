using System;
using System.Collections.Generic;
using System.Data;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Autodesk.Revit.ApplicationServices;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Events;
using Autodesk.Revit.UI;
using Autodesk.Revit.UI.Events;
using MEPTools.Common;
using TextBox = System.Windows.Controls.TextBox;
using ComboBox = System.Windows.Controls.ComboBox;
using Visibility = System.Windows.Visibility;
using Transform = Autodesk.Revit.DB.Transform;
using ProgressBar = System.Windows.Controls.ProgressBar;
using Application = Autodesk.Revit.ApplicationServices.Application;

namespace MEPTools.Tools
{
    /// <summary>The button also works with no model open (for batch mode).</summary>
    public class AlwaysAvailable : IExternalCommandAvailability
    {
        public bool IsCommandAvailable(UIApplication app, CategorySet selected) { return true; }
    }

    /// <summary>Length x width x height of every panel with its Panel Name, in
    /// the current model or in many models opened in the background.</summary>
    [Transaction(TransactionMode.ReadOnly)]
    public class PanelDimensionsCommand : IExternalCommand
    {
        const string Tool = "Panel Dimensions";
        static readonly Regex BackupFile = new Regex(@"\.\d{4}\.rvt$", RegexOptions.IgnoreCase);

        static readonly string[][] Categories =
        {
            new[] { "chkEquipment", "OST_ElectricalEquipment", "Electrical Equipment" },
            new[] { "chkFixtures", "OST_ElectricalFixtures", "Electrical Fixtures" },
            new[] { "chkMechanical", "OST_MechanicalEquipment", "Mechanical Equipment" },
        };

        // label, factor from feet, default decimals
        static readonly Tuple<string, double, int>[] Units =
        {
            Tuple.Create("mm", 304.8, 0), Tuple.Create("cm", 30.48, 1), Tuple.Create("m", 0.3048, 3),
            Tuple.Create("ft", 1.0, 2), Tuple.Create("in", 12.0, 1),
        };

        static readonly string[] Toggles =
        {
            "chkEquipment", "chkFixtures", "chkMechanical", "chkOnlyNamed", "chkSkipNested", "chkDesignOptions",
            "chkSubfolders", "chkAllWorksets", "chkReport"
        };

        static Dictionary<string, string> Defaults()
        {
            return new Dictionary<string, string>
            {
                {"source", "current"}, {"scope", "model"}, {"files", ""}, {"modelFilter", ""}, {"family", ""},
                {"panelName", ""}, {"level", ""}, {"method", "geometry"}, {"paramLength", "Width;Panel Width;Length"},
                {"paramWidth", "Depth;Panel Depth"}, {"paramHeight", "Height;Panel Height"}, {"units", "mm"}, {"decimals", "0"},
                {"chkEquipment", "1"}, {"chkFixtures", "0"}, {"chkMechanical", "0"}, {"chkOnlyNamed", "0"},
                {"chkSkipNested", "1"}, {"chkDesignOptions", "1"}, {"chkSubfolders", "1"}, {"chkAllWorksets", "1"},
                {"chkReport", "1"}
            };
        }

        class Row
        {
            public string Model, PanelName, Category, Family, Type, Level, Source;
            public double[] Size; public long Id; public bool IsCurrent;
        }

        class Options
        {
            public Dictionary<string, bool> Flags = new Dictionary<string, bool>();
            public Dictionary<string, string> Text = new Dictionary<string, string>();
            public List<string> Files = new List<string>();
            public string[] ParamLength, ParamWidth, ParamHeight;
            public double Factor; public int Decimals; public string Unit;
            public bool this[string k] { get { bool v; return Flags.TryGetValue(k, out v) && v; } }
            public string T(string k) { string v; return Text.TryGetValue(k, out v) ? v : ""; }
        }

        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            if (!License.Check()) return Result.Cancelled;
            try { return Run(data.Application); }
            catch (Autodesk.Revit.Exceptions.OperationCanceledException) { return Result.Cancelled; }
            catch (Exception ex) { Ui.Error(Tool, ex); return Result.Failed; }
        }

        Result Run(UIApplication uiapp)
        {
            UIDocument uidoc = uiapp.ActiveUIDocument;
            Document doc = uidoc != null ? uidoc.Document : null;
            bool hasDoc = doc != null && !doc.IsFamilyDocument;
            bool viewOk = hasDoc && Rv.ViewCanCollect(doc);
            bool hasSelection = hasDoc && uidoc.Selection.GetElementIds().Count > 0;

            var settings = new ToolSettings("PanelDimensions", Defaults());
            Options o = ShowDialog(settings, hasDoc, hasSelection, viewOk);
            if (o == null) return Result.Cancelled;

            List<Row> rows;
            var report = new List<Tuple<string, string>>();
            if (o.T("source") == "current")
            {
                HashSet<long> scope = o.T("scope") == "view" ? Rv.IdsInView(doc, doc.ActiveView)
                                    : o.T("scope") == "selection" ? new HashSet<long>(uidoc.Selection.GetElementIds().Select(Rv.IdValue))
                                    : null;
                rows = ReadModel(doc, doc.Title, o, scope, true);
            }
            else rows = ReadFiles(uiapp, o, report);

            var notRead = report.Where(r => !r.Item2.EndsWith("panel(s)")).ToList();
            if (rows.Count == 0)
            {
                Ui.Alert(Tool, "No panels match the filters." +
                               (report.Count > 0 ? "\n\n" + string.Join("\n", report.Select(r => r.Item1 + ": " + r.Item2)) : ""));
                return Result.Cancelled;
            }
            if (notRead.Count > 0)
                Ui.Alert(Tool, notRead.Count + " model(s) could not be read:\n\n" +
                               string.Join("\n", notRead.Select(r => r.Item1 + ": " + r.Item2)), true);

            // ---- results table -----------------------------------------------------
            Func<double, string> fmt = v => (v * o.Factor).ToString("F" + o.Decimals, System.Globalization.CultureInfo.InvariantCulture);
            Func<Row, string> sizeText = r => r.Size == null ? "" : string.Join(" x ", r.Size.Select(fmt));
            var table = new DataTable();
            foreach (string c in new[] { "Model", "PanelName", "LengthText", "WidthText", "HeightText", "Size", "Level", "Family", "Type", "Category", "Source" })
                table.Columns.Add(c, typeof(string));
            foreach (string c in new[] { "Length", "Width", "Height" }) table.Columns.Add(c, typeof(double));
            table.Columns.Add("Id", typeof(long));
            foreach (Row r in rows)
            {
                double[] v = r.Size == null ? new double[3] : r.Size.Select(x => Math.Round(x * o.Factor, o.Decimals)).ToArray();
                Func<int, string> t = i => r.Size == null ? "-" : fmt(r.Size[i]);
                table.Rows.Add(r.Model, r.PanelName, t(0), t(1), t(2), sizeText(r), r.Level, r.Family, r.Type, r.Category, r.Source,
                               v[0], v[1], v[2], r.Id);
            }
            string u = o.Unit;
            var spec = new ResultsSpec
            {
                Title = "Panel dimensions",
                Subtitle = "Length = across the panel face, Width = depth, Height = vertical  •  in " + u + "  •  click a column header to sort",
                Badge = "LWH", Table = table, Sort = "Model ASC, PanelName ASC", CsvName = "Panel_Dimensions",
                AllowSelect = o.T("source") == "current",
                Columns =
                {
                    new Col("MODEL", "Model", ColKind.Muted, "150"),
                    new Col("PANEL NAME", "PanelName", ColKind.NamePill, "170"),
                    new Col("LENGTH (" + u + ")", "LengthText", ColKind.Number, "100"),
                    new Col("WIDTH (" + u + ")", "WidthText", ColKind.Number, "100"),
                    new Col("HEIGHT (" + u + ")", "HeightText", ColKind.Number, "100"),
                    new Col("LEVEL", "Level", ColKind.Muted, "110"),
                    new Col("FAMILY : TYPE", "Family", ColKind.TwoLine, "*", "Type"),
                    new Col("CATEGORY", "Category", ColKind.Muted, "140"),
                    new Col("MEASURED FROM", "Source", ColKind.Muted, "130"),
                    new Col("ID", "Id", ColKind.Muted, "80"),
                },
                Stats =
                {
                    new Stat("Panels measured", rows.Count, "#2563EB"),
                    new Stat("Models", rows.Select(r => r.Model).Distinct().Count(), "#7C3AED"),
                    new Stat("Different sizes", rows.Select(r => r.Family + "|" + sizeText(r)).Distinct().Count(), "#16A34A"),
                    new Stat("Without Panel Name", rows.Count(r => string.IsNullOrEmpty(r.PanelName)), "#D97706"),
                },
            };
            List<DataRow> picked;
            ResultsAction action = ResultsWindow.Show(spec, out picked);
            if (action == ResultsAction.Select && uidoc != null)
            {
                var ids = picked.Select(r => Rv.NewId((long)r["Id"])).ToList();
                uidoc.Selection.SetElementIds(ids);
                uidoc.ShowElements(ids);
                return Result.Succeeded;
            }

            if (o["chkReport"])
            {
                var summary = new DataTable();
                foreach (string c in new[] { "Model", "Family", "Type", "Size", "Names" }) summary.Columns.Add(c, typeof(string));
                summary.Columns.Add("Count", typeof(int));
                foreach (var g in rows.GroupBy(r => new { r.Model, r.Family, r.Type, S = sizeText(r) }).OrderBy(g => g.Key.Model).ThenBy(g => g.Key.Family))
                {
                    var names = g.Select(r => r.PanelName).Where(n => !string.IsNullOrEmpty(n)).Distinct().OrderBy(n => n).ToList();
                    summary.Rows.Add(g.Key.Model, g.Key.Family, g.Key.Type, g.Key.S == "" ? "-" : g.Key.S,
                                     string.Join(", ", names.Take(8)) + (names.Count > 8 ? " ..." : ""), g.Count());
                }
                List<DataRow> dummy;
                ResultsWindow.Show(new ResultsSpec
                {
                    Title = "Size summary", Subtitle = "How many panels of each size per family and type (L x W x H in " + u + ").",
                    Badge = "SUM", Table = summary, Sort = "Model ASC, Family ASC", CsvName = "Panel_Size_Summary",
                    Columns =
                    {
                        new Col("MODEL", "Model", ColKind.Muted, "150"), new Col("FAMILY : TYPE", "Family", ColKind.TwoLine, "260", "Type"),
                        new Col("SIZE L x W x H (" + u + ")", "Size", ColKind.Number, "200"), new Col("COUNT", "Count", ColKind.Number, "80"),
                        new Col("PANEL NAMES", "Names", ColKind.Mono, "*"),
                    },
                    Stats = { new Stat("Size groups", summary.Rows.Count, "#16A34A"), new Stat("Panels", rows.Count, "#2563EB") },
                }, out dummy);
            }
            return Result.Succeeded;
        }

        // ---- measuring --------------------------------------------------------------
        static void CollectPoints(GeometryElement geometry, List<XYZ> points)
        {
            if (geometry == null) return;
            foreach (GeometryObject item in geometry)
            {
                var solid = item as Solid;
                if (solid != null)
                {
                    if (solid.Faces.Size == 0) continue;
                    foreach (Edge edge in solid.Edges) points.AddRange(edge.Tessellate());
                    continue;
                }
                var instance = item as GeometryInstance;
                if (instance != null) { CollectPoints(instance.GetInstanceGeometry(), points); continue; }
                var mesh = item as Mesh;
                if (mesh != null) points.AddRange(mesh.Vertices);
            }
        }

        static double[] GeometrySize(FamilyInstance e)
        {
            var points = new List<XYZ>();
            try
            {
                var opts = new Autodesk.Revit.DB.Options { DetailLevel = ViewDetailLevel.Fine, IncludeNonVisibleObjects = false, ComputeReferences = false };
                CollectPoints(e.get_Geometry(opts), points);
            }
            catch { points.Clear(); }
            if (points.Count == 0) return null;
            Transform toLocal;
            try { toLocal = e.GetTransform().Inverse; } catch { toLocal = Transform.Identity; }
            double[] min = { double.MaxValue, double.MaxValue, double.MaxValue }, max = { double.MinValue, double.MinValue, double.MinValue };
            foreach (XYZ p in points)
            {
                XYZ l = toLocal.OfPoint(p);
                double[] c = { l.X, l.Y, l.Z };
                for (int i = 0; i < 3; i++) { min[i] = Math.Min(min[i], c[i]); max[i] = Math.Max(max[i], c[i]); }
            }
            return new[] { max[0] - min[0], max[1] - min[1], max[2] - min[2] };
        }

        static double[] BoxSize(Element e)
        {
            BoundingBoxXYZ b = e.get_BoundingBox(null);
            return b == null ? null : new[] { b.Max.X - b.Min.X, b.Max.Y - b.Min.Y, b.Max.Z - b.Min.Z };
        }

        static double? LengthParameter(Element e, string[] names)
        {
            Element type = e.Document.GetElement(e.GetTypeId());
            foreach (string name in names)
                foreach (Element owner in new[] { e, type })
                {
                    if (owner == null) continue;
                    Parameter p = owner.LookupParameter(name);
                    if (p != null && p.HasValue && p.StorageType == StorageType.Double && p.AsDouble() > 0) return p.AsDouble();
                }
            return null;
        }

        static double[] Measure(FamilyInstance e, Options o, out string source)
        {
            if (o.T("method") == "parameters")
            {
                double?[] values = { LengthParameter(e, o.ParamLength), LengthParameter(e, o.ParamWidth), LengthParameter(e, o.ParamHeight) };
                if (values.All(v => v != null)) { source = "Parameters"; return values.Select(v => v.Value).ToArray(); }
                double[] shape = GeometrySize(e) ?? BoxSize(e);
                if (shape == null) { source = "No geometry"; return null; }
                source = values.Any(v => v != null) ? "Parameters + geometry" : "Geometry";
                return new[] { values[0] ?? shape[0], values[1] ?? shape[1], values[2] ?? shape[2] };
            }
            double[] g = GeometrySize(e);
            if (g != null) { source = "Geometry"; return g; }
            g = BoxSize(e);
            source = g != null ? "Bounding box" : "No geometry";
            return g;
        }

        static List<Row> ReadModel(Document doc, string modelName, Options o, HashSet<long> scope, bool isCurrent)
        {
            var familyTerms = Ui.Terms(o.T("family")); var nameTerms = Ui.Terms(o.T("panelName")); var levelTerms = Ui.Terms(o.T("level"));
            var rows = new List<Row>();
            foreach (string[] c in Categories)
            {
                if (!o[c[0]]) continue;
                BuiltInCategory? bic = Rv.Category(c[1]);
                if (bic == null) continue;
                foreach (Element el in new FilteredElementCollector(doc).OfCategory(bic.Value).WhereElementIsNotElementType())
                {
                    var e = el as FamilyInstance;
                    if (e == null) continue;
                    long id = Rv.IdValue(e.Id);
                    if (scope != null && !scope.Contains(id)) continue;
                    if (o["chkSkipNested"] && e.SuperComponent != null) continue;
                    if (o["chkDesignOptions"] && Rv.IsSecondaryDesignOption(e)) continue;
                    string name = (Rv.PanelName(e) ?? "").Trim();
                    if (o["chkOnlyNamed"] && name.Length == 0) continue;
                    if (!Ui.MatchesAny(name, nameTerms)) continue;
                    string family, type;
                    Rv.FamilyAndType(doc, e, out family, out type);
                    if (!Ui.MatchesAny(family + " " + type, familyTerms)) continue;
                    string level = Rv.LevelName(doc, e);
                    if (!Ui.MatchesAny(level, levelTerms)) continue;
                    string source;
                    double[] size = Measure(e, o, out source);
                    rows.Add(new Row { Model = modelName, PanelName = name, Category = c[2], Family = family, Type = type,
                                       Level = level, Size = size, Source = source, Id = id, IsCurrent = isCurrent });
                }
            }
            return rows;
        }

        // ---- batch ---------------------------------------------------------------------
        static void OnDialog(object sender, DialogBoxShowingEventArgs e)
        {
            try { e.OverrideResult(1); } catch { }
        }

        static void OnFailures(object sender, FailuresProcessingEventArgs e)
        {
            try { e.GetFailuresAccessor().DeleteAllWarnings(); } catch { }
        }

        const string ProgressXaml = @"<Window xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation'
 xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' Title='Reading models' Width='520' SizeToContent='Height'
 WindowStartupLocation='CenterScreen' ResizeMode='NoResize' Topmost='True' Background='#EEF2F7' FontFamily='Segoe UI' FontSize='12'>
 <StackPanel Margin='20'>
  <TextBlock x:Name='tbTitle' FontSize='15' FontWeight='SemiBold' Foreground='#0F172A' TextTrimming='CharacterEllipsis'/>
  <TextBlock x:Name='tbDetail' Foreground='#64748B' Margin='0,4,0,12' TextWrapping='Wrap'/>
  <ProgressBar x:Name='bar' Height='10' Minimum='0' Foreground='#2563EB'/>
  <Button x:Name='btnCancel' Content='Cancel after this model' HorizontalAlignment='Right' Margin='0,14,0,0' Padding='14,5'/>
 </StackPanel></Window>";

        List<Row> ReadFiles(UIApplication uiapp, Options o, List<Tuple<string, string>> report)
        {
            Application app = uiapp.Application;
            int appVersion; int.TryParse(app.VersionNumber, out appVersion);
            var rows = new List<Row>();
            Window progress = Ui.Parse(ProgressXaml);
            var title = progress.Find<TextBlock>("tbTitle"); var detail = progress.Find<TextBlock>("tbDetail");
            var bar = progress.Find<ProgressBar>("bar");
            bool cancelled = false;
            progress.Find<Button>("btnCancel").Click += (a, b) => { cancelled = true; detail.Text = "Stopping after the current model..."; };
            bar.Maximum = o.Files.Count;
            progress.Show();
            uiapp.DialogBoxShowing += OnDialog;
            app.FailuresProcessing += OnFailures;
            try
            {
                for (int i = 0; i < o.Files.Count; i++)
                {
                    string path = o.Files[i], name = Path.GetFileNameWithoutExtension(path);
                    if (cancelled) { report.Add(Tuple.Create(name, "Cancelled")); continue; }
                    title.Text = "Reading " + name;
                    detail.Text = "Model " + (i + 1) + " of " + o.Files.Count + "  •  " + rows.Count + " panel(s) so far. Opened in the background, closed without saving.";
                    bar.Value = i;
                    Ui.DoEvents();
                    try
                    {
                        var found = ReadOneFile(app, appVersion, path, name, o);
                        rows.AddRange(found);
                        report.Add(Tuple.Create(name, found.Count + " panel(s)"));
                    }
                    catch (Exception ex) { report.Add(Tuple.Create(name, "Not read: " + ex.Message)); }
                }
            }
            finally
            {
                uiapp.DialogBoxShowing -= OnDialog;
                app.FailuresProcessing -= OnFailures;
                progress.Close();
            }
            return rows;
        }

        static List<Row> ReadOneFile(Application app, int appVersion, string path, string name, Options o)
        {
            if (!File.Exists(path)) throw new FileNotFoundException("file not found");
            string full = Path.GetFullPath(path);
            foreach (Document open in app.Documents)
            {
                try
                {
                    if (!string.IsNullOrEmpty(open.PathName) && string.Equals(Path.GetFullPath(open.PathName), full, StringComparison.OrdinalIgnoreCase))
                        return ReadModel(open, name, o, null, false);
                }
                catch { }
            }
            BasicFileInfo info = BasicFileInfo.Extract(path);
            int fileVersion;
            if (appVersion > 0 && int.TryParse(info.Format, out fileVersion) && fileVersion > appVersion)
                throw new InvalidOperationException("saved in Revit " + fileVersion + " - open it with that version");
            var openOptions = new OpenOptions();
            if (info.IsWorkshared)
            {
                openOptions.DetachFromCentralOption = DetachFromCentralOption.DetachAndPreserveWorksets;
                openOptions.SetOpenWorksetsConfiguration(new WorksetConfiguration(
                    o["chkAllWorksets"] ? WorksetConfigurationOption.OpenAllWorksets : WorksetConfigurationOption.CloseAllWorksets));
            }
            Document doc = app.OpenDocumentFile(ModelPathUtils.ConvertUserVisiblePathToModelPath(path), openOptions);
            try { return ReadModel(doc, name, o, null, false); }
            finally { doc.Close(false); }
        }

        // ---- dialog -----------------------------------------------------------------------
        Options ShowDialog(ToolSettings s, bool hasDoc, bool hasSelection, bool viewOk)
        {
            Window w = Ui.LoadWindow("PanelDimensions");
            var txt = new Dictionary<string, TextBox>
            {
                {"modelFilter", w.Find<TextBox>("txtModelFilter")}, {"family", w.Find<TextBox>("txtFamily")},
                {"panelName", w.Find<TextBox>("txtPanelName")}, {"level", w.Find<TextBox>("txtLevel")},
                {"paramLength", w.Find<TextBox>("txtParamLength")}, {"paramWidth", w.Find<TextBox>("txtParamWidth")},
                {"paramHeight", w.Find<TextBox>("txtParamHeight")}, {"decimals", w.Find<TextBox>("txtDecimals")},
            };
            var rbCurrent = w.Find<RadioButton>("rbCurrent"); var rbBatch = w.Find<RadioButton>("rbBatch");
            var rbModel = w.Find<RadioButton>("rbModel"); var rbView = w.Find<RadioButton>("rbView"); var rbSelection = w.Find<RadioButton>("rbSelection");
            var rbGeometry = w.Find<RadioButton>("rbGeometry"); var rbParameters = w.Find<RadioButton>("rbParameters");
            var cbUnits = w.Find<ComboBox>("cbUnits"); var status = w.Find<TextBlock>("tbStatus");
            var spFiles = w.Find<StackPanel>("spFiles"); var fileCount = w.Find<TextBlock>("tbFileCount");
            w.Find<CheckBox>("chkReport").Content = "Show a size summary table after the results";

            foreach (var kv in txt) kv.Value.Text = s[kv.Key];
            foreach (string name in Toggles) w.Find<CheckBox>(name).IsChecked = s.Flag(name);
            foreach (var u in Units) cbUnits.Items.Add(u.Item1);
            int unitIndex = Array.FindIndex(Units, u => u.Item1 == s["units"]);
            cbUnits.SelectedIndex = unitIndex >= 0 ? unitIndex : 0;
            rbCurrent.IsEnabled = hasDoc; rbView.IsEnabled = viewOk; rbSelection.IsEnabled = hasSelection;
            (s["source"] == "batch" || !hasDoc ? rbBatch : rbCurrent).IsChecked = true;
            (s["scope"] == "view" && viewOk ? rbView : s["scope"] == "selection" && hasSelection ? rbSelection : rbModel).IsChecked = true;
            (s["method"] == "parameters" ? rbParameters : rbGeometry).IsChecked = true;

            var fileBoxes = new List<CheckBox>();
            Action refresh = () =>
            {
                var terms = Ui.Terms(txt["modelFilter"].Text);
                int shown = 0, ticked = 0;
                foreach (CheckBox b in fileBoxes)
                {
                    bool visible = Ui.MatchesAny(Path.GetFileNameWithoutExtension((string)b.Tag), terms);
                    b.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
                    if (visible) { shown++; if (b.IsChecked == true) ticked++; }
                }
                fileCount.Text = ticked + " model(s) ticked of " + shown + " shown (" + fileBoxes.Count + " in list)";
            };
            Action<string> addFile = path =>
            {
                if (!path.EndsWith(".rvt", StringComparison.OrdinalIgnoreCase) || BackupFile.IsMatch(path)) return;
                string full = Path.GetFullPath(path);
                if (fileBoxes.Any(b => string.Equals(Path.GetFullPath((string)b.Tag), full, StringComparison.OrdinalIgnoreCase))) return;
                CheckBox box = Ui.MakeCheckBox(Path.GetFileNameWithoutExtension(path), path, true);
                box.ToolTip = path;
                box.Click += (a, b) => refresh();
                spFiles.Children.Add(box); fileBoxes.Add(box);
            };
            foreach (string p in s["files"].Split('|').Where(p => p.Length > 0)) addFile(p);
            refresh();

            Action updateEnabled = () =>
            {
                bool batch = Ui.IsOn(rbBatch);
                w.Find<StackPanel>("spBatch").IsEnabled = batch;
                w.Find<WrapPanel>("wpScope").IsEnabled = !batch;
                w.Find<System.Windows.Controls.Grid>("gridParams").IsEnabled = Ui.IsOn(rbParameters);
            };
            foreach (RadioButton r in new[] { rbCurrent, rbBatch, rbGeometry, rbParameters }) r.Click += (a, b) => updateEnabled();
            updateEnabled();

            w.Find<Button>("btnAddFiles").Click += (a, b) => { foreach (string p in Ui.PickFiles("Select Revit models", "Revit models (*.rvt)|*.rvt")) addFile(p); refresh(); };
            w.Find<Button>("btnAddFolder").Click += (a, b) =>
            {
                string folder = Ui.PickFolder("Folder with Revit models");
                if (folder == null) return;
                var option = Ui.IsOn(w.Find<CheckBox>("chkSubfolders")) ? SearchOption.AllDirectories : SearchOption.TopDirectoryOnly;
                try { foreach (string p in Directory.GetFiles(folder, "*.rvt", option).OrderBy(p => p)) addFile(p); }
                catch (Exception ex) { status.Text = "Could not read the folder: " + ex.Message; }
                refresh();
            };
            w.Find<Button>("btnClearFiles").Click += (a, b) => { spFiles.Children.Clear(); fileBoxes.Clear(); refresh(); };
            w.Find<Button>("btnFilesAll").Click += (a, b) => { foreach (var x in fileBoxes.Where(x => x.Visibility == Visibility.Visible)) x.IsChecked = true; refresh(); };
            w.Find<Button>("btnFilesNone").Click += (a, b) => { foreach (var x in fileBoxes.Where(x => x.Visibility == Visibility.Visible)) x.IsChecked = false; refresh(); };
            txt["modelFilter"].TextChanged += (a, b) => refresh();
            w.Find<Button>("btnCancel").Click += (a, b) => w.Close();

            Options result = null;
            w.Find<Button>("btnRun").Click += (a, b) =>
            {
                var o = new Options();
                foreach (string name in Toggles) o.Flags[name] = Ui.IsOn(w.Find<CheckBox>(name));
                foreach (var kv in txt) o.Text[kv.Key] = kv.Value.Text ?? "";
                o.Text["source"] = Ui.IsOn(rbBatch) ? "batch" : "current";
                o.Text["scope"] = Ui.IsOn(rbView) ? "view" : Ui.IsOn(rbSelection) ? "selection" : "model";
                o.Text["method"] = Ui.IsOn(rbParameters) ? "parameters" : "geometry";
                o.Files = fileBoxes.Where(x => x.Visibility == Visibility.Visible && x.IsChecked == true).Select(x => (string)x.Tag).ToList();
                Func<string, string[]> split = k => o.T(k).Split(';').Select(n => n.Trim()).Where(n => n.Length > 0).ToArray();
                o.ParamLength = split("paramLength"); o.ParamWidth = split("paramWidth"); o.ParamHeight = split("paramHeight");
                var unit = Units[Math.Max(0, cbUnits.SelectedIndex)];
                o.Unit = unit.Item1; o.Factor = unit.Item2;
                int d; o.Decimals = int.TryParse(o.T("decimals"), out d) ? Math.Max(0, Math.Min(4, d)) : unit.Item3;
                string problem = !Categories.Any(c => o[c[0]]) ? "Tick at least one category."
                               : o.T("source") == "batch" && o.Files.Count == 0 ? "Add and tick at least one model." : null;
                if (problem != null) { status.Text = problem; status.Foreground = Brushes.Firebrick; return; }
                foreach (string name in Toggles) s.SetFlag(name, o[name]);
                foreach (var kv in o.Text) s[kv.Key] = kv.Value;
                s["units"] = o.Unit; s["decimals"] = o.Decimals.ToString();
                s["files"] = string.Join("|", fileBoxes.Select(x => (string)x.Tag));
                s.Save();
                result = o;
                w.Close();
            };
            w.ShowDialog();
            return result;
        }
    }
}
