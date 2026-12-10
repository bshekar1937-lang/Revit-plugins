using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using Autodesk.Revit.DB;
using Border = System.Windows.Controls.Border;
using CheckBox = System.Windows.Controls.CheckBox;
using TextBox = System.Windows.Controls.TextBox;

namespace CircuitManagerPro
{
    /// <summary>TAB 5 - elements that do not have a given parameter.</summary>
    internal partial class MainWindow
    {
        private TextBox txtPmName;
        private TextBlock txtPmSummary;
        private Border bdPmSummary;
        private ListBox lstPmRows;
        private CheckBox chkPmEquip, chkPmFixt, chkPmLight, chkPmLdev, chkPmMech, chkPmOther, chkPmView, chkPmEmpty;
        private PmResult _pm;
        private readonly Dictionary<string, List<long>> _pmGroups = new Dictionary<string, List<long>>();

        private void InitParamCheck()
        {
            txtPmName = F<TextBox>("txtPmName");
            txtPmSummary = F<TextBlock>("txtPmSummary");
            bdPmSummary = F<Border>("bdPmSummary");
            lstPmRows = F<ListBox>("lstPmRows");
            chkPmEquip = F<CheckBox>("chkPmEquip"); chkPmFixt = F<CheckBox>("chkPmFixt");
            chkPmLight = F<CheckBox>("chkPmLight"); chkPmLdev = F<CheckBox>("chkPmLdev");
            chkPmMech = F<CheckBox>("chkPmMech"); chkPmOther = F<CheckBox>("chkPmOther");
            chkPmView = F<CheckBox>("chkPmView"); chkPmEmpty = F<CheckBox>("chkPmEmpty");

            txtPmName.Text = Settings.Get("MissingParameterName", ParamCheck.DefaultName);
            Click("btnPmRun", OnPmRun);
            Click("btnPmSelect", () =>
            {
                var ids = PmSelectedIds();
                _uidoc.Selection.SetElementIds(ids.Select(Rvt.Id).ToList());
                Log($"Select: {ids.Count} element(s) selected in Revit.");
                RefreshLog();
            });
            Click("btnPmZoom", () =>
            {
                var ids = PmSelectedIds();
                if (ids.Count == 0) return;
                _uidoc.ShowElements(ids.Select(Rvt.Id).ToList());
                _uidoc.Selection.SetElementIds(ids.Select(Rvt.Id).ToList());
            });
            Click("btnPmCsv", OnPmCsv);
            chkPmEmpty.Click += (s, e) => { if (_pm != null && !_busy) ShowPm(_pm); };
        }

        private List<BuiltInCategory> PmCategories()
        {
            var cats = new List<BuiltInCategory>();
            if (chkPmEquip.IsChecked == true) cats.Add(BuiltInCategory.OST_ElectricalEquipment);
            if (chkPmFixt.IsChecked == true) cats.Add(BuiltInCategory.OST_ElectricalFixtures);
            if (chkPmLight.IsChecked == true) cats.Add(BuiltInCategory.OST_LightingFixtures);
            if (chkPmLdev.IsChecked == true) cats.Add(BuiltInCategory.OST_LightingDevices);
            if (chkPmMech.IsChecked == true) cats.Add(BuiltInCategory.OST_MechanicalEquipment);
            if (chkPmOther.IsChecked == true)
                cats.AddRange(new[]
                {
                    BuiltInCategory.OST_DataDevices, BuiltInCategory.OST_CommunicationDevices,
                    BuiltInCategory.OST_FireAlarmDevices, BuiltInCategory.OST_SecurityDevices,
                    BuiltInCategory.OST_NurseCallDevices, BuiltInCategory.OST_TelephoneDevices,
                });
            return cats;
        }

        private void OnPmRun()
        {
            string name = (txtPmName.Text ?? "").Trim();
            var cats = PmCategories();
            if (name.Length == 0 || cats.Count == 0)
            {
                txtPmSummary.Text = "Type a parameter name and tick at least one category.";
                return;
            }
            Settings.Set("MissingParameterName", name);

            View view = null;
            if (chkPmView.IsChecked == true)
            {
                view = _uidoc.ActiveView;
                if (view == null || view.ViewType == ViewType.Schedule || view.ViewType == ViewType.DrawingSheet
                    || view.ViewType == ViewType.ProjectBrowser || view.ViewType == ViewType.SystemBrowser)
                {
                    txtPmSummary.Text = "The active view has no model elements - open a plan or 3D view, or untick 'Only elements in the active view'.";
                    return;
                }
            }
            _pm = ParamCheck.Run(_doc, view, cats, name);
            ShowPm(_pm);
            Log($"Missing parameter '{name}' ({_pm.Scope}): {_pm.Checked} checked, {_pm.Missing.Count} without it, "
                + $"{_pm.Empty.Count} empty.");
            RefreshLog();
        }

        private void ShowPm(PmResult r)
        {
            bool withEmpty = chkPmEmpty.IsChecked == true;
            lstPmRows.Items.Clear();
            _pmGroups.Clear();
            AddPmSection($"NOT FOUND - these elements do not have '{r.ParamName}'", r.Missing, "#FDE7E5");
            if (withEmpty) AddPmSection($"EMPTY - '{r.ParamName}' exists but has no value", r.Empty, "#FFF1DC");

            int fams = r.Missing.Select(x => x.Family).Distinct().Count();
            var lines = new List<string>
            {
                $"{r.Checked} element(s) checked in the {r.Scope}:   {r.Filled} have '{r.ParamName}' filled,   "
                + $"{r.Empty.Count} have it empty,   {r.Missing.Count} do NOT have it ({fams} famil{(fams == 1 ? "y" : "ies")})."
            };
            var other = r.MatchedNames.Where(n => n != r.ParamName).ToList();
            if (other.Count > 0)
                lines.Add("Matched under the name(s): " + string.Join(", ", other.Select(n => "'" + n + "'")));
            if (r.Missing.Count > 0)
                lines.Add("To add it to all of them at once: Manage > Project Parameters > Add the same shared parameter "
                          + "for these categories - or add it to the families listed below.");
            txtPmSummary.Text = string.Join("\n", lines);
            bdPmSummary.Background = Color(r.Missing.Count > 0 ? "#FDE7E5"
                : (withEmpty && r.Empty.Count > 0) ? "#FFF1DC" : "#E3F6EA");
        }

        private void AddPmSection(string title, List<PmRow> rows, string color)
        {
            if (rows.Count == 0)
            {
                var none = ListItem($"■  {title}:  none", null);
                none.FontWeight = FontWeights.Bold;
                none.Background = Color("#E3F6EA");
                lstPmRows.Items.Add(none);
                return;
            }
            string stag = "pm:" + _pmGroups.Count;
            _pmGroups[stag] = rows.Select(x => x.Id).ToList();
            int fams = rows.Select(x => x.Family).Distinct().Count();
            var head = ListItem($"■  {title}    [{rows.Count} element(s), {fams} famil{(fams == 1 ? "y" : "ies")}]", stag);
            head.FontWeight = FontWeights.Bold;
            head.Background = Color(color);
            lstPmRows.Items.Add(head);

            foreach (var g in rows.GroupBy(x => x.Category + " : " + x.Family))
            {
                var list = g.ToList();
                string ftag = "pm:" + _pmGroups.Count;
                _pmGroups[ftag] = list.Select(x => x.Id).ToList();
                var fam = ListItem($"    {g.Key}    [{list.Count}]", ftag);
                fam.FontWeight = FontWeights.SemiBold;
                fam.Background = Color("#EEF2F8");
                lstPmRows.Items.Add(fam);
                foreach (PmRow x in list)
                {
                    var sb = new StringBuilder($"        {x.Type}   (id {x.Id})");
                    if (x.Level.Length > 0) sb.Append($"   Level: {x.Level}");
                    if (x.Mark.Length > 0) sb.Append($"   Mark: {x.Mark}");
                    sb.Append("   Circuit: ").Append(x.Circuit.Length > 0 ? x.Circuit : "none");
                    lstPmRows.Items.Add(ListItem(sb.ToString(), x.Id));
                }
            }
        }

        private List<long> PmSelectedIds()
        {
            var ids = new List<long>();
            foreach (object t in SelectedTags(lstPmRows))
            {
                IEnumerable<long> more = t is string g ? (_pmGroups.TryGetValue(g, out var l) ? l : new List<long>())
                                       : t is long v ? new[] { v } : new long[0];
                foreach (long v2 in more)
                    if (!ids.Contains(v2)) ids.Add(v2);
            }
            return ids;
        }

        private void OnPmCsv()
        {
            if (_pm == null)
            {
                Log("Export: press Find first.");
                RefreshLog();
                return;
            }
            string safe = string.Concat(($"{_docTitle} - without {_pm.ParamName}").Select(ch => Path.GetInvalidFileNameChars().Contains(ch) ? '_' : ch));
            var dlg = new Microsoft.Win32.SaveFileDialog
            {
                Title = "Export list",
                FileName = safe + ".csv",
                DefaultExt = ".csv",
                Filter = "CSV for Excel (*.csv)|*.csv",
            };
            if (dlg.ShowDialog(Win) != true) return;
            File.WriteAllText(dlg.FileName, ParamCheck.ToCsv(_pm, chkPmEmpty.IsChecked == true), new UTF8Encoding(true));
            Log($"Export: list saved to {dlg.FileName}");
            RefreshLog();
        }
    }
}
