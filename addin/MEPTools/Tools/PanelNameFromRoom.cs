using System;
using System.Collections.Generic;
using System.Data;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Architecture;
using Autodesk.Revit.UI;
using MEPTools.Common;
using TextBox = System.Windows.Controls.TextBox;
using ComboBox = System.Windows.Controls.ComboBox;
using Visibility = System.Windows.Visibility;
using Transform = Autodesk.Revit.DB.Transform;

namespace MEPTools.Tools
{
    /// <summary>Name DB panels after the room they stand in, e.g. room 304 ->
    /// DB-A2-L03-04. Rooms from this model or a linked model.</summary>
    [Transaction(TransactionMode.Manual)]
    public class PanelNameFromRoomCommand : IExternalCommand
    {
        const string Tool = "Panel Name from Room";
        static readonly string[] Tokens = { "prefix", "floor", "unit", "number", "name", "short", "level", "old", "mark" };
        static readonly double[] ProbeOffsetsMm = { 300, 600 };
        static readonly double[] ProbeHeightsMm = { 0, 500, 1500 };
        static readonly string[] Toggles = { "chkIgnoreCase", "chkShortName", "chkSuffix", "chkSkipDuplicates", "chkReport", "chkSelect", "chk3D" };

        static Dictionary<string, string> Defaults()
        {
            return new Dictionary<string, string>
            {
                {"source", ""}, {"roomName", "GUEST"}, {"roomNumber", ""}, {"shortParam", "Short Name"},
                {"shortContains", ""}, {"shortUnticked", ""}, {"panelContains", "DB"},
                {"template", "{prefix}-L{floor}-{unit}"}, {"prefix", "DB-A2"}, {"unitDigits", "2"}, {"floorDigits", "2"},
                {"separator", "-"}, {"copyParams", ""}, {"scope", "model"}, {"rename", "differ"},
                {"chkIgnoreCase", "1"}, {"chkShortName", "1"}, {"chkSuffix", "1"}, {"chkSkipDuplicates", "1"},
                {"chkReport", "1"}, {"chkSelect", "1"}, {"chk3D", "1"}
            };
        }

        // ---- data ------------------------------------------------------------------
        class Panel
        {
            public FamilyInstance Element; public long Id; public string Level, Family, Type, OldName, Mark;
            public Parameter NameParameter;
            public RoomInfo Room, ShortRoom; public string NewName, Status = "";
        }

        class RoomInfo
        {
            public long Key; public string Number, Name, Level, Short;
            public RoomInfo(Room room, string shortParameter)
            {
                Key = Rv.IdValue(room.Id);
                Number = room.Number ?? "";
                Name = Rv.Text(room.get_Parameter(BuiltInParameter.ROOM_NAME));
                Level = room.Level != null ? room.Level.Name : "";
                Short = string.IsNullOrEmpty(shortParameter) ? "" : Rv.Text(room.LookupParameter(shortParameter)).Trim();
            }
        }

        class RoomSource
        {
            public string Label; public Document Doc; public Transform ToLocal;
            public Room RoomAt(XYZ p)
            {
                if (ToLocal != null) p = ToLocal.OfPoint(p);
                try { return Doc.GetRoomAtPoint(p); } catch { return null; }
            }
        }

        class Options
        {
            public Dictionary<string, bool> Flags = new Dictionary<string, bool>();
            public Dictionary<string, string> Text = new Dictionary<string, string>();
            public int SourceIndex, UnitDigits, FloorDigits;
            public HashSet<string> Levels, Families, ShortValues;  // ShortValues null = no filter
            public bool this[string k] { get { bool v; return Flags.TryGetValue(k, out v) && v; } }
            public string T(string k) { string v; return Text.TryGetValue(k, out v) ? v : ""; }
        }

        readonly Dictionary<string, Room> _roomCache = new Dictionary<string, Room>();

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
            var panels = new List<Panel>();
            foreach (Element e in new FilteredElementCollector(doc).OfCategory(BuiltInCategory.OST_ElectricalEquipment).WhereElementIsNotElementType())
            {
                var fi = e as FamilyInstance;
                Parameter p = fi == null ? null : fi.get_Parameter(BuiltInParameter.RBS_ELEC_PANEL_NAME);
                if (p == null) continue;
                string family, type;
                Rv.FamilyAndType(doc, e, out family, out type);
                panels.Add(new Panel
                {
                    Element = fi, Id = Rv.IdValue(e.Id), Level = Rv.LevelName(doc, e), Family = family, Type = type,
                    NameParameter = p, OldName = p.AsString() ?? "", Mark = Rv.Text(e.get_Parameter(BuiltInParameter.ALL_MODEL_MARK))
                });
            }
            if (panels.Count == 0) { Ui.Alert(Tool, "No electrical equipment with a Panel Name was found in this model."); return Result.Cancelled; }

            var sources = new List<RoomSource> { new RoomSource { Label = "This model", Doc = doc } };
            foreach (RevitLinkInstance link in new FilteredElementCollector(doc).OfClass(typeof(RevitLinkInstance)))
            {
                Document ld = link.GetLinkDocument();
                if (ld != null) sources.Add(new RoomSource { Label = "Link: " + link.Name, Doc = ld, ToLocal = link.GetTotalTransform().Inverse });
            }

            var settings = new ToolSettings("PanelNameFromRoom", Defaults());
            if (settings["template"] == "DB-{number}") settings["template"] = Defaults()["template"];
            bool viewOk = Rv.ViewCanCollect(doc);
            bool hasSelection = uidoc.Selection.GetElementIds().Count > 0;

            Options o; RoomSource source; List<Panel> proposals, noRoom, otherRoom, noShort, changes;
            while (true)
            {
                o = ShowDialog(panels, sources, settings, hasSelection, viewOk);
                if (o == null) return Result.Cancelled;
                source = sources[o.SourceIndex];
                proposals = Propose(uidoc, panels, source, o, out noRoom, out otherRoom, out noShort);
                changes = proposals.Where(p => p.Status == "").ToList();
                if (changes.Count > 0) break;
                string msg = "No panel needs a new name.\n\nPanels in matching rooms: " + proposals.Count +
                             "\nPanels in other rooms: " + otherRoom.Count + "\nPanels in rooms without " + o.T("shortParam") + ": " + noShort.Count +
                             "\nPanels where no room was found: " + noRoom.Count;
                if (noRoom.Count > 0 && source.ToLocal == null && sources.Count > 1)
                    msg += "\n\nTip: the rooms may be in a linked model - pick the link under 'Take rooms from'.";
                if (!Ui.Ask(Tool, msg + "\n\nChange the options and try again?")) return Result.Cancelled;
            }

            // ---- preview table --------------------------------------------------------
            var skipped = proposals.Where(p => p.Status != "").ToList();
            var table = PreviewTable();
            foreach (Panel p in changes) AddRow(table, p, p.Room, p.NewName, "Will be renamed", true, "");
            foreach (Panel p in skipped)
                AddRow(table, p, p.Room, p.NewName, p.Status == "Unchanged" ? "Already correct" : p.Status, false,
                       p.Status == "Unchanged" ? "same" : "warn");
            foreach (Panel p in noShort) AddRow(table, p, p.ShortRoom, "", "Room has no " + o.T("shortParam"), false, "error");
            foreach (Panel p in otherRoom) AddRow(table, p, null, "", "Room does not match the filters", false, "error");
            foreach (Panel p in noRoom) AddRow(table, p, null, "", "No room found", false, "error");

            var spec = new ResultsSpec
            {
                Title = "Preview panel names",
                Subtitle = "Rooms from " + source.Label + "  •  existing Panel Name on the left, the new name built from the room in blue.",
                Badge = "DB", Table = table, HasApply = true, Sort = "CanApply DESC, Level ASC, RoomNo ASC",
                PrimaryText = "Rename ticked panels  →", CsvName = "Panel_Name_Preview",
                Footnote = "Nothing is written until you press Rename. One Ctrl+Z undoes it.",
                Columns =
                {
                    new Col("APPLY", "Apply", ColKind.Check, "62"),
                    new Col("EXISTING PANEL NAME", "Existing", ColKind.Mono, "180"),
                    new Col("", "", ColKind.Arrow, "34"),
                    new Col("NEW PANEL NAME", "New", ColKind.NamePill, "200"),
                    new Col("ROOM", "RoomNo", ColKind.TwoLine, "200", "RoomName"),
                    new Col("SHORT NAME", "Short", ColKind.Text, "100"),
                    new Col("LEVEL", "Level", ColKind.Muted, "100"),
                    new Col("STATUS", "Status", ColKind.Status, "200"),
                    new Col("FAMILY : TYPE", "FamilyType", ColKind.Muted, "*"),
                    new Col("ID", "Id", ColKind.Muted, "80"),
                },
                Stats =
                {
                    new Stat("Will be renamed", changes.Count, "#16A34A"),
                    new Stat("Already correct", skipped.Count(p => p.Status == "Unchanged"), "#475569"),
                    new Stat("Skipped (duplicate / invalid)", skipped.Count(p => p.Status != "Unchanged"), "#D97706"),
                    new Stat("No matching room / Short Name", noShort.Count + otherRoom.Count + noRoom.Count, "#DC2626"),
                },
            };
            List<DataRow> ticked;
            if (ResultsWindow.Show(spec, out ticked) != ResultsAction.Primary) return Result.Cancelled;
            var chosenIds = new HashSet<long>(ticked.Select(r => (long)r["Id"]));
            var chosen = changes.Where(p => chosenIds.Contains(p.Id)).ToList();
            foreach (Panel p in changes.Where(p => !chosenIds.Contains(p.Id))) { p.Status = "Not ticked"; skipped.Add(p); }

            // ---- write -----------------------------------------------------------------
            var copyNames = o.T("copyParams").Split(';').Select(n => n.Trim()).Where(n => n.Length > 0).ToList();
            var done = new List<Panel>(); var failed = new List<Panel>();
            using (var t = new Transaction(doc, "Panel Name from Room"))
            {
                t.Start();
                foreach (Panel p in chosen)
                {
                    try
                    {
                        if (p.NameParameter.IsReadOnly) throw new InvalidOperationException("Panel Name is read-only");
                        p.NameParameter.Set(p.NewName);
                        p.Status = "Renamed";
                        var problems = WriteCopies(p, copyNames);
                        if (problems.Count > 0) p.Status = "Renamed; not copied to " + string.Join(", ", problems);
                        done.Add(p);
                    }
                    catch (Exception ex) { p.Status = "Failed: " + ex.Message; failed.Add(p); }
                }
                t.Commit();
            }

            if (o["chk3D"] && done.Count + failed.Count > 0) ShowIn3D(uidoc, done, failed);
            if (o["chkSelect"] && done.Count > 0) uidoc.Selection.SetElementIds(done.Select(p => p.Element.Id).ToList());
            if (o["chkReport"])
            {
                var report = PreviewTable();
                foreach (Panel p in done) AddRow(report, p, p.Room, p.NewName, p.Status, false, p.Status == "Renamed" ? "" : "warn");
                foreach (Panel p in failed) AddRow(report, p, p.Room, p.NewName, p.Status, false, "error");
                foreach (Panel p in skipped) AddRow(report, p, p.Room, p.NewName, p.Status, false, "same");
                foreach (Panel p in noRoom) AddRow(report, p, null, "", "No room found", false, "error");
                List<DataRow> dummy;
                ResultsWindow.Show(new ResultsSpec
                {
                    Title = "Panel names updated", Subtitle = done.Count + " renamed, " + failed.Count + " failed, " + skipped.Count + " skipped.",
                    Badge = "DB", Table = report, Sort = "Status ASC, Level ASC", CsvName = "Panel_Name_from_Room",
                    Footnote = "One Ctrl+Z reverts the renaming.",
                    Columns =
                    {
                        new Col("OLD NAME", "Existing", ColKind.Mono, "180"), new Col("", "", ColKind.Arrow, "34"),
                        new Col("NEW NAME", "New", ColKind.NamePill, "200"), new Col("ROOM", "RoomNo", ColKind.TwoLine, "200", "RoomName"),
                        new Col("SHORT NAME", "Short", ColKind.Text, "100"), new Col("LEVEL", "Level", ColKind.Muted, "100"),
                        new Col("STATUS", "Status", ColKind.Status, "*"), new Col("ID", "Id", ColKind.Muted, "80"),
                    },
                    Stats = { new Stat("Renamed", done.Count, "#16A34A"), new Stat("Failed", failed.Count, "#DC2626"), new Stat("Skipped", skipped.Count, "#475569") },
                }, out dummy);
            }
            else
            {
                Ui.Alert(Tool, done.Count + " panel(s) renamed." + (failed.Count > 0 ? "\n" + failed.Count + " failed." : "") +
                               "\n\nOne Undo (Ctrl+Z) reverts the renaming.");
            }
            return Result.Succeeded;
        }

        static DataTable PreviewTable()
        {
            var t = new DataTable();
            t.Columns.Add("Apply", typeof(bool)); t.Columns.Add("CanApply", typeof(bool));
            foreach (string c in new[] { "Existing", "New", "RoomNo", "RoomName", "Short", "Level", "Status", "Kind", "FamilyType" })
                t.Columns.Add(c, typeof(string));
            t.Columns.Add("Id", typeof(long));
            return t;
        }

        static void AddRow(DataTable t, Panel p, RoomInfo room, string newName, string status, bool canApply, string kind)
        {
            t.Rows.Add(canApply, canApply, string.IsNullOrEmpty(p.OldName) ? "(empty)" : p.OldName, newName ?? "",
                       room != null ? room.Number : "", room != null ? room.Name : "", room != null ? room.Short : "",
                       p.Level, status, kind, p.Family + " : " + p.Type, p.Id);
        }

        static List<string> WriteCopies(Panel p, List<string> names)
        {
            var problems = new List<string>();
            foreach (string name in names)
            {
                Parameter q = p.Element.LookupParameter(name);   // instance only - never type
                if (q == null) problems.Add(name + " (not on the panel)");
                else if (q.IsReadOnly) problems.Add(name + " (read-only)");
                else if (q.StorageType != StorageType.String) problems.Add(name + " (not a text parameter)");
                else if (!q.Set(p.NewName)) problems.Add(name + " (could not be set)");
            }
            return problems;
        }

        // ---- rooms ------------------------------------------------------------------
        static Room InstanceRoom(FamilyInstance fi)
        {
            Document doc = fi.Document;
            var phases = new List<Phase>();
            try { var created = doc.GetElement(fi.CreatedPhaseId) as Phase; if (created != null) phases.Add(created); } catch { }
            try { if (doc.Phases.Size > 0) phases.Add(doc.Phases.get_Item(doc.Phases.Size - 1)); } catch { }
            foreach (Phase phase in phases)
            {
                try { Room r = fi.get_Room(phase); if (r != null) return r; } catch { }
            }
            return null;
        }

        static IEnumerable<XYZ> ProbePoints(FamilyInstance fi)
        {
            XYZ origin;
            var lp = fi.Location as LocationPoint;
            if (lp != null) origin = lp.Point;
            else
            {
                BoundingBoxXYZ b = fi.get_BoundingBox(null);
                if (b == null) yield break;
                origin = (b.Min + b.Max) * 0.5;
            }
            XYZ facing = null;
            try
            {
                XYZ f = fi.FacingOrientation;
                f = new XYZ(f.X, f.Y, 0);
                if (f.GetLength() > 1e-9) facing = f.Normalize();
            }
            catch { }
            foreach (double h in ProbeHeightsMm)
            {
                XYZ b = origin + new XYZ(0, 0, Rv.MmToFeet(h));
                yield return b;
                if (facing == null) continue;
                foreach (double off in ProbeOffsetsMm)
                {
                    XYZ step = facing * Rv.MmToFeet(off);
                    yield return b + step;
                    yield return b - step;
                }
            }
        }

        Room FindRoom(RoomSource source, Panel p)
        {
            string key = source.Label + "|" + p.Id;
            Room room;
            if (_roomCache.TryGetValue(key, out room)) return room;
            room = null;
            try
            {
                if (source.ToLocal == null) room = InstanceRoom(p.Element);
                if (room == null)
                    foreach (XYZ pt in ProbePoints(p.Element))
                    {
                        room = source.RoomAt(pt);
                        if (room != null) break;
                    }
            }
            catch { room = null; }
            _roomCache[key] = room;
            return room;
        }

        // ---- naming -------------------------------------------------------------------
        static string Letters(int index)
        {
            string s = ""; index++;
            while (index > 0) { int r = (index - 1) % 26; s = (char)('A' + r) + s; index = (index - 1) / 26; }
            return s;
        }

        /// <summary>'304' -> ('03','04'); '1204' -> ('12','04'); 'A-304' -> ('03','04').</summary>
        public static bool SplitRoomNumber(string number, int unitDigits, int floorDigits, out string floor, out string unit)
        {
            floor = unit = null;
            string digits = "";
            for (int i = (number ?? "").Length - 1; i >= 0; i--)
            {
                if (char.IsDigit(number[i])) digits = number[i] + digits;
                else if (digits.Length > 0) break;
            }
            if (digits.Length <= unitDigits) return false;
            string f = digits.Substring(0, digits.Length - unitDigits).TrimStart('0');
            if (f.Length == 0) f = "0";
            floor = f.PadLeft(floorDigits, '0');
            unit = digits.Substring(digits.Length - unitDigits);
            return true;
        }

        static string Fill(string template, Dictionary<string, string> values)
        {
            string r = template;
            foreach (string t in Tokens) { string v; r = r.Replace("{" + t + "}", values.TryGetValue(t, out v) ? v : ""); }
            return r.Trim();
        }

        List<Panel> Propose(UIDocument uidoc, List<Panel> panels, RoomSource source, Options o,
                            out List<Panel> noRoom, out List<Panel> otherRoom, out List<Panel> noShort)
        {
            Document doc = uidoc.Document;
            HashSet<long> scope = o.T("scope") == "view" ? Rv.IdsInView(doc, doc.ActiveView)
                                : o.T("scope") == "selection" ? new HashSet<long>(uidoc.Selection.GetElementIds().Select(Rv.IdValue))
                                : null;
            bool ic = o["chkIgnoreCase"];
            var inRooms = new Dictionary<long, List<Panel>>();
            noRoom = new List<Panel>(); otherRoom = new List<Panel>(); noShort = new List<Panel>();
            foreach (Panel p in panels)
            {
                p.Room = null; p.NewName = null; p.Status = "";
                if (scope != null && !scope.Contains(p.Id)) continue;
                if (!o.Levels.Contains(p.Level) || !o.Families.Contains(p.Family)) continue;
                if (!Ui.Contains(p.Family + " " + p.Type, o.T("panelContains"), ic)) continue;
                if (o.T("rename") == "empty" && p.OldName.Trim().Length > 0) continue;
                Room room = FindRoom(source, p);
                if (room == null) { noRoom.Add(p); continue; }
                var info = new RoomInfo(room, o.T("shortParam"));
                if (!(Ui.Contains(info.Name, o.T("roomName"), ic) && Ui.Contains(info.Number, o.T("roomNumber"), ic))) { otherRoom.Add(p); continue; }
                if (o["chkShortName"] && info.Short.Length == 0) { p.ShortRoom = info; noShort.Add(p); continue; }
                if (!Ui.Contains(info.Short, o.T("shortContains"), ic)) { otherRoom.Add(p); continue; }
                if (o.ShortValues != null && !o.ShortValues.Contains(info.Short)) { otherRoom.Add(p); continue; }
                p.Room = info;
                List<Panel> list;
                if (!inRooms.TryGetValue(info.Key, out list)) inRooms[info.Key] = list = new List<Panel>();
                list.Add(p);
            }

            var proposals = new List<Panel>();
            string template = o.T("template");
            bool needsSplit = template.Contains("{floor}") || template.Contains("{unit}");
            foreach (var members in inRooms.Values)
            {
                members.Sort((a, b) => a.Id.CompareTo(b.Id));
                for (int i = 0; i < members.Count; i++)
                {
                    Panel p = members[i];
                    string floor, unit;
                    bool ok = SplitRoomNumber(p.Room.Number, o.UnitDigits, o.FloorDigits, out floor, out unit);
                    string name = Fill(template, new Dictionary<string, string>
                    {
                        {"prefix", o.T("prefix")}, {"floor", floor ?? ""}, {"unit", unit ?? ""}, {"number", p.Room.Number},
                        {"name", p.Room.Name}, {"short", p.Room.Short}, {"level", p.Room.Level}, {"old", p.OldName}, {"mark", p.Mark}
                    });
                    if (o["chkSuffix"] && members.Count > 1) name = name + o.T("separator") + Letters(i);
                    p.NewName = name;
                    if (needsSplit && !ok) p.Status = "Room number has too few digits";
                    else if (name.Length == 0) p.Status = "Empty name";
                    else if (name == p.OldName) p.Status = "Unchanged";
                    proposals.Add(p);
                }
            }

            if (o["chkSkipDuplicates"])
            {
                var changing = new HashSet<long>(proposals.Where(p => p.Status == "").Select(p => p.Id));
                var taken = new HashSet<string>(panels.Where(p => !changing.Contains(p.Id) && p.OldName.Length > 0)
                                                      .Select(p => p.OldName.ToUpperInvariant()));
                foreach (Panel p in proposals.Where(x => x.Status == ""))
                {
                    if (!taken.Add(p.NewName.ToUpperInvariant())) p.Status = "Duplicate name";
                }
            }
            return proposals.OrderBy(p => p.Level.ToUpperInvariant()).ThenBy(p => p.Room.Number).ThenBy(p => p.Id).ToList();
        }

        // ---- dialog -------------------------------------------------------------------
        Options ShowDialog(List<Panel> panels, List<RoomSource> sources, ToolSettings s, bool hasSelection, bool viewOk)
        {
            Window w = Ui.LoadWindow("PanelNameFromRoom");
            var cbSource = w.Find<ComboBox>("cbSource");
            var txt = new Dictionary<string, TextBox>
            {
                {"roomName", w.Find<TextBox>("txtRoomName")}, {"roomNumber", w.Find<TextBox>("txtRoomNumber")},
                {"shortParam", w.Find<TextBox>("txtShortParam")}, {"shortContains", w.Find<TextBox>("txtShortContains")},
                {"panelContains", w.Find<TextBox>("txtPanelContains")}, {"template", w.Find<TextBox>("txtTemplate")},
                {"prefix", w.Find<TextBox>("txtPrefix")}, {"unitDigits", w.Find<TextBox>("txtUnitDigits")},
                {"floorDigits", w.Find<TextBox>("txtFloorDigits")}, {"separator", w.Find<TextBox>("txtSeparator")},
                {"copyParams", w.Find<TextBox>("txtCopyParams")},
            };
            var rbModel = w.Find<RadioButton>("rbModel"); var rbView = w.Find<RadioButton>("rbView");
            var rbSelection = w.Find<RadioButton>("rbSelection");
            var rbEmpty = w.Find<RadioButton>("rbRenameEmpty"); var rbDiffer = w.Find<RadioButton>("rbRenameDiffer");
            var status = w.Find<TextBlock>("tbStatus"); var example = w.Find<TextBlock>("tbExample");
            var spShort = w.Find<StackPanel>("spShort"); var shortInfo = w.Find<TextBlock>("tbShortInfo");
            w.Find<CheckBox>("chkCsv").Visibility = Visibility.Collapsed;
            w.Find<CheckBox>("chkReport").Content = "Show report table";

            int selected = 0;
            for (int i = 0; i < sources.Count; i++) { cbSource.Items.Add(sources[i].Label); if (sources[i].Label == s["source"]) selected = i; }
            cbSource.SelectedIndex = selected;
            foreach (var kv in txt) kv.Value.Text = s[kv.Key];
            foreach (string name in Toggles) w.Find<CheckBox>(name).IsChecked = s.Flag(name);
            rbView.IsEnabled = viewOk; rbSelection.IsEnabled = hasSelection;
            if (s["scope"] == "view" && viewOk) rbView.IsChecked = true;
            else if (s["scope"] == "selection" && hasSelection) rbSelection.IsChecked = true;
            else rbModel.IsChecked = true;
            (s["rename"] == "empty" ? rbEmpty : rbDiffer).IsChecked = true;

            var levelBoxes = Ui.FillTickList(w.Find<StackPanel>("spLevels"), panels.Select(p => p.Level));
            var familyBoxes = Ui.FillTickList(w.Find<StackPanel>("spFamilies"), panels.Select(p => p.Family));
            w.Find<Button>("btnLevelsAll").Click += (a, b) => Ui.Tick(levelBoxes, true);
            w.Find<Button>("btnLevelsNone").Click += (a, b) => Ui.Tick(levelBoxes, false);
            w.Find<Button>("btnFamiliesAll").Click += (a, b) => Ui.Tick(familyBoxes, true);
            w.Find<Button>("btnFamiliesNone").Click += (a, b) => Ui.Tick(familyBoxes, false);

            Func<TextBox, int?> digits = box => { int v; return int.TryParse((box.Text ?? "").Trim(), out v) && v >= 1 && v <= 6 ? v : (int?)null; };
            Action updateExample = () =>
            {
                string floor, unit;
                SplitRoomNumber("304", digits(txt["unitDigits"]) ?? 2, digits(txt["floorDigits"]) ?? 2, out floor, out unit);
                string name = Fill(txt["template"].Text ?? "", new Dictionary<string, string>
                {
                    {"prefix", (txt["prefix"].Text ?? "").Trim()}, {"floor", floor ?? ""}, {"unit", unit ?? ""}, {"number", "304"},
                    {"name", "GUEST ROOM"}, {"short", "GR"}, {"level", "Level 3"}, {"old", "DB-OLD"}, {"mark", "M1"}
                });
                string text = "Example (room 304 GUEST ROOM, Short Name GR): " + (name.Length > 0 ? name : "(empty)");
                if (Ui.IsOn(w.Find<CheckBox>("chkSuffix")))
                    text += "   two panels: " + name + txt["separator"].Text + "A, " + name + txt["separator"].Text + "B";
                example.Text = text;
            };
            foreach (string k in new[] { "template", "prefix", "unitDigits", "floorDigits", "separator" })
                txt[k].TextChanged += (a, b) => updateExample();
            w.Find<CheckBox>("chkSuffix").Click += (a, b) => updateExample();
            updateExample();

            // Short Name tick list
            var shortBoxes = new List<CheckBox>();
            var unticked = new HashSet<string>(s["shortUnticked"].Split('|').Where(v => v.Length > 0));
            string loadedKey = null;
            Func<string> currentKey = () => cbSource.SelectedIndex + "|" + (txt["shortParam"].Text ?? "").Trim();
            Action loadShort = () =>
            {
                if (shortBoxes.Count > 0) unticked = new HashSet<string>(shortBoxes.Where(b => b.IsChecked != true).Select(b => (string)b.Tag));
                spShort.Children.Clear(); shortBoxes.Clear();
                loadedKey = currentKey();
                string param = (txt["shortParam"].Text ?? "").Trim();
                if (param.Length == 0) { shortInfo.Text = "Enter the Short Name parameter, then Reload."; return; }
                RoomSource src = sources[cbSource.SelectedIndex];
                bool ic = Ui.IsOn(w.Find<CheckBox>("chkIgnoreCase"));
                var levels = Ui.Ticked(levelBoxes); var families = Ui.Ticked(familyBoxes);
                var counts = new Dictionary<string, int>(); int found = 0;
                foreach (Panel p in panels)
                {
                    if (!levels.Contains(p.Level) || !families.Contains(p.Family)) continue;
                    if (!Ui.Contains(p.Family + " " + p.Type, txt["panelContains"].Text, ic)) continue;
                    Room room = FindRoom(src, p);
                    if (room == null) continue;
                    var info = new RoomInfo(room, param);
                    if (!(Ui.Contains(info.Name, txt["roomName"].Text, ic) && Ui.Contains(info.Number, txt["roomNumber"].Text, ic))) continue;
                    found++;
                    int c; counts.TryGetValue(info.Short, out c); counts[info.Short] = c + 1;
                }
                foreach (string v in counts.Keys.OrderBy(v => v == "" ? 1 : 0).ThenBy(v => v.ToUpperInvariant()))
                {
                    CheckBox box = Ui.MakeCheckBox((v.Length > 0 ? v : "(empty)") + "  (" + counts[v] + " panel" + (counts[v] == 1 ? "" : "s") + ")",
                                                   v, !unticked.Contains(v));
                    spShort.Children.Add(box); shortBoxes.Add(box);
                }
                shortInfo.Text = counts.Count + " Short Name value(s) from " + found + " panel(s) in matching rooms. Press Reload after changing other filters.";
            };
            w.Find<Button>("btnShortAll").Click += (a, b) => Ui.Tick(shortBoxes, true);
            w.Find<Button>("btnShortNone").Click += (a, b) => Ui.Tick(shortBoxes, false);
            w.Find<Button>("btnShortReload").Click += (a, b) => loadShort();
            cbSource.SelectionChanged += (a, b) => loadShort();
            txt["shortParam"].LostFocus += (a, b) => { if (loadedKey != currentKey()) loadShort(); };
            loadShort();

            w.Find<Button>("btnCancel").Click += (a, b) => w.Close();
            status.Text = panels.Count + " electrical equipment element(s) with a Panel Name in this model.";

            Options result = null;
            w.Find<Button>("btnFind").Click += (a, b) =>
            {
                Action<string> fail = m => { status.Text = m; status.Foreground = Brushes.Firebrick; };
                var o = new Options();
                foreach (string name in Toggles) o.Flags[name] = Ui.IsOn(w.Find<CheckBox>(name));
                foreach (var kv in txt) o.Text[kv.Key] = kv.Key == "separator" ? (kv.Value.Text ?? "") : (kv.Value.Text ?? "").Trim();
                o.Text["scope"] = Ui.IsOn(rbView) ? "view" : Ui.IsOn(rbSelection) ? "selection" : "model";
                o.Text["rename"] = Ui.IsOn(rbEmpty) ? "empty" : "differ";
                o.SourceIndex = cbSource.SelectedIndex;
                o.Levels = Ui.Ticked(levelBoxes); o.Families = Ui.Ticked(familyBoxes);
                if (loadedKey != currentKey()) loadShort();
                var tk = shortBoxes.Where(x => x.IsChecked == true).Select(x => (string)x.Tag).ToList();
                var un = shortBoxes.Where(x => x.IsChecked != true).Select(x => (string)x.Tag).ToList();
                o.ShortValues = un.Count > 0 ? new HashSet<string>(tk) : null;
                int? ud = digits(txt["unitDigits"]), fd = digits(txt["floorDigits"]);
                string tpl = o.T("template");
                if (tpl.Length == 0) { fail("Enter a name template, e.g. {prefix}-L{floor}-{unit}."); return; }
                if (ud == null || fd == null) { fail("Unit digits and floor digits must be whole numbers from 1 to 6."); return; }
                if (tpl.Contains("{prefix}") && o.T("prefix").Length == 0) { fail("Enter the building prefix, e.g. DB-A2."); return; }
                if (!Tokens.Where(x => x != "prefix").Any(x => tpl.Contains("{" + x + "}"))) { fail("The template needs a token such as {unit} or {number} - otherwise every panel gets the same name."); return; }
                bool usesShort = o["chkShortName"] || o.T("shortContains").Length > 0 || tpl.Contains("{short}");
                if (usesShort && o.T("shortParam").Length == 0) { fail("Enter the room parameter name for Short Name."); return; }
                if (shortBoxes.Count > 0 && tk.Count == 0) { fail("Tick at least one Short Name value."); return; }
                if (o.Levels.Count == 0) { fail("Tick at least one level."); return; }
                if (o.Families.Count == 0) { fail("Tick at least one family."); return; }
                o.UnitDigits = ud.Value; o.FloorDigits = fd.Value;
                foreach (string name in Toggles) s.SetFlag(name, o[name]);
                foreach (var kv in o.Text) s[kv.Key] = kv.Value;
                s["source"] = sources[o.SourceIndex].Label;
                s["shortUnticked"] = string.Join("|", un);
                s.Save();
                result = o;
                w.Close();
            };
            w.ShowDialog();
            return result;
        }

        static void ShowIn3D(UIDocument uidoc, List<Panel> done, List<Panel> failed)
        {
            Document doc = uidoc.Document;
            var ids = done.Concat(failed).Select(p => p.Element.Id).ToList();
            View3D view;
            using (var t = new Transaction(doc, "Panel Name from Room - 3D view"))
            {
                t.Start();
                view = Rv.FindOrCreate3DView(doc, Rv.PreviewViewName(doc, "Panel Name from Room"));
                Rv.ResetView(doc, view);
                Rv.ShowCategories(doc, view, new[] { BuiltInCategory.OST_ElectricalEquipment });
                ElementId solid = Rv.SolidFillId(doc);
                var green = Rv.ColourOverride(new Autodesk.Revit.DB.Color(40, 170, 70), solid);
                var red = Rv.ColourOverride(new Autodesk.Revit.DB.Color(220, 30, 30), solid);
                foreach (Panel p in done) view.SetElementOverrides(p.Element.Id, green);
                foreach (Panel p in failed) view.SetElementOverrides(p.Element.Id, red);
                Rv.FocusElements(doc, view, ids, true, true);
                t.Commit();
            }
            Rv.OpenAndZoom(uidoc, view, null);
        }
    }
}
