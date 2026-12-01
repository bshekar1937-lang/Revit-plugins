using System;
using System.Collections.Generic;
using System.Data;
using System.Linq;
using System.Security;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;

namespace MEPTools.Common
{
    public enum ColKind { Text, Muted, Mono, NamePill, Number, Status, Check, Arrow, TwoLine, Swatch }

    public class Col
    {
        public string Header, Field, Field2;
        public ColKind Kind;
        public string Width = "120";
        public Col(string header, string field, ColKind kind, string width = "120", string field2 = null)
        { Header = header; Field = field; Kind = kind; Width = width; Field2 = field2; }
    }

    public class Stat
    {
        public string Label, Value, Colour;
        public Stat(string label, object value, string colour) { Label = label; Value = Convert.ToString(value); Colour = colour; }
    }

    public class ResultsSpec
    {
        public string Title = "Results", Subtitle = "", Badge = "MEP";
        public List<Stat> Stats = new List<Stat>();
        public List<Col> Columns = new List<Col>();
        public DataTable Table;
        public string Sort = "";
        /// <summary>Table has bool columns Apply / CanApply: rows can be ticked.</summary>
        public bool HasApply;
        /// <summary>Text of the main button (null = no main button).</summary>
        public string PrimaryText;
        /// <summary>Table has an Id column of the current model: offer Select &amp; zoom.</summary>
        public bool AllowSelect;
        public string CsvName = "Results";
        public string Footnote = "";
    }

    public enum ResultsAction { Closed, Primary, Select }

    /// <summary>One styled results / preview window for every tool.</summary>
    public static class ResultsWindow
    {
        const string Ns = "xmlns=\"http://schemas.microsoft.com/winfx/2006/xaml/presentation\" " +
                          "xmlns:x=\"http://schemas.microsoft.com/winfx/2006/xaml\"";

        public static ResultsAction Show(ResultsSpec spec, out List<DataRow> rows)
        {
            Window w = Ui.Parse(BuildXaml(spec));
            DataGrid grid = w.Find<DataGrid>("grid");
            TextBox search = w.Find<TextBox>("txtSearch");
            TextBlock count = w.Find<TextBlock>("tbCount");
            CheckBox showAll = w.FindName("chkShowAll") as CheckBox;
            Brush countBrush = count.Foreground;

            foreach (Col c in spec.Columns) grid.Columns.Add(BuildColumn(c, spec));
            DataView view = spec.Table.DefaultView;
            if (!string.IsNullOrEmpty(spec.Sort)) view.Sort = spec.Sort;
            grid.ItemsSource = view;

            var stringColumns = spec.Table.Columns.Cast<DataColumn>()
                .Where(c => c.DataType == typeof(string)).Select(c => c.ColumnName).ToList();
            bool hasId = spec.Table.Columns.Contains("Id");

            Func<int> ticked = () => spec.Table.Rows.Cast<DataRow>()
                .Count(r => (bool)r["CanApply"] && (bool)r["Apply"]);
            int canApply = spec.HasApply ? spec.Table.Rows.Cast<DataRow>().Count(r => (bool)r["CanApply"]) : 0;

            Action update = () =>
            {
                count.Foreground = countBrush;
                count.Text = spec.HasApply
                    ? ticked() + " of " + canApply + " ticked  •  " + view.Count + " row(s) shown"
                    : view.Count + " of " + spec.Table.Rows.Count + " row(s) shown";
            };
            Action filter = () =>
            {
                var parts = new List<string>();
                if (showAll != null && showAll.IsChecked != true) parts.Add("CanApply = true");
                string text = (search.Text ?? "").Trim();
                if (text.Length > 0)
                {
                    string p = Like(text);
                    var ors = stringColumns.Select(c => "[" + c + "] LIKE '%" + p + "%'").ToList();
                    if (hasId) ors.Add("CONVERT([Id], 'System.String') LIKE '%" + p + "%'");
                    parts.Add("(" + string.Join(" OR ", ors) + ")");
                }
                try { view.RowFilter = string.Join(" AND ", parts); }
                catch { view.RowFilter = showAll != null && showAll.IsChecked != true ? "CanApply = true" : ""; }
                update();
            };
            search.TextChanged += (s, e) => filter();
            if (showAll != null) showAll.Click += (s, e) => filter();
            if (spec.HasApply)
            {
                spec.Table.ColumnChanged += (s, e) => { if (e.Column.ColumnName == "Apply") update(); };
                Action<bool> tick = state =>
                {
                    grid.CommitEdit();
                    foreach (DataRowView rv in view.Cast<DataRowView>().ToList())
                        if ((bool)rv.Row["CanApply"]) rv.Row["Apply"] = state;
                    update();
                };
                w.Find<Button>("btnTickAll").Click += (s, e) => tick(true);
                w.Find<Button>("btnTickNone").Click += (s, e) => tick(false);
            }

            ResultsAction action = ResultsAction.Closed;
            List<DataRow> result = new List<DataRow>();
            Button primary = w.FindName("btnPrimary") as Button;
            if (primary != null)
                primary.Click += (s, e) =>
                {
                    grid.CommitEdit();
                    result = spec.HasApply
                        ? spec.Table.Rows.Cast<DataRow>().Where(r => (bool)r["CanApply"] && (bool)r["Apply"]).ToList()
                        : view.Cast<DataRowView>().Select(v => v.Row).ToList();
                    if (result.Count == 0)
                    {
                        count.Text = spec.HasApply ? "Tick at least one row." : "No rows shown.";
                        count.Foreground = Brushes.Firebrick;
                        return;
                    }
                    action = ResultsAction.Primary;
                    w.Close();
                };
            Button select = w.FindName("btnSelect") as Button;
            if (select != null)
                select.Click += (s, e) =>
                {
                    result = grid.SelectedItems.Cast<DataRowView>().Select(v => v.Row).ToList();
                    if (result.Count == 0) result = view.Cast<DataRowView>().Select(v => v.Row).ToList();
                    action = ResultsAction.Select;
                    w.Close();
                };
            w.Find<Button>("btnExport").Click += (s, e) => Export(spec, view, count);
            w.Find<Button>("btnClose").Click += (s, e) => w.Close();

            filter();
            w.ShowDialog();
            rows = result;
            return action;
        }

        static string Like(string text)
        {
            var sb = new StringBuilder();
            foreach (char c in text.Replace("'", "''"))
                sb.Append("[]%*".IndexOf(c) >= 0 ? "[" + c + "]" : c.ToString());
            return sb.ToString();
        }

        static void Export(ResultsSpec spec, DataView view, TextBlock count)
        {
            string path = Ui.SaveCsvPath(spec.CsvName);
            if (path == null) return;
            var cols = new List<Tuple<string, string>>();
            foreach (Col c in spec.Columns)
            {
                if (c.Kind == ColKind.Check || c.Kind == ColKind.Arrow || c.Kind == ColKind.Swatch) continue;
                cols.Add(Tuple.Create(c.Header, c.Field));
                if (c.Field2 != null) cols.Add(Tuple.Create(c.Field2, c.Field2));
            }
            var rows = new List<IEnumerable<object>> { cols.Select(c => (object)Title(c.Item1)) };
            foreach (DataRowView rv in view) rows.Add(cols.Select(c => rv.Row[c.Item2]));
            try
            {
                Ui.WriteCsv(path, rows);
                count.Text = "Saved " + view.Count + " row(s) to " + path;
            }
            catch (Exception ex) { count.Text = "Could not save: " + ex.Message; }
        }

        static string Title(string header)
        {
            if (string.IsNullOrEmpty(header)) return header;
            return header.Length > 1 ? header.Substring(0, 1) + header.Substring(1).ToLowerInvariant() : header;
        }

        static string X(string s) { return SecurityElement.Escape(s ?? ""); }

        static DataGridColumn BuildColumn(Col c, ResultsSpec spec)
        {
            return (DataGridColumn)XamlReader.Parse(ColumnXaml(c, spec));
        }

        /// <summary>XAML of one grid column (separate so it can be checked
        /// without WPF).</summary>
        public static string ColumnXaml(Col c, ResultsSpec spec)
        {
            string f = c.Field, cell;
            switch (c.Kind)
            {
                case ColKind.Check:
                    cell = "<CheckBox HorizontalAlignment='Center' VerticalAlignment='Center' IsChecked='{Binding Apply, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}' IsEnabled='{Binding CanApply}'/>";
                    break;
                case ColKind.Arrow:
                    cell = "<TextBlock Text='&#x2192;' FontSize='16' Foreground='#94A3B8' HorizontalAlignment='Center' VerticalAlignment='Center'/>";
                    break;
                case ColKind.Mono:
                    cell = "<TextBlock Text='{Binding " + f + "}' FontFamily='Consolas' FontSize='13' Foreground='#64748B' TextTrimming='CharacterEllipsis' VerticalAlignment='Center'/>";
                    break;
                case ColKind.Muted:
                    cell = "<TextBlock Text='{Binding " + f + "}' Foreground='#64748B' TextTrimming='CharacterEllipsis' VerticalAlignment='Center'/>";
                    break;
                case ColKind.Number:
                    cell = "<TextBlock Text='{Binding " + f + "}' FontFamily='Consolas' FontSize='13' FontWeight='SemiBold' HorizontalAlignment='Right' VerticalAlignment='Center'/>";
                    break;
                case ColKind.Swatch:
                    cell = "<Border Width='16' Height='16' CornerRadius='4' Background='{Binding " + f + "}' HorizontalAlignment='Center'/>";
                    break;
                case ColKind.TwoLine:
                    cell = "<StackPanel VerticalAlignment='Center'><TextBlock Text='{Binding " + f + "}' FontWeight='SemiBold' Foreground='#0F172A' TextTrimming='CharacterEllipsis'/>" +
                           "<TextBlock Text='{Binding " + c.Field2 + "}' FontSize='11' Foreground='#64748B' TextTrimming='CharacterEllipsis'/></StackPanel>";
                    break;
                case ColKind.NamePill:
                    cell = "<Border x:Name='pill' CornerRadius='7' Padding='9,3' HorizontalAlignment='Left' Background='#EFF6FF' BorderBrush='#BFDBFE' BorderThickness='1'>" +
                           "<TextBlock x:Name='txt' Text='{Binding " + f + "}' FontFamily='Consolas' FontSize='13' FontWeight='Bold' Foreground='#1D4ED8'/></Border>";
                    string extra = spec.HasApply
                        ? "<DataTrigger Binding='{Binding CanApply}' Value='False'><Setter TargetName='pill' Property='Background' Value='#F8FAFC'/><Setter TargetName='pill' Property='BorderBrush' Value='#E2E8F0'/><Setter TargetName='txt' Property='Foreground' Value='#64748B'/></DataTrigger>"
                        : "";
                    return Wrap(c, cell, "<DataTemplate.Triggers><DataTrigger Binding='{Binding " + f + "}' Value=''><Setter TargetName='pill' Property='Visibility' Value='Collapsed'/></DataTrigger>" + extra + "</DataTemplate.Triggers>");
                case ColKind.Status:
                    cell = "<Border x:Name='pill' CornerRadius='10' Padding='9,3' HorizontalAlignment='Left' Background='#DCFCE7'><StackPanel Orientation='Horizontal'>" +
                           "<Ellipse x:Name='dot' Width='7' Height='7' Fill='#16A34A' VerticalAlignment='Center' Margin='0,0,6,0'/>" +
                           "<TextBlock x:Name='txt' Text='{Binding " + f + "}' FontSize='11' FontWeight='SemiBold' Foreground='#166534'/></StackPanel></Border>";
                    var sb = new StringBuilder("<DataTemplate.Triggers>");
                    foreach (var k in new[] { new[] { "same", "#F1F5F9", "#94A3B8", "#475569" }, new[] { "warn", "#FEF3C7", "#D97706", "#92400E" },
                                              new[] { "error", "#FEE2E2", "#DC2626", "#991B1B" }, new[] { "info", "#DBEAFE", "#2563EB", "#1E3A8A" } })
                        sb.Append("<DataTrigger Binding='{Binding Kind}' Value='" + k[0] + "'><Setter TargetName='pill' Property='Background' Value='" + k[1] +
                                  "'/><Setter TargetName='dot' Property='Fill' Value='" + k[2] + "'/><Setter TargetName='txt' Property='Foreground' Value='" + k[3] + "'/></DataTrigger>");
                    sb.Append("</DataTemplate.Triggers>");
                    return Wrap(c, cell, sb.ToString());
                default:
                    cell = "<TextBlock Text='{Binding " + f + "}' Foreground='#0F172A' TextTrimming='CharacterEllipsis' VerticalAlignment='Center'/>";
                    break;
            }
            return Wrap(c, cell, "");
        }

        static string Wrap(Col c, string cell, string triggers)
        {
            string sortPath = c.Kind == ColKind.Check ? "Apply" : (c.Field ?? "");
            bool sortable = c.Kind != ColKind.Arrow && c.Kind != ColKind.Swatch;
            string xaml = "<DataGridTemplateColumn " + Ns + " Header='" + X(c.Header) + "' Width='" + c.Width + "'" +
                          (sortable ? " SortMemberPath='" + sortPath + "'" : " CanUserSort='False'") + ">" +
                          "<DataGridTemplateColumn.CellTemplate><DataTemplate>" + cell + triggers +
                          "</DataTemplate></DataGridTemplateColumn.CellTemplate></DataGridTemplateColumn>";
            return xaml;
        }

        public static string BuildXaml(ResultsSpec spec)
        {
            var stats = new StringBuilder();
            foreach (Stat s in spec.Stats)
                stats.Append("<Border Style='{StaticResource Stat}'><StackPanel><TextBlock Text='" + X(s.Value) +
                             "' FontSize='26' FontWeight='Bold' Foreground='" + s.Colour + "'/><TextBlock Text='" + X(s.Label) +
                             "' FontSize='11' Foreground='#64748B'/></StackPanel></Border>");
            string tools = spec.HasApply
                ? "<StackPanel Orientation='Horizontal' DockPanel.Dock='Right'><CheckBox x:Name='chkShowAll' VerticalAlignment='Center' Margin='14,0,14,0' Content='Show unchanged / skipped rows'/>" +
                  "<Button x:Name='btnTickAll' Content='Tick all' Style='{StaticResource BtnGhost}' Margin='0,0,8,0'/><Button x:Name='btnTickNone' Content='Untick all' Style='{StaticResource BtnGhost}'/></StackPanel>"
                : "";
            string primary = spec.PrimaryText == null ? "" :
                "<Button x:Name='btnPrimary' Content='" + X(spec.PrimaryText) + "' Style='{StaticResource BtnPrimary}' MinWidth='180' Margin='10,0,0,0' IsDefault='True'/>";
            string select = spec.AllowSelect ? "<Button x:Name='btnSelect' Content='Select &amp; zoom' Style='{StaticResource BtnGhost}' Margin='0,0,10,0'/>" : "";

            return @"<Window " + Ns + @" Title='" + X(spec.Title) + @"' Width='1280' Height='780'
  WindowStartupLocation='CenterScreen' ShowInTaskbar='False' Background='#EEF2F7'
  FontFamily='Segoe UI' FontSize='12' Foreground='#1E293B' UseLayoutRounding='True'>
 <Window.Resources>
  <Style x:Key='BtnBase' TargetType='Button'>
   <Setter Property='Cursor' Value='Hand'/><Setter Property='Height' Value='34'/><Setter Property='Padding' Value='16,0'/><Setter Property='FontWeight' Value='SemiBold'/>
   <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='Button'>
    <Border x:Name='bd' CornerRadius='8' Background='{TemplateBinding Background}' BorderBrush='{TemplateBinding BorderBrush}' BorderThickness='1' Padding='{TemplateBinding Padding}'>
     <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/></Border>
    <ControlTemplate.Triggers><Trigger Property='IsMouseOver' Value='True'><Setter TargetName='bd' Property='Opacity' Value='0.88'/></Trigger></ControlTemplate.Triggers>
   </ControlTemplate></Setter.Value></Setter>
  </Style>
  <Style x:Key='BtnPrimary' TargetType='Button' BasedOn='{StaticResource BtnBase}'><Setter Property='Background' Value='#2563EB'/><Setter Property='BorderBrush' Value='#1D4ED8'/><Setter Property='Foreground' Value='White'/></Style>
  <Style x:Key='BtnGhost' TargetType='Button' BasedOn='{StaticResource BtnBase}'><Setter Property='Background' Value='White'/><Setter Property='BorderBrush' Value='#CBD5E1'/><Setter Property='Foreground' Value='#334155'/></Style>
  <Style x:Key='Stat' TargetType='Border'><Setter Property='Background' Value='White'/><Setter Property='CornerRadius' Value='12'/><Setter Property='BorderBrush' Value='#E2E8F0'/><Setter Property='BorderThickness' Value='1'/><Setter Property='Padding' Value='16,12'/><Setter Property='Margin' Value='0,0,12,0'/></Style>
  <Style x:Key='Cell' TargetType='DataGridCell'><Setter Property='BorderThickness' Value='0'/><Setter Property='FocusVisualStyle' Value='{x:Null}'/>
   <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='DataGridCell'><Border Background='Transparent' Padding='10,0'><ContentPresenter VerticalAlignment='Center'/></Border></ControlTemplate></Setter.Value></Setter></Style>
 </Window.Resources>
 <Grid Margin='18'>
  <Grid.RowDefinitions><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='*'/><RowDefinition Height='Auto'/></Grid.RowDefinitions>
  <Border Grid.Row='0' CornerRadius='14' Padding='22,16' Margin='0,0,0,14'>
   <Border.Background><LinearGradientBrush StartPoint='0,0' EndPoint='1,1'><GradientStop Color='#1E3A8A' Offset='0'/><GradientStop Color='#2563EB' Offset='1'/></LinearGradientBrush></Border.Background>
   <DockPanel>
    <Border DockPanel.Dock='Left' Width='46' Height='46' CornerRadius='12' Background='#33FFFFFF' Margin='0,0,16,0'>
     <TextBlock Text='" + X(spec.Badge) + @"' Foreground='White' FontWeight='Bold' FontSize='12' HorizontalAlignment='Center' VerticalAlignment='Center'/></Border>
    <StackPanel VerticalAlignment='Center'>
     <TextBlock Text='" + X(spec.Title) + @"' Foreground='White' FontSize='20' FontWeight='SemiBold'/>
     <TextBlock Text='" + X(spec.Subtitle) + @"' Foreground='#DBEAFE' Margin='0,3,0,0' TextWrapping='Wrap'/>
    </StackPanel>
   </DockPanel>
  </Border>
  <UniformGrid Grid.Row='1' Rows='1' Margin='0,0,-12,14'>" + stats + @"</UniformGrid>
  <DockPanel Grid.Row='2' Margin='0,0,0,10'>" + tools + @"
   <Border Background='White' CornerRadius='8' BorderBrush='#CBD5E1' BorderThickness='1' Height='34'>
    <Grid>
     <TextBlock Text='Search' Foreground='#94A3B8' VerticalAlignment='Center' Margin='10,0,0,0' FontWeight='SemiBold'/>
     <TextBox x:Name='txtSearch' BorderThickness='0' Background='Transparent' VerticalContentAlignment='Center' Margin='62,0,8,0'/>
    </Grid>
   </Border>
  </DockPanel>
  <Border Grid.Row='3' Background='White' CornerRadius='12' BorderBrush='#E2E8F0' BorderThickness='1' Padding='2'>
   <DataGrid x:Name='grid' AutoGenerateColumns='False' CanUserAddRows='False' CanUserDeleteRows='False' CanUserResizeRows='False'
     HeadersVisibility='Column' GridLinesVisibility='None' RowHeight='40' Background='White' BorderThickness='0'
     AlternationCount='2' SelectionMode='Extended' SelectionUnit='FullRow' CellStyle='{StaticResource Cell}'>
    <DataGrid.ColumnHeaderStyle><Style TargetType='DataGridColumnHeader'>
     <Setter Property='Background' Value='#F8FAFC'/><Setter Property='Foreground' Value='#475569'/><Setter Property='FontWeight' Value='SemiBold'/>
     <Setter Property='FontSize' Value='11'/><Setter Property='Height' Value='36'/><Setter Property='Padding' Value='10,0'/>
     <Setter Property='BorderBrush' Value='#E2E8F0'/><Setter Property='BorderThickness' Value='0,0,0,1'/></Style></DataGrid.ColumnHeaderStyle>
    <DataGrid.RowStyle><Style TargetType='DataGridRow'>
     <Setter Property='Background' Value='White'/><Setter Property='BorderBrush' Value='#F1F5F9'/><Setter Property='BorderThickness' Value='0,0,0,1'/>
     <Style.Triggers>
      <Trigger Property='ItemsControl.AlternationIndex' Value='1'><Setter Property='Background' Value='#FBFCFE'/></Trigger>
      <Trigger Property='IsMouseOver' Value='True'><Setter Property='Background' Value='#EFF6FF'/></Trigger>
      <Trigger Property='IsSelected' Value='True'><Setter Property='Background' Value='#DBEAFE'/></Trigger>
     </Style.Triggers></Style></DataGrid.RowStyle>
   </DataGrid>
  </Border>
  <Grid Grid.Row='4' Margin='0,14,0,0'>
   <StackPanel Orientation='Horizontal' VerticalAlignment='Center'>
    <Border Background='#DBEAFE' CornerRadius='10' Padding='10,4' Margin='0,0,10,0'><TextBlock x:Name='tbCount' Foreground='#1E3A8A' FontWeight='SemiBold'/></Border>
    <TextBlock Text='" + X(spec.Footnote) + @"' Foreground='#64748B' VerticalAlignment='Center'/>
   </StackPanel>
   <StackPanel Orientation='Horizontal' HorizontalAlignment='Right'>" + select + @"
    <Button x:Name='btnExport' Content='Export CSV' Style='{StaticResource BtnGhost}' Margin='0,0,10,0'/>
    <Button x:Name='btnClose' Content='Close' Style='{StaticResource BtnGhost}' Width='100' IsCancel='True'/>" + primary + @"
   </StackPanel>
  </Grid>
 </Grid>
</Window>";
        }
    }
}
