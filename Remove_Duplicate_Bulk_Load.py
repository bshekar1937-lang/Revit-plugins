# -*- coding: utf-8 -*-
__title__ = "Remove Duplicate\nBulk Load"
__doc__ = (
    "Pick DBs level by level and keep only the dummy load (e.g. "
    "'JAC_EL_Lighting') on each one. Every other load on the picked DBs, such "
    "as the old 'Total guest room load', is removed so it is not counted twice."
)

# =============================================================================
# REMOVE DUPLICATE BULK LOAD  -  keep only the dummy load on the picked DBs
# -----------------------------------------------------------------------------
#   One window does everything:
#     - DUMMY LOAD: text that identifies the load to KEEP. It is searched (any
#       case, part of the name is enough) in the circuit Load Name and in the
#       family / type names of the connected elements.
#     - LEVELS: tick the levels whose DBs you want to see.
#     - DB LIST: one row per DB, with the loads that would be deleted. Filter
#       by text and status, then tick the DBs to clean.
#   A DB can only be ticked when exactly ONE circuit matches the dummy load,
#   that circuit has a load above zero, and there is something to delete.
#   Never deleted: a circuit feeding a panel that has circuits of its own, a
#   circuit checked out by someone else, and spares / spaces without load.
#   Nothing changes in the model until you press Clean and confirm.
#   DB totals are reported before and after.
#
# MODIFIES THE MODEL in one transaction: a single Undo restores everything.
# Revit 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    CircuitType, ElectricalSystem, ElectricalSystemType
)
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Data")
from System import Boolean, DBNull, Double, Int32, String
from System.Data import DataTable
from System.Windows import SystemParameters, Thickness
from System.Windows.Controls import CheckBox

doc = revit.doc
output = script.get_output()

TITLE = "Remove Duplicate Bulk Load"
DEFAULT_DUMMY = "JAC_EL_Lighting"
MIN_LOAD_VA = 0.5

STATUS_CLEAN = "OK - only the dummy load"


def id_value(element_id):
    """ElementId.IntegerValue was removed in Revit 2026."""
    if hasattr(element_id, "Value"):
        return element_id.Value
    return element_id.IntegerValue


def to_va(value):
    return DB.UnitUtils.ConvertFromInternalUnits(
        value, DB.UnitTypeId.VoltAmperes
    )


def kva_text(va):
    return "?" if va is None else "{:.2f}".format(va / 1000.0)


def circuit_load_va(circuit):
    """Connected apparent load, or None when Revit cannot give one."""
    try:
        return to_va(circuit.ApparentLoad)
    except Exception:
        return None


def panel_total_va(panel):
    parameter = panel.get_Parameter(
        DB.BuiltInParameter.RBS_ELEC_PANEL_TOTALLOAD_PARAM
    )
    if parameter is None or not parameter.HasValue:
        return None
    return to_va(parameter.AsDouble())


def level_of(panel):
    level = doc.GetElement(panel.LevelId)
    if level is None:
        parameter = panel.get_Parameter(
            DB.BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM
        )
        if parameter is not None:
            level = doc.GetElement(parameter.AsElementId())
    if level is None:
        return "-", 0.0
    return level.Name, level.Elevation


def connected_elements(circuit):
    try:
        return list(circuit.Elements or [])
    except Exception:
        return []


def circuit_names(circuit):
    """Load name, then the family / type names of connected elements."""
    names = [circuit.LoadName or ""]
    for element in connected_elements(circuit):
        if isinstance(element, DB.FamilyInstance):
            names.append(element.Symbol.FamilyName or "")
            names.append(DB.Element.Name.GetValue(element.Symbol) or "")
    return names


def feeds_live_panel(circuit):
    """True when the circuit supplies equipment that has its own circuits."""
    for element in connected_elements(circuit):
        model = getattr(element, "MEPModel", None)
        if model is not None and model.GetAssignedElectricalSystems():
            return True
    return False


def owned_by_other(element_id):
    if not doc.IsWorkshared:
        return False
    status = DB.WorksharingUtils.GetCheckoutStatus(doc, element_id)
    return status == DB.CheckoutStatus.OwnedByOtherUser


def removable_family_ids(circuit):
    """Families used by this circuit alone and not inside a model group."""
    result = []
    for element in connected_elements(circuit):
        model = getattr(element, "MEPModel", None)
        if model is None:
            continue
        others = [
            system for system in (model.GetElectricalSystems() or [])
            if system.Id != circuit.Id
        ]
        grouped = element.GroupId != DB.ElementId.InvalidElementId
        if not others and not grouped and not owned_by_other(element.Id):
            result.append(element.Id)
    return result


def first_name(circuit):
    return next((name for name in circuit_names(circuit) if name), "-")


class PanelItem(object):
    """One DB: the dummy load it keeps and the circuits to delete."""

    def __init__(self, panel, circuits, dummy_text):
        self.panel_id = panel.Id
        self.name = DB.Element.Name.GetValue(panel) or ""
        for circuit in circuits:
            if circuit.PanelName:
                self.name = circuit.PanelName
                break
        self.level, self.elevation = level_of(panel)
        self.total_va = panel_total_va(panel)

        dummies, extras, kept = [], [], []
        for circuit in circuits:
            if dummy_text in "\n".join(circuit_names(circuit)).lower():
                dummies.append(circuit)
            elif (circuit.CircuitType != CircuitType.Circuit
                    and (circuit_load_va(circuit) or 0.0) < MIN_LOAD_VA):
                continue            # empty spare or space
            elif feeds_live_panel(circuit):
                kept.append("{} kept: feeds another panel".format(
                    first_name(circuit)))
            elif owned_by_other(circuit.Id):
                kept.append("{} kept: checked out by another user".format(
                    first_name(circuit)))
            else:
                extras.append(circuit)

        self.dummy_name = ", ".join(first_name(c) for c in dummies)
        self.dummy_va = sum(circuit_load_va(c) or 0.0 for c in dummies)
        self.extra_ids = [c.Id for c in extras]
        self.extra_va = sum(circuit_load_va(c) or 0.0 for c in extras)
        self.extra_names = ", ".join(
            "[{}] {}".format(c.CircuitNumber, first_name(c)) for c in extras
        )

        self.ready = False
        if not dummies:
            self.status = "No dummy load on this DB"
        elif len(dummies) > 1:
            self.status = "{} circuits match the dummy load".format(
                len(dummies))
        elif not extras:
            self.status = "; ".join(kept) or STATUS_CLEAN
        elif self.dummy_va < MIN_LOAD_VA:
            self.status = "Dummy load is ZERO"
        else:
            self.ready = True
            self.status = "; ".join(
                ["{} load(s) to delete".format(len(extras))] + kept)


def find_panels(dummy_text):
    """Every DB that has power circuits, sorted by level then name."""
    panels = {}
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        if circuit.SystemType != ElectricalSystemType.PowerCircuit:
            continue
        panel = circuit.BaseEquipment
        if panel is not None:
            panels.setdefault(id_value(panel.Id), (panel, []))[1].append(
                circuit)
    items = [PanelItem(panel, circuits, dummy_text)
             for panel, circuits in panels.values()]
    return sorted(items, key=lambda p: (p.elevation, p.level, p.name))


# =============================================================================
# DIALOG (WPF)
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Remove Duplicate Bulk Load" Width="1200" Height="720"
        MinWidth="900" MinHeight="480" ResizeMode="CanResize"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="14"/>
    </Style>
    <Style x:Key="CardTitle" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#0F172A"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Margin" Value="0,0,0,5"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="6,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
    </Style>
    <Style x:Key="SecondaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="#1E293B"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="12,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}"
                    BorderThickness="1" CornerRadius="6"
                    Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.8"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.4"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="PrimaryButton" TargetType="Button"
           BasedOn="{StaticResource SecondaryButton}">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="BorderBrush" Value="#2563EB"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
    <Style x:Key="DangerButton" TargetType="Button"
           BasedOn="{StaticResource PrimaryButton}">
      <Setter Property="Background" Value="#DC2626"/>
      <Setter Property="BorderBrush" Value="#DC2626"/>
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="20,0"/>
    </Style>
    <Style x:Key="NumberCell" TargetType="TextBlock">
      <Setter Property="HorizontalAlignment" Value="Right"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
    </Style>
  </Window.Resources>
  <Grid Margin="16">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <Border Grid.Row="0" Style="{StaticResource Card}" Margin="0,0,0,12">
      <Grid>
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="*"/>
          <ColumnDefinition Width="12"/>
          <ColumnDefinition Width="Auto"/>
        </Grid.ColumnDefinitions>
        <StackPanel Grid.Column="0">
          <TextBlock Style="{StaticResource Label}"
                     Text="Dummy load / node to KEEP (every other load on the ticked DBs is deleted)"/>
          <TextBox x:Name="tbDummy"/>
        </StackPanel>
        <Button x:Name="btnFind" Grid.Column="2" Content="Find DBs"
                Style="{StaticResource PrimaryButton}" VerticalAlignment="Bottom"/>
      </Grid>
    </Border>

    <Grid Grid.Row="1">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="230"/>
        <ColumnDefinition Width="12"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <Border Grid.Column="0" Style="{StaticResource Card}">
        <DockPanel>
          <TextBlock DockPanel.Dock="Top" Style="{StaticResource CardTitle}" Text="Levels"/>
          <Grid DockPanel.Dock="Top" Margin="0,10">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="8"/>
              <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>
            <Button x:Name="btnLevelsAll" Grid.Column="0" Content="All"
                    Style="{StaticResource SecondaryButton}"/>
            <Button x:Name="btnLevelsNone" Grid.Column="2" Content="None"
                    Style="{StaticResource SecondaryButton}"/>
          </Grid>
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel x:Name="spLevels"/>
          </ScrollViewer>
        </DockPanel>
      </Border>

      <Border Grid.Column="2" Style="{StaticResource Card}">
        <DockPanel>
          <Grid DockPanel.Dock="Top" Margin="0,0,0,10">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="Auto"/>
            </Grid.ColumnDefinitions>
            <TextBlock Style="{StaticResource CardTitle}" Text="Search DB" Margin="0,0,10,0"/>
            <TextBox x:Name="tbSearch" Grid.Column="1"
                     ToolTip="Part of the DB name or of a load name"/>
            <ComboBox x:Name="cbStatus" Grid.Column="2" Width="150" Height="30"
                      Margin="8,0" VerticalContentAlignment="Center" SelectedIndex="0">
              <ComboBoxItem Content="To clean"/>
              <ComboBoxItem Content="Not selectable / OK"/>
              <ComboBoxItem Content="All DBs"/>
            </ComboBox>
            <Button x:Name="btnTick" Grid.Column="3" Content="Tick all shown"
                    Style="{StaticResource SecondaryButton}" Margin="0,0,8,0"/>
            <Button x:Name="btnUntick" Grid.Column="4" Content="Untick all shown"
                    Style="{StaticResource SecondaryButton}"/>
          </Grid>
          <DataGrid x:Name="dgRows" AutoGenerateColumns="False" IsReadOnly="True"
                    CanUserAddRows="False" CanUserDeleteRows="False"
                    HeadersVisibility="Column" GridLinesVisibility="Horizontal"
                    HorizontalGridLinesBrush="#E2E8F0" BorderBrush="#E2E8F0"
                    Background="White" RowBackground="White"
                    AlternatingRowBackground="#F8FAFC" RowHeight="28"
                    SelectionMode="Single">
            <DataGrid.RowStyle>
              <Style TargetType="DataGridRow">
                <Style.Triggers>
                  <DataTrigger Binding="{Binding Ready}" Value="False">
                    <Setter Property="Foreground" Value="#94A3B8"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Pick}" Value="True">
                    <Setter Property="Background" Value="#FEE2E2"/>
                  </DataTrigger>
                </Style.Triggers>
              </Style>
            </DataGrid.RowStyle>
            <DataGrid.CellStyle>
              <Style TargetType="DataGridCell">
                <Setter Property="BorderThickness" Value="0"/>
                <Setter Property="VerticalContentAlignment" Value="Center"/>
                <Style.Triggers>
                  <Trigger Property="IsSelected" Value="True">
                    <Setter Property="Background" Value="#DBEAFE"/>
                    <Setter Property="Foreground" Value="#1E293B"/>
                  </Trigger>
                </Style.Triggers>
              </Style>
            </DataGrid.CellStyle>
            <DataGrid.Columns>
              <DataGridTemplateColumn Header="Clean" Width="55" SortMemberPath="Pick">
                <DataGridTemplateColumn.CellTemplate>
                  <DataTemplate>
                    <CheckBox HorizontalAlignment="Center" VerticalAlignment="Center"
                              IsEnabled="{Binding Ready}"
                              IsChecked="{Binding Pick, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"/>
                  </DataTemplate>
                </DataGridTemplateColumn.CellTemplate>
              </DataGridTemplateColumn>
              <DataGridTextColumn Header="Level" Binding="{Binding Level}" SortMemberPath="LevelIndex" Width="100"/>
              <DataGridTextColumn Header="DB" Binding="{Binding Panel}" Width="140"/>
              <DataGridTextColumn Header="Keep (dummy load)" Binding="{Binding Dummy}" Width="*"/>
              <DataGridTextColumn Header="Keep kVA" Binding="{Binding DummyKva, StringFormat=N2}" Width="70" ElementStyle="{StaticResource NumberCell}"/>
              <DataGridTemplateColumn Header="Loads to DELETE" Width="1.6*" SortMemberPath="Extra">
                <DataGridTemplateColumn.CellTemplate>
                  <DataTemplate>
                    <TextBlock Text="{Binding Extra}" ToolTip="{Binding Extra}"
                               TextTrimming="CharacterEllipsis" VerticalAlignment="Center"/>
                  </DataTemplate>
                </DataGridTemplateColumn.CellTemplate>
              </DataGridTemplateColumn>
              <DataGridTextColumn Header="Delete kVA" Binding="{Binding ExtraKva, StringFormat=N2}" Width="75" ElementStyle="{StaticResource NumberCell}"/>
              <DataGridTextColumn Header="DB total" Binding="{Binding TotalKva, StringFormat=N2}" Width="70" ElementStyle="{StaticResource NumberCell}"/>
              <DataGridTextColumn Header="Status" Binding="{Binding Status}" Width="1.2*"/>
            </DataGrid.Columns>
          </DataGrid>
        </DockPanel>
      </Border>
    </Grid>

    <DockPanel Grid.Row="2" Margin="0,12,0,0" LastChildFill="True">
      <Button x:Name="btnRemove" DockPanel.Dock="Right" Content="Clean"
              Style="{StaticResource DangerButton}"/>
      <Button x:Name="btnCancel" DockPanel.Dock="Right" Content="Cancel"
              Height="36" IsCancel="True" Margin="12,0,8,0"
              Style="{StaticResource SecondaryButton}"/>
      <StackPanel VerticalAlignment="Center">
        <TextBlock x:Name="tbSummary" FontWeight="SemiBold" TextWrapping="Wrap"/>
        <CheckBox x:Name="cbFamilies" Margin="0,6,0,0"
                  Content="Also delete the families connected to the deleted circuits (off = they stay, uncircuited)"/>
      </StackPanel>
    </DockPanel>
  </Grid>
</Window>
"""

TABLE_COLUMNS = (
    ("Index", Int32), ("Pick", Boolean), ("Ready", Boolean),
    ("Show", Boolean), ("LevelIndex", Int32), ("Level", String),
    ("Panel", String), ("Dummy", String), ("DummyKva", Double),
    ("Extra", String), ("ExtraKva", Double), ("TotalKva", Double),
    ("Status", String)
)


def kva_cell(va):
    return DBNull.Value if va is None else va / 1000.0


class BulkLoadForm(forms.WPFWindow):
    def __init__(self, dummy_text):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height
        except Exception:
            pass
        self.found = []
        self.level_boxes = []
        self.chosen = None          # set only when the user confirms Remove
        self.delete_families = False
        self.busy = True            # no refresh until fully built

        self.table = DataTable()
        for name, column_type in TABLE_COLUMNS:
            self.table.Columns.Add(name, clr.GetClrType(column_type))
        self.table.DefaultView.RowFilter = "Show = true"
        self.dgRows.ItemsSource = self.table.DefaultView

        self.tbDummy.Text = dummy_text

        self.table.ColumnChanged += self.on_cell_changed
        self.btnFind.Click += self.on_find
        self.tbDummy.TextChanged += self.on_name_changed
        self.btnLevelsAll.Click += self.on_levels_all
        self.btnLevelsNone.Click += self.on_levels_none
        self.tbSearch.TextChanged += self.on_filter_changed
        self.cbStatus.SelectionChanged += self.on_filter_changed
        self.btnTick.Click += self.on_tick_shown
        self.btnUntick.Click += self.on_untick_shown
        self.btnRemove.Click += self.on_remove
        self.btnCancel.Click += self.on_cancel
        self.busy = False
        self.load_rows()

    # ----- data -------------------------------------------------------------
    def load_rows(self):
        """Search the model and rebuild the level list and the DB list."""
        dummy_text = self.tbDummy.Text.strip().lower()
        self.busy = True
        self.found = []
        self.table.Rows.Clear()
        self.spLevels.Children.Clear()
        self.level_boxes = []
        if dummy_text:
            self.found = find_panels(dummy_text)

        levels = []
        for item in self.found:
            key = (item.elevation, item.level)
            if key not in levels:
                levels.append(key)
        for index, key in enumerate(levels):
            items = [p for p in self.found if (p.elevation, p.level) == key]
            ready = len([p for p in items if p.ready])
            box = CheckBox()
            # "__": a single underscore would become a WPF access key.
            box.Content = "{}   ({} of {})".format(
                key[1].replace("_", "__"), ready, len(items)
            )
            box.ToolTip = "{} to clean, {} DB(s) on this level".format(
                ready, len(items)
            )
            box.IsChecked = True
            box.Margin = Thickness(0, 4, 0, 4)
            box.Checked += self.on_filter_changed
            box.Unchecked += self.on_filter_changed
            self.spLevels.Children.Add(box)
            self.level_boxes.append(box)

        for index, item in enumerate(self.found):
            row = self.table.NewRow()
            row["Index"] = index
            row["Pick"] = False
            row["Ready"] = item.ready
            row["Show"] = True
            row["LevelIndex"] = levels.index((item.elevation, item.level))
            row["Level"] = item.level
            row["Panel"] = item.name
            row["Dummy"] = item.dummy_name
            row["DummyKva"] = kva_cell(item.dummy_va)
            row["Extra"] = item.extra_names
            row["ExtraKva"] = kva_cell(item.extra_va)
            row["TotalKva"] = kva_cell(item.total_va)
            row["Status"] = item.status
            self.table.Rows.Add(row)
        self.busy = False
        self.apply_filter()

    def rows(self):
        return list(self.table.Rows)

    def apply_filter(self):
        if self.busy:
            return
        self.busy = True
        search = (self.tbSearch.Text or "").strip().lower()
        status = self.cbStatus.SelectedIndex
        for row in self.rows():
            text = " ".join(
                [row["Panel"], row["Dummy"], row["Extra"]]
            ).lower()
            row["Show"] = bool(
                self.level_boxes[row["LevelIndex"]].IsChecked
                and search in text
                and (status != 0 or row["Ready"])
                and (status != 1 or not row["Ready"])
            )
            row.EndEdit()
        self.busy = False
        self.update_summary()

    def tick_shown(self, value):
        self.busy = True
        for row in self.rows():
            if row["Show"] and row["Ready"]:
                row["Pick"] = value
                row.EndEdit()
        self.busy = False
        self.update_summary()

    def update_summary(self):
        rows = self.rows()
        picked = [r for r in rows if r["Pick"]]
        shown = len([r for r in rows if r["Show"]])
        hidden = len([r for r in picked if not r["Show"]])
        if not rows:
            text = "No DB with power circuits was found."
        else:
            total = sum(self.found[r["Index"]].extra_va for r in picked)
            text = "{} of {} DBs shown   |   {} ticked, {} kVA to delete".format(
                shown, len(rows), len(picked), kva_text(total)
            )
            if hidden:
                text += "   |   {} ticked DB(s) HIDDEN by the filter".format(
                    hidden
                )
        self.tbSummary.Text = text
        self.btnRemove.Content = "Clean {} DB(s)".format(len(picked))
        self.btnRemove.IsEnabled = bool(picked)

    # ----- events -----------------------------------------------------------
    def on_cell_changed(self, sender, args):
        if not self.busy and args.Column.ColumnName == "Pick":
            self.update_summary()

    def on_find(self, sender, args):
        self.load_rows()

    def on_name_changed(self, sender, args):
        """The list no longer matches the name: make the user search again."""
        if self.found:
            self.busy = True
            self.found = []
            self.table.Rows.Clear()
            self.spLevels.Children.Clear()
            self.level_boxes = []
            self.busy = False
            self.update_summary()
        self.tbSummary.Text = "Name changed - press Find DBs."

    def set_levels(self, value):
        self.busy = True
        for box in self.level_boxes:
            box.IsChecked = value
        self.busy = False
        self.apply_filter()

    def on_levels_all(self, sender, args):
        self.set_levels(True)

    def on_levels_none(self, sender, args):
        self.set_levels(False)

    def on_filter_changed(self, sender, args):
        self.apply_filter()

    def on_tick_shown(self, sender, args):
        self.tick_shown(True)

    def on_untick_shown(self, sender, args):
        self.tick_shown(False)

    def on_remove(self, sender, args):
        picked = [self.found[r["Index"]] for r in self.rows()
                  if r["Pick"] and r["Ready"]]
        if not picked:
            return
        names = ["{} - {}: {}".format(p.level, p.name, p.extra_names)
                 for p in picked]
        if len(names) > 15:
            names = names[:15] + ["... and {} more".format(len(picked) - 15)]
        families = bool(self.cbFamilies.IsChecked)
        if forms.alert(
                "Delete {} circuit(s){} on {} DB(s) and keep only the dummy "
                "load?\n\n{}\n\nOne Undo restores them.".format(
                    sum(len(p.extra_ids) for p in picked),
                    " AND their connected families" if families else "",
                    len(picked), "\n".join(names)),
                title=TITLE, yes=True, no=True):
            self.chosen = picked
            self.delete_families = families
            self.Close()

    def on_cancel(self, sender, args):
        self.Close()


# =============================================================================
# MODEL CHANGE
# =============================================================================
def clean_panels(chosen, delete_families):
    """Clean each DB fully or not at all; returns (cleaned, failures)."""
    cleaned, failures = [], []
    transaction = DB.Transaction(doc, TITLE)
    transaction.Start()
    try:
        for item in chosen:
            step = DB.SubTransaction(doc)
            step.Start()
            try:
                for circuit_id in item.extra_ids:
                    family_ids = []
                    if delete_families:
                        family_ids = removable_family_ids(
                            doc.GetElement(circuit_id)
                        )
                    doc.Delete(circuit_id)
                    for family_id in family_ids:
                        if doc.GetElement(family_id) is not None:
                            doc.Delete(family_id)
                step.Commit()
                cleaned.append(item)
            except Exception as error:
                step.RollBack()
                failures.append(
                    "{} - {}: {}".format(item.level, item.name, error))
        status = transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    if status != DB.TransactionStatus.Committed:
        forms.alert("Revit cancelled the change. Nothing was removed.",
                    title=TITLE, exitscript=True)
    return cleaned, failures


def report(cleaned, failures):
    if cleaned:
        output.print_table(
            [[p.level, p.name, len(p.extra_ids), kva_text(p.total_va),
              kva_text(panel_total_va(doc.GetElement(p.panel_id))),
              output.linkify(p.panel_id)] for p in cleaned],
            title="DB total connected load",
            columns=["Level", "DB", "Deleted", "Before kVA", "After kVA",
                     "Select"]
        )
    for failure in failures:
        print("FAILED - " + failure)
    forms.alert(
        "{} DB(s) cleaned, {} failed.\n\nCompare the DB totals in the "
        "output window.".format(len(cleaned), len(failures)),
        title=TITLE
    )


def main():
    config = script.get_config()
    form = BulkLoadForm(config.get_option("dummy_text", DEFAULT_DUMMY))
    form.show_dialog()
    if not form.chosen:
        return
    config.dummy_text = form.tbDummy.Text.strip()
    script.save_config()
    report(*clean_panels(form.chosen, form.delete_families))


main()
