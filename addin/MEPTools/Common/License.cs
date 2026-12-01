using System;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using Microsoft.Win32;
using TextBox = System.Windows.Controls.TextBox;
using Visibility = System.Windows.Visibility;

namespace MEPTools.Common
{
    /// <summary>Trial dates and the activation key, kept in two places
    /// (registry + file) so deleting one does not restart the trial.</summary>
    class LicenseState
    {
        const string RegPath = @"Software\MEPTools\License";
        static readonly string FilePath = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MEPTools", "license.dat");

        public DateTime Start, LastSeen;
        public string Key = "", LastReminder = "";

        static DateTime? Date(string s)
        {
            DateTime d;
            return DateTime.TryParseExact(s ?? "", "yyyyMMdd", CultureInfo.InvariantCulture, DateTimeStyles.None, out d) ? d : (DateTime?)null;
        }

        public static LicenseState Load()
        {
            DateTime today = DateTime.Today;
            DateTime? regStart = null, fileStart = null, regSeen = null, fileSeen = null;
            string regKey = "", fileKey = "", reminder = "";
            try
            {
                using (RegistryKey k = Registry.CurrentUser.OpenSubKey(RegPath))
                    if (k != null)
                    {
                        regStart = Date(Convert.ToString(k.GetValue("Start")));
                        regSeen = Date(Convert.ToString(k.GetValue("LastSeen")));
                        regKey = Convert.ToString(k.GetValue("Key")) ?? "";
                        reminder = Convert.ToString(k.GetValue("Reminder")) ?? "";
                    }
            }
            catch { }
            try
            {
                if (File.Exists(FilePath))
                {
                    string[] lines = File.ReadAllLines(FilePath, Encoding.UTF8);
                    if (lines.Length > 0) fileStart = Date(lines[0]);
                    if (lines.Length > 1) fileSeen = Date(lines[1]);
                    if (lines.Length > 2) fileKey = lines[2].Trim();
                }
            }
            catch { }
            var starts = new[] { regStart, fileStart }.Where(d => d.HasValue).Select(d => d.Value).ToList();
            var seens = new[] { regSeen, fileSeen }.Where(d => d.HasValue).Select(d => d.Value).ToList();
            var state = new LicenseState
            {
                Start = starts.Count > 0 ? starts.Min() : today,
                LastSeen = seens.Count > 0 ? seens.Max() : today,
                Key = regKey.Length > 0 ? regKey : fileKey,
                LastReminder = reminder
            };
            if (starts.Count < 2 || regKey != fileKey) state.Save();   // first run, or one copy missing
            return state;
        }

        public void Save()
        {
            string s = Start.ToString("yyyyMMdd"), l = LastSeen.ToString("yyyyMMdd");
            try
            {
                using (RegistryKey k = Registry.CurrentUser.CreateSubKey(RegPath))
                {
                    k.SetValue("Start", s); k.SetValue("LastSeen", l);
                    k.SetValue("Key", Key ?? ""); k.SetValue("Reminder", LastReminder ?? "");
                }
            }
            catch { }
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(FilePath));
                File.WriteAllLines(FilePath, new[] { s, l, Key ?? "" }, Encoding.UTF8);
            }
            catch { }
        }
    }

    /// <summary>Called at the start of every tool.</summary>
    public static class License
    {
        internal static LicenseStatus Current(out LicenseState state)
        {
            state = LicenseState.Load();
            return LicenseCore.Evaluate(DateTime.Now, state.Start, state.LastSeen, state.Key, LicenseCore.RequestCode());
        }

        /// <summary>True when the tool may run. After the trial this shows the
        /// activation window.</summary>
        public static bool Check()
        {
            LicenseState state;
            LicenseStatus status = Current(out state);
            if (status.Allowed)
            {
                if (DateTime.Today > state.LastSeen) state.LastSeen = DateTime.Today;
                string today = DateTime.Today.ToString("yyyyMMdd");
                bool remind = (status.Kind == LicenseKind.Trial && status.DaysLeft <= 5) ||
                              (status.Kind == LicenseKind.Licensed && status.DaysLeft >= 0 && status.DaysLeft <= 7);
                if (remind && state.LastReminder != today)
                {
                    state.LastReminder = today;
                    state.Save();
                    var d = new TaskDialog("MEP Tools")
                    {
                        MainInstruction = status.Kind == LicenseKind.Trial ? "MEP Tools trial: " + status.DaysLeft + " day(s) left"
                                                                           : "MEP Tools licence ends in " + status.DaysLeft + " day(s)",
                        MainContent = "Ask your administrator for an activation key. Your request code is " + LicenseCore.RequestCode() + ".",
                        CommonButtons = TaskDialogCommonButtons.Close
                    };
                    d.AddCommandLink(TaskDialogCommandLinkId.CommandLink1, "Enter an activation key now");
                    if (d.Show() == TaskDialogResult.CommandLink1) ShowWindow(false);
                }
                else state.Save();
                return true;
            }
            return ShowWindow(true);
        }

        /// <summary>The licence window. Returns true when MEP Tools may be used
        /// after it closes.</summary>
        public static bool ShowWindow(bool blocking)
        {
            Window w = Ui.Parse(Xaml);
            var tbStatus = w.Find<TextBlock>("tbStatus");
            var tbDetail = w.Find<TextBlock>("tbDetail");
            var txtCode = w.Find<TextBox>("txtCode");
            var txtKey = w.Find<TextBox>("txtKey");
            var tbMessage = w.Find<TextBlock>("tbMessage");
            var badge = w.Find<Border>("bdBadge");
            string code = LicenseCore.RequestCode();
            txtCode.Text = code;

            Action refresh = () =>
            {
                LicenseState st;
                LicenseStatus s = Current(out st);
                tbStatus.Text = s.Kind == LicenseKind.Licensed ? "Activated" : s.Kind == LicenseKind.Trial ? "Trial" : "Activation needed";
                tbDetail.Text = s.Message;
                badge.Background = (Brush)new BrushConverter().ConvertFromString(
                    s.Kind == LicenseKind.Licensed ? "#16A34A" : s.Kind == LicenseKind.Trial ? "#2563EB" : "#DC2626");
                w.Find<Button>("btnClose").Content = s.Allowed ? (blocking ? "Continue" : "Close") : "Close";
            };
            refresh();

            w.Find<Button>("btnCopyCode").Click += (a, b) =>
            {
                try { Clipboard.SetText(code); tbMessage.Text = "Request code copied - send it to your administrator."; tbMessage.Foreground = Brushes.DimGray; }
                catch { tbMessage.Text = "Copy failed - select the code and press Ctrl+C."; }
            };
            w.Find<Button>("btnActivate").Click += (a, b) =>
            {
                string licensee, error; DateTime? expiry;
                if (LicenseCore.Verify(txtKey.Text, code, DateTime.Now, out licensee, out expiry, out error))
                {
                    LicenseState st = LicenseState.Load();
                    st.Key = txtKey.Text.Trim();
                    if (DateTime.Today > st.LastSeen) st.LastSeen = DateTime.Today;
                    st.Save();
                    tbMessage.Text = "MEP Tools is activated. Thank you!";
                    tbMessage.Foreground = Brushes.SeaGreen;
                    refresh();
                }
                else { tbMessage.Text = error; tbMessage.Foreground = Brushes.Firebrick; }
            };

            // ---- admin: key generator, only on a PC that holds the private key ----
            string privatePath = LicenseCore.PrivateKeyPath();
            if (File.Exists(privatePath))
            {
                w.Find<Border>("bdAdmin").Visibility = Visibility.Visible;
                var txtForCode = w.Find<TextBox>("txtForCode");
                var txtLicensee = w.Find<TextBox>("txtLicensee");
                var txtDays = w.Find<TextBox>("txtDays");
                var txtOut = w.Find<TextBox>("txtGenerated");
                var tbAdmin = w.Find<TextBlock>("tbAdmin");
                txtForCode.Text = code;
                w.Find<Button>("btnGenerate").Click += (a, b) =>
                {
                    try
                    {
                        int days;
                        if (!int.TryParse((txtDays.Text ?? "").Trim(), out days) || days < 0)
                            throw new ArgumentException("Days must be 0 (no expiry) or a positive whole number.");
                        DateTime? expiry = days == 0 ? (DateTime?)null : DateTime.Today.AddDays(days);
                        txtOut.Text = LicenseCore.MakeKey(txtForCode.Text, expiry, txtLicensee.Text, File.ReadAllText(privatePath));
                        try { Clipboard.SetText(txtOut.Text); } catch { }
                        tbAdmin.Text = "Key created and copied" + (expiry.HasValue ? " - valid until " + expiry.Value.ToString("d MMM yyyy") : " - no expiry") +
                                       (txtForCode.Text.Trim() == "*" ? ", for ANY PC." : ".");
                        tbAdmin.Foreground = Brushes.SeaGreen;
                    }
                    catch (Exception ex) { tbAdmin.Text = ex.Message; tbAdmin.Foreground = Brushes.Firebrick; }
                };
            }

            w.Find<Button>("btnClose").Click += (a, b) => w.Close();
            w.ShowDialog();
            LicenseState final;
            return Current(out final).Allowed;
        }

        const string Xaml = @"<Window xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation'
 xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' Title='MEP Tools - Licence' Width='620' SizeToContent='Height'
 ResizeMode='NoResize' WindowStartupLocation='CenterScreen' ShowInTaskbar='False' Background='#EEF2F7'
 FontFamily='Segoe UI' FontSize='12' Foreground='#1E293B' UseLayoutRounding='True'>
 <Window.Resources>
  <Style TargetType='TextBox'><Setter Property='Padding' Value='6,4'/><Setter Property='BorderBrush' Value='#CBD5E1'/><Setter Property='VerticalContentAlignment' Value='Center'/></Style>
  <Style TargetType='Button'><Setter Property='Padding' Value='14,5'/><Setter Property='Background' Value='White'/><Setter Property='BorderBrush' Value='#CBD5E1'/></Style>
  <Style x:Key='Label' TargetType='TextBlock'><Setter Property='FontWeight' Value='SemiBold'/><Setter Property='Foreground' Value='#334155'/><Setter Property='Margin' Value='0,10,0,4'/></Style>
 </Window.Resources>
 <StackPanel Margin='16'>
  <Border CornerRadius='12' Padding='20,16' Margin='0,0,0,12'>
   <Border.Background><LinearGradientBrush StartPoint='0,0' EndPoint='1,1'><GradientStop Color='#1E3A8A' Offset='0'/><GradientStop Color='#2563EB' Offset='1'/></LinearGradientBrush></Border.Background>
   <DockPanel>
    <Border x:Name='bdBadge' DockPanel.Dock='Right' CornerRadius='10' Padding='12,4' VerticalAlignment='Center' Background='#2563EB' BorderBrush='#66FFFFFF' BorderThickness='1'>
     <TextBlock x:Name='tbStatus' Foreground='White' FontWeight='Bold'/></Border>
    <StackPanel>
     <TextBlock Text='MEP Tools for Revit' Foreground='White' FontSize='18' FontWeight='SemiBold'/>
     <TextBlock x:Name='tbDetail' Foreground='#DBEAFE' TextWrapping='Wrap' Margin='0,4,12,0'/>
    </StackPanel>
   </DockPanel>
  </Border>

  <Border Background='White' CornerRadius='12' BorderBrush='#E2E8F0' BorderThickness='1' Padding='16,12'>
   <StackPanel>
    <TextBlock Style='{StaticResource Label}' Margin='0,0,0,4' Text='1  Your request code - send it to your administrator'/>
    <DockPanel>
     <Button x:Name='btnCopyCode' DockPanel.Dock='Right' Content='Copy' Margin='8,0,0,0'/>
     <TextBox x:Name='txtCode' IsReadOnly='True' FontFamily='Consolas' FontSize='16' FontWeight='Bold' Foreground='#1D4ED8' Height='34'/>
    </DockPanel>
    <TextBlock Style='{StaticResource Label}' Text='2  Paste the activation key you received'/>
    <TextBox x:Name='txtKey' FontFamily='Consolas' Height='58' TextWrapping='Wrap' AcceptsReturn='False' VerticalContentAlignment='Top'/>
    <DockPanel Margin='0,8,0,0'>
     <Button x:Name='btnActivate' DockPanel.Dock='Right' Content='Activate' Background='#2563EB' Foreground='White' BorderBrush='#1D4ED8' FontWeight='SemiBold'/>
     <TextBlock x:Name='tbMessage' VerticalAlignment='Center' TextWrapping='Wrap' Foreground='#64748B'
                Text='A key works only for the PC and Windows user shown above.'/>
    </DockPanel>
   </StackPanel>
  </Border>

  <Border x:Name='bdAdmin' Visibility='Collapsed' Background='#FFFBEB' CornerRadius='12' BorderBrush='#FDE68A' BorderThickness='1' Padding='16,12' Margin='0,12,0,0'>
   <StackPanel>
    <TextBlock Text='Administrator - create an activation key' FontSize='13' FontWeight='SemiBold' Foreground='#92400E'/>
    <TextBlock Foreground='#92400E' FontSize='11' TextWrapping='Wrap' Margin='0,2,0,0'
               Text='Shown only on this PC because the private key file is present. Never share that file.'/>
    <Grid Margin='0,8,0,0'>
     <Grid.ColumnDefinitions><ColumnDefinition Width='2*'/><ColumnDefinition Width='8'/><ColumnDefinition Width='2*'/><ColumnDefinition Width='8'/><ColumnDefinition Width='*'/></Grid.ColumnDefinitions>
     <StackPanel><TextBlock Style='{StaticResource Label}' Margin='0,0,0,4' Text='Request code (* = any PC)'/><TextBox x:Name='txtForCode' FontFamily='Consolas'/></StackPanel>
     <StackPanel Grid.Column='2'><TextBlock Style='{StaticResource Label}' Margin='0,0,0,4' Text='Licensed to'/><TextBox x:Name='txtLicensee'/></StackPanel>
     <StackPanel Grid.Column='4'><TextBlock Style='{StaticResource Label}' Margin='0,0,0,4' Text='Days (0 = no expiry)'/><TextBox x:Name='txtDays' Text='365'/></StackPanel>
    </Grid>
    <DockPanel Margin='0,8,0,0'>
     <Button x:Name='btnGenerate' DockPanel.Dock='Right' Content='Create key' Margin='8,0,0,0' FontWeight='SemiBold'/>
     <TextBox x:Name='txtGenerated' IsReadOnly='True' FontFamily='Consolas' Height='44' TextWrapping='Wrap' VerticalContentAlignment='Top'/>
    </DockPanel>
    <TextBlock x:Name='tbAdmin' Margin='0,6,0,0' TextWrapping='Wrap' Foreground='#92400E'/>
   </StackPanel>
  </Border>

  <Button x:Name='btnClose' Content='Close' HorizontalAlignment='Right' Margin='0,12,0,0' MinWidth='100' IsCancel='True'/>
 </StackPanel>
</Window>";
    }

    /// <summary>Ribbon button: licence status, activation and (admin) key creation.</summary>
    [Transaction(TransactionMode.ReadOnly)]
    public class LicenseCommand : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            try { License.ShowWindow(false); return Result.Succeeded; }
            catch (Exception ex) { Ui.Error("MEP Tools licence", ex); return Result.Failed; }
        }
    }
}
