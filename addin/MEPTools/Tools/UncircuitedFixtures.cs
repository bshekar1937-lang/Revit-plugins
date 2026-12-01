using System;
using System.Collections.Generic;
using System.Data;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Electrical;
using Autodesk.Revit.UI;
using MEPTools.Common;
using TextBox = System.Windows.Controls.TextBox;
using Visibility = System.Windows.Visibility;

namespace MEPTools.Tools
{
    /// <summary>Find fixtures and devices whose electrical connectors are not
    /// assigned to a circuit.</summary>
    [Transaction(TransactionMode.Manual)]
    public class UncircuitedFixturesCommand : IExternalCommand
    {
        const string Tool = "Uncircuited Fixtures";
        const string None = "Not circuited", Partial = "Partially circuited";

        // BuiltInCategory name, ticked by default
        static readonly Tuple<string, bool>[] CategoryChoices =
        {
            Tuple.Create("OST_ElectricalFixtures", true), Tuple.Create("OST_LightingFixtures", true),
            Tuple.Create("OST_LightingDevices", true), Tuple.Create("OST_CommunicationDevices", false),
            Tuple.Create("OST_DataDevices", false), Tuple.Create("OST_FireAlarmDevices", false),
            Tuple.Create("OST_NurseCallDevices", false), Tuple.Create("OST_SecurityDevices", false),
            Tuple.Create("OST_TelephoneDevices", false), Tuple.Create("OST_AudioVisualDevices", false),
            Tuple.Create("OST_ElectricalEquipment", false), Tuple.Create("OST_MechanicalEquipment", false),
        };

        static readonly Tuple<string, string[]>[] SystemGroups =
        {
            Tuple.Create("chkPower", new[] { "PowerCircuit", "PowerBalanced", "PowerUnBalanced" }),
            Tuple.Create("chkData", new[] { "Data" }), Tuple.Create("chkCommunication", new[] { "Communication" }),
            Tuple.Create("chkFireAlarm", new[] { "FireAlarm" }), Tuple.Create("chkTelephone", new[] { "Telephone" }),
            Tuple.Create("chkSecurity", new[] { "Security" }), Tuple.Create("chkNurseCall", new[] { "NurseCall" }),
            Tuple.Create("chkControls", new[] { "Controls" }),
        };

        static readonly string[] Toggles =
        {
            "chkPower", "chkData", "chkCommunication", "chkFireAlarm", "chkTelephone", "chkSecurity", "chkNurseCall",
            "chkControls", "chkPartial", "chkDesignOptions", "chkDemolished", "chkNested", "chkColour",
            "chkSectionBox", "chkSelect"
        };

        static Dictionary<string, string> Defaults()
        {
            var d = new Dictionary<string, string>
            {
                {"scope", "model"}, {"preview", "isolate"},
                {"categories", string.Join("|", CategoryChoices.Where(c => c.Item2).Select(c => c.Item1))},
                {"chkPower", "1"}, {"chkPartial", "1"}, {"chkDesignOptions", "1"}, {"chkDemolished", "1"},
                {"chkColour", "1"}, {"chkSectionBox", "1"}, {"chkSelect", "1"}
            };
            foreach (string t in Toggles) if (!d.ContainsKey(t)) d[t] = "0";
            return d;
        }

        class Record
        {
            public FamilyInstance Element; public long Id; public string CategoryKey, Category, Level, Family, Type;
            public string Status = "", Missing = "", Circuits = "";
        }

        class Options
        {
            public Dictionary<string, bool> Flags = new Dictionary<string, bool>();
            public string Scope, Preview;
            public HashSet<string> Categories, Levels, Families;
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
            var categories = new List<Tuple<string, string, BuiltInCategory, bool>>();
            foreach (var c in CategoryChoices)
            {
                BuiltInCategory? bic = Rv.Category(c.Item1);
                if (bic == null) continue;
                Category cat = null;
                try { cat = Category.GetCategory(doc, bic.Value); } catch { }
                if (cat != null) categories.Add(Tuple.Create(c.Item1, cat.Name, bic.Value, c.Item2));
            }
            var records = new List<Record>();
            foreach (var c in categories)
                foreach (Element e in new FilteredElementCollector(doc).OfCategory(c.Item3).WhereElementIsNotElementType())
                {
                    var fi = e as FamilyInstance;
                    if (fi == null) continue;
                    string family, type;
                    Rv.FamilyAndType(doc, e, out family, out type);
                    records.Add(new Record { Element = fi, Id = Rv.IdValue(e.Id), CategoryKey = c.Item1, Category = c.Item2,
                                             Level = Rv.LevelName(doc, e), Family = family, Type = type });
                }
            if (records.Count == 0) { Ui.Alert(Tool, "No fixtures or devices were found in this model."); return Result.Cancelled; }

            var settings = new ToolSettings("UncircuitedFixtures", Defaults());
            bool viewOk = Rv.ViewCanCollect(doc);
            bool hasSelection = uidoc.Selection.GetElementIds().Count > 0;
            Options o;
            List<Record> results;
            Dictionary<string, int> stats;
            while (true)
            {
                o = ShowDialog(records, categories, settings, hasSelection, viewOk);
                if (o == null) return Result.Cancelled;
                results = Find(uidoc, records, o, out stats);
                if (results.Count > 0) break;
                if (!Ui.Ask(Tool, "Every checked element is on a circuit.\n\n" + stats["checked"] + " element(s) checked, " +
                                  stats["circuited"] + " fully circuited, " + stats["noConnector"] +
                                  " without a connector of the ticked types.\n\nChange the filters and check again?"))
                    return Result.Cancelled;
            }

            var table = new DataTable();
            foreach (string col in new[] { "Status", "Kind", "Category", "Level", "Family", "Type", "Missing", "Circuits" })
                table.Columns.Add(col, typeof(string));
            table.Columns.Add("Id", typeof(long));
            foreach (Record r in results)
                table.Rows.Add(r.Status, r.Status == None ? "error" : "warn", r.Category, r.Level, r.Family, r.Type,
                               r.Missing, string.IsNullOrEmpty(r.Circuits) ? "-" : r.Circuits, r.Id);

            var spec = new ResultsSpec
            {
                Title = "Uncircuited fixtures",
                Subtitle = "Red = no connector on a circuit, orange = some connectors on a circuit. Search to narrow, then show in 3D.",
                Badge = "CKT",
                Table = table,
                Sort = "Level ASC, Category ASC",
                AllowSelect = true,
                PrimaryText = o.Preview == "none" ? null : "Show in 3D  →",
                CsvName = "Uncircuited_Fixtures",
                Columns =
                {
                    new Col("STATUS", "Status", ColKind.Status, "170"),
                    new Col("LEVEL", "Level", ColKind.Muted, "120"),
                    new Col("CATEGORY", "Category", ColKind.Muted, "150"),
                    new Col("FAMILY : TYPE", "Family", ColKind.TwoLine, "*", "Type"),
                    new Col("UNCONNECTED", "Missing", ColKind.Text, "170"),
                    new Col("ON CIRCUIT", "Circuits", ColKind.Mono, "150"),
                    new Col("ID", "Id", ColKind.Muted, "90"),
                },
                Stats =
                {
                    new Stat("Not circuited", stats[None], "#DC2626"),
                    new Stat("Partially circuited", stats[Partial], "#D97706"),
                    new Stat("Fully circuited", stats["circuited"], "#16A34A"),
                    new Stat("No connector of ticked types", stats["noConnector"], "#64748B"),
                },
            };
            List<DataRow> picked;
            ResultsAction action = ResultsWindow.Show(spec, out picked);
            if (action == ResultsAction.Closed) return Result.Succeeded;
            var pickedIds = new HashSet<long>(picked.Select(r => (long)r["Id"]));
            var ids = pickedIds.Select(Rv.NewId).ToList();
            if (action == ResultsAction.Select)
            {
                uidoc.Selection.SetElementIds(ids);
                uidoc.ShowElements(ids);
                return Result.Succeeded;
            }

            View3D view;
            using (var t = new Transaction(doc, "Uncircuited Fixtures - 3D preview"))
            {
                t.Start();
                view = Rv.FindOrCreate3DView(doc, Rv.PreviewViewName(doc, "Uncircuited Fixtures"));
                Rv.ResetView(doc, view);
                Rv.ShowCategories(doc, view, categories.Where(c => o.Categories.Contains(c.Item1)).Select(c => c.Item3));
                if (o["chkColour"])
                {
                    ElementId solid = Rv.SolidFillId(doc);
                    var red = Rv.ColourOverride(new Autodesk.Revit.DB.Color(220, 30, 30), solid);
                    var orange = Rv.ColourOverride(new Autodesk.Revit.DB.Color(245, 140, 20), solid);
                    foreach (Record r in results.Where(x => pickedIds.Contains(x.Id)))
                        view.SetElementOverrides(r.Element.Id, r.Status == None ? red : orange);
                }
                Rv.FocusElements(doc, view, ids, o.Preview == "isolate", o["chkSectionBox"]);
                t.Commit();
            }
            Rv.OpenAndZoom(uidoc, view, o["chkSelect"] ? ids : null);
            return Result.Succeeded;
        }

        // ------------------------------------------------------------------------
        Options ShowDialog(List<Record> records, List<Tuple<string, string, BuiltInCategory, bool>> categories,
                           ToolSettings s, bool hasSelection, bool viewOk)
        {
            Window w = Ui.LoadWindow("UncircuitedFixtures");
            var rbModel = w.Find<RadioButton>("rbModel");
            var rbView = w.Find<RadioButton>("rbView");
            var rbSelection = w.Find<RadioButton>("rbSelection");
            var rbIsolate = w.Find<RadioButton>("rbIsolate");
            var rbHalftone = w.Find<RadioButton>("rbHalftone");
            var rbNoView = w.Find<RadioButton>("rbNoView");
            var status = w.Find<TextBlock>("tbStatus");
            w.Find<CheckBox>("chkReport").Visibility = Visibility.Collapsed;
            w.Find<CheckBox>("chkCsv").Visibility = Visibility.Collapsed;

            foreach (string name in Toggles) w.Find<CheckBox>(name).IsChecked = s.Flag(name);
            rbView.IsEnabled = viewOk;
            rbSelection.IsEnabled = hasSelection;
            if (s["scope"] == "view" && viewOk) rbView.IsChecked = true;
            else if (s["scope"] == "selection" && hasSelection) rbSelection.IsChecked = true;
            else rbModel.IsChecked = true;
            (s["preview"] == "halftone" ? rbHalftone : s["preview"] == "none" ? rbNoView : rbIsolate).IsChecked = true;

            var ticked = new HashSet<string>(s["categories"].Split('|'));
            var catPanel = w.Find<StackPanel>("spCategories");
            var categoryBoxes = new List<CheckBox>();
            foreach (var c in categories)
            {
                CheckBox box = Ui.MakeCheckBox(c.Item2 + "  (" + records.Count(r => r.CategoryKey == c.Item1) + ")",
                                               c.Item1, ticked.Contains(c.Item1));
                catPanel.Children.Add(box);
                categoryBoxes.Add(box);
            }
            var levelBoxes = Ui.FillTickList(w.Find<StackPanel>("spLevels"), records.Select(r => r.Level));
            var familyBoxes = Ui.FillTickList(w.Find<StackPanel>("spFamilies"), records.Select(r => r.Family));
            w.Find<Button>("btnCategoriesAll").Click += (a, b) => Ui.Tick(categoryBoxes, true);
            w.Find<Button>("btnCategoriesNone").Click += (a, b) => Ui.Tick(categoryBoxes, false);
            w.Find<Button>("btnLevelsAll").Click += (a, b) => Ui.Tick(levelBoxes, true);
            w.Find<Button>("btnLevelsNone").Click += (a, b) => Ui.Tick(levelBoxes, false);
            w.Find<Button>("btnFamiliesAll").Click += (a, b) => Ui.Tick(familyBoxes, true);
            w.Find<Button>("btnFamiliesNone").Click += (a, b) => Ui.Tick(familyBoxes, false);
            w.Find<Button>("btnCancel").Click += (a, b) => w.Close();
            status.Text = records.Count + " element(s) found in the listed categories.";

            Options result = null;
            w.Find<Button>("btnFind").Click += (a, b) =>
            {
                var o = new Options();
                foreach (string name in Toggles) o.Flags[name] = Ui.IsOn(w.Find<CheckBox>(name));
                o.Scope = Ui.IsOn(rbView) ? "view" : Ui.IsOn(rbSelection) ? "selection" : "model";
                o.Preview = Ui.IsOn(rbHalftone) ? "halftone" : Ui.IsOn(rbNoView) ? "none" : "isolate";
                o.Categories = Ui.Ticked(categoryBoxes);
                o.Levels = Ui.Ticked(levelBoxes);
                o.Families = Ui.Ticked(familyBoxes);
                string problem = !SystemGroups.Any(g => o[g.Item1]) ? "Tick at least one connector type."
                               : o.Categories.Count == 0 ? "Tick at least one category."
                               : o.Levels.Count == 0 ? "Tick at least one level."
                               : o.Families.Count == 0 ? "Tick at least one family." : null;
                if (problem != null) { status.Text = problem; status.Foreground = Brushes.Firebrick; return; }
                foreach (string name in Toggles) s.SetFlag(name, o[name]);
                s["scope"] = o.Scope; s["preview"] = o.Preview; s["categories"] = string.Join("|", o.Categories);
                s.Save();
                result = o;
                w.Close();
            };
            w.ShowDialog();
            return result;
        }

        static bool ConnectorCircuited(Connector c)
        {
            try
            {
                foreach (Connector r in c.AllRefs)
                    if (r.Owner is ElectricalSystem) return true;
            }
            catch { }
            return false;
        }

        static string CircuitLabel(ElectricalSystem s)
        {
            var parts = new List<string>();
            try { if (!string.IsNullOrEmpty(s.PanelName)) parts.Add(s.PanelName); } catch { }
            try { if (!string.IsNullOrEmpty(s.CircuitNumber)) parts.Add(s.CircuitNumber); } catch { }
            return parts.Count > 0 ? string.Join("/", parts) : "circuit " + Rv.IdValue(s.Id);
        }

        List<Record> Find(UIDocument uidoc, List<Record> records, Options o, out Dictionary<string, int> stats)
        {
            Document doc = uidoc.Document;
            HashSet<long> scope = o.Scope == "view" ? Rv.IdsInView(doc, doc.ActiveView)
                                : o.Scope == "selection" ? new HashSet<long>(uidoc.Selection.GetElementIds().Select(Rv.IdValue))
                                : null;
            var wanted = new HashSet<string>(SystemGroups.Where(g => o[g.Item1]).SelectMany(g => g.Item2));
            stats = new Dictionary<string, int> { { "checked", 0 }, { "noConnector", 0 }, { "circuited", 0 }, { None, 0 }, { Partial, 0 } };
            var results = new List<Record>();
            foreach (Record r in records)
            {
                if (!o.Categories.Contains(r.CategoryKey)) continue;
                if (scope != null && !scope.Contains(r.Id)) continue;
                if (!o.Levels.Contains(r.Level) || !o.Families.Contains(r.Family)) continue;
                FamilyInstance e = r.Element;
                if (o["chkDesignOptions"] && Rv.IsSecondaryDesignOption(e)) continue;
                if (o["chkDemolished"] && Rv.IsDemolished(e)) continue;
                if (o["chkNested"] && e.SuperComponent != null) continue;

                ISet<ElectricalSystem> systems = Rv.ElectricalSystems(e);
                var systemTypes = new HashSet<string>(systems.Select(x => x.SystemType.ToString()));
                var connectors = new List<Tuple<string, bool>>();
                ConnectorManager manager = e.MEPModel != null ? e.MEPModel.ConnectorManager : null;
                if (manager != null)
                    foreach (Connector c in manager.Connectors)
                    {
                        string typeName;
                        try
                        {
                            if (c.Domain != Domain.DomainElectrical) continue;
                            typeName = c.ElectricalSystemType.ToString();
                        }
                        catch { continue; }
                        if (!wanted.Contains(typeName)) continue;
                        connectors.Add(Tuple.Create(typeName, ConnectorCircuited(c) || systemTypes.Contains(typeName)));
                    }
                stats["checked"]++;
                if (connectors.Count == 0) { stats["noConnector"]++; continue; }
                int connected = connectors.Count(c => c.Item2);
                if (connected == connectors.Count) { stats["circuited"]++; continue; }
                string status = connected == 0 ? None : Partial;
                stats[status]++;
                if (status == Partial && !o["chkPartial"]) continue;
                r.Status = status;
                r.Missing = string.Join(", ", connectors.Where(c => !c.Item2).Select(c => c.Item1).Distinct().OrderBy(x => x));
                r.Circuits = string.Join(", ", systems.Select(CircuitLabel).Distinct().OrderBy(x => x));
                results.Add(r);
            }
            return results;
        }
    }
}
