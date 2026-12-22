# -*- coding: utf-8 -*-
__title__ = "Update\nLoad Names"
__doc__ = (
    "Update circuit Load Names on one or more panels. Isolators: Load Name = "
    "Comments. Sockets and everything else: Load Name = Load Classification "
    "Abbreviation. You review current and new names before anything is "
    "changed."
)

# MODIFIES THE MODEL - writes only the Load Name of the ticked circuits.
# Panel schedule templates, families and load classifications are not changed.
# Every click on "Update" is one transaction, so one Ctrl+Z restores it.
# pyRevit, IronPython engine.

import re

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Windows import RoutedEventHandler
from System.Windows.Controls.Primitives import ButtonBase

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem, PanelScheduleView
from pyrevit import forms, revit

TITLE = "Update Load Names"

# Used only when "Kitchen workset only" is ticked in the window: the kitchen
# workset is the one whose name contains this text. If the model does not have
# exactly one such workset, you are asked to pick.
KITCHEN_WORKSET_TEXT = "KITCHEN"

ISOLATOR_PREFIX = "ISOLATOR - "
NO_PANEL = "<no panel>"

# Text looked for anywhere in the "Family: Type" name of connected devices.
# Add the words your own families use.
SOCKET_WORDS = ["SOCKET", "RECEPTACLE", "OUTLET", "SSO"]
ISOLATOR_WORDS = ["ISOLATOR", "DISCONNECT"]

SOCKET = "Socket"
ISOLATOR = "Isolator"
OTHER = "Other"

FROM_COMMENTS = "Comments"
FROM_CIRCUIT_COMMENTS = "Circuit Comments"
FROM_ABBREVIATION = "Abbreviation"

doc = revit.doc


# =============================================================================
# Circuits
# =============================================================================
def natural_key(text):
    return [int(part) if part.isdigit() else part.upper()
            for part in re.split(r"(\d+)", text)]


def device_name(element):
    """"Family: Type" of a connected element."""
    parameter = element.get_Parameter(
        DB.BuiltInParameter.ELEM_FAMILY_AND_TYPE_PARAM
    )
    name = parameter.AsValueString() if parameter is not None else None
    return name or element.Name or ""


def device_kind(name):
    name = name.upper()
    if any(word in name for word in ISOLATOR_WORDS):
        return ISOLATOR
    return SOCKET if any(word in name for word in SOCKET_WORDS) else OTHER


def abbreviation_text(circuit):
    # Read as a parameter: circuits that are not power circuits have none.
    parameter = circuit.get_Parameter(
        DB.BuiltInParameter.CIRCUIT_LOAD_CLASSIFICATION_ABBREVIATION_PARAM
    )
    text = parameter.AsString() if parameter is not None else None
    return (text or "").strip()


def comments_text(element):
    parameter = element.get_Parameter(
        DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS
    )
    text = parameter.AsString() if parameter is not None else None
    return (text or "").strip()


def named_isolator(text):
    return re.match(r"\s*ISOLATORS?\b", text, re.IGNORECASE) is not None


def pick_kitchen_worksets():
    """Integer ids of the kitchen worksets, or None if there are none."""
    if not doc.IsWorkshared:
        return None
    worksets = sorted(
        DB.FilteredWorksetCollector(doc).OfKind(DB.WorksetKind.UserWorkset),
        key=lambda w: w.Name.upper()
    )
    matches = [w for w in worksets
               if KITCHEN_WORKSET_TEXT in w.Name.upper()]
    if len(matches) != 1:
        matches = forms.SelectFromList.show(
            worksets,
            name_attr="Name",
            title="Which workset holds the kitchen loads?",
            button_name="Next",
            multiselect=True
        )
    if not matches:
        return None
    return set(w.Id.IntegerValue for w in matches)


class CircuitRow(object):
    """One line of the table. The window binds to these attributes.
    can_change: may be ticked.  auto: clear case, ticked from the start.
    check: may be ticked, but only after a look (shown yellow)."""

    def __init__(self, circuit, parameter):
        elements = list(circuit.Elements)
        names = [device_name(e) for e in elements]
        current = parameter.AsString() or ""
        # A device that is not a known socket is also an isolator when its
        # Comments or the circuit's Load Name say so; this catches isolator
        # families whose own name does not contain the word.
        kinds = []
        for element, name in zip(elements, names):
            kind = device_kind(name)
            if kind == OTHER and (named_isolator(comments_text(element))
                                  or named_isolator(current)):
                kind = ISOLATOR
            kinds.append(kind)
        self.circuit = circuit
        self.parameter = parameter
        self.panel = circuit.PanelName or NO_PANEL
        self.number = circuit.CircuitNumber or "-"
        self.device = u", ".join(sorted(set(names)))
        self.current = current
        self.is_isolator = ISOLATOR in kinds
        self.source = FROM_COMMENTS if self.is_isolator else FROM_ABBREVIATION
        self.abbreviation = abbreviation_text(circuit)
        self.comments = sorted(set(
            comments_text(e) for e, kind in zip(elements, kinds)
            if kind == ISOLATOR and comments_text(e)
        ))
        if self.is_isolator and not self.comments:
            text = comments_text(circuit)
            if text:
                self.comments = [text]
                self.source = FROM_CIRCUIT_COMMENTS
        self.only_isolators = all(kind == ISOLATOR for kind in kinds)
        # WorksetId.IntegerValue still exists in 2026+; only ElementId lost it.
        self.workset_ids = [e.WorksetId.IntegerValue for e in elements]

    def set_new_name(self, add_prefix, kitchen_ids):
        """Work out the new name, and whether it may be / should be ticked.
        kitchen_ids limits non-isolators to those worksets; None = no limit."""
        on_kitchen = [kitchen_ids is None or workset_id in kitchen_ids
                      for workset_id in self.workset_ids]
        if self.is_isolator:
            self.new = u", ".join(
                ISOLATOR_PREFIX + text
                if add_prefix and not named_isolator(text) else text
                for text in self.comments
            )
        else:
            self.new = self.abbreviation

        self.can_change = self.auto = False
        if not self.is_isolator and not any(on_kitchen):
            self.new = ""
            self.status = "Not kitchen - skipped"
        elif not self.new:
            self.status = ("Comments are empty" if self.is_isolator
                           else "No abbreviation")
        elif self.new == self.current:
            self.status = "Already matches"
        elif self.parameter.IsReadOnly:
            self.status = "Read-only"
        else:
            self.can_change = True
            self.status = self.doubt(on_kitchen) or "Ready"
            self.auto = self.status == "Ready"
        self.check = self.can_change and not self.auto
        self.ticked = self.auto

    def doubt(self, on_kitchen):
        """Why the circuit needs a look before it is ticked, or None."""
        if self.is_isolator:
            if not self.only_isolators:
                return "Check: feeds others too"
            if len(self.comments) > 1:
                return "Check: mixed Comments"
        elif not all(on_kitchen):
            return "Check: other worksets"
        return None


class PanelRow(object):
    """One line of the panel list. The window binds to these attributes."""

    def __init__(self, name, ticked):
        self.name = name
        self.ticked = ticked
        self.label = name


def read_rows():
    rows = []
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        parameter = circuit.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_CIRCUIT_NAME
        )
        if parameter is not None:
            rows.append(CircuitRow(circuit, parameter))
    rows.sort(key=lambda row: (natural_key(row.panel),
                               natural_key(row.number)))
    return rows


def open_schedule_panel():
    """Name of the panel whose schedule is the active view, or None."""
    view = doc.ActiveView
    if isinstance(view, PanelScheduleView):
        panel = doc.GetElement(view.GetPanel())
        parameter = panel.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_PANEL_NAME
        ) if panel is not None else None
        if parameter is not None:
            return parameter.AsString()
    return None


def ownership_problem(element_id):
    """Worksharing reason why a circuit cannot be edited now, or None."""
    if not doc.IsWorkshared:
        return None
    status = DB.WorksharingUtils.GetCheckoutStatus(doc, element_id)
    if status == DB.CheckoutStatus.OwnedByOtherUser:
        info = DB.WorksharingUtils.GetWorksharingTooltipInfo(doc, element_id)
        return u"Owned by {}".format(info.Owner or "another user")
    updates = DB.WorksharingUtils.GetModelUpdatesStatus(doc, element_id)
    if updates in (DB.ModelUpdatesStatus.UpdatedInCentral,
                   DB.ModelUpdatesStatus.DeletedInCentral):
        return "Changed in central - sync first"
    return None


def update_load_names(rows):
    """Write the new names and set each row's status.
    Returns the number updated, or None if Revit cancelled the change."""
    ready = []
    for row in rows:
        problem = ownership_problem(row.circuit.Id)
        if problem:
            row.status, row.ticked = problem, False
        else:
            ready.append(row)
    if not ready:
        return 0

    done = []
    transaction = DB.Transaction(doc, "Update Load Names")
    transaction.Start()
    try:
        for row in ready:
            if row.parameter.Set(row.new):
                done.append(row)
            else:
                row.status, row.ticked = "Refused by Revit", False
        status = transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    if status != DB.TransactionStatus.Committed:
        return None
    for row in done:
        row.current = row.new
        row.status = "Updated"
        row.can_change = row.auto = row.check = row.ticked = False
    return len(done)


# =============================================================================
# Window
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Update Load Names" Width="1320" Height="720"
        MinWidth="980" MinHeight="460"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Button" TargetType="Button">
      <Setter Property="Height" Value="32"/>
      <Setter Property="Padding" Value="14,0"/>
      <Setter Property="Margin" Value="8,0,0,0"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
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
                <Setter TargetName="bd" Property="Opacity" Value="0.85"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.45"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Primary" TargetType="Button"
           BasedOn="{StaticResource Button}">
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="BorderBrush" Value="#2563EB"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
    <Style x:Key="CellText" TargetType="TextBlock">
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="Margin" Value="10,0"/>
      <Setter Property="TextTrimming" Value="CharacterEllipsis"/>
    </Style>
    <Style x:Key="NewText" TargetType="TextBlock"
           BasedOn="{StaticResource CellText}">
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#1D4ED8"/>
    </Style>
    <Style TargetType="DataGridColumnHeader">
      <Setter Property="Background" Value="#F8FAFC"/>
      <Setter Property="Foreground" Value="#475569"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Padding" Value="10,0"/>
      <Setter Property="Height" Value="34"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="0,0,0,1"/>
    </Style>
    <Style TargetType="DataGridCell">
      <Setter Property="BorderThickness" Value="0"/>
      <Setter Property="FocusVisualStyle" Value="{x:Null}"/>
      <Style.Triggers>
        <Trigger Property="IsSelected" Value="True">
          <Setter Property="Background" Value="#DBEAFE"/>
          <Setter Property="Foreground" Value="#1E293B"/>
        </Trigger>
      </Style.Triggers>
    </Style>
    <Style TargetType="DataGridRow">
      <Style.Triggers>
        <DataTrigger Binding="{Binding check}" Value="True">
          <Setter Property="Background" Value="#FFFBEB"/>
        </DataTrigger>
        <DataTrigger Binding="{Binding can_change}" Value="False">
          <Setter Property="Foreground" Value="#94A3B8"/>
        </DataTrigger>
        <DataTrigger Binding="{Binding status}" Value="Updated">
          <Setter Property="Background" Value="#ECFDF5"/>
          <Setter Property="Foreground" Value="#047857"/>
        </DataTrigger>
      </Style.Triggers>
    </Style>
  </Window.Resources>

  <Grid Margin="20">
    <Grid.ColumnDefinitions>
      <ColumnDefinition Width="250"/>
      <ColumnDefinition Width="*"/>
    </Grid.ColumnDefinitions>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <StackPanel Grid.Row="0" Grid.ColumnSpan="2" Margin="0,0,0,14">
      <TextBlock Text="Update Load Names" FontSize="20"
                 FontWeight="SemiBold" Foreground="#0F172A"/>
      <TextBlock Foreground="#64748B" Margin="0,4,0,0" TextWrapping="Wrap"
                 Text="Isolators: Comments are copied to Load Name. Sockets and all other loads: Load Classification Abbreviation is copied to Load Name. Yellow rows need a check before you tick them."/>
    </StackPanel>

    <Border Grid.Row="1" Grid.RowSpan="2" Background="White"
            BorderBrush="#E2E8F0" BorderThickness="1" CornerRadius="8"
            Padding="12" Margin="0,0,16,0">
      <DockPanel LastChildFill="True">
        <TextBlock x:Name="txtPanels" DockPanel.Dock="Top" FontSize="14"
                   FontWeight="SemiBold" Foreground="#0F172A"
                   Margin="0,0,0,8"/>
        <TextBox x:Name="tbPanels" DockPanel.Dock="Top" Height="32"
                 Padding="6,0" BorderBrush="#CBD5E1"
                 VerticalContentAlignment="Center"
                 ToolTip="Filter the panels, for example EDB or KIT"/>
        <TextBlock DockPanel.Dock="Top" Foreground="#64748B" FontSize="11"
                   Margin="0,4,0,8" TextWrapping="Wrap"
                   Text="Type to filter, e.g. EDB or KIT. The number is how many circuits are ready."/>
        <Grid DockPanel.Dock="Bottom" Margin="0,10,0,0">
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="*"/>
            <ColumnDefinition Width="*"/>
          </Grid.ColumnDefinitions>
          <Button x:Name="btnPanelsAll" Content="Tick listed" Margin="0"
                  Style="{StaticResource Button}"/>
          <Button x:Name="btnPanelsNone" Grid.Column="1" Content="Clear all"
                  Style="{StaticResource Button}"/>
        </Grid>
        <ListBox x:Name="lbPanels" BorderThickness="0"
                 ScrollViewer.HorizontalScrollBarVisibility="Disabled">
          <ListBox.ItemTemplate>
            <DataTemplate>
              <CheckBox Margin="0,3" VerticalContentAlignment="Center"
                        IsChecked="{Binding ticked, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}">
                <TextBlock Text="{Binding label, Mode=OneWay}"
                           ToolTip="{Binding name, Mode=OneWay}"/>
              </CheckBox>
            </DataTemplate>
          </ListBox.ItemTemplate>
        </ListBox>
      </DockPanel>
    </Border>

    <DockPanel Grid.Row="1" Grid.Column="1" Margin="0,0,0,12"
               LastChildFill="True">
      <TextBlock Text="Search circuits" FontWeight="SemiBold" Margin="0,0,8,0"
                 VerticalAlignment="Center"/>
      <Button x:Name="btnNone" DockPanel.Dock="Right" Content="Untick all"
              Style="{StaticResource Button}"/>
      <Button x:Name="btnOthers" DockPanel.Dock="Right"
              Content="Sockets / others only" Style="{StaticResource Button}"/>
      <Button x:Name="btnIsolators" DockPanel.Dock="Right"
              Content="Isolators only" Style="{StaticResource Button}"/>
      <Button x:Name="btnReady" DockPanel.Dock="Right"
              Content="Tick all ready" Style="{StaticResource Button}"/>
      <TextBox x:Name="tbSearch" Height="32" Padding="6,0"
               BorderBrush="#CBD5E1" VerticalContentAlignment="Center"
               ToolTip="Circuit number, device, current or new name"/>
    </DockPanel>

    <Border Grid.Row="2" Grid.Column="1" Background="White" BorderBrush="#E2E8F0"
            BorderThickness="1" CornerRadius="8" Padding="1">
      <DataGrid x:Name="grid" AutoGenerateColumns="False" IsReadOnly="True"
                CanUserAddRows="False" CanUserSortColumns="False"
                CanUserReorderColumns="False" CanUserResizeRows="False"
                HeadersVisibility="Column" GridLinesVisibility="Horizontal"
                HorizontalGridLinesBrush="#F1F5F9" RowHeight="32"
                BorderThickness="0" Background="White">
        <DataGrid.Columns>
          <DataGridTemplateColumn Width="44" CanUserResize="False">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <CheckBox HorizontalAlignment="Center"
                          VerticalAlignment="Center"
                          IsEnabled="{Binding can_change, Mode=OneWay}"
                          IsChecked="{Binding ticked, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
          <DataGridTextColumn Header="Panel" Width="140"
                              Binding="{Binding panel, Mode=OneWay}"
                              ElementStyle="{StaticResource CellText}"/>
          <DataGridTextColumn Header="Circuit" Width="70"
                              Binding="{Binding number, Mode=OneWay}"
                              ElementStyle="{StaticResource CellText}"/>
          <DataGridTextColumn Header="Connected device" Width="*"
                              Binding="{Binding device, Mode=OneWay}"
                              ElementStyle="{StaticResource CellText}"/>
          <DataGridTextColumn Header="Current Load Name" Width="1.3*"
                              Binding="{Binding current, Mode=OneWay}"
                              ElementStyle="{StaticResource CellText}"/>
          <DataGridTextColumn Header="New Load Name" Width="*"
                              Binding="{Binding new, Mode=OneWay}"
                              ElementStyle="{StaticResource NewText}"/>
          <DataGridTextColumn Header="Copied from" Width="120"
                              Binding="{Binding source, Mode=OneWay}"
                              ElementStyle="{StaticResource CellText}"/>
          <DataGridTextColumn Header="Status" Width="165"
                              Binding="{Binding status, Mode=OneWay}"
                              ElementStyle="{StaticResource CellText}"/>
        </DataGrid.Columns>
      </DataGrid>
    </Border>

    <DockPanel Grid.Row="3" Grid.ColumnSpan="2" Margin="0,14,0,0">
      <Button x:Name="btnClose" DockPanel.Dock="Right" Content="Close"
              IsCancel="True" Style="{StaticResource Button}"/>
      <Button x:Name="btnApply" DockPanel.Dock="Right" Content="Update"
              Style="{StaticResource Primary}"/>
      <CheckBox x:Name="cbPrefix" DockPanel.Dock="Right" IsChecked="True"
                VerticalAlignment="Center" Margin="12,0,8,0"
                Content="Start isolator names with 'ISOLATOR - '"
                ToolTip="Added only when the Comments do not already start with ISOLATOR"/>
      <CheckBox x:Name="cbKitchen" DockPanel.Dock="Right" IsChecked="False"
                VerticalAlignment="Center" Margin="12,0,4,0"
                Content="Kitchen workset only"
                ToolTip="Skip sockets and other loads that are not on the kitchen workset. Isolators are always included."/>
      <TextBlock x:Name="txtSummary" VerticalAlignment="Center"
                 Foreground="#475569" TextWrapping="Wrap"/>
    </DockPanel>
  </Grid>
</Window>
"""


class LoadNameForm(forms.WPFWindow):
    def __init__(self, rows, start_panel):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.rows = rows
        self.shown = []
        self.message = ""
        self.kitchen_ids = None
        self.set_new_names()

        self.panels = []
        for row in rows:        # rows are already sorted by panel
            if not self.panels or self.panels[-1].name != row.panel:
                self.panels.append(
                    PanelRow(row.panel, row.panel == start_panel)
                )

        self.tbPanels.TextChanged += self.on_panel_filter
        self.btnPanelsAll.Click += self.on_panels_all
        self.btnPanelsNone.Click += self.on_panels_none
        self.lbPanels.AddHandler(ButtonBase.ClickEvent,
                                 RoutedEventHandler(self.on_filter))
        self.tbSearch.TextChanged += self.on_filter
        self.btnReady.Click += self.on_tick_ready
        self.btnIsolators.Click += self.on_tick_isolators
        self.btnOthers.Click += self.on_tick_others
        self.cbPrefix.Click += self.on_options
        self.cbKitchen.Click += self.on_kitchen
        self.btnNone.Click += self.on_untick_all
        self.btnApply.Click += self.on_apply
        # Clicks on the check boxes inside the table bubble up to the grid.
        self.grid.AddHandler(ButtonBase.ClickEvent,
                             RoutedEventHandler(self.on_row_click))
        self.show_panels()
        self.show_rows()

    def set_new_names(self):
        for row in self.rows:
            row.set_new_name(bool(self.cbPrefix.IsChecked),
                             self.kitchen_ids)

    def listed_panels(self):
        words = (self.tbPanels.Text or "").upper().split()
        return [panel for panel in self.panels
                if all(word in panel.name.upper() for word in words)]

    def show_panels(self):
        ready = {}
        for row in self.rows:
            if row.auto:
                ready[row.panel] = ready.get(row.panel, 0) + 1
        for panel in self.panels:
            panel.label = u"{}  ({})".format(
                panel.name, ready.get(panel.name, 0)
            )
        self.lbPanels.ItemsSource = None
        self.lbPanels.ItemsSource = self.listed_panels()

    def show_rows(self):
        chosen = set(panel.name for panel in self.panels if panel.ticked)
        self.txtPanels.Text = "Panels - {} of {} ticked".format(
            len(chosen), len(self.panels)
        )
        words = (self.tbSearch.Text or "").upper().split()
        self.shown = []
        for row in self.rows:
            text = u" ".join([row.number, row.device, row.current,
                              row.new, row.status]).upper()
            if row.panel in chosen and all(word in text for word in words):
                self.shown.append(row)
        self.grid.ItemsSource = None        # makes the table re-read the rows
        self.grid.ItemsSource = self.shown
        self.show_summary()

    def ticked_rows(self):
        """Only rows on screen count, so nothing hidden is ever changed."""
        return [row for row in self.shown if row.ticked and row.can_change]

    def show_summary(self):
        ticked = self.ticked_rows()
        count = len(ticked)
        panel_count = len(set(row.panel for row in ticked))
        self.btnApply.Content = "Update {} Load Name{} in {} panel{}".format(
            count, "" if count == 1 else "s",
            panel_count, "" if panel_count == 1 else "s"
        )
        self.btnApply.IsEnabled = count > 0
        text = "{} circuits listed, {} ticked.".format(len(self.shown), count)
        if not any(panel.ticked for panel in self.panels):
            text = "Tick one or more panels on the left."
        self.txtSummary.Text = (self.message + "  " + text).strip()

    def tick(self, rule):
        self.message = ""
        for row in self.shown:
            row.ticked = bool(row.auto and rule(row))
        self.show_rows()

    def on_filter(self, sender, args):
        self.message = ""
        self.show_rows()

    def on_panel_filter(self, sender, args):
        self.show_panels()

    def on_panels_all(self, sender, args):
        for panel in self.listed_panels():
            panel.ticked = True
        self.show_panels()
        self.on_filter(sender, args)

    def on_panels_none(self, sender, args):
        for panel in self.panels:
            panel.ticked = False
        self.show_panels()
        self.on_filter(sender, args)

    def on_row_click(self, sender, args):
        self.message = ""
        self.show_summary()

    def on_kitchen(self, sender, args):
        self.kitchen_ids = None
        if self.cbKitchen.IsChecked:
            self.kitchen_ids = pick_kitchen_worksets()
            if self.kitchen_ids is None:
                self.cbKitchen.IsChecked = False
        self.on_options(sender, args)

    def on_options(self, sender, args):
        self.set_new_names()
        self.show_panels()
        self.on_filter(sender, args)

    def on_tick_ready(self, sender, args):
        self.tick(lambda row: True)

    def on_tick_isolators(self, sender, args):
        self.tick(lambda row: row.is_isolator)

    def on_tick_others(self, sender, args):
        self.tick(lambda row: not row.is_isolator)

    def on_untick_all(self, sender, args):
        self.tick(lambda row: False)

    def on_apply(self, sender, args):
        rows = self.ticked_rows()
        try:
            done = update_load_names(rows)
        except Exception as error:
            forms.alert(u"Nothing was changed.\n\n{}".format(error),
                        title=TITLE)
            return
        if done is None:
            self.message = "Revit cancelled the change; nothing was updated."
        else:
            self.message = "{} updated, {} not updated.".format(
                done, len(rows) - done
            )
        self.show_panels()
        self.show_rows()


def main():
    rows = read_rows()
    if not rows:
        forms.alert("This model has no electrical circuits.", title=TITLE)
        return
    LoadNameForm(rows, open_schedule_panel()).ShowDialog()


if __name__ == "__main__":
    main()
