using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Threading;
using Autodesk.Revit.UI;

namespace MEPTools.Common
{
    /// <summary>WPF / dialog helpers. Windows are loaded from the XAML files
    /// embedded in Resources, so the designs stay identical to the pyRevit
    /// versions.</summary>
    public static class Ui
    {
        public static Window LoadWindow(string resource)
        {
            Assembly asm = typeof(Ui).Assembly;
            string name = asm.GetManifestResourceNames().First(n => n.EndsWith("." + resource + ".xaml"));
            using (Stream s = asm.GetManifestResourceStream(name))
            using (var reader = new StreamReader(s, Encoding.UTF8))
                return Parse(reader.ReadToEnd());
        }

        public static Window Parse(string xaml)
        {
            var window = (Window)XamlReader.Parse(xaml);
            try { window.MaxHeight = SystemParameters.WorkArea.Height - 20; } catch { }
            return window;
        }

        public static T Find<T>(this Window w, string name) where T : class
        {
            var found = w.FindName(name) as T;
            if (found == null) throw new InvalidOperationException("Control '" + name + "' not found.");
            return found;
        }

        public static CheckBox MakeCheckBox(string text, object tag, bool isChecked)
        {
            return new CheckBox
            {
                Content = new TextBlock { Text = text },   // TextBlock keeps '_' visible
                Tag = tag,
                IsChecked = isChecked,
                Margin = new Thickness(0, 2, 0, 2)
            };
        }

        public static List<CheckBox> FillTickList(StackPanel panel, IEnumerable<string> names,
                                                  Func<string, bool> isChecked = null)
        {
            var boxes = new List<CheckBox>();
            foreach (var g in names.GroupBy(n => n).OrderBy(g => g.Key.ToUpperInvariant()))
            {
                CheckBox box = MakeCheckBox(g.Key + "  (" + g.Count() + ")", g.Key,
                                            isChecked == null || isChecked(g.Key));
                panel.Children.Add(box);
                boxes.Add(box);
            }
            return boxes;
        }

        public static void Tick(IEnumerable<CheckBox> boxes, bool state)
        {
            foreach (CheckBox b in boxes) b.IsChecked = state;
        }

        public static HashSet<string> Ticked(IEnumerable<CheckBox> boxes)
        {
            return new HashSet<string>(boxes.Where(b => b.IsChecked == true).Select(b => (string)b.Tag));
        }

        public static bool IsOn(CheckBox box) { return box.IsChecked == true; }
        public static bool IsOn(RadioButton box) { return box.IsChecked == true; }

        public static void Alert(string title, string message, bool warning = false)
        {
            var d = new TaskDialog(title) { MainInstruction = title, MainContent = message };
            if (warning) d.MainIcon = TaskDialogIcon.TaskDialogIconWarning;
            d.Show();
        }

        public static bool Ask(string title, string message)
        {
            var d = new TaskDialog(title)
            {
                MainInstruction = title,
                MainContent = message,
                CommonButtons = TaskDialogCommonButtons.Yes | TaskDialogCommonButtons.No,
                DefaultButton = TaskDialogResult.Yes
            };
            return d.Show() == TaskDialogResult.Yes;
        }

        public static void Error(string tool, Exception ex)
        {
            Alert(tool, tool + " stopped with an error:\n\n" + ex.Message + "\n\n" + ex.StackTrace, true);
        }

        public static string SaveCsvPath(string defaultName)
        {
            var d = new Microsoft.Win32.SaveFileDialog
            {
                FileName = defaultName,
                DefaultExt = ".csv",
                Filter = "CSV file (*.csv)|*.csv"
            };
            return d.ShowDialog() == true ? d.FileName : null;
        }

        public static string[] PickFiles(string title, string filter)
        {
            var d = new Microsoft.Win32.OpenFileDialog { Title = title, Filter = filter, Multiselect = true };
            return d.ShowDialog() == true ? d.FileNames : new string[0];
        }

        public static string PickFolder(string title)
        {
            using (var d = new System.Windows.Forms.FolderBrowserDialog { Description = title })
                return d.ShowDialog() == System.Windows.Forms.DialogResult.OK ? d.SelectedPath : null;
        }

        /// <summary>Let WPF repaint while the Revit main thread is busy.</summary>
        public static void DoEvents()
        {
            var frame = new DispatcherFrame();
            Dispatcher.CurrentDispatcher.BeginInvoke(DispatcherPriority.Background,
                new DispatcherOperationCallback(f => { ((DispatcherFrame)f).Continue = false; return null; }), frame);
            Dispatcher.PushFrame(frame);
        }

        // ----- CSV ---------------------------------------------------------------
        public static string CsvCell(object value)
        {
            string text = value == null ? "" : Convert.ToString(value, System.Globalization.CultureInfo.InvariantCulture);
            if (text.IndexOfAny(new[] { ',', '"', '\n', '\r' }) >= 0)
                text = "\"" + text.Replace("\"", "\"\"") + "\"";
            return text;
        }

        public static void WriteCsv(string path, IEnumerable<IEnumerable<object>> rows)
        {
            var sb = new StringBuilder();
            foreach (var row in rows) sb.AppendLine(string.Join(",", row.Select(CsvCell)));
            File.WriteAllText(path, sb.ToString(), new UTF8Encoding(true));
        }

        // ----- matching ----------------------------------------------------------
        public static List<string> Terms(string text)
        {
            return (text ?? "").Split(';').Select(t => t.Trim().ToUpperInvariant())
                               .Where(t => t.Length > 0).ToList();
        }

        public static bool MatchesAny(string value, List<string> terms)
        {
            if (terms.Count == 0) return true;
            string v = (value ?? "").ToUpperInvariant();
            return terms.Any(t => v.Contains(t));
        }

        public static bool Contains(string value, string wanted, bool ignoreCase)
        {
            wanted = (wanted ?? "").Trim();
            if (wanted.Length == 0) return true;
            return (value ?? "").IndexOf(wanted, ignoreCase ? StringComparison.OrdinalIgnoreCase
                                                            : StringComparison.Ordinal) >= 0;
        }
    }

    /// <summary>Settings remembered between runs, one small file per tool in
    /// %APPDATA%\MEPTools.</summary>
    public class ToolSettings
    {
        readonly string _path;
        readonly Dictionary<string, string> _values;

        public ToolSettings(string tool, Dictionary<string, string> defaults)
        {
            _values = new Dictionary<string, string>(defaults);
            string folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "MEPTools");
            _path = Path.Combine(folder, tool + ".ini");
            try
            {
                if (!File.Exists(_path)) return;
                foreach (string line in File.ReadAllLines(_path, Encoding.UTF8))
                {
                    int i = line.IndexOf('=');
                    if (i > 0) _values[line.Substring(0, i)] = Uri.UnescapeDataString(line.Substring(i + 1));
                }
            }
            catch { }
        }

        public string this[string key]
        {
            get { string v; return _values.TryGetValue(key, out v) ? v : ""; }
            set { _values[key] = value ?? ""; }
        }

        public bool Flag(string key) { return this[key] == "1"; }
        public void SetFlag(string key, bool on) { this[key] = on ? "1" : "0"; }

        public void Save()
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(_path));
                File.WriteAllLines(_path, _values.Select(kv => kv.Key + "=" + Uri.EscapeDataString(kv.Value)), Encoding.UTF8);
            }
            catch { }
        }
    }
}
