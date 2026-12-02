# -*- coding: utf-8 -*-
"""Panel Tools - every panel schedule tool in one window with tabs.

Left: the project's panel schedule templates (search, multi-select). Every
tab acts on the templates selected there.
Tabs:
    Edit        grid editor, column editor, list available parameters
    Excel       export selected templates to CSV, import CSV files
    Format      bulk formatting of selected, copy a layout onto selected
    Schedules   auto by panel name with rules, preview and apply inside the
                window; switch schedules; create missing schedules
    Calculations  your formulas from an Excel sheet (diversified load,
                currents...) calculated per panel / circuit and written to
                parameters the schedules show
    Clean up    delete selected templates (skip or reassign used ones)
    Help        the recommended workflow
Each action opens the same dialogs as the separate buttons, shows its
changes first and is one Undo (Ctrl+Z).
"""

import System
import clr

# .NET assemblies used by the windows (DataTable, WPF). IronPython does not
# load System.Data by itself ("No module named Data" without this).
for _assembly in ("System.Data", "PresentationFramework",
                  "PresentationCore", "WindowsBase"):
    try:
        clr.AddReference(_assembly)
    except Exception:
        pass
from pyrevit import forms, revit

import os

from panelsched import calc, delete, editor, manager

TITLE = "Panel Tools"

XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Tools" Width="1180" Height="780" MinWidth="900"
        MinHeight="560" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" ResizeMode="CanResizeWithGrip"
        FontSize="13">
  <Window.Resources>
    <Style TargetType="Button">
      <Setter Property="Padding" Value="12,6"/>
      <Setter Property="Margin" Value="0,0,8,8"/>
      <Setter Property="MinHeight" Value="34"/>
      <Setter Property="HorizontalAlignment" Value="Left"/>
    </Style>
    <Style x:Key="Head" TargetType="TextBlock">
      <Setter Property="FontSize" Value="18"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Margin" Value="0,0,0,6"/>
    </Style>
    <Style x:Key="Note" TargetType="TextBlock">
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Foreground" Value="#555"/>
      <Setter Property="Margin" Value="0,0,0,10"/>
    </Style>
  </Window.Resources>
  <DockPanel Margin="10">
    <DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
      <Button DockPanel.Dock="Right" Content="Refresh" Click="refresh_click"
              Margin="0"/>
      <StackPanel>
        <TextBlock x:Name="title_text" FontSize="20" FontWeight="Bold"
                   Text="Panel Tools"/>
        <TextBlock x:Name="stats_text" Foreground="#555"/>
      </StackPanel>
    </DockPanel>
    <Border DockPanel.Dock="Bottom" Background="#F2F3F5" Padding="8,5"
            Margin="0,8,0,0">
      <TextBlock x:Name="status_text" TextWrapping="Wrap"
                 Text="Select templates on the left, then use a tab."/>
    </Border>
    <Grid>
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="320"/>
        <ColumnDefinition Width="10"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>
      <DockPanel Grid.Column="0">
        <TextBlock DockPanel.Dock="Top" Style="{StaticResource Head}"
                   Text="Templates"/>
        <TextBox DockPanel.Dock="Top" x:Name="filter_box"
                 TextChanged="filter_changed" Margin="0,0,0,6"
                 ToolTip="Type to filter by name or type"/>
        <StackPanel DockPanel.Dock="Bottom" Orientation="Horizontal"
                    Margin="0,6,0,0">
          <Button Content="Select all" Click="select_all_click"/>
          <Button Content="Select none" Click="select_none_click"/>
        </StackPanel>
        <TextBlock DockPanel.Dock="Bottom" x:Name="sel_text"
                   Foreground="#555" Margin="0,6,0,0" Text="0 selected"/>
        <ListBox x:Name="template_list" SelectionMode="Extended"
                 SelectionChanged="selection_changed"/>
      </DockPanel>
      <TabControl Grid.Column="2" x:Name="tabs">
        <TabItem Header="  Edit  ">
          <StackPanel Margin="14">
            <TextBlock Style="{StaticResource Head}"
                       Text="Edit the first selected template"/>
            <TextBlock Style="{StaticResource Note}"
                       Text="Grid: cells with Revit colours, a searchable parameter list, combined parameters and formulas. Column editor: add, remove, move columns and set widths and parameters. Parameter list: what each section accepts."/>
            <WrapPanel>
              <Button Content="Open grid editor" Click="grid_click"
                      FontWeight="Bold"/>
              <Button Content="Column editor" Click="columns_click"/>
              <Button Content="List available parameters"
                      Click="params_click"/>
            </WrapPanel>
          </StackPanel>
        </TabItem>
        <TabItem Header="  Excel  ">
          <StackPanel Margin="14">
            <TextBlock Style="{StaticResource Head}"
                       Text="Edit in Excel"/>
            <TextBlock Style="{StaticResource Note}"
                       Text="Export writes one Excel workbook per selected template, drawn like the Revit template: colours, merged cells, column widths, fonts, borders. Edit the cell texts ({Parameter}, [[{A} x {B}]] for combined, &lt;calc:Name&gt; for formulas) and the grey width rows, save as .xlsx, then import. Only changed cells are written, and you confirm the change list. (Plain CSV is still offered.)"/>
            <WrapPanel>
              <Button Content="Export selected to Excel" Click="export_click"
                      FontWeight="Bold"/>
              <Button Content="Import Excel / CSV files" Click="import_click"/>
            </WrapPanel>
          </StackPanel>
        </TabItem>
        <TabItem Header="  Format &amp; copy  ">
          <StackPanel Margin="14">
            <TextBlock Style="{StaticResource Head}"
                       Text="Same look, same layout"/>
            <TextBlock Style="{StaticResource Note}"
                       Text="Bulk formatting: fonts, text size, bold, alignment, colours and border line styles on the selected templates. Copy layout: pick a source template (from any open project) and its whole layout is copied onto the selected templates of the same type. Names are kept."/>
            <WrapPanel>
              <Button Content="Bulk formatting of selected"
                      Click="format_click" FontWeight="Bold"/>
              <Button Content="Copy a layout onto selected"
                      Click="copy_click"/>
            </WrapPanel>
          </StackPanel>
        </TabItem>
        <TabItem Header="  Schedules  ">
          <DockPanel Margin="14">
            <StackPanel DockPanel.Dock="Top">
              <TextBlock Style="{StaticResource Head}"
                         Text="Templates on panels, by panel name"/>
              <TextBlock Style="{StaticResource Note}"
                         Text="One rule per line: part of panel name = template name. The longest match wins; switchboards only take switchboard templates. Rules are remembered for the next building."/>
            </StackPanel>
            <Grid>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="300"/>
                <ColumnDefinition Width="12"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <DockPanel Grid.Column="0">
                <StackPanel DockPanel.Dock="Bottom" Margin="0,8,0,0">
                  <CheckBox x:Name="create_check" IsChecked="True"
                            Margin="0,0,0,4"
                            Content="Create schedules for panels without one"/>
                  <CheckBox x:Name="switch_check" Margin="0,0,0,8"
                            Content="Switch schedules on another template"/>
                  <WrapPanel>
                    <Button Content="Preview" Click="preview_click"
                            FontWeight="Bold"/>
                    <Button x:Name="apply_button" Content="Apply"
                            Click="apply_click" IsEnabled="False"/>
                  </WrapPanel>
                  <TextBlock Text="By hand:" Margin="0,6,0,4"
                             Foreground="#555"/>
                  <WrapPanel>
                    <Button Content="Switch schedules..."
                            Click="switch_click"/>
                    <Button Content="Create missing..."
                            Click="create_click"/>
                  </WrapPanel>
                </StackPanel>
                <TextBox x:Name="rules_box" AcceptsReturn="True"
                         TextWrapping="NoWrap" FontFamily="Consolas"
                         VerticalScrollBarVisibility="Auto"
                         TextChanged="rules_changed"/>
              </DockPanel>
              <DockPanel Grid.Column="2">
                <TextBlock DockPanel.Dock="Top" x:Name="plan_text"
                           TextWrapping="Wrap" Margin="0,0,0,6"
                           Text="Click Preview to see what would change."/>
                <DataGrid x:Name="plan_grid" AutoGenerateColumns="True"
                          IsReadOnly="True" CanUserAddRows="False"
                          HeadersVisibility="Column"
                          GridLinesVisibility="Horizontal"/>
              </DockPanel>
            </Grid>
          </DockPanel>
        </TabItem>
        <TabItem Header="  Calculations  ">
          <DockPanel Margin="14">
            <StackPanel DockPanel.Dock="Top">
              <TextBlock Style="{StaticResource Head}"
                         Text="Your formulas from Excel (diversified load, currents, ...)"/>
              <TextBlock Style="{StaticResource Note}"
                         Text="One row per requirement in the formula sheet: Enabled, Applies to (Panel / Circuit), Target parameter, Formula, Unit, Decimals. Example: {JAC_EL_MDL_kVA} * {JAC_EL_OverallDiversityFactor}. The values are written to the target parameters; show them in templates as {Target parameter}. Run again whenever loads change."/>
              <DockPanel Margin="0,0,0,6">
                <Button DockPanel.Dock="Right" Content="Open in Excel"
                        Click="calc_open_click" Margin="8,0,0,0"/>
                <Button DockPanel.Dock="Right" Content="New starter sheet..."
                        Click="calc_new_click" Margin="8,0,0,0"/>
                <Button DockPanel.Dock="Right" Content="Browse..."
                        Click="calc_browse_click" Margin="8,0,0,0"/>
                <TextBox x:Name="calc_path" IsReadOnly="True"
                         VerticalContentAlignment="Center"/>
              </DockPanel>
              <WrapPanel Margin="0,0,0,6">
                <TextBlock Text="Panels whose name contains (blank = all):"
                           VerticalAlignment="Center" Margin="0,0,6,8"/>
                <TextBox x:Name="calc_filter" Width="160" Margin="0,0,12,8"
                         VerticalContentAlignment="Center"/>
                <Button Content="Preview" Click="calc_preview_click"
                        FontWeight="Bold"/>
                <Button x:Name="calc_apply_button" Content="Write values"
                        Click="calc_apply_click" IsEnabled="False"/>
              </WrapPanel>
              <TextBlock x:Name="calc_text" TextWrapping="Wrap"
                         Margin="0,0,0,6"
                         Text="Pick or create a formula sheet, then Preview."/>
            </StackPanel>
            <DataGrid x:Name="calc_grid" AutoGenerateColumns="True"
                      IsReadOnly="True" CanUserAddRows="False"
                      HeadersVisibility="Column"
                      GridLinesVisibility="Horizontal"/>
          </DockPanel>
        </TabItem>
        <TabItem Header="  Clean up  ">
          <StackPanel Margin="14">
            <TextBlock Style="{StaticResource Head}"
                       Text="Delete templates"/>
            <TextBlock Style="{StaticResource Note}"
                       Text="Deletes the selected templates. For templates used by panel schedules you choose: skip them, or move their schedules to another template first. The last template of each type is always kept."/>
            <WrapPanel>
              <Button Content="Delete selected templates"
                      Click="delete_selected_click" FontWeight="Bold"/>
              <Button Content="Delete... (choose from list)"
                      Click="delete_click"/>
            </WrapPanel>
          </StackPanel>
        </TabItem>
        <TabItem Header="  Help  ">
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel Margin="14">
              <TextBlock Style="{StaticResource Head}"
                         Text="Recommended workflow"/>
              <TextBlock Style="{StaticResource Note}" xml:space="preserve">ONCE, in a master project
  1. Keep 3-5 standard templates (MDB, SMDB, DB power, DB lighting).
  2. Edit: List available parameters - check shared circuit parameters.
  3. Excel tab for the big first setup, Edit tab for columns and quick fixes.
  4. Format &amp; copy: bulk formatting for one consistent look.

EACH BUILDING (a few minutes)
  1. Open the master project and the building project.
  2. Format &amp; copy: select the building's templates, Copy a layout onto selected.
  3. Schedules: Preview, check, Apply.
  4. Clean up: delete old templates, choosing Reassign.

RULES
  - Edit templates, never single schedules.
  - Fix in the master, then copy out.
  - Consistent panel names (MDB, SMDB, DB, LP) make the rules work.
  - MDB families must be switchboards to get switchboard templates.
  - In Excel never start a cell with '='.</TextBlock>
            </StackPanel>
          </ScrollViewer>
        </TabItem>
      </TabControl>
    </Grid>
  </DockPanel>
</Window>
"""


class TemplateRow(object):
    def __init__(self, template, schedules):
        self.template = template
        self.id_value = editor.element_id_value(template.Id)
        self.name = editor.element_name(template)
        self.type_label = editor.template_type_label(template)
        self.schedules = schedules

    @property
    def display(self):
        used = u"{} schedule(s)".format(self.schedules) if self.schedules \
            else u"unused"
        return u"[{}]  {}   ({})".format(self.type_label, self.name, used)


class PanelToolsWindow(forms.WPFWindow):
    def __init__(self):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.rows = []
        self.shown = []
        self.plan = None
        self._loading_rules = True
        self.rules_box.Text = manager.get_saved_rules()
        self._loading_rules = False
        self.title_text.Text = u"Panel Tools - {}".format(revit.doc.Title)
        calc.bind()
        self.calc_rows = None
        self.calc_path.Text = calc.get_sheet_path() or u""
        self.refresh()

    # ---- data ---------------------------------------------------------------
    def refresh(self, keep_ids=None):
        for module in (editor, manager, delete, calc):
            module.bind()
        keep_ids = keep_ids if keep_ids is not None else self.selected_ids()
        templates, with_schedule, without_schedule = manager.collect()
        counts = {}
        for item in with_schedule:
            counts[item.template_name] = counts.get(item.template_name, 0) + 1
        self.rows = [TemplateRow(t.template, counts.get(t.name, 0))
                     for t in templates]
        self.stats_text.Text = (
            u"{} templates   |   {} panel schedules   |   {} panels without "
            u"a schedule".format(len(self.rows), len(with_schedule),
                                 len(without_schedule)))
        self.show_rows(keep_ids)

    def show_rows(self, keep_ids):
        text = (self.filter_box.Text or u"").strip().lower()
        self.shown = [r for r in self.rows
                      if not text or text in r.display.lower()]
        self.template_list.ItemsSource = [r.display for r in self.shown]
        for index, row in enumerate(self.shown):
            if row.id_value in keep_ids:
                self.template_list.SelectedItems.Add(
                    self.template_list.Items[index])
        self.update_selection_text()

    def selected_rows(self):
        chosen = set(self.template_list.Items.IndexOf(item)
                     for item in self.template_list.SelectedItems)
        return [row for index, row in enumerate(self.shown)
                if index in chosen]

    def selected_ids(self):
        try:
            return set(r.id_value for r in self.selected_rows())
        except Exception:
            return set()

    def update_selection_text(self):
        count = self.template_list.SelectedItems.Count
        self.sel_text.Text = u"{} selected".format(count)

    def editor_items(self, one=False):
        rows = self.selected_rows()
        if not rows:
            forms.alert("Select one or more templates on the left first.",
                        title=TITLE)
            return None
        items = [editor.TemplateItem(r.template) for r in rows]
        if one:
            if len(items) > 1:
                self.status(u"Using the first selected template: {}".format(
                    items[0].name))
            return items[0]
        return items

    def status(self, text):
        self.status_text.Text = text

    def run_tool(self, label, func, *args):
        """Run a tool, report errors in the window, refresh afterwards."""
        keep = self.selected_ids()
        try:
            func(*args)
            self.status(u"{} finished. See the output window for the "
                        u"report.".format(label))
        except SystemExit:
            self.status(u"{} closed.".format(label))
        except Exception as error:
            self.status(u"{} failed: {}".format(label, error))
            forms.alert(u"{} failed:\n{}".format(label, error), title=TITLE,
                        warn_icon=True)
        self.refresh(keep)

    # ---- left pane ---------------------------------------------------------
    def refresh_click(self, sender, args):
        self.refresh()
        self.status("Refreshed.")

    def filter_changed(self, sender, args):
        self.show_rows(self.selected_ids())

    def selection_changed(self, sender, args):
        self.update_selection_text()

    def select_all_click(self, sender, args):
        self.template_list.SelectAll()

    def select_none_click(self, sender, args):
        self.template_list.UnselectAll()

    # ---- Edit --------------------------------------------------------------
    def grid_click(self, sender, args):
        item = self.editor_items(one=True)
        if item:
            self.run_tool("Grid editor", editor.run_grid_editor, item)

    def columns_click(self, sender, args):
        item = self.editor_items(one=True)
        if item:
            self.run_tool("Column editor", editor.run_column_editor, item)

    def params_click(self, sender, args):
        item = self.editor_items(one=True)
        if item:
            self.run_tool("Parameter list", editor.run_list_parameters, item)

    # ---- Excel -------------------------------------------------------------
    def export_click(self, sender, args):
        items = self.editor_items()
        if items:
            self.run_tool("Export", editor.run_export, items)

    def import_click(self, sender, args):
        self.run_tool("Import", editor.run_import)

    # ---- Format & copy -----------------------------------------------------
    def format_click(self, sender, args):
        items = self.editor_items()
        if items:
            self.run_tool("Bulk formatting", editor.run_bulk_formatting,
                          items)

    def copy_click(self, sender, args):
        items = self.editor_items()
        if items:
            self.run_tool("Copy layout", editor.run_copy_layout, items)

    # ---- Schedules ---------------------------------------------------------
    def rules_changed(self, sender, args):
        if not self._loading_rules:
            self.plan = None
            self.apply_button.IsEnabled = False

    def preview_click(self, sender, args):
        from System.Data import DataTable
        manager.bind()
        rules_text = self.rules_box.Text or u""
        manager.save_rules(rules_text)
        to_create, to_switch, no_rule, errors = manager.plan_auto(
            rules_text, bool(self.create_check.IsChecked),
            bool(self.switch_check.IsChecked))
        table = DataTable("plan")
        for column in ("Action", "Panel", "From", "To template"):
            table.Columns.Add(column)
        for item, template in to_create:
            table.Rows.Add(System.Array[System.Object](
                [u"Create", item.name, u"-", template.name]))
        for item, template in to_switch:
            table.Rows.Add(System.Array[System.Object](
                [u"Switch", item.name, item.template_name or u"-",
                 template.name]))
        for name in no_rule:
            table.Rows.Add(System.Array[System.Object](
                [u"No rule", name, u"-", u"(left alone)"]))
        self.plan_grid.ItemsSource = table.DefaultView
        if errors:
            self.plan = None
            self.apply_button.IsEnabled = False
            self.plan_text.Text = u"Fix the rules first: " + u"; ".join(errors)
            return
        self.plan = (to_create, to_switch)
        self.apply_button.IsEnabled = bool(to_create or to_switch)
        self.plan_text.Text = (
            u"{} to create, {} to switch, {} panels with no matching rule. "
            u"Check the list, then Apply.".format(
                len(to_create), len(to_switch), len(no_rule)))

    def apply_click(self, sender, args):
        if not self.plan:
            return
        to_create, to_switch = self.plan
        if not forms.alert(u"Create {} and switch {} panel schedule(s)?"
                           .format(len(to_create), len(to_switch)),
                           title=TITLE, yes=True, no=True):
            return
        try:
            done, failed = manager.apply_auto(to_create, to_switch)
            self.status(u"{} done, {} skipped - details in the output "
                        u"window.".format(len(done), len(failed)))
        except Exception as error:
            forms.alert(u"Failed, nothing changed:\n{}".format(error),
                        title=TITLE, warn_icon=True)
        self.plan = None
        self.apply_button.IsEnabled = False
        self.plan_grid.ItemsSource = None
        self.plan_text.Text = "Done. Preview again to check."
        self.refresh()

    def switch_click(self, sender, args):
        self.run_tool("Switch schedules", manager.run_switch)

    def create_click(self, sender, args):
        self.run_tool("Create schedules", manager.run_create)

    # ---- Calculations ------------------------------------------------------
    def _calc_sheet(self):
        path = (self.calc_path.Text or u"").strip()
        if not path or not os.path.exists(path):
            forms.alert("Pick a formula sheet (Browse) or create one (New "
                        "starter sheet) first.", title=TITLE)
            return None
        return path

    def _calc_reset(self):
        self.calc_rows = None
        self.calc_apply_button.IsEnabled = False

    def calc_browse_click(self, sender, args):
        path = forms.pick_file(file_ext="csv", title="Formula sheet (CSV)")
        if path:
            calc.save_sheet_path(path)
            self.calc_path.Text = path
            self._calc_reset()

    def calc_new_click(self, sender, args):
        path = forms.save_file(file_ext="csv",
                               default_name="Panel load formulas")
        if not path:
            return
        calc.write_starter(path)
        calc.save_sheet_path(path)
        self.calc_path.Text = path
        self._calc_reset()
        self.calc_text.Text = (
            u"Starter sheet created with examples (TCL, MDL, demand factor, "
            u"diversified load and current, circuit design current). Rename "
            u"the JAC_EL_ parameters to yours in Excel, save as CSV UTF-8, "
            u"then Preview.")
        self.calc_open_click(None, None)

    def calc_open_click(self, sender, args):
        path = self._calc_sheet()
        if path:
            try:
                os.startfile(path)
            except Exception as error:
                forms.alert(u"Cannot open: {}".format(error), title=TITLE)

    def _show_calc(self, results):
        from System.Data import DataTable
        table = DataTable("calc")
        for column in ("Panel", "Circuit", "Target", "Value", "Status"):
            table.Columns.Add(column)
        for r in results:
            table.Rows.Add(System.Array[System.Object](
                [r["panel"], r["circuit"], r["target"], r["value"],
                 r["status"]]))
        self.calc_grid.ItemsSource = table.DefaultView

    def calc_preview_click(self, sender, args):
        path = self._calc_sheet()
        if not path:
            return
        calc.bind()
        try:
            rows = calc.read_sheet(path)
            results = calc.calculate(rows, self.calc_filter.Text or u"")
        except Exception as error:
            forms.alert(u"Cannot read the formula sheet:\n{}".format(error),
                        title=TITLE, warn_icon=True)
            return
        self._show_calc(results)
        ok = len([r for r in results if r["status"] == u"ok"])
        self.calc_rows = rows if ok else None
        self.calc_apply_button.IsEnabled = bool(ok)
        self.calc_text.Text = (
            u"{} value(s) ready to write, {} row(s) with a problem (see "
            u"Status). Nothing is written until you click Write values."
            .format(ok, len(results) - ok))

    def calc_apply_click(self, sender, args):
        if not self.calc_rows:
            return
        if not forms.alert("Write the calculated values to the panels and "
                           "circuits?", title=TITLE, yes=True, no=True):
            return
        try:
            results = calc.apply(self.calc_rows, self.calc_filter.Text or u"")
            calc.report(results, "Load calculations written")
            self._show_calc(results)
            ok = len([r for r in results if r["status"] == u"ok"])
            self.calc_text.Text = (
                u"Written: {} value(s). {} problem(s). One Ctrl+Z undoes "
                u"it.".format(ok, len(results) - ok))
            self.status(u"Load calculations written: {} value(s).".format(ok))
        except Exception as error:
            forms.alert(u"Failed, nothing written:\n{}".format(error),
                        title=TITLE, warn_icon=True)
        self._calc_reset()

    # ---- Clean up ----------------------------------------------------------
    def delete_selected_click(self, sender, args):
        ids = self.selected_ids()
        if not ids:
            forms.alert("Select templates on the left first.", title=TITLE)
            return
        self.run_tool("Delete templates", delete.run_bulk_delete, ids)

    def delete_click(self, sender, args):
        self.run_tool("Delete templates", delete.run_bulk_delete)


def show():
    for module in (editor, manager, delete, calc):
        module.bind()
    if revit.doc.IsFamilyDocument:
        forms.alert("Panel schedules exist only in project documents.",
                    title=TITLE)
        return
    PanelToolsWindow().ShowDialog()
