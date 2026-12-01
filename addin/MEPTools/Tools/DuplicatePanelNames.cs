using System;
using System.Collections.Generic;
using System.Data;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using MEPTools.Common;
using Grid = System.Windows.Controls.Grid;
using TextBox = System.Windows.Controls.TextBox;
using ComboBox = System.Windows.Controls.ComboBox;
using Visibility = System.Windows.Visibility;

namespace MEPTools.Tools
{
    /// <summary>Find panels that share the same Panel Name (or any text
    /// parameter), review them in a table and show them coloured in 3D.</summary>
    [Transaction(TransactionMode.Manual)]
    public class DuplicatePanelNamesCommand : IExternalCommand
    {
        const string Tool = "Duplicate Panel Names";

        static readonly string[][] Categories =
        {
            new[] { "chkEquipment", "OST_ElectricalEquipment", "Electrical Equipment" },
            new[] { "chkFixtures", "OST_ElectricalFixtures", "Electrical Fixtures" },
        };

        static readonly string[] Colours =
        {
            "#E6194B", "#3CB44B", "#0082C8", "#F58230", "#911EB4", "#46C8C8", "#F032E6", "#D2B400",
            "#008080", "#AA6E28", "#800000", "#000080", "#808000", "#FF69B4", "#6464FF", "#00C878"
        };

        static readonly string[] Toggles =
        {
            "chkEquipment", "chkFixtures", "chkIgnoreCase", "chkTrim", "chkSeparators", "chkSkipEmpty",
            "chkDesignOptions", "chkDemolished", "chkColour", "chkSectionBox", "chkSelect", "chkReport"
        };

        static Dictionary<string, string> Defaults()
        {
            return new Dictionary<string, string>
            {
                {"parameter", ""}, {"contains", ""}, {"scope", "model"}, {"preview", "isolate"},
                {"chkEquipment", "1"}, {"chkFixtures", "0"}, {"chkIgnoreCase", "1"}, {"chkTrim", "1"},
                {"chkSeparators", "0"}, {"chkSkipEmpty", "1"}, {"chkDesignOptions", "1"}, {"chkDemolished", "1"},
                {"chkColour", "1"}, {"chkSectionBox", "1"}, {"chkSelect", "1"}, {"chkReport", "1"}
            };
        }

        class Record
        {
            public Element Element; public long Id; public string CategoryKey, Category, Level, Family, Type;
            public string Raw, Key;
        }

        class Options
        {
            public Dictionary<string, bool> Flags = new Dictionary<string, bool>();
            public string Parameter, Contains, Scope, Preview;
            public HashSet<string> Levels, Families;
            public bool this[string k] { get { bool v; return Flags.TryGetValue(k, out v) && v; } }
        }

        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            if (!License.Check()) return Result.Cancelled;
            try { return Run(data.Application.ActiveUIDocument); }
            catch (Autodesk.Revit.Exceptions.OperationCanceledException) { return Result.Cancelled; }
            catch (Exception ex) { Ui.Error(Tool, ex); return Result.Failed; }
        }

        Result Run(UIDocument uidoc)
        {
            Document doc = uidoc.Document;
            var records = new List<Record>();
            foreach (string[] c in Categories)
            {
                BuiltInCategory? bic = Rv.Category(c[1]);
                if (bic == null) continue;
                foreach (Element e in new FilteredElementCollector(doc).OfCategory(bic.Value).WhereElementIsNotElementType())
                {
                    string family, type;
                    Rv.FamilyAndType(doc, e, out family, out type);
                    records.Add(new Record { Element = e, Id = Rv.IdValue(e.Id), CategoryKey = c[0], Category = c[2],
                                             Level = Rv.LevelName(doc, e), Family = family, Type = type });
                }
            }
            if (records.Count == 0)
            {
                Ui.Alert(Tool, "No Electrical Equipment or Electrical Fixtures were found in this model.");
                return Result.Cancelled;
            }

            var settings = new ToolSettings("DuplicatePanelNames", Defaults());
            bool viewOk = Rv.ViewCanCollect(doc);
            bool hasSelection = uidoc.Selection.GetElementIds().Count > 0;
            List<Tuple<string, List<Record>>> groups;
            int counted;
            Options o;
            while (true)
            {
                o = ShowDialog(records, settings, hasSelection, viewOk);
                if (o == null) return Result.Cancelled;
                groups = FindDuplicates(uidoc, records, o, out counted);
                if (groups.Count > 0) break;
                if (!Ui.Ask(Tool, "No duplicate names were found among the " + counted +
                                  " element(s) that match the filters.\n\nChange the filters and search again?"))
                    return Result.Cancelled;
            }

            // ---- results table -------------------------------------------------
            var colourOf = new Dictionary<string, string>();
            for (int i = 0; i < groups.Count; i++) colourOf[groups[i].Item1] = Colours[i % Colours.Length];
            var table = new DataTable();
            foreach (string col in new[] { "Colour", "Group", "Name", "Level", "Family", "Type", "Category" })
                table.Columns.Add(col, typeof(string));
            table.Columns.Add("Count", typeof(int));
            table.Columns.Add("Id", typeof(long));
            foreach (var g in groups)
                foreach (Record r in g.Item2)
                    table.Rows.Add(colourOf[g.Item1], g.Item1, r.Raw, r.Level, r.Family, r.Type, r.Category, g.Item2.Count, r.Id);

            string param = string.IsNullOrEmpty(o.Parameter) ? "Panel Name" : o.Parameter;
            var spec = new ResultsSpec
            {
                Title = "Duplicate " + param + " values",
                Subtitle = "Each colour is one group of elements sharing a name. Search to narrow the groups, then show them in 3D.",
                Badge = "DUP",
                Table = table,
                Sort = "Group ASC, Level ASC",
                AllowSelect = true,
                PrimaryText = o.Preview == "none" ? null : "Show in 3D  →",
                CsvName = "Duplicate_Panel_Names",
                Footnote = "Select & zoom selects the highlighted rows in Revit.",
                Columns =
                {
                    new Col("", "Colour", ColKind.Swatch, "40"),
                    new Col("GROUP", "Group", ColKind.NamePill, "190"),
                    new Col("COUNT", "Count", ColKind.Number, "70"),
                    new Col("NAME", "Name", ColKind.Mono, "150"),
                    new Col("LEVEL", "Level", ColKind.Muted, "120"),
                    new Col("FAMILY : TYPE", "Family", ColKind.TwoLine, "*", "Type"),
                    new Col("CATEGORY", "Category", ColKind.Muted, "150"),
                    new Col("ID", "Id", ColKind.Muted, "90"),
                },
                Stats =
                {
                    new Stat("Elements checked", counted, "#2563EB"),
                    new Stat("Duplicate groups", groups.Count, "#DC2626"),
                    new Stat("Elements involved", groups.Sum(g => g.Item2.Count), "#D97706"),
                },
            };

            List<DataRow> picked;
            ResultsAction action = ResultsWindow.Show(spec, out picked);
            if (action == ResultsAction.Closed) return Result.Succeeded;
            var pickedIds = new HashSet<long>(picked.Select(r => (long)r["Id"]));
            if (action == ResultsAction.Select)
            {
                var ids = pickedIds.Select(Rv.NewId).ToList();
                uidoc.Selection.SetElementIds(ids);
                uidoc.ShowElements(ids);
                return Result.Succeeded;
            }

            // ---- 3D preview of the shown groups --------------------------------
            var shown = groups.Select(g => Tuple.Create(g.Item1, g.Item2.Where(r => pickedIds.Contains(r.Id)).ToList()))
                              .Where(g => g.Item2.Count > 0).ToList();
            var all = shown.SelectMany(g => g.Item2).Select(r => r.Element.Id).ToList();
            View3D view;
            using (var t = new Transaction(doc, "Duplicate Panel Names - 3D preview"))
            {
                t.Start();
                view = Rv.FindOrCreate3DView(doc, Rv.PreviewViewName(doc, "Duplicate Panel Names"));
                Rv.ResetView(doc, view);
                Rv.ShowCategories(doc, view, Categories.Select(c => Rv.Category(c[1])).Where(b => b != null).Select(b => b.Value));
                if (o["chkColour"])
                {
                    ElementId solid = Rv.SolidFillId(doc);
                    foreach (var g in shown)
                    {
                        System.Windows.Media.Color c = (System.Windows.Media.Color)ColorConverter.ConvertFromString(colourOf[g.Item1]);
                        OverrideGraphicSettings ogs = Rv.ColourOverride(new Autodesk.Revit.DB.Color(c.R, c.G, c.B), solid);
                        foreach (Record r in g.Item2) view.SetElementOverrides(r.Element.Id, ogs);
                    }
                }
                Rv.FocusElements(doc, view, all, o.Preview == "isolate", o["chkSectionBox"]);
                t.Commit();
            }
            Rv.OpenAndZoom(uidoc, view, o["chkSelect"] ? all : null);
            return Result.Succeeded;
        }

        // ------------------------------------------------------------------------
        Options ShowDialog(List<Record> records, ToolSettings s, bool hasSelection, bool viewOk)
        {
            Window w = Ui.LoadWindow("DuplicatePanelNames");
            var txtParameter = w.Find<TextBox>("txtParameter");
            var txtContains = w.Find<TextBox>("txtContains");
            var rbModel = w.Find<RadioButton>("rbModel");
            var rbView = w.Find<RadioButton>("rbView");
            var rbSelection = w.Find<RadioButton>("rbSelection");
            var rbIsolate = w.Find<RadioButton>("rbIsolate");
            var rbHalftone = w.Find<RadioButton>("rbHalftone");
            var rbNoView = w.Find<RadioButton>("rbNoView");
            var status = w.Find<TextBlock>("tbStatus");
            w.Find<CheckBox>("chkReport").Content = "Show results table";
            w.Find<CheckBox>("chkReport").Visibility = Visibility.Collapsed;   // always shown
            w.Find<CheckBox>("chkCsv").Visibility = Visibility.Collapsed;      // export is in the table

            txtParameter.Text = s["parameter"];
            txtContains.Text = s["contains"];
            foreach (string name in Toggles) w.Find<CheckBox>(name).IsChecked = s.Flag(name);
            rbView.IsEnabled = viewOk;
            rbSelection.IsEnabled = hasSelection;
            if (s["scope"] == "view" && viewOk) rbView.IsChecked = true;
            else if (s["scope"] == "selection" && hasSelection) rbSelection.IsChecked = true;
            else rbModel.IsChecked = true;
            (s["preview"] == "halftone" ? rbHalftone : s["preview"] == "none" ? rbNoView : rbIsolate).IsChecked = true;

            var levelBoxes = Ui.FillTickList(w.Find<StackPanel>("spLevels"), records.Select(r => r.Level));
            var familyBoxes = Ui.FillTickList(w.Find<StackPanel>("spFamilies"), records.Select(r => r.Family));
            w.Find<Button>("btnLevelsAll").Click += (a, b) => Ui.Tick(levelBoxes, true);
            w.Find<Button>("btnLevelsNone").Click += (a, b) => Ui.Tick(levelBoxes, false);
            w.Find<Button>("btnFamiliesAll").Click += (a, b) => Ui.Tick(familyBoxes, true);
            w.Find<Button>("btnFamiliesNone").Click += (a, b) => Ui.Tick(familyBoxes, false);
            w.Find<Button>("btnCancel").Click += (a, b) => w.Close();
            status.Text = records.Count + " element(s) found in the supported categories.";

            Options result = null;
            w.Find<Button>("btnFind").Click += (a, b) =>
            {
                var o = new Options();
                foreach (string name in Toggles) o.Flags[name] = Ui.IsOn(w.Find<CheckBox>(name));
                o.Parameter = (txtParameter.Text ?? "").Trim();
                o.Contains = txtContains.Text ?? "";
                o.Scope = Ui.IsOn(rbView) ? "view" : Ui.IsOn(rbSelection) ? "selection" : "model";
                o.Preview = Ui.IsOn(rbHalftone) ? "halftone" : Ui.IsOn(rbNoView) ? "none" : "isolate";
                o.Levels = Ui.Ticked(levelBoxes);
                o.Families = Ui.Ticked(familyBoxes);
                string problem = !(o["chkEquipment"] || o["chkFixtures"]) ? "Tick at least one category."
                               : o.Levels.Count == 0 ? "Tick at least one level."
                               : o.Families.Count == 0 ? "Tick at least one family." : null;
                if (problem != null) { status.Text = problem; status.Foreground = Brushes.Firebrick; return; }
                foreach (string name in Toggles) s.SetFlag(name, o[name]);
                s["parameter"] = o.Parameter; s["contains"] = o.Contains; s["scope"] = o.Scope; s["preview"] = o.Preview;
                s.Save();
                result = o;
                w.Close();
            };
            w.ShowDialog();
            return result;
        }

        static readonly Regex Separators = new Regex(@"[\s\-_\.]+");

        static string NameKey(string name, Options o)
        {
            string key = name;
            if (o["chkTrim"]) key = key.Trim();
            if (o["chkSeparators"]) key = Separators.Replace(key, "");
            if (o["chkIgnoreCase"]) key = key.ToUpperInvariant();
            return key;
        }

        static string ReadName(Element e, string parameterName)
        {
            Parameter p;
            if (!string.IsNullOrEmpty(parameterName))
            {
                p = e.LookupParameter(parameterName);
                if (p == null)
                {
                    Element t = e.Document.GetElement(e.GetTypeId());
                    if (t != null) p = t.LookupParameter(parameterName);
                }
                if (p == null) return null;
                return p.StorageType == StorageType.String ? (p.AsString() ?? "") : (p.AsValueString() ?? "");
            }
            return Rv.PanelName(e);
        }

        List<Tuple<string, List<Record>>> FindDuplicates(UIDocument uidoc, List<Record> records, Options o, out int counted)
        {
            Document doc = uidoc.Document;
            HashSet<long> scope = o.Scope == "view" ? Rv.IdsInView(doc, doc.ActiveView)
                                : o.Scope == "selection" ? new HashSet<long>(uidoc.Selection.GetElementIds().Select(Rv.IdValue))
                                : null;
            string contains = o.Contains.Trim();
            string containsKey = contains.Length > 0 ? NameKey(contains, o) : "";
            var byKey = new Dictionary<string, List<Record>>();
            counted = 0;
            foreach (Record r in records)
            {
                if (!o[r.CategoryKey]) continue;
                if (scope != null && !scope.Contains(r.Id)) continue;
                if (!o.Levels.Contains(r.Level) || !o.Families.Contains(r.Family)) continue;
                if (o["chkDesignOptions"] && Rv.IsSecondaryDesignOption(r.Element)) continue;
                if (o["chkDemolished"] && Rv.IsDemolished(r.Element)) continue;
                string raw = ReadName(r.Element, o.Parameter);
                if (raw == null) continue;
                string key = NameKey(raw, o);
                if (o["chkSkipEmpty"] && key.Trim().Length == 0) continue;
                if (containsKey.Length > 0 && !key.Contains(containsKey)) continue;
                r.Raw = raw; r.Key = key;
                counted++;
                List<Record> list;
                if (!byKey.TryGetValue(key, out list)) byKey[key] = list = new List<Record>();
                list.Add(r);
            }
            return byKey.Values.Where(l => l.Count > 1).Select(l =>
            {
                var spellings = l.Select(m => m.Raw).Distinct().OrderBy(x => x).ToList();
                string display = spellings.Count == 1 && spellings[0] == "" ? "(empty)" : string.Join(" / ", spellings);
                return Tuple.Create(display, l.OrderBy(m => m.Level).ThenBy(m => m.Id).ToList());
            }).OrderBy(g => g.Item1.ToUpperInvariant()).ToList();
        }
    }
}
