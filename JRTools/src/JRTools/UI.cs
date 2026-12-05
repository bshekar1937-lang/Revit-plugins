// Small windows (progress, input, report, licence) and WPF helpers. All
// windows are built from XAML at runtime with XamlReader.
using System;
using System.IO;
using System.Reflection;
using System.Security;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Threading;
using TaskDialog = Autodesk.Revit.UI.TaskDialog;
using TaskDialogCommonButtons = Autodesk.Revit.UI.TaskDialogCommonButtons;
using TaskDialogResult = Autodesk.Revit.UI.TaskDialogResult;
using JRTools.Licensing;

namespace JRTools.UI
{
    public static class Ui
    {
        public const string Brand = "JR Tools";
        public const string Ink = "#1F3864";
        public const string Head = "#DCE8F6";
        public const string Line = "#C9D6E8";
        public const string Muted = "#5B6B84";
        public const string Back = "#F4F7FB";
        public const string Highlight = "#FFF6D9";
        public static IntPtr RevitWindow = IntPtr.Zero;

        public static string Version
        {
            get
            {
                Version v = Assembly.GetExecutingAssembly().GetName().Version;
                return string.Format("v{0}.{1}.{2}", v.Major, v.Minor, v.Build);
            }
        }

        public static Window Parse(string xaml)
        {
            var window = (Window)XamlReader.Parse(xaml);
            if (RevitWindow != IntPtr.Zero)
                new WindowInteropHelper(window).Owner = RevitWindow;
            return window;
        }

        public static Window FromResource(string name)
        {
            var assembly = Assembly.GetExecutingAssembly();
            string full = "JRTools.Resources." + name;
            using (Stream stream = assembly.GetManifestResourceStream(full))
            {
                if (stream == null)
                    throw new Exception("missing resource " + full);
                using (var reader = new StreamReader(stream))
                    return Parse(reader.ReadToEnd());
            }
        }

        public static T Find<T>(Window window, string name) where T : class
        {
            var found = window.FindName(name) as T;
            if (found == null)
                throw new Exception("window part not found: " + name);
            return found;
        }

        public static Brush Brush(string hex)
        {
            return (Brush)new BrushConverter().ConvertFromString(hex);
        }

        public static void Alert(string message, string title = null)
        {
            TaskDialog.Show(title ?? Brand, message);
        }

        public static bool Ask(string message, string title = null)
        {
            var dialog = new TaskDialog(title ?? Brand)
            {
                MainContent = message,
                CommonButtons = TaskDialogCommonButtons.Yes
                                | TaskDialogCommonButtons.No,
                DefaultButton = TaskDialogResult.Yes
            };
            return dialog.Show() == TaskDialogResult.Yes;
        }

        /// <summary>Let WPF draw while Revit is busy on this thread.</summary>
        public static void DoEvents()
        {
            try
            {
                Dispatcher.CurrentDispatcher.Invoke(DispatcherPriority.Background,
                                                    new Action(delegate { }));
            }
            catch (Exception)
            {
            }
        }

        public static string X(string text)
        {
            return SecurityElement.Escape(text ?? "");
        }

        /// <summary>Window start tag + resources shared by the small windows.</summary>
        public static string Open(string title, int width, string extra = "")
        {
            return "<Window xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' "
                + "xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' "
                + "Title='" + X(title) + "' Width='" + width + "' SizeToContent='Height' "
                + "WindowStartupLocation='CenterScreen' ResizeMode='NoResize' "
                + "Background='" + Back + "' FontFamily='Segoe UI' FontSize='12.5' "
                + "Foreground='#22324D' " + extra + ">"
                + "<Window.Resources>"
                + "<Style TargetType='Button'><Setter Property='Background' Value='White'/>"
                + "<Setter Property='BorderBrush' Value='" + Line + "'/>"
                + "<Setter Property='Foreground' Value='" + Ink + "'/>"
                + "<Setter Property='FontWeight' Value='SemiBold'/>"
                + "<Setter Property='Padding' Value='16,6'/>"
                + "<Setter Property='Margin' Value='8,0,0,0'/>"
                + "<Setter Property='Cursor' Value='Hand'/></Style>"
                + "<Style x:Key='Primary' TargetType='Button'>"
                + "<Setter Property='Background' Value='" + Ink + "'/>"
                + "<Setter Property='BorderBrush' Value='" + Ink + "'/>"
                + "<Setter Property='Foreground' Value='White'/>"
                + "<Setter Property='FontWeight' Value='Bold'/>"
                + "<Setter Property='Padding' Value='18,6'/>"
                + "<Setter Property='Margin' Value='8,0,0,0'/>"
                + "<Setter Property='Cursor' Value='Hand'/></Style>"
                + "<Style TargetType='TextBox'><Setter Property='BorderBrush' Value='"
                + Line + "'/><Setter Property='Padding' Value='5,3'/></Style>"
                + "</Window.Resources>";
        }

        /// <summary>JR logo + title strip.</summary>
        public static string Header(string title, string subtitle)
        {
            return "<Grid DockPanel.Dock='Top' Margin='16,14,16,10'>"
                + "<Grid.ColumnDefinitions><ColumnDefinition Width='Auto'/>"
                + "<ColumnDefinition Width='*'/></Grid.ColumnDefinitions>"
                + "<Grid Width='40' Height='40'>"
                + "<Border Background='" + Ink + "' CornerRadius='8'/>"
                + "<TextBlock Text='JR' Foreground='White' FontSize='16' FontWeight='ExtraBold' "
                + "HorizontalAlignment='Center' VerticalAlignment='Center'/>"
                + "<Border Background='#F2C14E' Width='8' Height='8' CornerRadius='2' "
                + "HorizontalAlignment='Right' VerticalAlignment='Bottom' Margin='0,0,5,5'/>"
                + "</Grid>"
                + "<StackPanel Grid.Column='1' Margin='12,0,0,0' VerticalAlignment='Center'>"
                + "<TextBlock Text='" + X(title) + "' FontSize='17' FontWeight='Bold' "
                + "Foreground='" + Ink + "'/>"
                + "<TextBlock Text='" + X(subtitle) + "' Foreground='" + Muted
                + "' TextWrapping='Wrap'/></StackPanel></Grid>";
        }
    }

    /// <summary>Non-modal progress window; Revit keeps working on its thread.</summary>
    public sealed class ProgressWindow
    {
        readonly Window _window;
        readonly TextBlock _text;
        readonly ProgressBar _bar;
        public bool Cancelled { get; private set; }

        public ProgressWindow(string title)
        {
            _window = Ui.Parse(Ui.Open(title, 520, "Topmost='True'")
                + "<DockPanel>" + Ui.Header("JR TOOLS", "Working in the background - "
                + "models are opened, exported and closed without saving.")
                + "<StackPanel Margin='16,0,16,14'>"
                + "<TextBlock x:Name='text' TextWrapping='Wrap' Margin='0,0,0,8'/>"
                + "<ProgressBar x:Name='bar' Height='14' Foreground='" + Ui.Ink + "'/>"
                + "<Button x:Name='cancel' Content='Stop after this model' "
                + "HorizontalAlignment='Right' Margin='0,10,0,0'/>"
                + "</StackPanel></DockPanel></Window>");
            _text = Ui.Find<TextBlock>(_window, "text");
            _bar = Ui.Find<ProgressBar>(_window, "bar");
            var cancel = Ui.Find<Button>(_window, "cancel");
            cancel.Click += (s, e) =>
            {
                Cancelled = true;
                cancel.IsEnabled = false;
                _text.Text = "Stopping after the current model...";
            };
            _window.Show();
            Ui.DoEvents();
        }

        public void Update(int done, int total, string text)
        {
            if (!Cancelled)
                _text.Text = text;
            _bar.Maximum = Math.Max(1, total);
            _bar.Value = done;
            Ui.DoEvents();
        }

        public void Close()
        {
            try
            {
                _window.Close();
            }
            catch (Exception)
            {
            }
        }
    }

    public static class InputDialog
    {
        /// <summary>ACC link + model name. False when cancelled.</summary>
        public static bool AccModel(ref string link, out string name)
        {
            name = null;
            Window w = Ui.Parse(Ui.Open("JR Tools - add an ACC model", 640)
                + "<DockPanel>" + Ui.Header("ADD AN ACC MODEL",
                    "Open the model's folder in ACC Docs (acc.autodesk.com), copy the "
                    + "address from the browser, and type the model name.")
                + "<StackPanel Margin='16,0,16,14'>"
                + "<TextBlock Text='ACC link (browser address)' FontWeight='Bold' Margin='0,0,0,4'/>"
                + "<TextBox x:Name='link' TextWrapping='Wrap' Height='54'/>"
                + "<TextBlock Text='Model name exactly as in ACC (e.g. R04H01-...-EL-90001)' "
                + "FontWeight='Bold' Margin='0,10,0,4'/>"
                + "<TextBox x:Name='name'/>"
                + "<StackPanel Orientation='Horizontal' HorizontalAlignment='Right' Margin='0,14,0,0'>"
                + "<Button x:Name='cancel' Content='Cancel' IsCancel='True'/>"
                + "<Button x:Name='ok' Content='Add model' IsDefault='True' "
                + "Style='{StaticResource Primary}'/>"
                + "</StackPanel></StackPanel></DockPanel></Window>");
            var linkBox = Ui.Find<TextBox>(w, "link");
            var nameBox = Ui.Find<TextBox>(w, "name");
            linkBox.Text = link ?? "";
            Ui.Find<Button>(w, "ok").Click += (s, e) => w.DialogResult = true;
            if (w.ShowDialog() != true)
                return false;
            link = linkBox.Text.Trim();
            name = nameBox.Text.Trim();
            return link != "" && name != "";
        }
    }

    public static class ReportWindow
    {
        public static void Show(string report, string folder, string savedTo)
        {
            Window w = Ui.Parse(Ui.Open("JR Tools - report", 780)
                + "<DockPanel>" + Ui.Header("DONE", savedTo != null
                    ? "Report saved: " + savedTo : "Batch export finished.")
                + "<StackPanel Margin='16,0,16,14'>"
                + "<TextBox x:Name='text' IsReadOnly='True' FontFamily='Consolas' "
                + "FontSize='11.5' Height='380' VerticalScrollBarVisibility='Auto' "
                + "HorizontalScrollBarVisibility='Auto' TextWrapping='NoWrap'/>"
                + "<StackPanel Orientation='Horizontal' HorizontalAlignment='Right' Margin='0,12,0,0'>"
                + "<Button x:Name='open' Content='Open output folder'/>"
                + "<Button x:Name='close' Content='Close' IsCancel='True' IsDefault='True' "
                + "Style='{StaticResource Primary}'/>"
                + "</StackPanel></StackPanel></DockPanel></Window>");
            Ui.Find<TextBox>(w, "text").Text = report;
            var open = Ui.Find<Button>(w, "open");
            open.IsEnabled = !string.IsNullOrEmpty(folder) && Directory.Exists(folder);
            open.Click += (s, e) =>
            {
                try
                {
                    System.Diagnostics.Process.Start("explorer.exe",
                                                     "\"" + folder + "\"");
                }
                catch (Exception)
                {
                }
            };
            Ui.Find<Button>(w, "close").Click += (s, e) => w.Close();
            w.ShowDialog();
        }
    }

    public static class LicenceWindow
    {
        /// <summary>Shows the licence; returns true when JR Tools may run.</summary>
        public static bool Show(string reason = null)
        {
            Window w = Ui.Parse(Ui.Open("JR Tools - licence", 640)
                + "<DockPanel>" + Ui.Header("JR TOOLS LICENCE", "Batch Export & Print "
                    + "for Revit - " + Ui.Version)
                + "<StackPanel Margin='16,0,16,14'>"
                + "<Border x:Name='status_border' CornerRadius='6' Padding='10,8' BorderThickness='1'>"
                + "<TextBlock x:Name='status' TextWrapping='Wrap' FontWeight='SemiBold'/></Border>"
                + "<TextBlock Text='Product key' FontWeight='Bold' Margin='0,12,0,4'/>"
                + "<TextBox x:Name='key' TextWrapping='Wrap' Height='76' FontFamily='Consolas' "
                + "AcceptsReturn='False' VerticalScrollBarVisibility='Auto'/>"
                + "<TextBlock Foreground='" + Ui.Muted + "' Margin='0,4,0,0' TextWrapping='Wrap' "
                + "Text='Paste the whole key you were sent (it starts with JRT-).'/>"
                + "<DockPanel Margin='0,12,0,0'>"
                + "<Button x:Name='copy' DockPanel.Dock='Right' Content='Copy' Padding='10,2'/>"
                + "<TextBlock VerticalAlignment='Center'><Run Text='Machine ID of this PC:  '/>"
                + "<Run x:Name='machine' FontFamily='Consolas' FontWeight='Bold'/></TextBlock>"
                + "</DockPanel>"
                + "<StackPanel Orientation='Horizontal' HorizontalAlignment='Right' Margin='0,16,0,0'>"
                + "<Button x:Name='remove' Content='Remove key from this PC'/>"
                + "<Button x:Name='close' Content='Close' IsCancel='True'/>"
                + "<Button x:Name='activate' Content='Activate' IsDefault='True' "
                + "Style='{StaticResource Primary}'/>"
                + "</StackPanel></StackPanel></DockPanel></Window>");
            var statusBorder = Ui.Find<Border>(w, "status_border");
            var status = Ui.Find<TextBlock>(w, "status");
            var keyBox = Ui.Find<TextBox>(w, "key");
            var machine = (System.Windows.Documents.Run)w.FindName("machine");
            machine.Text = Licence.MachineText;
            bool valid = false;
            Action<LicenceStatus, string> show = (s, extra) =>
            {
                valid = s.Valid;
                status.Text = (extra != null ? extra + "\n" : "") + s.Message
                    + (s.Key != null ? "\n" + s.Key.Describe() + ", serial "
                       + s.Key.SerialText : "");
                statusBorder.Background = Ui.Brush(s.Valid ? "#E4F1E8" : Ui.Highlight);
                statusBorder.BorderBrush = Ui.Brush(s.Valid ? "#A9D3B5" : "#EBD9A3");
                status.Foreground = Ui.Brush(s.Valid ? "#1D5B2E" : "#5C4400");
            };
            LicenceStatus current = Licence.Check();
            show(current, reason);
            if (current.KeyText != null)
                keyBox.Text = current.KeyText;
            Ui.Find<Button>(w, "copy").Click += (s, e) =>
            {
                try
                {
                    Clipboard.SetText(Licence.MachineText);
                }
                catch (Exception)
                {
                }
            };
            Ui.Find<Button>(w, "activate").Click += (s, e) =>
            {
                LicenceStatus result = Licence.Activate(keyBox.Text);
                show(result, result.Valid ? "Activated - thank you!" : null);
                if (result.Valid)
                    keyBox.Text = result.KeyText;
            };
            Ui.Find<Button>(w, "remove").Click += (s, e) =>
            {
                if (!Ui.Ask("Remove the product key from this PC?"))
                    return;
                Licence.Remove();
                keyBox.Text = "";
                show(Licence.Check(), null);
            };
            Ui.Find<Button>(w, "close").Click += (s, e) => w.Close();
            w.ShowDialog();
            return valid;
        }

        /// <summary>Called by every command: true when licensed (asks for a
        /// key when not).</summary>
        public static bool Ensure()
        {
            LicenceStatus status = Licence.Check();
            if (status.Valid)
            {
                if (status.DaysLeft <= 5)
                    Ui.Alert(status.Message + "\n\nAsk " + Licence.Contact
                             + " for a new product key.", "JR Tools licence");
                return true;
            }
            return Show(status.Message);
        }
    }
}
