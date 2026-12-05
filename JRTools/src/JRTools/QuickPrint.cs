// Quick Print: tick models -> one click -> printed with the last used
// printer, print setting, copies, sheet sets and links.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using Application = Autodesk.Revit.ApplicationServices.Application;

namespace JRTools.UI
{
    public static class QuickPrint
    {
        /// <summary>Returns the chosen models, or null when cancelled.
        /// changeSettings = the user asked for the full window instead.</summary>
        public static List<string> Pick(Application app, out bool changeSettings)
        {
            changeSettings = false;
            string defaultPrinter;
            var printers = Sheets.Printers(out defaultPrinter);
            string printer = Settings.Get("printer", defaultPrinter ?? "");
            if (!printers.Contains(printer))
                printer = defaultPrinter ?? printers.FirstOrDefault() ?? "(no printer)";
            var sets = Settings.GetList("sets", "|");
            var off = Links.Off();
            string summary = string.Format(
                "Printer:  {0}\nPrint setting:  {1}\nCopies:  {2}\nSheet sets:  {3}\nLinks not loaded:  {4}",
                printer, Settings.Get("print_setting", Sheets.PrintCurrent),
                Settings.GetInt("copies", 1),
                sets.Count > 0 ? string.Join(", ", sets) + "  (all sheets where a model has none of them)"
                               : Sheets.AllSheets,
                off.Count > 0 ? string.Join(", ", off) : "none - all links load");

            Window w = Ui.Parse(Ui.Open("JR Tools - Quick Print - " + Ui.Version, 660)
                + "<DockPanel>" + Ui.Header("QUICK PRINT", "Tick the models and print with "
                    + "your last settings. Models open in the background and close without saving.")
                + "<StackPanel Margin='16,0,16,14'>"
                + "<Border Background='White' BorderBrush='" + Ui.Line + "' BorderThickness='1' "
                + "CornerRadius='6' Padding='10,8'>"
                + "<ScrollViewer MaxHeight='260' VerticalScrollBarVisibility='Auto'>"
                + "<StackPanel x:Name='models'/></ScrollViewer></Border>"
                + "<WrapPanel Margin='0,8,0,0'>"
                + "<Button x:Name='cache' Content='ACC models opened on this PC' Margin='0,0,8,0'/>"
                + "<Button x:Name='files' Content='+ Add .rvt files' Margin='0'/></WrapPanel>"
                + "<Border Background='" + Ui.Highlight + "' BorderBrush='#EBD9A3' BorderThickness='1' "
                + "CornerRadius='6' Padding='10,8' Margin='0,12,0,0'>"
                + "<TextBlock x:Name='summary' TextWrapping='Wrap' FontFamily='Consolas' FontSize='11.5'/>"
                + "</Border>"
                + "<DockPanel Margin='0,14,0,0'>"
                + "<Button x:Name='change' Content='Change settings...' Margin='0'/>"
                + "<StackPanel Orientation='Horizontal' HorizontalAlignment='Right'>"
                + "<Button x:Name='cancel' Content='Cancel' IsCancel='True'/>"
                + "<Button x:Name='print' Content='PRINT' IsDefault='True' "
                + "Style='{StaticResource Primary}'/></StackPanel></DockPanel>"
                + "</StackPanel></DockPanel></Window>");
            var panel = Ui.Find<StackPanel>(w, "models");
            Ui.Find<TextBlock>(w, "summary").Text = summary;
            var ticked = new HashSet<string>(Settings.GetList("last_models", ";;"));
            var entries = ModelRef.SavedCloud(app);
            entries.AddRange(ticked.Where(p => !ModelRef.IsCloud(p) && File.Exists(p)));
            var checks = new Dictionary<string, CheckBox>();
            Action build = () =>
            {
                panel.Children.Clear();
                checks.Clear();
                var seen = new HashSet<string>();
                foreach (string entry in entries)
                {
                    if (!seen.Add(ModelRef.Key(entry)))
                        continue;
                    var box = new CheckBox
                    {
                        Content = ModelRef.Name(entry) + (ModelRef.IsCloud(entry) ? "   (ACC)" : "   (file)"),
                        IsChecked = ticked.Contains(entry),
                        Margin = new Thickness(0, 2, 0, 2)
                    };
                    box.Click += (s, e) =>
                    {
                        if (box.IsChecked == true) ticked.Add(entry);
                        else ticked.Remove(entry);
                    };
                    checks[entry] = box;
                    panel.Children.Add(box);
                }
                if (checks.Count == 0)
                    panel.Children.Add(new TextBlock { Text = "No models yet - use the buttons below.",
                                                       Foreground = Ui.Brush(Ui.Muted) });
            };
            build();
            Ui.Find<Button>(w, "cache").Click += (s, e) =>
            {
                entries.AddRange(ModelRef.CachedCloud(app));
                build();
            };
            Ui.Find<Button>(w, "files").Click += (s, e) =>
            {
                var dialog = new Microsoft.Win32.OpenFileDialog
                {
                    Filter = "Revit models (*.rvt)|*.rvt",
                    Multiselect = true
                };
                if (dialog.ShowDialog() == true)
                {
                    foreach (string path in dialog.FileNames)
                    {
                        entries.Add(path);
                        ticked.Add(path);
                    }
                    build();
                }
            };
            bool change = false, go = false;
            Ui.Find<Button>(w, "change").Click += (s, e) => { change = true; w.Close(); };
            Ui.Find<Button>(w, "print").Click += (s, e) =>
            {
                if (!checks.Any(p => p.Value.IsChecked == true))
                {
                    Ui.Alert("Tick at least one model.");
                    return;
                }
                if (!printers.Contains(printer))
                {
                    Ui.Alert("No printer is installed on this PC.");
                    return;
                }
                go = true;
                w.Close();
            };
            Ui.Find<Button>(w, "cancel").Click += (s, e) => w.Close();
            w.ShowDialog();
            changeSettings = change;
            if (!go)
                return null;
            var chosen = checks.Where(p => p.Value.IsChecked == true).Select(p => p.Key).ToList();
            Settings.SetList("last_models", chosen, ";;");
            Settings.Save();
            return chosen;
        }

        public static ExportSettings LastSettings()
        {
            string defaultPrinter;
            var printers = Sheets.Printers(out defaultPrinter);
            string printer = Settings.Get("printer", defaultPrinter ?? "");
            if (!printers.Contains(printer))
                printer = defaultPrinter ?? printers.FirstOrDefault();
            var sets = Settings.GetList("sets", "|");
            return new ExportSettings
            {
                Print = true,
                Printer = printer,
                PrintSetting = Settings.Get("print_setting", Sheets.PrintCurrent),
                Copies = Settings.GetInt("copies", 1),
                Sets = sets.Count > 0 ? sets : new List<string> { Sheets.AllSheets },
                Pattern = Settings.Get("name_pattern", Sheets.DefaultPattern),
                AllSheetsWhenMissing = true
            };
        }
    }
}
