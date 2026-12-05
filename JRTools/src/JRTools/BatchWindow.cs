// The JR Tools Batch Export & Print window: models, links, sheet sets,
// output, file-name builder and live preview on one screen.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using Application = Autodesk.Revit.ApplicationServices.Application;
using Autodesk.Revit.DB;
using Visibility = System.Windows.Visibility;
using WpfGrid = System.Windows.Controls.Grid;

namespace JRTools.UI
{
    public sealed class BatchResult
    {
        public List<string> Models;
        public ExportSettings Settings;
        public HashSet<string> Skip;
    }

    public sealed class BatchWindow
    {
        readonly Application _app;
        readonly Window _w;
        public readonly Opener Opener;
        public BatchResult Result;

        // state
        string _source = "cloud";
        List<string> _cloud = new List<string>();
        readonly List<string> _files = new List<string>();
        HashSet<string> _ticked;
        readonly Dictionary<string, CheckBox> _modelChecks = new Dictionary<string, CheckBox>();
        Dictionary<string, CheckBox> _linkChecks = new Dictionary<string, CheckBox>();
        Dictionary<string, CheckBox> _setChecks = new Dictionary<string, CheckBox>();
        public List<KeyValuePair<string, Document>> Docs =
            new List<KeyValuePair<string, Document>>();
        Dictionary<string, Dictionary<string, List<ViewSheet>>> _sheetsByModel =
            new Dictionary<string, Dictionary<string, List<ViewSheet>>>();
        List<KeyValuePair<string, string>> _params = new List<KeyValuePair<string, string>>();
        List<KeyValuePair<string, string>> _shownParams = new List<KeyValuePair<string, string>>();
        bool _busy = true;

        // controls
        readonly TextBlock statusText, modelsCount, linksCount, setsCount, statModels,
            statSheets, statTotal, foldersText, warnText, printerText;
        readonly StackPanel modelsPanel, linksPanel, setsPanel;
        readonly WrapPanel chipsPanel;
        readonly TextBox modelFilter, copiesBox, folderBox, patternBox, sepBox, fixedBox,
            paramFilter;
        readonly Button srcCloud, srcFiles, pasteBtn, cacheBtn, browseBtn, goBtn;
        readonly CheckBox pdfCheck, dwgCheck, printCheck;
        readonly ComboBox pdfMode, dwgSetup, printerCombo, printSettingCombo;
        readonly ListBox paramList, namesList;
        readonly Border warnBorder;

        public BatchWindow(Application app)
        {
            _app = app;
            Opener = new Opener(app);
            _w = Ui.FromResource("BatchWindow.xaml");
            _w.Title = string.Format("{0} - Batch Export & Print - {1}", Ui.Brand, Ui.Version);
            statusText = T("status_text"); modelsCount = T("models_count");
            linksCount = T("links_count"); setsCount = T("sets_count");
            statModels = T("stat_models"); statSheets = T("stat_sheets");
            statTotal = T("stat_total"); foldersText = T("folders_text");
            warnText = T("warn_text"); printerText = T("printer_text");
            modelsPanel = F<StackPanel>("models_panel"); linksPanel = F<StackPanel>("links_panel");
            setsPanel = F<StackPanel>("sets_panel"); chipsPanel = F<WrapPanel>("chips_panel");
            modelFilter = F<TextBox>("model_filter"); copiesBox = F<TextBox>("copies_box");
            folderBox = F<TextBox>("folder_box"); patternBox = F<TextBox>("pattern_box");
            sepBox = F<TextBox>("sep_box"); fixedBox = F<TextBox>("fixed_box");
            paramFilter = F<TextBox>("param_filter");
            srcCloud = F<Button>("src_cloud_btn"); srcFiles = F<Button>("src_files_btn");
            pasteBtn = F<Button>("paste_btn"); cacheBtn = F<Button>("cache_btn");
            browseBtn = F<Button>("browse_btn"); goBtn = F<Button>("go_btn");
            pdfCheck = F<CheckBox>("pdf_check"); dwgCheck = F<CheckBox>("dwg_check");
            printCheck = F<CheckBox>("print_check");
            pdfMode = F<ComboBox>("pdf_mode"); dwgSetup = F<ComboBox>("dwg_setup");
            printerCombo = F<ComboBox>("printer_combo");
            printSettingCombo = F<ComboBox>("print_setting_combo");
            paramList = F<ListBox>("param_list"); namesList = F<ListBox>("names_list");
            warnBorder = F<Border>("warn_border");

            // events
            srcCloud.Click += (s, e) => SetSource("cloud");
            srcFiles.Click += (s, e) => SetSource("files");
            modelFilter.TextChanged += (s, e) => BuildModels();
            pasteBtn.Click += (s, e) => PasteClick();
            cacheBtn.Click += (s, e) => CacheClick();
            browseBtn.Click += (s, e) => BrowseClick();
            F<Button>("load_btn").Click += (s, e) => LoadClick();
            foreach (var box in new[] { pdfCheck, dwgCheck, printCheck })
                box.Click += (s, e) => OptionChanged();
            foreach (var combo in new[] { pdfMode, dwgSetup, printerCombo, printSettingCombo })
                combo.SelectionChanged += (s, e) => OptionChanged();
            copiesBox.TextChanged += (s, e) => OptionChanged();
            folderBox.TextChanged += (s, e) => OptionChanged();
            F<Button>("folder_btn").Click += (s, e) => FolderClick();
            paramFilter.TextChanged += (s, e) => ShowParams();
            paramList.SelectionChanged += (s, e) => ParamPicked();
            F<Button>("add_text_btn").Click += (s, e) => AddTextClick();
            F<Button>("undo_btn").Click += (s, e) => UndoClick();
            F<Button>("clear_btn").Click += (s, e) => patternBox.Text = "";
            patternBox.TextChanged += (s, e) =>
            {
                DrawChips();
                if (!_busy) UpdatePreview();
            };
            goBtn.Click += (s, e) => Finish(false);
            F<Button>("print_only_btn").Click += (s, e) => Finish(true);
            F<Button>("cancel_btn").Click += (s, e) => _w.Close();

            // last choices
            _ticked = new HashSet<string>(Settings.GetList("last_models", ";;"));
            _files.AddRange(_ticked.Where(p => !ModelRef.IsCloud(p) && File.Exists(p)));
            pdfCheck.IsChecked = Settings.GetBool("pdf", true);
            dwgCheck.IsChecked = Settings.GetBool("dwg", true);
            printCheck.IsChecked = Settings.GetBool("print", false);
            pdfMode.ItemsSource = new[] { Sheets.PdfPerSheet, Sheets.PdfPerSet };
            pdfMode.SelectedItem = Settings.Get("pdf_mode", Sheets.PdfPerSheet);
            if (pdfMode.SelectedItem == null) pdfMode.SelectedIndex = 0;
            dwgSetup.ItemsSource = new[] { Sheets.DwgDefault };
            dwgSetup.SelectedIndex = 0;
            string defaultPrinter;
            List<string> printers = Sheets.Printers(out defaultPrinter);
            printerCombo.ItemsSource = printers;
            string lastPrinter = Settings.Get("printer", defaultPrinter ?? "");
            printerCombo.SelectedItem = printers.Contains(lastPrinter) ? lastPrinter : defaultPrinter;
            printSettingCombo.ItemsSource = new[] { Sheets.PrintCurrent };
            printSettingCombo.SelectedIndex = 0;
            copiesBox.Text = Settings.GetInt("copies", 1).ToString();
            folderBox.Text = Settings.Get("folder", "");
            string pattern = Settings.Get("name_pattern", Sheets.DefaultPattern);
            patternBox.Text = pattern == "" ? Sheets.DefaultPattern : pattern;
            _cloud = Merge(ModelRef.SavedCloud(app), new List<string>());
            _source = _cloud.Count > 0 || _files.Count == 0 ? "cloud" : "files";
            _busy = false;
            SetSource(_source);
            Status("Tick the models, then click 'Read links and sheet sets'. Revit: "
                   + app.VersionName);
        }

        public bool ShowDialog()
        {
            _w.ShowDialog();
            return Result != null;
        }

        TextBlock T(string name) { return Ui.Find<TextBlock>(_w, name); }
        TC F<TC>(string name) where TC : class { return Ui.Find<TC>(_w, name); }
        void Status(string text) { statusText.Text = text; Ui.DoEvents(); }

        static List<string> Merge(IEnumerable<string> first, IEnumerable<string> second)
        {
            var seen = new HashSet<string>();
            return first.Concat(second).Where(e => seen.Add(ModelRef.Key(e)))
                .OrderBy(e => ModelRef.Parts(e)[0], StringComparer.OrdinalIgnoreCase).ToList();
        }

        CheckBox MakeCheck(string text, bool isChecked, string tag, string tagColour = null)
        {
            var box = new CheckBox
            {
                IsChecked = isChecked,
                Margin = new Thickness(0, 2, 0, 2),
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
                VerticalContentAlignment = VerticalAlignment.Center
            };
            var row = new DockPanel { LastChildFill = true };
            if (!string.IsNullOrEmpty(tag))
            {
                var badge = new Border
                {
                    Background = Ui.Brush(tagColour ?? "#EEF3FA"),
                    CornerRadius = new CornerRadius(8),
                    Padding = new Thickness(6, 0, 6, 1),
                    Margin = new Thickness(8, 0, 0, 0),
                    Child = new TextBlock { Text = tag, FontSize = 10.5,
                                            Foreground = Ui.Brush(Ui.Muted) }
                };
                DockPanel.SetDock(badge, Dock.Right);
                row.Children.Add(badge);
            }
            row.Children.Add(new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap,
                                             VerticalAlignment = VerticalAlignment.Center });
            box.Content = row;
            box.Click += (s, e) =>
            {
                if (_modelChecks.ContainsValue(box))
                {
                    foreach (var pair in _modelChecks)
                        if (pair.Value.IsChecked == true) _ticked.Add(pair.Key);
                        else _ticked.Remove(pair.Key);
                }
                UpdateCounts();
                UpdatePreview();
            };
            return box;
        }

        // ---- models ----------------------------------------------------------
        void SetSource(string source)
        {
            _source = source;
            bool cloud = source == "cloud";
            Button on = cloud ? srcCloud : srcFiles, off = cloud ? srcFiles : srcCloud;
            on.Background = Ui.Brush(Ui.Ink); on.Foreground = Ui.Brush("#FFFFFF");
            off.Background = Ui.Brush("#FFFFFF"); off.Foreground = Ui.Brush(Ui.Muted);
            pasteBtn.Visibility = cloud ? Visibility.Visible : Visibility.Collapsed;
            cacheBtn.Visibility = cloud ? Visibility.Visible : Visibility.Collapsed;
            browseBtn.Visibility = cloud ? Visibility.Collapsed : Visibility.Visible;
            BuildModels();
        }

        List<Tuple<string, string, string>> ModelRows()
        {
            var rows = new List<Tuple<string, string, string>>();
            if (_source == "cloud")
            {
                var names = _cloud.Select(e => ModelRef.Parts(e)[0]).ToList();
                foreach (string entry in _cloud)
                {
                    string name = ModelRef.Parts(entry)[0];
                    string label = names.Count(n => n == name) == 1 ? name
                        : string.Format("{0}  [{1}]", name, ModelRef.Parts(entry)[2].Substring(0, 8));
                    rows.Add(Tuple.Create(entry, label, "ACC"));
                }
            }
            else
                foreach (string path in _files)
                    rows.Add(Tuple.Create(path, ModelRef.Name(path), "RVT"));
            return rows;
        }

        void BuildModels()
        {
            modelsPanel.Children.Clear();
            _modelChecks.Clear();
            string text = (modelFilter.Text ?? "").Trim().ToLowerInvariant();
            var rows = ModelRows();
            foreach (var row in rows)
            {
                if (text != "" && !row.Item2.ToLowerInvariant().Contains(text))
                    continue;
                CheckBox box = MakeCheck(row.Item2, _ticked.Contains(row.Item1), row.Item3,
                                         row.Item3 == "ACC" ? "#E4F1E8" : null);
                _modelChecks[row.Item1] = box;
                modelsPanel.Children.Add(box);
            }
            if (rows.Count == 0)
                modelsPanel.Children.Add(new TextBlock
                {
                    TextWrapping = TextWrapping.Wrap,
                    Foreground = Ui.Brush(Ui.Muted),
                    Text = _source == "cloud"
                        ? "No ACC models yet - click 'Models opened on this PC' or '+ Paste ACC link'."
                        : "No model files yet - click '+ Add .rvt files'."
                });
            UpdateCounts();
            UpdatePreview();
        }

        List<string> TickedModels()
        {
            return ModelRows().Select(r => r.Item1).Where(e => _ticked.Contains(e)).ToList();
        }

        void PasteClick()
        {
            string link = "";
            while (true)
            {
                string name;
                if (!InputDialog.AccModel(ref link, out name))
                    return;
                string project, folder;
                if (!ModelRef.ParseAccLink(link, out project, out folder))
                {
                    Ui.Alert("This link has no ACC project / folder in it.\n\nOpen the folder "
                        + "that holds the model in ACC Docs (acc.autodesk.com) and copy the "
                        + "address from the browser's address bar.");
                    continue;
                }
                Status("Looking up " + name + " on ACC...");
                string reason;
                string entry = ModelRef.ResolveAcc(_app, project, folder, name, out reason);
                if (entry == null)
                {
                    Ui.Alert(string.Format("Could not find '{0}'.\n\n{1}\n\nAlso check the name "
                        + "matches ACC exactly and Revit is signed in to Autodesk.", name, reason));
                    continue;
                }
                ModelRef.Remember(entry);
                _cloud = Merge(_cloud, new[] { entry });
                _ticked.Add(entry);
                BuildModels();
                Status("Added " + ModelRef.Name(entry));
                return;
            }
        }

        void CacheClick()
        {
            var found = ModelRef.CachedCloud(_app);
            _cloud = Merge(_cloud, found);
            BuildModels();
            Status(found.Count + " ACC model(s) found in Revit's cache on this PC.");
        }

        void BrowseClick()
        {
            var dialog = new Microsoft.Win32.OpenFileDialog
            {
                Filter = "Revit models (*.rvt)|*.rvt",
                Multiselect = true,
                Title = "Revit models"
            };
            if (dialog.ShowDialog() != true)
                return;
            foreach (string path in dialog.FileNames)
                if (path.EndsWith(".rvt", StringComparison.OrdinalIgnoreCase) && !_files.Contains(path))
                {
                    _files.Add(path);
                    _ticked.Add(path);
                }
            BuildModels();
        }

        // ---- read the ticked models -------------------------------------------
        void LoadClick()
        {
            var models = TickedModels();
            if (models.Count == 0)
            {
                Ui.Alert("Tick at least one model first.");
                return;
            }
            foreach (var pair in Docs)
                if (!models.Contains(pair.Key))
                    Opener.Close(pair.Key);
            var docs = new List<KeyValuePair<string, Document>>();
            var failed = new List<string>();
            var progress = new ProgressWindow("JR Tools - opening models");
            try
            {
                for (int i = 0; i < models.Count; i++)
                {
                    if (progress.Cancelled)
                        break;
                    progress.Update(i, models.Count, string.Format("Opening {0} ({1} of {2}) "
                        + "in the background - ACC models can take a few minutes...",
                        ModelRef.Name(models[i]), i + 1, models.Count));
                    try
                    {
                        bool ours;
                        docs.Add(new KeyValuePair<string, Document>(models[i],
                            Opener.Get(models[i], out ours)));
                    }
                    catch (Exception error)
                    {
                        failed.Add(ModelRef.Name(models[i]) + ": " + error.Message);
                    }
                }
            }
            finally
            {
                progress.Close();
            }
            if (failed.Count > 0)
                Ui.Alert("Could not open:\n" + string.Join("\n", failed));
            if (docs.Count == 0)
            {
                Status("No model could be opened.");
                return;
            }
            Docs = docs;
            FillFromDocs();
            Status(string.Format("Read {0} model(s) - tick links and sheet sets, check the "
                + "preview, then Export.", docs.Count));
        }

        void FillFromDocs()
        {
            _busy = true;
            int count = Docs.Count;
            // links
            linksPanel.Children.Clear();
            _linkChecks = new Dictionary<string, CheckBox>();
            HashSet<string> off = Links.Off();
            var names = new Dictionary<string, string>();
            var usedBy = new Dictionary<string, int>();
            foreach (var pair in Docs)
                foreach (var link in Links.Of(pair.Value))
                {
                    if (!names.ContainsKey(link.Key)) names[link.Key] = link.Value;
                    usedBy[link.Key] = (usedBy.ContainsKey(link.Key) ? usedBy[link.Key] : 0) + 1;
                }
            foreach (string key in names.Keys.OrderBy(k => names[k], StringComparer.OrdinalIgnoreCase))
            {
                string tag = Links.Tag(names[key]);
                if (count > 1) tag += string.Format("  {0}/{1}", usedBy[key], count);
                CheckBox box = MakeCheck(names[key], !off.Contains(key), tag);
                _linkChecks[key] = box;
                linksPanel.Children.Add(box);
            }
            // sheet sets
            setsPanel.Children.Clear();
            _setChecks = new Dictionary<string, CheckBox>();
            var remembered = new HashSet<string>(Settings.GetList("sets", "|"));
            _sheetsByModel = new Dictionary<string, Dictionary<string, List<ViewSheet>>>();
            var setNames = new HashSet<string>();
            foreach (var pair in Docs)
            {
                var bySet = new Dictionary<string, List<ViewSheet>>();
                foreach (string name in Sheets.SetsOf(pair.Value).Keys.Concat(new[] { Sheets.AllSheets }))
                {
                    bySet[name] = Sheets.SheetsOfSet(pair.Value, name) ?? new List<ViewSheet>();
                    setNames.Add(name);
                }
                _sheetsByModel[pair.Key] = bySet;
            }
            var ordered = setNames.Where(n => n != Sheets.AllSheets)
                .OrderBy(n => n, StringComparer.OrdinalIgnoreCase).ToList();
            ordered.Add(Sheets.AllSheets);
            foreach (string name in ordered)
            {
                var counts = Docs.Where(p => _sheetsByModel[p.Key].ContainsKey(name))
                    .Select(p => _sheetsByModel[p.Key][name].Count).ToList();
                string tag = counts.Sum() + " sheets";
                if (count > 1) tag += string.Format("  in {0}/{1}", counts.Count, count);
                CheckBox box = MakeCheck(name, remembered.Contains(name), tag);
                _setChecks[name] = box;
                setsPanel.Children.Add(box);
            }
            // DWG setups / print settings / parameters from the first model
            Document doc = Docs[0].Value;
            var setups = Sheets.DwgSetups(doc);
            dwgSetup.ItemsSource = new[] { Sheets.DwgDefault }.Concat(setups).ToList();
            string lastSetup = Settings.Get("dwg_setup", Sheets.DwgDefault);
            dwgSetup.SelectedItem = setups.Contains(lastSetup) ? lastSetup : Sheets.DwgDefault;
            var printSettings = new[] { Sheets.PrintCurrent }.Concat(Sheets.PrintSettings(doc).Keys
                .OrderBy(n => n, StringComparer.OrdinalIgnoreCase)).ToList();
            printSettingCombo.ItemsSource = printSettings;
            string lastSetting = Settings.Get("print_setting", Sheets.PrintCurrent);
            printSettingCombo.SelectedItem = printSettings.Contains(lastSetting) ? lastSetting
                : Sheets.PrintCurrent;
            var all = Sheets.All(doc);
            _params = all.Count > 0 ? Sheets.Parameters(doc, all[0])
                : new List<KeyValuePair<string, string>>();
            _busy = false;
            ShowParams();
            UpdateCounts();
            UpdatePreview();
        }

        // ---- options / file name ----------------------------------------------
        void OptionChanged()
        {
            if (!_busy) UpdatePreview();
        }

        void FolderClick()
        {
            using (var dialog = new System.Windows.Forms.FolderBrowserDialog
            {
                Description = "Output folder for PDF / DWG",
                SelectedPath = folderBox.Text
            })
            {
                if (dialog.ShowDialog() == System.Windows.Forms.DialogResult.OK)
                    folderBox.Text = dialog.SelectedPath;
            }
        }

        void ShowParams()
        {
            string text = (paramFilter.Text ?? "").Trim().ToLowerInvariant();
            _shownParams = _params.Where(r => text == "" || r.Value.ToLowerInvariant().Contains(text))
                .ToList();
            paramList.ItemsSource = _shownParams.Select(r => "+  " + r.Value).ToList();
        }

        void ParamPicked()
        {
            int index = paramList.SelectedIndex;
            if (index < 0 || index >= _shownParams.Count)
                return;
            string field = _shownParams[index].Key;
            paramList.SelectedIndex = -1;
            AppendPart("{" + field + "}");
        }

        void AppendPart(string part)
        {
            string current = patternBox.Text ?? "";
            string sep = sepBox.Text ?? "";
            patternBox.Text = current + (current != "" && !current.EndsWith(sep) ? sep : "") + part;
        }

        void AddTextClick()
        {
            string text = (fixedBox.Text ?? "").Trim();
            if (text == "") return;
            AppendPart(text);
            fixedBox.Text = "";
        }

        void UndoClick()
        {
            var parts = Regex.Matches(patternBox.Text ?? "", "\\{[^{}]+\\}|[^{}]+")
                .Cast<Match>().Select(m => m.Value).ToList();
            if (parts.Count > 0) parts.RemoveAt(parts.Count - 1);
            string sep = sepBox.Text ?? "", text = string.Join("", parts);
            if (sep != "" && text.EndsWith(sep)) text = text.Substring(0, text.Length - sep.Length);
            patternBox.Text = text;
        }

        void DrawChips()
        {
            chipsPanel.Children.Clear();
            var parts = new List<string>();
            foreach (Match m in Regex.Matches(patternBox.Text ?? "", "\\{[^{}]+\\}|[^{}]+"))
            {
                if (m.Value.StartsWith("{")) parts.Add(m.Value);
                else parts.AddRange(Regex.Split(m.Value, "([-_. ]+)").Where(p => p != ""));
            }
            foreach (string part in parts)
            {
                var label = new TextBlock { FontWeight = FontWeights.SemiBold, Foreground = Ui.Brush(Ui.Ink) };
                var chip = new Border { CornerRadius = new CornerRadius(11), Padding = new Thickness(8, 1, 8, 2),
                                        Margin = new Thickness(0, 2, 4, 2), Child = label };
                if (part.StartsWith("{"))
                {
                    chip.Background = Ui.Brush(Ui.Head);
                    chip.BorderBrush = Ui.Brush("#B8CBE6");
                    chip.BorderThickness = new Thickness(1);
                    label.Text = part.Substring(1, part.Length - 2);
                }
                else if (part.Trim(' ', '-', '_', '.') == "")
                {
                    chip.Padding = new Thickness(1, 1, 1, 2);
                    label.Text = part;
                    label.Foreground = Ui.Brush(Ui.Muted);
                }
                else
                {
                    chip.Background = Ui.Brush("#FFFFFF");
                    chip.BorderBrush = Ui.Brush("#B8CBE6");
                    chip.BorderThickness = new Thickness(1);
                    label.Text = part;
                }
                chipsPanel.Children.Add(chip);
            }
        }

        // ---- preview ----------------------------------------------------------
        List<string> ChosenSets()
        {
            return _setChecks.Where(p => p.Value.IsChecked == true).Select(p => p.Key).ToList();
        }

        List<ViewSheet> ChosenSheets(string entry)
        {
            Dictionary<string, List<ViewSheet>> bySet;
            if (!_sheetsByModel.TryGetValue(entry, out bySet))
                return new List<ViewSheet>();
            var seen = new HashSet<long>();
            var sheets = new List<ViewSheet>();
            foreach (string name in bySet.Keys)
            {
                CheckBox box;
                if (!_setChecks.TryGetValue(name, out box) || box.IsChecked != true)
                    continue;
                foreach (ViewSheet v in bySet[name])
                    if (seen.Add(v.Id.Value)) sheets.Add(v);
            }
            return sheets.OrderBy(v => v.SheetNumber, StringComparer.OrdinalIgnoreCase).ToList();
        }

        List<string> ReadEntries()
        {
            var ticked = new HashSet<string>(TickedModels());
            return Docs.Select(p => p.Key).Where(ticked.Contains).ToList();
        }

        string Pattern
        {
            get
            {
                string p = (patternBox.Text ?? "").Trim();
                return p == "" ? Sheets.DefaultPattern : p;
            }
        }

        int Copies
        {
            get
            {
                int n;
                return int.TryParse(copiesBox.Text, out n) ? Math.Max(1, n) : 1;
            }
        }

        void UpdateCounts()
        {
            var rows = ModelRows();
            modelsCount.Text = string.Format("{0} of {1} ticked", rows.Count(r => _ticked.Contains(r.Item1)),
                                             rows.Count);
            if (_linkChecks.Count > 0)
                linksCount.Text = string.Format("{0} of {1}{2}", _linkChecks.Values.Count(c => c.IsChecked == true),
                    _linkChecks.Count, Docs.Count > 1 ? string.Format("  -  {0} models", Docs.Count) : "");
            else
                linksCount.Text = Docs.Count == 0 ? "read from the ticked models" : "no links";
            setsCount.Text = _setChecks.Count > 0
                ? string.Format("{0} of {1}", ChosenSets().Count, _setChecks.Count)
                : "read from the ticked models";
        }

        void UpdatePreview()
        {
            if (_busy) return;
            var models = TickedModels();
            bool pdf = pdfCheck.IsChecked == true, dwg = dwgCheck.IsChecked == true,
                 prn = printCheck.IsChecked == true;
            bool perSet = (pdfMode.SelectedItem as string) == Sheets.PdfPerSet;
            goBtn.Content = (pdf || dwg) && prn ? "EXPORT & PRINT" : prn ? "PRINT" : "EXPORT";
            statModels.Text = models.Count.ToString();
            var read = Docs.Count > 0 ? ReadEntries() : new List<string>();
            int sheetCount = read.Sum(e => ChosenSheets(e).Count);
            if (Docs.Count == 0)
            {
                statSheets.Text = "-";
                statTotal.Text = "-";
                namesList.ItemsSource = new[] { "Click 'Read links and sheet sets'", "to see the file names." };
            }
            else
            {
                int sets = ChosenSets().Count, total = 0;
                var names = new List<string>();
                string ext = ((pdf && !perSet ? ".pdf" : "") + (dwg ? " .dwg" : "")).Trim();
                foreach (string entry in read)
                {
                    var sheets = ChosenSheets(entry);
                    int n = sheets.Count;
                    total += (perSet ? sets : n) * (pdf ? 1 : 0) + n * (dwg ? 1 : 0) + n * (prn ? 1 : 0);
                    if (read.Count > 1)
                        names.Add(string.Format("--- {0}  ({1} sheets) ---", ModelRef.Name(entry), n));
                    if (perSet && pdf)
                        names.Add(string.Format("{0} - {1}.pdf", ModelRef.Name(entry),
                                                string.Join(", ", ChosenSets())));
                    var used = new HashSet<string>();
                    foreach (ViewSheet v in sheets)
                        names.Add(Sheets.Unique(Sheets.FileName(v, Pattern), used) + "   " + ext);
                }
                statSheets.Text = sheetCount.ToString();
                statTotal.Text = total.ToString();
                namesList.ItemsSource = names.Count > 200
                    ? names.Take(200).Concat(new[] { string.Format("... {0} more", names.Count - 200) }).ToList()
                    : names;
            }
            // folders
            string folder = (folderBox.Text ?? "").Trim();
            if (pdf || dwg)
            {
                var lines = new List<string> { (folder == "" ? "(choose a folder)" : folder) + "\\" };
                var shown = models.Take(6).ToList();
                for (int i = 0; i < shown.Count; i++)
                {
                    string name = ModelRef.Name(shown[i]);
                    lines.Add(string.Format(" {0} {1}\\  {2}{3}", i == shown.Count - 1 ? "L" : "|-",
                        name.Length > 34 ? name.Substring(0, 34) : name, pdf ? "PDF\\ " : "", dwg ? "DWG\\" : ""));
                }
                if (models.Count > 6) lines.Add(string.Format("    ... {0} more", models.Count - 6));
                foldersText.Text = string.Join("\n", lines);
            }
            else
                foldersText.Text = "(no files - printing only)";
            // warnings
            var warnings = new List<string>();
            if ((pdf || dwg) && folder == "") warnings.Add("Choose an output folder.");
            if (models.Count > 0 && Docs.Count == 0)
                warnings.Add("Click 'Read links and sheet sets' to open the ticked models.");
            var readSet = new HashSet<string>(Docs.Select(p => p.Key));
            int unread = models.Count(e => !readSet.Contains(e));
            if (Docs.Count > 0 && unread > 0)
                warnings.Add(unread + " ticked model(s) not read yet - click 'Read links and sheet sets' "
                             + "again (or they use the same sets by name).");
            if (Docs.Count > 0 && ChosenSets().Count == 0) warnings.Add("Tick at least one sheet set.");
            foreach (string entry in read)
            {
                var missing = ChosenSets().Where(n => !_sheetsByModel[entry].ContainsKey(n)).ToList();
                if (missing.Count > 0)
                    warnings.Add(ModelRef.Name(entry) + ": no set " + string.Join(", ", missing));
            }
            if (sheetCount > 0 && Pattern.ToLowerInvariant().Contains("{current revision}"))
            {
                int empty = read.Sum(e => ChosenSheets(e).Count(v => Sheets.Field(v, "Current Revision") == ""));
                if (empty > 0) warnings.Add(empty + " sheet(s) have no revision - their names skip it.");
            }
            int clash = 0;
            foreach (string entry in read)
            {
                var raw = ChosenSheets(entry).Select(v => Sheets.FileName(v, Pattern).ToLowerInvariant()).ToList();
                clash += raw.Count - raw.Distinct().Count();
            }
            if (clash > 0)
                warnings.Add(clash + " sheet(s) get the same name - '(2)' is added. Add a parameter like "
                             + "Sheet Number.");
            warnBorder.Visibility = warnings.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
            warnText.Text = string.Join("\n", warnings.Select(x => "! " + x));
            printerText.Text = prn
                ? string.Format("{0}  |  {1}  |  {2} copy(ies)\n{3} sheet(s) in total, in sheet-number order",
                    printerCombo.SelectedItem ?? "(no printer)", printSettingCombo.SelectedItem ?? Sheets.PrintCurrent,
                    Copies, sheetCount > 0 ? sheetCount.ToString() : "-")
                : "(printing is off)";
        }

        // ---- go ---------------------------------------------------------------
        void Finish(bool printOnly)
        {
            var models = TickedModels();
            bool pdf = pdfCheck.IsChecked == true && !printOnly;
            bool dwg = dwgCheck.IsChecked == true && !printOnly;
            bool prn = printCheck.IsChecked == true || printOnly;
            var problems = new List<string>();
            if (models.Count == 0) problems.Add("Tick at least one model.");
            if (Docs.Count == 0) problems.Add("Click 'Read links and sheet sets' first.");
            else if (ChosenSets().Count == 0) problems.Add("Tick at least one sheet set.");
            if (!(pdf || dwg || prn)) problems.Add("Switch on PDF, DWG or Print.");
            string folder = (folderBox.Text ?? "").Trim();
            if ((pdf || dwg) && folder == "") problems.Add("Choose an output folder.");
            if (prn && printerCombo.SelectedItem == null) problems.Add("Choose a printer.");
            if (problems.Count > 0)
            {
                Ui.Alert(string.Join("\n", problems));
                return;
            }
            var settings = new ExportSettings
            {
                Pdf = pdf, Dwg = dwg, Print = prn,
                PdfPerSet = (pdfMode.SelectedItem as string) == Sheets.PdfPerSet,
                DwgSetup = dwgSetup.SelectedItem as string ?? Sheets.DwgDefault,
                Printer = printerCombo.SelectedItem as string,
                PrintSetting = printSettingCombo.SelectedItem as string ?? Sheets.PrintCurrent,
                Copies = Copies,
                Folder = pdf || dwg ? folder : null,
                Pattern = Pattern,
                Sets = ChosenSets()
            };
            if (prn)
            {
                int sheets = ReadEntries().Sum(e => ChosenSheets(e).Count);
                if (!Ui.Ask(string.Format("Send {0} sheet(s) from {1} model(s) to\n{2}\nusing '{3}', {4} copy(ies)?",
                        sheets, models.Count, settings.Printer, settings.PrintSetting, settings.Copies)))
                    return;
            }
            var skip = new HashSet<string>(_linkChecks.Where(p => p.Value.IsChecked != true).Select(p => p.Key));
            var off = new HashSet<string>(Links.Off().Where(k => !_linkChecks.ContainsKey(k)));
            off.UnionWith(skip);
            Settings.SetList("links_off", off.OrderBy(k => k), "|");
            Settings.SetList("sets", settings.Sets, "|");
            Settings.Set("pdf", pdfCheck.IsChecked == true);
            Settings.Set("dwg", dwgCheck.IsChecked == true);
            Settings.Set("print", printCheck.IsChecked == true);
            Settings.Set("pdf_mode", pdfMode.SelectedItem as string ?? Sheets.PdfPerSheet);
            Settings.Set("dwg_setup", settings.DwgSetup);
            Settings.Set("printer", settings.Printer ?? "");
            Settings.Set("print_setting", settings.PrintSetting);
            Settings.Set("copies", settings.Copies);
            Settings.Set("folder", folder);
            Settings.Set("name_pattern", settings.Pattern);
            Settings.SetList("last_models", models, ";;");
            Settings.Save();
            foreach (string entry in models.Where(ModelRef.IsCloud))
                ModelRef.Remember(entry);
            Result = new BatchResult { Models = models, Settings = settings, Skip = skip };
            _w.Close();
        }
    }
}
