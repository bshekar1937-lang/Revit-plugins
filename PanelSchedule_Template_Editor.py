# -*- coding: utf-8 -*-
__title__ = "Panel Schedule\nTemplate Editor"
__doc__ = (
    "Interactive editor for electrical panel schedule templates. The editor "
    "is on the left and the panel schedule is drawn on the right - click any "
    "cell to edit it, double-click to type straight into the schedule. "
    "Auto-suggest offers matching parameters and standard labels as you "
    "type, and proposes the right parameter for a cell from the label next "
    "to it. Preview the template layout or real panel data. Nothing is kept "
    "until you press Apply - Cancel undoes every change."
)

# =============================================================================
# PANEL SCHEDULE TEMPLATE EDITOR
# -----------------------------------------------------------------------------
# Layout of the window
#   LEFT  - EDITOR
#     Template    pick a panel schedule template (Branch / Switchboard /
#                 Data), rename it, see how many panels use it.
#     Cell        the selected cell: text or parameter, with AUTO-SUGGEST:
#                   - typing shows matching parameters (blue P) and standard
#                     panel schedule labels (grey T); Up / Down, Enter / Tab
#                   - an empty cell suggests parameters from the label to its
#                     left or above it ("VOLTS:" -> Voltage, "TRIP" -> Rating)
#                 Bold / Italic / Underline, alignment, background and text
#                 colour.
#     Rows & columns   insert / delete rows and columns, column width and
#                 row height in mm, merge / unmerge cells.
#     Template options every on/off and number setting of the template's
#                 PanelScheduleData (number of slots etc.), read from the API
#                 itself so it adapts to your Revit version.
#     Change log.
#   RIGHT - PANEL SCHEDULE
#     The schedule drawn as on a sheet: Header, Body, Summary, Footer.
#     Source: "Template layout" (parameters shown as blue chips) or any panel
#     - panels already using the template show their real values, other
#     panels get a temporary schedule that is deleted again on close.
#     Click = select, double-click / F2 / typing = edit in place, arrows move,
#     Delete clears, Ctrl+B / I / U style, Ctrl+wheel zooms.
#
# How changes are kept safe
#   The whole session runs inside one TransactionGroup:
#     Apply & Close -> one undo step in Revit (Ctrl+Z removes it again).
#     Cancel / X    -> everything rolled back, the model is untouched.
#   Temporary preview schedules are always deleted.
#
# MODIFIES THE MODEL - only the panel schedule templates you edit.
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
#   - Lengths: Revit stores column widths / row heights in decimal feet; the
#     editor shows mm.
# =============================================================================

import datetime
import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import PanelScheduleTemplate, PanelScheduleView
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Windows.Forms")
clr.AddReference("System.Drawing")
import System
from System.Windows import (
    CornerRadius, FontStyles, FontWeights, GridLength, GridUnitType,
    HorizontalAlignment, TextDecorations, TextTrimming, TextWrapping,
    Thickness, VerticalAlignment,
)
from System.Windows.Controls import (
    Border, Button, CheckBox, ColumnDefinition, ComboBoxItem, Grid,
    ItemsControl, ListBoxItem, RowDefinition, StackPanel, TextBlock, TextBox,
    Orientation,
)
from System.Windows.Documents import Run
from System.Windows.Input import Key, Keyboard, ModifierKeys
from System.Windows.Media import BrushConverter, Color as WpfColor
from System.Windows.Media import SolidColorBrush


doc = revit.doc
uidoc = revit.uidoc

TITLE = "Panel Schedule Template Editor"
FEET_TO_MM = 304.8
PX_PER_MM = 2.8              # preview drawing scale at 100 % zoom
MAX_SUGGESTIONS = 10
SECTION_NAMES = ["Header", "Body", "Summary", "Footer"]

LABEL_LIBRARY = [
    "PANEL:", "LOCATION:", "SUPPLY FROM:", "MOUNTING:", "ENCLOSURE:",
    "VOLTS:", "PHASES:", "WIRES:", "MAINS TYPE:", "MAINS RATING:",
    "MCB RATING:", "A.I.C. RATING:", "NOTES:", "CKT", "CIRCUIT DESCRIPTION",
    "TRIP", "POLES", "LOAD (VA)", "A", "B", "C", "TOTAL LOAD:",
    "TOTAL AMPS:", "CONNECTED LOAD", "DEMAND FACTOR", "ESTIMATED DEMAND",
    "LOAD CLASSIFICATION", "SPARE", "SPACE", "FEED:", "NEUTRAL:", "GROUND:",
]

# label word -> phrases that appear in the matching parameter name
CONTEXT_SYNONYMS = {
    "panel": ["panel name"], "name": ["panel name", "load name"],
    "volts": ["voltage"], "voltage": ["voltage"], "volt": ["voltage"],
    "phases": ["number of phases", "phases"], "phase": ["phase"],
    "wires": ["number of wires", "wires"], "mains": ["mains"],
    "mcb": ["mcb rating", "main breaker"], "aic": ["short circuit rating"],
    "a.i.c.": ["short circuit rating"], "location": ["location"],
    "supply": ["supply from"], "fed": ["supply from"],
    "feed": ["feed", "supply from"], "mounting": ["mounting"],
    "enclosure": ["enclosure"], "ckt": ["circuit number"],
    "circuit": ["circuit number"], "description": ["load name"],
    "trip": ["rating", "trip"], "rating": ["rating"],
    "poles": ["number of poles", "poles"], "load": ["apparent load", "load"],
    "va": ["apparent load"], "total": ["total connected", "total"],
    "amps": ["current"], "current": ["current"], "demand": ["demand"],
    "notes": ["notes", "comments"], "neutral": ["neutral"],
    "ground": ["ground"], "classification": ["load classification"],
}

PALETTE = [
    "#FFFFFF", "#F3F4F6", "#D1D5DB", "#9CA3AF", "#4B5563", "#000000",
    "#FEE2E2", "#FFEDD5", "#FEF9C3", "#DCFCE7", "#DBEAFE", "#EDE9FE",
    "#DC2626", "#EA580C", "#CA8A04", "#16A34A", "#2563EB", "#7C3AED",
]


# =============================================================================
# Helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


_BRUSH_CONVERTER = BrushConverter()
_BRUSHES = {}


def brush(hex_colour):
    if hex_colour not in _BRUSHES:
        _BRUSHES[hex_colour] = _BRUSH_CONVERTER.ConvertFromString(hex_colour)
    return _BRUSHES[hex_colour]


def colour_is_valid(colour):
    try:
        return colour is not None and colour.IsValid
    except Exception:
        return False


def revit_colour_brush(colour):
    return SolidColorBrush(WpfColor.FromRgb(colour.Red, colour.Green,
                                            colour.Blue))


def hex_to_revit(hex_colour):
    return DB.Color(int(hex_colour[1:3], 16), int(hex_colour[3:5], 16),
                    int(hex_colour[5:7], 16))


def safe(getter, default=None):
    try:
        return getter()
    except Exception:
        return default


def now_text():
    return datetime.datetime.now().strftime("%H:%M:%S")


def column_letter(index):
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def pretty_name(text):
    return re.sub(r"(?<!^)(?=[A-Z][a-z])", " ", text)


def section_type(name):
    return getattr(DB.SectionType, name)


def template_kind(template):
    kind = safe(lambda: str(template.GetPanelScheduleType()), "")
    return {"Branch": "Branch panel", "Switchboard": "Switchboard",
            "Data": "Data panel"}.get(kind, kind or "Panel schedule")


def panel_display_name(panel):
    parameter = panel.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    name = parameter.AsString() if parameter is not None else None
    return name or panel.Name


# =============================================================================
# Fuzzy matching (auto-suggest)
# =============================================================================
_WORD_SPLIT = re.compile(r"[\s\-_/()\.,:]+")


def match_score(query, text):
    """(score, matched positions) or None. Lower score = better."""
    q = query.lower().strip()
    t = text.lower()
    if not q:
        return (9, [])
    if t == q:
        return (0, list(range(len(t))))
    if t.startswith(q):
        return (1, list(range(len(q))))
    position = 0
    for word in _WORD_SPLIT.split(t):
        index = t.find(word, position)
        if word and word.startswith(q):
            return (2, list(range(index, index + len(q))))
        if index >= 0:
            position = index + len(word)
    starts = [0] + [m.end() for m in _WORD_SPLIT.finditer(t)
                    if m.end() < len(t)]
    initials = "".join(t[i] for i in starts)
    if len(q) > 1 and initials.startswith(q.replace(" ", "")):
        return (3, starts[:len(q)])
    index = t.find(q)
    if index >= 0:
        return (4, list(range(index, index + len(q))))
    positions = []
    start = 0
    for char in q.replace(" ", ""):
        found = t.find(char, start)
        if found < 0:
            return None
        positions.append(found)
        start = found + 1
    spread = positions[-1] - positions[0] - len(positions) + 1
    return (5 + spread / 10.0, positions)


def highlighted_text_block(text, positions):
    block = TextBlock()
    marks = set(positions)
    chunk, bold = "", False
    for index, char in enumerate(text):
        is_mark = index in marks
        if is_mark != bold and chunk:
            block.Inlines.Add(_run(chunk, bold))
            chunk = ""
        bold = is_mark
        chunk += char
    if chunk:
        block.Inlines.Add(_run(chunk, bold))
    return block


def _run(text, bold):
    run = Run(text)
    if bold:
        run.FontWeight = FontWeights.Bold
        run.Foreground = brush("#1D4ED8")
    return run


# =============================================================================
# Parameters available for schedule cells
# =============================================================================
def parameter_name(parameter_id):
    value = element_id_value(parameter_id)
    if value < 0:
        try:
            bip = System.Enum.ToObject(DB.BuiltInParameter, int(value))
            return DB.LabelUtils.GetLabelFor(bip)
        except Exception:
            return "Parameter {}".format(value)
    element = doc.GetElement(parameter_id)
    return element.Name if element is not None else "Parameter {}".format(
        value)


def collect_parameters(bic):
    """[(name, parameter id)] usable in cells of the given category."""
    category_id = DB.ElementId(bic)
    ids = []
    try:
        ids = list(DB.TableView.GetAvailableParameters(doc, category_id))
    except Exception:
        ids = []
    found = {}
    for parameter_id in ids:
        name = safe(lambda: parameter_name(parameter_id))
        if name and name not in found:
            found[name] = parameter_id
    if not found:
        # Fallback: the parameters of one element of that category.
        element = (DB.FilteredElementCollector(doc).OfCategory(bic)
                   .WhereElementIsNotElementType().FirstElement())
        if element is not None:
            for parameter in element.Parameters:
                name = safe(lambda: parameter.Definition.Name)
                if name and name not in found:
                    found[name] = parameter.Id
    return sorted(found.items(), key=lambda item: item[0].lower())


# =============================================================================
# Transactions: one group for the session, one transaction per edit
# =============================================================================
class WarningSwallower(DB.IFailuresPreprocessor):
    def PreprocessFailures(self, accessor):
        for failure in accessor.GetFailureMessages():
            if failure.GetSeverity() == DB.FailureSeverity.Warning:
                accessor.DeleteWarning(failure)
        return DB.FailureProcessingResult.Continue


class EditSession(object):
    def __init__(self, document):
        self.doc = document
        self.group = DB.TransactionGroup(document, TITLE)
        self.group.Start()
        self.history = []
        self.temp_views = []            # preview schedules to delete
        self.closed = False

    def run(self, name, action):
        transaction = DB.Transaction(self.doc, name)
        options = transaction.GetFailureHandlingOptions()
        options.SetFailuresPreprocessor(WarningSwallower())
        transaction.SetFailureHandlingOptions(options)
        transaction.Start()
        try:
            result = action()
            status = transaction.Commit()
        except Exception:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
            raise
        if status != DB.TransactionStatus.Committed:
            raise Exception("Revit did not accept the change.")
        return result

    def probe(self, action):
        """Run something and always roll it back. Returns its result."""
        transaction = DB.Transaction(self.doc, "Probe")
        transaction.Start()
        try:
            return action()
        finally:
            transaction.RollBack()

    def edit(self, label, template, action, undo):
        self.run(label, action)
        entry = {"label": label, "undo": undo, "time": now_text(),
                 "template_key": element_id_value(template.Id),
                 "template_name": template.Name}
        self.history.append(entry)
        return entry

    def undo_last(self):
        entry = self.history.pop()
        try:
            self.run("Undo " + entry["label"], entry["undo"])
        except Exception:
            self.history.append(entry)
            raise
        return entry

    def finish(self, keep):
        if self.closed:
            return
        self.closed = True
        if not keep:
            self.group.RollBack()
            return
        if self.temp_views:
            def delete():
                for view_id in self.temp_views:
                    try:
                        self.doc.Delete(view_id)
                    except Exception:
                        pass
            try:
                self.run("Delete preview schedules", delete)
            except Exception:
                pass
        self.group.Assimilate()


# =============================================================================
# Window
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Schedule Template Editor" Width="1500" Height="900"
        MinWidth="1100" MinHeight="650"
        WindowStartupLocation="CenterScreen" Background="#EEF1F6"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1F2937"
        UseLayoutRounding="True"
        PreviewKeyDown="on_window_key" PreviewTextInput="on_text_input"
        Closing="on_closing">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="14,12"/>
      <Setter Property="Margin" Value="0,0,0,10"/>
    </Style>
    <Style x:Key="Heading" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#0F172A"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#475569"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
    </Style>
    <Style x:Key="Caption" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Padding" Value="6,4"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="28"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="Button">
      <Setter Property="Background" Value="#F1F5F9"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Foreground" Value="#1F2937"/>
      <Setter Property="Padding" Value="10,5"/>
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
              <Trigger Property="IsPressed" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.6"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.35"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Primary" TargetType="Button"
           BasedOn="{StaticResource {x:Type Button}}">
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="BorderBrush" Value="#2563EB"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
    <Style x:Key="Ghost" TargetType="Button"
           BasedOn="{StaticResource {x:Type Button}}">
      <Setter Property="Background" Value="Transparent"/>
      <Setter Property="BorderBrush" Value="Transparent"/>
      <Setter Property="Foreground" Value="#2563EB"/>
      <Setter Property="Padding" Value="6,3"/>
    </Style>
    <Style x:Key="Tool" TargetType="ToggleButton">
      <Setter Property="Width" Value="32"/>
      <Setter Property="Height" Value="28"/>
      <Setter Property="Margin" Value="0,0,4,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ToggleButton">
            <Border x:Name="bd" Background="#F1F5F9" BorderBrush="#CBD5E1"
                    BorderThickness="1" CornerRadius="6">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsChecked" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#DBEAFE"/>
                <Setter TargetName="bd" Property="BorderBrush" Value="#3B82F6"/>
              </Trigger>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.8"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.35"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>

  <Grid Margin="14">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <!-- ============ header ============ -->
    <Grid Margin="2,0,2,12">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <StackPanel>
        <TextBlock Text="Panel Schedule Template Editor" FontSize="20"
                   FontWeight="SemiBold" Foreground="#0F172A"/>
        <TextBlock Style="{StaticResource Caption}" Margin="0,2,0,0"
                   Text="Edit on the left or click straight into the schedule on the right. Nothing is kept until you press Apply."/>
      </StackPanel>
      <Border Grid.Column="1" Background="#DBEAFE" CornerRadius="16"
              Padding="12,6" VerticalAlignment="Center">
        <CheckBox x:Name="cb_autosuggest" IsChecked="True"
                  VerticalContentAlignment="Center"
                  Click="on_autosuggest_click"
                  ToolTip="Suggest parameters and labels while typing in a cell">
          <TextBlock Text="Auto-suggest" FontWeight="SemiBold"
                     Foreground="#1D4ED8"/>
        </CheckBox>
      </Border>
    </Grid>

    <!-- ============ editor | schedule ============ -->
    <Grid Grid.Row="1">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="430" MinWidth="380"/>
        <ColumnDefinition Width="10"/>
        <ColumnDefinition Width="*" MinWidth="500"/>
      </Grid.ColumnDefinitions>

      <!-- ===== EDITOR ===== -->
      <ScrollViewer VerticalScrollBarVisibility="Auto" Padding="0,0,4,0">
        <StackPanel>

          <!-- template -->
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <DockPanel Margin="0,0,0,10">
                <Border DockPanel.Dock="Right" Background="#F1F5F9"
                        CornerRadius="10" Padding="8,2">
                  <TextBlock x:Name="lbl_kind" FontSize="11"
                             Foreground="#475569"/>
                </Border>
                <TextBlock Text="Template" Style="{StaticResource Heading}"/>
              </DockPanel>
              <ComboBox x:Name="cb_template"
                        SelectionChanged="on_template_changed"/>
              <Grid Margin="0,8,0,0">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="Auto"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <TextBlock Text="Name" Style="{StaticResource Label}"/>
                <TextBox x:Name="tb_name" Grid.Column="1"
                         KeyDown="on_name_key" LostFocus="on_name_lost_focus"
                         ToolTip="Press Enter to rename"/>
              </Grid>
              <TextBlock x:Name="lbl_usage" Style="{StaticResource Caption}"
                         Margin="0,6,0,0"/>
            </StackPanel>
          </Border>

          <!-- cell -->
          <Border Style="{StaticResource Card}" BorderBrush="#BFDBFE">
            <StackPanel>
              <DockPanel Margin="0,0,0,8">
                <Border DockPanel.Dock="Right" Background="#DBEAFE"
                        CornerRadius="10" Padding="8,2">
                  <TextBlock x:Name="lbl_cell_loc" FontSize="11"
                             FontWeight="SemiBold" Foreground="#1D4ED8"/>
                </Border>
                <TextBlock Text="Selected cell"
                           Style="{StaticResource Heading}"/>
              </DockPanel>
              <TextBlock x:Name="lbl_cell_kind" Style="{StaticResource Caption}"
                         Margin="0,0,0,6"/>
              <Grid>
                <TextBox x:Name="tb_cell" FontSize="13" Padding="8,6"
                         TextChanged="on_cell_text_changed"
                         PreviewKeyDown="on_cell_text_key"
                         GotKeyboardFocus="on_cell_text_focus"/>
                <TextBlock x:Name="ph_cell" IsHitTestVisible="False"
                           Foreground="#94A3B8" Margin="11,0,0,0"
                           VerticalAlignment="Center"
                           Text="Type a label or a parameter name..."/>
              </Grid>
              <TextBlock Style="{StaticResource Caption}" Margin="0,4,0,8"
                         Text="Enter applies. Suggestions: P = parameter (live value), T = text label."/>
              <WrapPanel>
                <ToggleButton x:Name="tg_bold" Style="{StaticResource Tool}"
                              Click="on_bold" ToolTip="Bold (Ctrl+B)">
                  <TextBlock Text="B" FontWeight="Bold"/>
                </ToggleButton>
                <ToggleButton x:Name="tg_italic" Style="{StaticResource Tool}"
                              Click="on_italic" ToolTip="Italic (Ctrl+I)">
                  <TextBlock Text="I" FontStyle="Italic" FontFamily="Georgia"/>
                </ToggleButton>
                <ToggleButton x:Name="tg_underline"
                              Style="{StaticResource Tool}"
                              Click="on_underline" ToolTip="Underline (Ctrl+U)"
                              Margin="0,0,12,0">
                  <TextBlock Text="U" TextDecorations="Underline"/>
                </ToggleButton>
                <ToggleButton x:Name="tg_left" Style="{StaticResource Tool}"
                              Click="on_align_left" ToolTip="Align left">
                  <TextBlock Text="&#x2261;" FontSize="14"
                             HorizontalAlignment="Left"/>
                </ToggleButton>
                <ToggleButton x:Name="tg_center" Style="{StaticResource Tool}"
                              Click="on_align_center" ToolTip="Align centre">
                  <TextBlock Text="&#x2630;" FontSize="11"/>
                </ToggleButton>
                <ToggleButton x:Name="tg_right" Style="{StaticResource Tool}"
                              Click="on_align_right" ToolTip="Align right"
                              Margin="0,0,12,0">
                  <TextBlock Text="&#x2261;" FontSize="14"
                             HorizontalAlignment="Right"/>
                </ToggleButton>
                <Button x:Name="btn_fill" Click="on_fill_colour" Padding="6,3"
                        Margin="0,0,4,0" ToolTip="Background colour">
                  <StackPanel Orientation="Horizontal">
                    <TextBlock Text="Fill" Margin="0,0,5,0"/>
                    <Border x:Name="sw_fill" Width="14" Height="14"
                            CornerRadius="3" BorderBrush="#94A3B8"
                            BorderThickness="1" Background="White"/>
                  </StackPanel>
                </Button>
                <Button x:Name="btn_text_colour" Click="on_text_colour"
                        Padding="6,3" ToolTip="Text colour">
                  <StackPanel Orientation="Horizontal">
                    <TextBlock Text="Text" Margin="0,0,5,0"/>
                    <Border x:Name="sw_text" Width="14" Height="14"
                            CornerRadius="3" BorderBrush="#94A3B8"
                            BorderThickness="1" Background="Black"/>
                  </StackPanel>
                </Button>
              </WrapPanel>
              <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                <Button Content="Clear cell" Click="on_clear_cell"
                        Margin="0,0,6,0"/>
                <Button Content="Suggest for this cell"
                        Click="on_suggest_for_cell"
                        Style="{StaticResource Ghost}"/>
              </StackPanel>
            </StackPanel>
          </Border>

          <!-- rows & columns -->
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="Rows &amp; columns" Margin="0,0,0,10"
                         Style="{StaticResource Heading}"/>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="64"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <Grid.RowDefinitions>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="6"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="6"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="6"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="6"/>
                  <RowDefinition Height="Auto"/>
                </Grid.RowDefinitions>
                <TextBlock Text="Row" Style="{StaticResource Label}"/>
                <WrapPanel Grid.Column="1">
                  <Button Content="+ Above" Click="on_row_above"
                          Margin="0,0,4,0"/>
                  <Button Content="+ Below" Click="on_row_below"
                          Margin="0,0,4,0"/>
                  <Button Content="Delete" Click="on_row_delete"/>
                </WrapPanel>
                <TextBlock Grid.Row="2" Text="Column"
                           Style="{StaticResource Label}"/>
                <WrapPanel Grid.Row="2" Grid.Column="1">
                  <Button Content="+ Left" Click="on_col_left"
                          Margin="0,0,4,0"/>
                  <Button Content="+ Right" Click="on_col_right"
                          Margin="0,0,4,0"/>
                  <Button Content="Delete" Click="on_col_delete"/>
                </WrapPanel>
                <TextBlock Grid.Row="4" Text="Width"
                           Style="{StaticResource Label}"/>
                <StackPanel Grid.Row="4" Grid.Column="1"
                            Orientation="Horizontal">
                  <Button Content="&#x2212;" Click="on_width_minus"
                          Width="30"/>
                  <TextBox x:Name="tb_width" Width="70" Margin="4,0"
                           KeyDown="on_width_key" TextAlignment="Center"/>
                  <Button Content="+" Click="on_width_plus" Width="30"/>
                  <TextBlock Text="mm   column" Style="{StaticResource Caption}"
                             Margin="6,0,0,0"/>
                </StackPanel>
                <TextBlock Grid.Row="6" Text="Height"
                           Style="{StaticResource Label}"/>
                <StackPanel Grid.Row="6" Grid.Column="1"
                            Orientation="Horizontal">
                  <Button Content="&#x2212;" Click="on_height_minus"
                          Width="30"/>
                  <TextBox x:Name="tb_height" Width="70" Margin="4,0"
                           KeyDown="on_height_key" TextAlignment="Center"/>
                  <Button Content="+" Click="on_height_plus" Width="30"/>
                  <TextBlock Text="mm   row" Style="{StaticResource Caption}"
                             Margin="6,0,0,0"/>
                </StackPanel>
                <TextBlock Grid.Row="8" Text="Merge"
                           Style="{StaticResource Label}"/>
                <WrapPanel Grid.Row="8" Grid.Column="1">
                  <Button Content="Merge &#x2192;" Click="on_merge_right"
                          Margin="0,0,4,0"/>
                  <Button Content="Merge &#x2193;" Click="on_merge_down"
                          Margin="0,0,4,0"/>
                  <Button Content="Unmerge" Click="on_unmerge"/>
                </WrapPanel>
              </Grid>
            </StackPanel>
          </Border>

          <!-- template options -->
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="Template options" Margin="0,0,0,8"
                         Style="{StaticResource Heading}"/>
              <StackPanel x:Name="sp_options"/>
            </StackPanel>
          </Border>

          <!-- change log -->
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <DockPanel Margin="0,0,0,6">
                <TextBlock x:Name="lbl_changes" DockPanel.Dock="Right"
                           Style="{StaticResource Caption}"/>
                <TextBlock Text="Change log" Style="{StaticResource Heading}"/>
              </DockPanel>
              <ListBox x:Name="lb_log" Height="120" BorderThickness="1"
                       BorderBrush="#E2E8F0" FontSize="11"/>
            </StackPanel>
          </Border>
        </StackPanel>
      </ScrollViewer>

      <GridSplitter Grid.Column="1" Width="10" HorizontalAlignment="Stretch"
                    Background="Transparent"/>

      <!-- ===== PANEL SCHEDULE ===== -->
      <Border Grid.Column="2" Style="{StaticResource Card}" Margin="0">
        <Grid>
          <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
          </Grid.RowDefinitions>
          <Grid Margin="0,0,0,10">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="Auto"/>
            </Grid.ColumnDefinitions>
            <TextBlock Text="Panel schedule" Style="{StaticResource Heading}"
                       Margin="0,0,14,0"/>
            <ComboBox x:Name="cb_source" Grid.Column="1" MaxWidth="420"
                      HorizontalAlignment="Left" MinWidth="260"
                      SelectionChanged="on_source_changed"
                      ToolTip="Show the template layout, or the schedule of a real panel"/>
            <StackPanel Grid.Column="2" Orientation="Horizontal">
              <TextBlock Text="Zoom" Style="{StaticResource Caption}"
                         Margin="10,0,6,0"/>
              <Slider x:Name="sl_zoom" Width="120" Minimum="0.5"
                      Maximum="2.5" Value="1" VerticalAlignment="Center"
                      ValueChanged="on_zoom_changed"/>
              <TextBlock x:Name="lbl_zoom" Text="100 %" Width="44"
                         Style="{StaticResource Caption}" Margin="6,0,0,0"/>
              <Button Content="Refresh" Style="{StaticResource Ghost}"
                      Click="on_refresh"/>
            </StackPanel>
          </Grid>
          <ScrollViewer x:Name="sv_preview" Grid.Row="1"
                        HorizontalScrollBarVisibility="Auto"
                        VerticalScrollBarVisibility="Auto"
                        Background="#E5E7EB" Focusable="True"
                        PreviewMouseWheel="on_preview_wheel">
            <Border Background="White" Margin="24" Padding="22"
                    HorizontalAlignment="Center" VerticalAlignment="Top">
              <Border.Effect>
                <DropShadowEffect BlurRadius="16" ShadowDepth="2"
                                  Opacity="0.2"/>
              </Border.Effect>
              <StackPanel x:Name="sp_preview">
                <StackPanel.LayoutTransform>
                  <ScaleTransform x:Name="zoom" ScaleX="1" ScaleY="1"/>
                </StackPanel.LayoutTransform>
              </StackPanel>
            </Border>
          </ScrollViewer>
        </Grid>
      </Border>
    </Grid>

    <!-- ============ footer ============ -->
    <Grid Grid.Row="2" Margin="2,12,0,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBlock x:Name="tb_status" VerticalAlignment="Center"
                 TextTrimming="CharacterEllipsis" Foreground="#475569"/>
      <StackPanel Grid.Column="1" Orientation="Horizontal">
        <Button x:Name="btn_undo" Content="Undo  (Ctrl+Z)" Click="on_undo"
                Margin="0,0,8,0"/>
        <Button Content="Cancel" Click="on_cancel" Margin="0,0,8,0"
                MinWidth="90"/>
        <Button Content="Apply &amp; Close" Click="on_apply"
                Style="{StaticResource Primary}" MinWidth="130"/>
      </StackPanel>
    </Grid>

    <!-- ============ popups ============ -->
    <Popup x:Name="ac_popup" StaysOpen="False" AllowsTransparency="True"
           Placement="Bottom">
      <Border Background="White" BorderBrush="#CBD5E1" BorderThickness="1"
              CornerRadius="8" Padding="4" Margin="0,4,10,10" MinWidth="340">
        <Border.Effect>
          <DropShadowEffect BlurRadius="14" ShadowDepth="2" Opacity="0.25"/>
        </Border.Effect>
        <StackPanel>
          <TextBlock x:Name="ac_header" Style="{StaticResource Caption}"
                     Margin="8,4,8,4"/>
          <ListBox x:Name="ac_list" BorderThickness="0" MaxHeight="300"
                   Focusable="False"
                   PreviewMouseLeftButtonDown="on_ac_mouse"/>
          <TextBlock Style="{StaticResource Caption}" Margin="8,4,8,2"
                     FontSize="10"
                     Text="Up/Down to move - Enter or Tab to use - Esc to close"/>
        </StackPanel>
      </Border>
    </Popup>

    <Popup x:Name="palette_popup" StaysOpen="False" AllowsTransparency="True"
           Placement="Bottom">
      <Border Background="White" BorderBrush="#CBD5E1" BorderThickness="1"
              CornerRadius="8" Padding="8" Margin="0,4,10,10">
        <Border.Effect>
          <DropShadowEffect BlurRadius="14" ShadowDepth="2" Opacity="0.25"/>
        </Border.Effect>
        <StackPanel>
          <TextBlock x:Name="palette_title" Style="{StaticResource Caption}"
                     Margin="2,0,0,6"/>
          <WrapPanel x:Name="palette_panel" Width="174"/>
          <Button Content="Custom..." Click="on_palette_custom"
                  Padding="8,3" Margin="0,8,0,0"
                  HorizontalAlignment="Left"/>
        </StackPanel>
      </Border>
    </Popup>
  </Grid>
</Window>
"""


class PanelScheduleEditor(forms.WPFWindow):
    def __init__(self, templates, settings):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True,
                                 handle_esc=False)
        self.templates = templates
        self.session = EditSession(doc)
        self.template = None
        self.applied = False
        self.loading = False
        self.sel = None                 # (section name, row, column)
        self.layout = []                # sections as drawn
        self.cells = {}                 # (section, row, col) -> cell info
        self.inline_box = None
        self.inline_done = False
        self.ac_target = None
        self.suppress_ac = False
        self.palette_mode = None
        self.sources = []
        self.source_choice = {}         # template key -> source index
        self.temp_views = {}            # (template key, panel key) -> view
        self.temp_dirty = set()
        self.render_count = 0

        self.cb_autosuggest.IsChecked = settings.get("autosuggest", True)
        self.parameters = {
            "equipment": collect_parameters(
                DB.BuiltInCategory.OST_ElectricalEquipment),
            "circuit": collect_parameters(
                DB.BuiltInCategory.OST_ElectricalCircuit),
        }
        self.parameter_names = {}
        for items in self.parameters.values():
            for name, parameter_id in items:
                self.parameter_names[element_id_value(parameter_id)] = name
        self.collect_panels()
        self.undo_supported = True
        self.build_palette()

        for template in templates:
            self.cb_template.Items.Add(u"{}   \u00B7  {}".format(
                template.Name, template_kind(template)))
        start = 0
        for index, template in enumerate(templates):
            if template.Name == settings.get("last_template"):
                start = index
        self.cb_template.SelectedIndex = start     # -> load_template
        self.update_footer()
        self.set_status("Click a cell in the schedule to edit it. "
                        "Double-click or start typing to edit in place.")

    # ------------------------------------------------------------- data
    def collect_panels(self):
        self.panel_views = {}           # panel key -> PanelScheduleView
        self.usage = {}                 # template key -> count
        for view in DB.FilteredElementCollector(doc).OfClass(
                PanelScheduleView):
            try:
                if view.IsTemplate:
                    continue
                panel_id = view.GetPanel()
                template_key = element_id_value(view.GetTemplate())
                self.panel_views[element_id_value(panel_id)] = view
                self.usage[template_key] = self.usage.get(template_key, 0) + 1
            except Exception:
                continue
        self.panels = []
        for panel in (DB.FilteredElementCollector(doc)
                      .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
                      .WhereElementIsNotElementType()):
            if isinstance(panel, DB.FamilyInstance):
                self.panels.append(panel)
        self.panels.sort(key=lambda p: panel_display_name(p).lower())

    def check_undo_support(self):
        """Edits are undone by putting back a copy of the table data.
        Check once that GetTableData() really returns a copy."""
        template = self.template

        def test():
            before = template.GetTableData()
            section = before.GetSectionData(DB.SectionType.Header)
            row, col = section.FirstRowNumber, section.FirstColumnNumber
            original = section.GetCellText(row, col)
            work = template.GetTableData()
            work_section = work.GetSectionData(DB.SectionType.Header)
            work_section.SetCellText(row, col, "__probe__")
            template.SetTableData(work)
            return before.GetSectionData(DB.SectionType.Header).GetCellText(
                row, col) == original
        self.undo_supported = bool(safe(lambda: self.session.probe(test),
                                        True))

    # ----------------------------------------------------------- palette
    def build_palette(self):
        for hex_colour in PALETTE:
            swatch = Button()
            swatch.Width = 24
            swatch.Height = 24
            swatch.Margin = Thickness(2)
            swatch.Padding = Thickness(0)
            swatch.Background = brush(hex_colour)
            swatch.BorderBrush = brush("#CBD5E1")
            swatch.Tag = hex_colour
            swatch.ToolTip = hex_colour
            swatch.Click += self.on_palette_pick
            self.palette_panel.Children.Add(swatch)

    def on_fill_colour(self, sender, args):
        self.open_palette("fill", self.btn_fill, "Background colour")

    def on_text_colour(self, sender, args):
        self.open_palette("text", self.btn_text_colour, "Text colour")

    def open_palette(self, mode, target, title):
        if not self.require_cell():
            return
        self.palette_mode = mode
        self.palette_title.Text = title
        self.palette_popup.PlacementTarget = target
        self.palette_popup.IsOpen = True

    def on_palette_pick(self, sender, args):
        self.palette_popup.IsOpen = False
        self.apply_colour(hex_to_revit(sender.Tag), sender.Tag)

    def on_palette_custom(self, sender, args):
        self.palette_popup.IsOpen = False
        from System.Windows.Forms import ColorDialog, DialogResult
        dialog = ColorDialog()
        dialog.FullOpen = True
        if dialog.ShowDialog() == DialogResult.OK:
            c = dialog.Color
            self.apply_colour(DB.Color(c.R, c.G, c.B),
                              "#{:02X}{:02X}{:02X}".format(c.R, c.G, c.B))

    def apply_colour(self, colour, label):
        if self.palette_mode == "fill":
            self.edit_style("Fill " + label, background=colour)
        else:
            self.edit_style("Text colour " + label, text_colour=colour)

    # ------------------------------------------------------- status/log
    def set_status(self, text, kind="info"):
        colours = {"info": "#475569", "ok": "#15803D", "warn": "#B45309",
                   "err": "#B91C1C"}
        self.tb_status.Text = text
        self.tb_status.Foreground = brush(colours.get(kind, "#475569"))

    def add_log(self, entry):
        block = TextBlock()
        block.TextWrapping = TextWrapping.Wrap
        time_run = Run(entry["time"] + "  ")
        time_run.Foreground = brush("#94A3B8")
        block.Inlines.Add(time_run)
        block.Inlines.Add(Run(entry["label"]))
        self.lb_log.Items.Insert(0, block)

    def update_footer(self):
        count = len(self.session.history)
        self.btn_undo.IsEnabled = count > 0 and self.undo_supported
        self.lbl_changes.Text = ("no changes yet" if not count else
                                 "{} change{}".format(
                                     count, "" if count == 1 else "s"))

    # ------------------------------------------------------- templates
    def on_template_changed(self, sender, args):
        if self.loading:
            return
        index = self.cb_template.SelectedIndex
        if 0 <= index < len(self.templates):
            self.load_template(self.templates[index])

    def load_template(self, template):
        self.commit_name()
        self.template = template
        if len(self.session.history) == 0:
            self.check_undo_support()
        self.lbl_kind.Text = template_kind(template)
        self.loading = True
        self.tb_name.Text = template.Name
        self.loading = False
        uses = self.usage.get(element_id_value(template.Id), 0)
        self.lbl_usage.Text = ("Used by {} panel schedule{}.".format(
            uses, "" if uses == 1 else "s") if uses else
            "Not used by any panel schedule yet.")
        if not self.undo_supported:
            self.lbl_usage.Text += ("  Step-by-step undo is not available "
                                    "in this Revit version - Cancel still "
                                    "discards everything.")
        self.sel = None
        self.fill_sources()
        self.build_options()

    def commit_name(self):
        if self.template is None or self.loading:
            return
        name = (self.tb_name.Text or "").strip()
        template = self.template
        old = template.Name
        if not name or name == old:
            self.tb_name.Text = old
            return

        def action():
            template.Name = name

        def undo():
            template.Name = old
        if self.do_edit(u"Rename to \u201C{}\u201D".format(name), action,
                        undo):
            index = self.templates.index(template)
            self.loading = True
            self.cb_template.Items[index] = u"{}   \u00B7  {}".format(
                name, template_kind(template))
            self.cb_template.SelectedIndex = index
            self.loading = False
        else:
            self.tb_name.Text = old

    def on_name_key(self, sender, args):
        if args.Key == Key.Enter:
            self.commit_name()
            args.Handled = True

    def on_name_lost_focus(self, sender, args):
        self.commit_name()

    # ------------------------------------------------- template options
    def build_options(self):
        self.sp_options.Children.Clear()
        data = safe(lambda: self.template.GetTableData())
        if data is None:
            return
        rows = 0
        for prop in sorted(data.GetType().GetProperties(),
                           key=lambda p: p.Name):
            type_name = prop.PropertyType.FullName
            if (not prop.CanRead or not prop.CanWrite
                    or prop.GetIndexParameters().Length
                    or type_name not in ("System.Boolean", "System.Int32")):
                continue
            value = safe(lambda: prop.GetValue(data, None))
            if value is None:
                continue
            rows += 1
            if type_name == "System.Boolean":
                box = CheckBox()
                box.Content = pretty_name(prop.Name)
                box.IsChecked = bool(value)
                box.Margin = Thickness(0, 3, 0, 3)
                box.Tag = prop.Name
                box.Click += self.on_option_bool
                self.sp_options.Children.Add(box)
            else:
                line = Grid()
                for width in (GridLength(1, GridUnitType.Star),
                              GridLength(80)):
                    column = ColumnDefinition()
                    column.Width = width
                    line.ColumnDefinitions.Add(column)
                label = TextBlock()
                label.Text = pretty_name(prop.Name)
                label.VerticalAlignment = VerticalAlignment.Center
                line.Children.Add(label)
                box = TextBox()
                box.Text = str(value)
                box.Tag = prop.Name
                box.TextAlignment = System.Windows.TextAlignment.Center
                box.ToolTip = "Press Enter to apply"
                box.KeyDown += self.on_option_int
                Grid.SetColumn(box, 1)
                line.Children.Add(box)
                line.Margin = Thickness(0, 3, 0, 3)
                self.sp_options.Children.Add(line)
        if not rows:
            note = TextBlock()
            note.Text = "No editable options exposed by this Revit version."
            note.Foreground = brush("#64748B")
            self.sp_options.Children.Add(note)

    def set_option(self, name, value):
        def mutate(data):
            prop = data.GetType().GetProperty(name)
            prop.SetValue(data, value, None)
        self.edit_table(u"{} = {}".format(pretty_name(name), value), mutate)
        self.build_options()

    def on_option_bool(self, sender, args):
        self.set_option(sender.Tag, sender.IsChecked == True)

    def on_option_int(self, sender, args):
        if args.Key != Key.Enter:
            return
        args.Handled = True
        try:
            value = int(sender.Text.strip())
        except ValueError:
            self.set_status("Type a whole number.", "warn")
            return
        self.set_option(sender.Tag, value)

    # ------------------------------------------------------ edit core
    def do_edit(self, label, action, undo):
        try:
            entry = self.session.edit(label, self.template, action, undo)
        except Exception as error:
            self.set_status(u"Could not {}: {}".format(
                label[0].lower() + label[1:], error), "err")
            return False
        self.add_log(entry)
        self.update_footer()
        self.temp_dirty = set(self.temp_views.keys())
        self.set_status(u"\u2714 " + label, "ok")
        return True

    def edit_table(self, label, mutate, keep_selection=None):
        """mutate(data) changes a fresh copy of the template's table data,
        which is then written back. Undo writes the old copy back."""
        template = self.template
        snapshot = template.GetTableData()

        def action():
            data = template.GetTableData()
            mutate(data)
            template.SetTableData(data)

        def undo():
            template.SetTableData(snapshot)
        ok = self.do_edit(label, action, undo)
        if ok and keep_selection is not None:
            self.sel = keep_selection
        self.render()
        if not isinstance(Keyboard.FocusedElement, TextBox):
            self.sv_preview.Focus()     # arrows keep moving the selection
        return ok

    def require_cell(self, editable=True):
        if self.sel is None:
            self.set_status("Select a cell in the schedule first.", "warn")
            self.refresh_inspector()
            return False
        if editable and not self.sel_editable():
            self.set_status("This part of a real panel's schedule cannot be "
                            "mapped to the template - switch the source to "
                            "'Template layout' to edit it.", "warn")
            return False
        return True

    def sel_editable(self):
        info = self.cells.get(self.sel)
        return info is not None and info["editable"]

    def section_of(self, data, name):
        return data.GetSectionData(section_type(name))

    # cell content -----------------------------------------------------
    def apply_text(self, text):
        if not self.require_cell():
            return
        name, row, col = self.sel
        info = self.cells[self.sel]
        if not info["param"] and text == info["raw"]:
            return

        def mutate(data):
            section = self.section_of(data, name)
            try:
                section.SetCellType(row, col, DB.CellType.Text)
            except Exception:
                pass
            section.SetCellText(row, col, text)
        label = (u"Text \u201C{}\u201D in {} {}{}".format(
            text, name, column_letter(col - info["col0"]), row - info["row0"]
            + 1) if text else u"Clear {} {}{}".format(
            name, column_letter(col - info["col0"]), row - info["row0"] + 1))
        self.edit_table(label, mutate, keep_selection=self.sel)

    def apply_parameter(self, parameter_id, parameter_label):
        if not self.require_cell():
            return
        name, row, col = self.sel
        category = (DB.BuiltInCategory.OST_ElectricalCircuit if name == "Body"
                    else DB.BuiltInCategory.OST_ElectricalEquipment)
        category_id = DB.ElementId(category)

        def mutate(data):
            section = self.section_of(data, name)
            section.SetCellParamIdAndCategoryId(row, col, parameter_id,
                                                category_id)
        info = self.cells[self.sel]
        self.edit_table(u"Parameter \u201C{}\u201D in {} {}{}".format(
            parameter_label, name, column_letter(col - info["col0"]),
            row - info["row0"] + 1), mutate, keep_selection=self.sel)

    def on_clear_cell(self, sender, args):
        self.apply_text("")

    # cell style -------------------------------------------------------
    def edit_style(self, label, bold=None, italic=None, underline=None,
                   align=None, background=None, text_colour=None):
        if not self.require_cell():
            return
        name, row, col = self.sel

        def mutate(data):
            section = self.section_of(data, name)
            style = section.GetTableCellStyle(row, col)
            options = style.GetCellStyleOverrideOptions()
            if bold is not None:
                options.Bold = True
                style.IsFontBold = bold
            if italic is not None:
                options.Italics = True
                style.IsFontItalic = italic
            if underline is not None:
                options.Underline = True
                style.IsFontUnderline = underline
            if align is not None:
                options.HorizontalAlignment = True
                style.FontHorizontalAlignment = getattr(
                    DB.HorizontalAlignmentStyle, align)
            if background is not None:
                options.BackgroundColor = True
                style.BackgroundColor = background
            if text_colour is not None:
                options.FontColor = True
                style.TextColor = text_colour
            style.SetCellStyleOverrideOptions(options)
            section.SetCellStyle(row, col, style)
        self.edit_table(label, mutate, keep_selection=self.sel)

    def on_bold(self, sender, args):
        self.toggle_style("bold")

    def on_italic(self, sender, args):
        self.toggle_style("italic")

    def on_underline(self, sender, args):
        self.toggle_style("underline")

    def toggle_style(self, what):
        if not self.require_cell():
            self.refresh_inspector()
            return
        style = self.cells[self.sel]["style"]
        current = {
            "bold": safe(lambda: style.IsFontBold, False),
            "italic": safe(lambda: style.IsFontItalic, False),
            "underline": safe(lambda: style.IsFontUnderline, False),
        }[what]
        self.edit_style("{} {}".format(what.capitalize(),
                                       "off" if current else "on"),
                        **{what: not current})

    def on_align_left(self, sender, args):
        self.edit_style("Align left", align="Left")

    def on_align_center(self, sender, args):
        self.edit_style("Align centre", align="Center")

    def on_align_right(self, sender, args):
        self.edit_style("Align right", align="Right")

    # rows / columns ---------------------------------------------------
    def structure_edit(self, label, operation, new_sel=None):
        if not self.require_cell():
            return
        name, row, col = self.sel

        def mutate(data):
            operation(self.section_of(data, name), row, col)
        self.edit_table(label, mutate,
                        keep_selection=new_sel(name, row, col) if new_sel
                        else self.sel)

    def on_row_above(self, sender, args):
        self.structure_edit("Insert row in " + self.sel_name(),
                            lambda s, r, c: s.InsertRow(r))

    def on_row_below(self, sender, args):
        self.structure_edit("Insert row in " + self.sel_name(),
                            lambda s, r, c: s.InsertRow(r + 1),
                            lambda n, r, c: (n, r + 1, c))

    def on_row_delete(self, sender, args):
        self.structure_edit("Delete row in " + self.sel_name(),
                            lambda s, r, c: s.RemoveRow(r),
                            lambda n, r, c: (n, max(r - 1, 0), c))

    def on_col_left(self, sender, args):
        self.structure_edit("Insert column in " + self.sel_name(),
                            lambda s, r, c: s.InsertColumn(c))

    def on_col_right(self, sender, args):
        self.structure_edit("Insert column in " + self.sel_name(),
                            lambda s, r, c: s.InsertColumn(c + 1),
                            lambda n, r, c: (n, r, c + 1))

    def on_col_delete(self, sender, args):
        self.structure_edit("Delete column in " + self.sel_name(),
                            lambda s, r, c: s.RemoveColumn(c),
                            lambda n, r, c: (n, r, max(c - 1, 0)))

    def sel_name(self):
        return self.sel[0] if self.sel else ""

    def size_edit(self, what, text=None, delta=None):
        if not self.require_cell():
            return
        info = self.cells[self.sel]
        current = info["width_mm"] if what == "width" else info["height_mm"]
        if text is not None:
            try:
                value = float(text.replace(",", ".").strip())
            except ValueError:
                self.set_status("Type a size in mm, e.g. 25.", "warn")
                return
        else:
            value = current + delta
        value = max(2.0, round(value, 1))
        feet = value / FEET_TO_MM
        if what == "width":
            operation = lambda s, r, c: s.SetColumnWidth(c, feet)
        else:
            operation = lambda s, r, c: s.SetRowHeight(r, feet)
        self.structure_edit("{} {} mm".format(
            "Column width" if what == "width" else "Row height", value),
            operation)

    def on_width_minus(self, sender, args):
        self.size_edit("width", delta=-2.0)

    def on_width_plus(self, sender, args):
        self.size_edit("width", delta=2.0)

    def on_width_key(self, sender, args):
        if args.Key == Key.Enter:
            self.size_edit("width", text=self.tb_width.Text)
            args.Handled = True

    def on_height_minus(self, sender, args):
        self.size_edit("height", delta=-1.0)

    def on_height_plus(self, sender, args):
        self.size_edit("height", delta=1.0)

    def on_height_key(self, sender, args):
        if args.Key == Key.Enter:
            self.size_edit("height", text=self.tb_height.Text)
            args.Handled = True

    def merge(self, label, grow_right, grow_down):
        def operation(section, row, col):
            current = section.GetMergedCell(row, col)
            top, left = current.Top, current.Left
            bottom = current.Bottom + (1 if grow_down else 0)
            right = current.Right + (1 if grow_right else 0)
            if (bottom > section.LastRowNumber
                    or right > section.LastColumnNumber):
                raise Exception("there is no cell to merge with")
            section.SetMergedCell(top, left,
                                  DB.TableMergedCell(top, left, bottom,
                                                     right))
        self.structure_edit(label, operation)

    def on_merge_right(self, sender, args):
        self.merge("Merge right", True, False)

    def on_merge_down(self, sender, args):
        self.merge("Merge down", False, True)

    def on_unmerge(self, sender, args):
        def operation(section, row, col):
            current = section.GetMergedCell(row, col)
            section.SetMergedCell(current.Top, current.Left,
                                  DB.TableMergedCell(current.Top,
                                                     current.Left,
                                                     current.Top,
                                                     current.Left))
        self.structure_edit("Unmerge", operation)

    # ------------------------------------------------------------ sources
    def fill_sources(self):
        template = self.template
        key = element_id_value(template.Id)
        self.sources = [("template", None, "Template layout")]
        using, others = [], []
        for panel in self.panels:
            panel_key = element_id_value(panel.Id)
            view = self.panel_views.get(panel_key)
            if view is not None and element_id_value(
                    view.GetTemplate()) == key:
                using.append(("view", view, u"{}  \u00B7  uses this template"
                              .format(panel_display_name(panel))))
            elif view is None:
                others.append(("temp", panel, u"{}  \u00B7  temporary preview"
                               .format(panel_display_name(panel))))
        self.sources += using + others
        self.loading = True
        self.cb_source.Items.Clear()
        for kind, _, label in self.sources:
            item = ComboBoxItem()
            item.Content = label
            if kind == "template":
                item.FontWeight = FontWeights.SemiBold
            self.cb_source.Items.Add(item)
        self.cb_source.SelectedIndex = min(self.source_choice.get(key, 0),
                                           len(self.sources) - 1)
        self.loading = False
        self.render()

    def on_source_changed(self, sender, args):
        if self.loading or self.template is None:
            return
        self.source_choice[element_id_value(self.template.Id)] = \
            self.cb_source.SelectedIndex
        self.render()

    def current_view(self):
        """PanelScheduleView for the chosen source, or None (template)."""
        index = self.cb_source.SelectedIndex
        if not 0 <= index < len(self.sources):
            return None
        kind, obj, _ = self.sources[index]
        if kind == "view":
            return obj
        if kind == "temp":
            key = (element_id_value(self.template.Id),
                   element_id_value(obj.Id))
            view = self.temp_views.get(key)
            if view is None:
                template_id = self.template.Id

                def create():
                    return PanelScheduleView.CreateInstanceView(
                        doc, template_id, obj.Id)
                view = self.session.run("Preview schedule", create)
                self.session.temp_views.append(view.Id)
                self.temp_views[key] = view
            elif key in self.temp_dirty:
                template_id = self.template.Id
                self.session.run("Refresh preview schedule",
                                 lambda: view.GenerateInstanceFromTemplate(
                                     template_id))
            self.temp_dirty.discard(key)
            return view
        return None

    # ------------------------------------------------------------- RENDER
    def render(self):
        self.render_count += 1
        self.sp_preview.Children.Clear()
        self.cells = {}
        self.layout = []
        self.inline_box = None
        view = None
        try:
            view = self.current_view()
        except Exception as error:
            self.set_status("This panel cannot use the template: {}".format(
                error), "warn")
            self.loading = True
            self.cb_source.SelectedIndex = 0
            self.loading = False
            self.source_choice[element_id_value(self.template.Id)] = 0
        template_data = safe(lambda: self.template.GetTableData())
        data = safe(lambda: view.GetTableData()) if view else template_data
        if data is None:
            self.sp_preview.Children.Add(self.message(
                "Could not read this panel schedule."))
            return
        for name in SECTION_NAMES:
            section = safe(lambda: data.GetSectionData(section_type(name)))
            if section is None or safe(lambda: section.NumberOfRows, 0) <= 0:
                continue
            template_section = safe(lambda: template_data.GetSectionData(
                section_type(name)))
            editable = view is None or (
                template_section is not None
                and template_section.NumberOfRows == section.NumberOfRows
                and template_section.NumberOfColumns
                == section.NumberOfColumns)
            self.draw_section(name, section, view, editable)
        if self.sel not in self.cells:
            self.sel = self.first_cell()
        self.paint_selection()
        self.refresh_inspector()

    def message(self, text):
        block = TextBlock()
        block.Text = text
        block.Foreground = brush("#94A3B8")
        block.Margin = Thickness(40)
        return block

    def first_cell(self):
        for name, rows, cols in self.layout:
            if rows and cols:
                key = (name, rows[0], cols[0])
                if key in self.cells:
                    return key
        return None

    def draw_section(self, name, section, view, editable):
        rows = list(range(section.FirstRowNumber, section.LastRowNumber + 1))
        cols = list(range(section.FirstColumnNumber,
                          section.LastColumnNumber + 1))
        self.layout.append((name, rows, cols))

        caption = TextBlock()
        caption.Text = name.upper() + ("" if editable else
                                       u"   \u00B7  view only")
        caption.FontSize = 9
        caption.FontWeight = FontWeights.SemiBold
        caption.Foreground = brush("#94A3B8")
        caption.Margin = Thickness(0, 8 if self.layout[1:] else 0, 0, 3)
        self.sp_preview.Children.Add(caption)

        grid = Grid()
        grid.HorizontalAlignment = HorizontalAlignment.Left
        widths = {}
        for col in cols:
            width_mm = safe(lambda: section.GetColumnWidth(col), 0.08) \
                * FEET_TO_MM
            widths[col] = width_mm
            column = ColumnDefinition()
            column.Width = GridLength(max(22.0, width_mm * PX_PER_MM))
            grid.ColumnDefinitions.Add(column)
        heights = {}
        for row in rows:
            height_mm = safe(lambda: section.GetRowHeight(row), 0.02) \
                * FEET_TO_MM
            heights[row] = height_mm
            definition = RowDefinition()
            definition.Height = GridLength(max(18.0, height_mm * PX_PER_MM))
            grid.RowDefinitions.Add(definition)

        covered = set()
        st = section_type(name)
        for row in rows:
            for col in cols:
                if (row, col) in covered:
                    continue
                merged = safe(lambda: section.GetMergedCell(row, col))
                bottom, right = row, col
                if merged is not None and merged.Top == row \
                        and merged.Left == col:
                    bottom, right = merged.Bottom, merged.Right
                for r in range(row, bottom + 1):
                    for c in range(col, right + 1):
                        covered.add((r, c))
                info = self.read_cell(name, st, section, view, row, col)
                info.update({
                    "editable": editable, "row0": rows[0], "col0": cols[0],
                    "width_mm": widths[col], "height_mm": heights[row],
                })
                border = self.cell_visual(info)
                Grid.SetRow(border, row - rows[0])
                Grid.SetColumn(border, col - cols[0])
                Grid.SetRowSpan(border, bottom - row + 1)
                Grid.SetColumnSpan(border, right - col + 1)
                grid.Children.Add(border)
                info["border"] = border
                key = (name, row, col)
                self.cells[key] = info
                # covered cells of a merge select the merge's anchor
                for r in range(row, bottom + 1):
                    for c in range(col, right + 1):
                        if (r, c) != (row, col):
                            self.cells.setdefault((name, r, c), info)

        frame = Border()
        frame.BorderBrush = brush("#374151")
        frame.BorderThickness = Thickness(1, 1, 0, 0)
        frame.HorizontalAlignment = HorizontalAlignment.Left
        frame.Child = grid
        self.sp_preview.Children.Add(frame)

    def read_cell(self, name, st, section, view, row, col):
        cell_type = str(safe(lambda: section.GetCellType(row, col), "Text"))
        raw = safe(lambda: section.GetCellText(row, col), "") or ""
        param_id = None
        if "Parameter" in cell_type:
            param_id = safe(lambda: section.GetCellParamId(row, col))
            if param_id is not None and element_id_value(param_id) == -1:
                param_id = None
        param_label = None
        if param_id is not None:
            param_label = self.parameter_names.get(
                element_id_value(param_id)) or safe(
                lambda: parameter_name(param_id), "Parameter")
        if view is not None:
            shown = safe(lambda: view.GetCellText(st, row, col), raw) or ""
        else:
            shown = raw
        return {
            "section": name, "row": row, "col": col, "raw": raw,
            "shown": shown, "param": param_id is not None,
            "param_id": param_id, "param_label": param_label,
            "type": cell_type, "live": view is not None,
            "style": safe(lambda: section.GetTableCellStyle(row, col)),
        }

    def cell_visual(self, info):
        style = info["style"]
        border = Border()
        border.BorderBrush = brush("#374151")
        border.BorderThickness = Thickness(0, 0, 1, 1)
        background = safe(lambda: style.BackgroundColor)
        if colour_is_valid(background):
            base = revit_colour_brush(background)
        else:
            base = brush("#FFFFFF")
        info["base"] = base
        border.Background = base
        border.Padding = Thickness(3, 1, 3, 1)
        border.Cursor = System.Windows.Input.Cursors.Hand
        align = str(safe(lambda: style.FontHorizontalAlignment, "Left"))
        h_align = {"Center": HorizontalAlignment.Center,
                   "Right": HorizontalAlignment.Right}.get(
                       align, HorizontalAlignment.Left)

        if info["param"] and not info["live"]:
            chip = Border()
            chip.Background = brush("#DBEAFE")
            chip.BorderBrush = brush("#93C5FD")
            chip.BorderThickness = Thickness(1)
            chip.CornerRadius = CornerRadius(3)
            chip.Padding = Thickness(4, 0, 4, 0)
            chip.HorizontalAlignment = h_align
            chip.VerticalAlignment = VerticalAlignment.Center
            text = TextBlock()
            text.Text = info["param_label"]
            text.FontSize = 10.5
            text.Foreground = brush("#1D4ED8")
            text.TextTrimming = TextTrimming.CharacterEllipsis
            chip.Child = text
            border.Child = chip
            border.ToolTip = u"Parameter: {}".format(info["param_label"])
        else:
            text = TextBlock()
            text.Text = info["shown"]
            text.FontSize = 11
            text.TextTrimming = TextTrimming.CharacterEllipsis
            text.HorizontalAlignment = h_align
            text.VerticalAlignment = VerticalAlignment.Center
            if safe(lambda: style.IsFontBold, False):
                text.FontWeight = FontWeights.Bold
            if safe(lambda: style.IsFontItalic, False):
                text.FontStyle = FontStyles.Italic
            if safe(lambda: style.IsFontUnderline, False):
                text.TextDecorations = TextDecorations.Underline
            colour = safe(lambda: style.TextColor)
            if colour_is_valid(colour):
                text.Foreground = revit_colour_brush(colour)
            border.Child = text
            if info["param"]:
                border.ToolTip = u"{}  (parameter: {})".format(
                    info["shown"], info["param_label"])
        border.Tag = (info["section"], info["row"], info["col"])
        border.MouseLeftButtonDown += self.on_cell_mouse
        border.MouseEnter += self.on_cell_enter
        border.MouseLeave += self.on_cell_leave
        return border

    # selection painting -----------------------------------------------
    def paint_selection(self):
        for key, info in self.cells.items():
            if key != (info["section"], info["row"], info["col"]):
                continue        # covered part of a merge
            border = info["border"]
            selected = (self.sel is not None
                        and self.cells.get(self.sel) is info)
            if selected:
                border.BorderBrush = brush("#2563EB")
                border.BorderThickness = Thickness(2)
                border.Background = brush("#EFF6FF")
            else:
                border.BorderBrush = brush("#374151")
                border.BorderThickness = Thickness(0, 0, 1, 1)
                border.Background = info["base"]

    def on_cell_enter(self, sender, args):
        info = self.cells.get(sender.Tag)
        if info is not None and self.cells.get(self.sel) is not info:
            sender.Background = brush("#F1F5F9")

    def on_cell_leave(self, sender, args):
        info = self.cells.get(sender.Tag)
        if info is not None and self.cells.get(self.sel) is not info:
            sender.Background = info["base"]

    def on_cell_mouse(self, sender, args):
        self.select(sender.Tag)
        self.sv_preview.Focus()
        if args.ClickCount == 2:
            self.start_inline()
        args.Handled = True

    def select(self, key):
        if key not in self.cells:
            return
        info = self.cells[key]
        self.sel = (info["section"], info["row"], info["col"])
        self.paint_selection()
        self.refresh_inspector()
        try:
            info["border"].BringIntoView()
        except Exception:
            pass

    def move_selection(self, d_row, d_col):
        if self.sel is None:
            self.sel = self.first_cell()
            self.select(self.sel)
            return
        name, row, col = self.sel
        info = self.cells[self.sel]
        names = [entry[0] for entry in self.layout]
        index = names.index(name)
        rows, cols = self.layout[index][1], self.layout[index][2]
        # step past the far edge of a merged cell
        span = info["border"]
        if d_col > 0:
            col += Grid.GetColumnSpan(span) - 1
        if d_row > 0:
            row += Grid.GetRowSpan(span) - 1
        row += d_row
        col = max(cols[0], min(cols[-1], col + d_col))
        if row > rows[-1] and index + 1 < len(self.layout):
            name, rows, cols = self.layout[index + 1]
            row, col = rows[0], max(cols[0], min(cols[-1], col))
        elif row < rows[0] and index > 0:
            name, rows, cols = self.layout[index - 1]
            row, col = rows[-1], max(cols[0], min(cols[-1], col))
        row = max(rows[0], min(rows[-1], row))
        self.select((name, row, col))

    # inspector (left side) --------------------------------------------
    def refresh_inspector(self):
        info = self.cells.get(self.sel) if self.sel else None
        self.loading = True
        self.suppress_ac = True
        try:
            if info is None:
                self.lbl_cell_loc.Text = "none"
                self.lbl_cell_kind.Text = "Click a cell in the schedule."
                self.tb_cell.Text = ""
                for toggle in (self.tg_bold, self.tg_italic,
                               self.tg_underline, self.tg_left,
                               self.tg_center, self.tg_right):
                    toggle.IsChecked = False
                return
            self.lbl_cell_loc.Text = u"{}  \u00B7  {}{}".format(
                info["section"], column_letter(info["col"] - info["col0"]),
                info["row"] - info["row0"] + 1)
            if info["param"]:
                kind = u"Parameter: {}".format(info["param_label"])
                if info["live"] and info["shown"]:
                    kind += u"   \u2192  {}".format(info["shown"])
                self.tb_cell.Text = ""
            else:
                kind = "Text" if info["raw"] else "Empty cell"
                self.tb_cell.Text = info["raw"]
            if not info["editable"]:
                kind += "   (view only in this source)"
            self.lbl_cell_kind.Text = kind
            style = info["style"]
            self.tg_bold.IsChecked = safe(lambda: style.IsFontBold, False)
            self.tg_italic.IsChecked = safe(lambda: style.IsFontItalic, False)
            self.tg_underline.IsChecked = safe(
                lambda: style.IsFontUnderline, False)
            align = str(safe(lambda: style.FontHorizontalAlignment, ""))
            self.tg_left.IsChecked = align == "Left"
            self.tg_center.IsChecked = align == "Center"
            self.tg_right.IsChecked = align == "Right"
            background = safe(lambda: style.BackgroundColor)
            self.sw_fill.Background = (revit_colour_brush(background)
                                       if colour_is_valid(background)
                                       else brush("#FFFFFF"))
            colour = safe(lambda: style.TextColor)
            self.sw_text.Background = (revit_colour_brush(colour)
                                       if colour_is_valid(colour)
                                       else brush("#000000"))
            self.tb_width.Text = "{:.1f}".format(info["width_mm"])
            self.tb_height.Text = "{:.1f}".format(info["height_mm"])
        finally:
            self.ph_cell.Visibility = (System.Windows.Visibility.Collapsed
                                       if self.tb_cell.Text else
                                       System.Windows.Visibility.Visible)
            self.loading = False
            self.suppress_ac = False

    # ------------------------------------------------- inline editing
    def start_inline(self, initial=None):
        if not self.require_cell():
            return
        info = self.cells[self.sel]
        box = TextBox()
        box.Text = initial if initial is not None else (
            "" if info["param"] else info["raw"])
        box.BorderThickness = Thickness(0)
        box.Padding = Thickness(2, 0, 2, 0)
        box.Background = brush("#FFFFFF")
        box.FontSize = 11
        box.PreviewKeyDown += self.on_inline_key
        box.TextChanged += self.on_inline_changed
        box.LostKeyboardFocus += self.on_inline_lost
        info["border"].Child = box
        self.inline_box = box
        self.inline_done = False
        box.Focus()
        if initial is None:
            box.SelectAll()
        else:
            box.CaretIndex = len(box.Text)
        self.show_ac(box, box.Text)

    def end_inline(self, commit):
        box = self.inline_box
        if box is None or self.inline_done:
            return
        self.inline_done = True
        self.ac_popup.IsOpen = False
        text = box.Text
        self.inline_box = None
        count = self.render_count
        if commit:
            self.apply_text(text)
        if self.render_count == count:
            self.render()       # unchanged text: just close the box
        self.sv_preview.Focus()

    def on_inline_key(self, sender, args):
        if self.ac_key(args):
            return
        if args.Key == Key.Enter:
            self.end_inline(True)
            args.Handled = True
        elif args.Key == Key.Escape:
            self.end_inline(False)
            args.Handled = True

    def on_inline_changed(self, sender, args):
        if not self.inline_done:
            self.show_ac(sender, sender.Text)

    def on_inline_lost(self, sender, args):
        if self.inline_box is sender and not self.inline_done:
            self.end_inline(True)

    # ---------------------------------------------- inspector text box
    def on_cell_text_changed(self, sender, args):
        self.ph_cell.Visibility = (System.Windows.Visibility.Collapsed
                                   if self.tb_cell.Text else
                                   System.Windows.Visibility.Visible)
        if not self.suppress_ac and not self.loading:
            self.show_ac(self.tb_cell, self.tb_cell.Text)

    def on_cell_text_focus(self, sender, args):
        if not self.suppress_ac:
            self.show_ac(self.tb_cell, self.tb_cell.Text)

    def on_cell_text_key(self, sender, args):
        if self.ac_key(args):
            return
        if args.Key == Key.Enter:
            self.ac_popup.IsOpen = False
            self.apply_text(self.tb_cell.Text)
            args.Handled = True

    def on_suggest_for_cell(self, sender, args):
        if not self.require_cell():
            return
        self.tb_cell.Focus()
        self.show_ac(self.tb_cell, "", force=True)

    # ------------------------------------------------------ AUTO-SUGGEST
    def section_parameters(self):
        if self.sel and self.sel[0] == "Body":
            return self.parameters["circuit"]
        return self.parameters["equipment"]

    def context_words(self):
        """Words of the label left of / above the selected cell."""
        if self.sel is None:
            return [], ""
        name, row, col = self.sel
        keys = [(name, row, col - 1), (name, row - 1, col)]
        for section_name, rows, _ in self.layout:
            if name == "Body" and section_name == "Header" and rows:
                keys.append(("Header", rows[-1], col))  # column title
        for key in keys:
            info = self.cells.get(key)
            if info is None:
                continue
            text = info["param_label"] if info["param"] else info["raw"]
            if text and not info["param"]:
                words = [w for w in re.split(r"[\s:/()]+", text.lower()) if w]
                return words, text
        return [], ""

    def context_suggestions(self):
        words, label = self.context_words()
        phrases = []
        for word in words:
            phrases.extend(CONTEXT_SYNONYMS.get(word, [word]))
        scored = []
        for name, parameter_id in self.section_parameters():
            lower = name.lower()
            hits = sum(1 for phrase in phrases if phrase in lower)
            if hits:
                scored.append((-hits, len(name), name, parameter_id))
        scored.sort()
        return [("param", name, parameter_id, [])
                for _, _, name, parameter_id in scored[:MAX_SUGGESTIONS]], \
            label

    def show_ac(self, target, text, force=False):
        if (self.cb_autosuggest.IsChecked != True and not force) \
                or self.sel is None or not self.sel_editable():
            self.ac_popup.IsOpen = False
            return
        query = (text or "").strip()
        items = []
        if query:
            items.append(("text", query, None, []))
            scored = []
            for name, parameter_id in self.section_parameters():
                score = match_score(query, name)
                if score is not None:
                    scored.append((score[0], 0, name, ("param", name,
                                                       parameter_id,
                                                       score[1])))
            for label in LABEL_LIBRARY:
                score = match_score(query, label)
                if score is not None and label.lower() != query.lower():
                    scored.append((score[0], 1, label, ("label", label, None,
                                                        score[1])))
            scored.sort(key=lambda s: (s[0], s[1], s[2].lower()))
            items += [s[3] for s in scored[:MAX_SUGGESTIONS]]
            self.ac_header.Text = ("Parameters and labels" if len(items) > 1
                                   else "Press Enter to use this text")
        else:
            items, label = self.context_suggestions()
            self.ac_header.Text = (u"Suggested for \u201C{}\u201D".format(
                label) if label else "")
            if not items:
                self.ac_popup.IsOpen = False
                return
        self.ac_target = target
        self.ac_list.Items.Clear()
        for item in items:
            self.ac_list.Items.Add(self.ac_item(item))
        self.ac_list.SelectedIndex = 0
        self.ac_popup.PlacementTarget = target
        self.ac_popup.IsOpen = True

    def ac_item(self, entry):
        kind, text, _, positions = entry
        grid = Grid()
        for width in (GridLength(26), GridLength(1, GridUnitType.Star)):
            column = ColumnDefinition()
            column.Width = width
            grid.ColumnDefinitions.Add(column)
        badge = Border()
        badge.Width = 18
        badge.Height = 18
        badge.CornerRadius = CornerRadius(4)
        badge_text = TextBlock()
        badge_text.FontSize = 10
        badge_text.FontWeight = FontWeights.Bold
        badge_text.HorizontalAlignment = HorizontalAlignment.Center
        badge_text.VerticalAlignment = VerticalAlignment.Center
        if kind == "param":
            badge.Background = brush("#DBEAFE")
            badge_text.Text = "P"
            badge_text.Foreground = brush("#1D4ED8")
        elif kind == "label":
            badge.Background = brush("#F1F5F9")
            badge_text.Text = "T"
            badge_text.Foreground = brush("#475569")
        else:
            badge.Background = brush("#DCFCE7")
            badge_text.Text = u"\u21B5"
            badge_text.Foreground = brush("#15803D")
        badge.Child = badge_text
        grid.Children.Add(badge)
        if kind == "text":
            block = TextBlock()
            block.Inlines.Add(Run(u"Use text  "))
            quoted = Run(u"\u201C{}\u201D".format(text))
            quoted.FontWeight = FontWeights.SemiBold
            block.Inlines.Add(quoted)
        else:
            block = highlighted_text_block(text, positions)
        block.VerticalAlignment = VerticalAlignment.Center
        Grid.SetColumn(block, 1)
        grid.Children.Add(block)
        item = ListBoxItem()
        item.Content = grid
        item.Tag = entry
        item.Focusable = False
        item.Padding = Thickness(4, 4, 8, 4)
        return item

    def ac_key(self, args):
        """Keyboard in a text box while the popup is open. True = handled."""
        if not self.ac_popup.IsOpen:
            return False
        count = self.ac_list.Items.Count
        if args.Key == Key.Down and count:
            self.ac_list.SelectedIndex = min(count - 1,
                                             self.ac_list.SelectedIndex + 1)
            self.ac_list.ScrollIntoView(self.ac_list.SelectedItem)
        elif args.Key == Key.Up and count:
            self.ac_list.SelectedIndex = max(0,
                                             self.ac_list.SelectedIndex - 1)
            self.ac_list.ScrollIntoView(self.ac_list.SelectedItem)
        elif args.Key in (Key.Enter, Key.Tab) and count:
            self.ac_accept(self.ac_list.SelectedItem)
        elif args.Key == Key.Escape:
            self.ac_popup.IsOpen = False
        else:
            return False
        args.Handled = True
        return True

    def on_ac_mouse(self, sender, args):
        item = ItemsControl.ContainerFromElement(self.ac_list,
                                                 args.OriginalSource)
        if item is not None:
            args.Handled = True
            self.ac_accept(item)

    def ac_accept(self, item):
        if item is None:
            return
        kind, text, parameter_id, _ = item.Tag
        self.ac_popup.IsOpen = False
        was_inline = self.inline_box is not None
        if was_inline:
            self.inline_done = True
            self.inline_box = None
        count = self.render_count
        if kind == "param":
            self.apply_parameter(parameter_id, text)
        else:
            self.apply_text(text)
        if was_inline and self.render_count == count:
            self.render()
        self.sv_preview.Focus()

    def on_autosuggest_click(self, sender, args):
        if self.cb_autosuggest.IsChecked != True:
            self.ac_popup.IsOpen = False

    # -------------------------------------------------------------- misc
    def on_zoom_changed(self, sender, args):
        try:
            self.zoom.ScaleX = self.sl_zoom.Value
            self.zoom.ScaleY = self.sl_zoom.Value
            self.lbl_zoom.Text = "{:.0f} %".format(self.sl_zoom.Value * 100)
        except Exception:
            pass        # fires once while the window is still loading

    def on_preview_wheel(self, sender, args):
        if Keyboard.Modifiers & ModifierKeys.Control:
            step = 0.1 if args.Delta > 0 else -0.1
            self.sl_zoom.Value = max(0.5, min(2.5, self.sl_zoom.Value + step))
            args.Handled = True

    def on_refresh(self, sender, args):
        self.temp_dirty = set(self.temp_views.keys())
        self.render()

    def on_undo(self, sender, args):
        self.undo_last()

    def undo_last(self):
        if not self.session.history:
            self.set_status("Nothing to undo.", "warn")
            return
        if not self.undo_supported:
            self.set_status("Step-by-step undo is not available here - "
                            "Cancel discards all changes.", "warn")
            return
        try:
            entry = self.session.undo_last()
        except Exception as error:
            self.set_status("Undo failed: {}".format(error), "err")
            return
        if self.lb_log.Items.Count:
            self.lb_log.Items.RemoveAt(0)
        self.temp_dirty = set(self.temp_views.keys())
        target = None
        for template in self.templates:
            if element_id_value(template.Id) == entry["template_key"]:
                target = template
        if target is not None and target is not self.template:
            self.cb_template.SelectedIndex = self.templates.index(target)
        else:
            self.loading = True
            self.tb_name.Text = self.template.Name
            self.loading = False
            self.build_options()
            self.render()
        index = self.templates.index(self.template)
        self.loading = True
        self.cb_template.Items[index] = u"{}   \u00B7  {}".format(
            self.template.Name, template_kind(self.template))
        self.cb_template.SelectedIndex = index
        self.loading = False
        self.update_footer()
        self.set_status(u"\u21B6 Undone: " + entry["label"], "ok")

    def on_window_key(self, sender, args):
        ctrl = (Keyboard.Modifiers & ModifierKeys.Control) == \
            ModifierKeys.Control
        focused = Keyboard.FocusedElement
        in_text = isinstance(focused, TextBox)
        key = args.Key
        if ctrl and key == Key.S:
            self.on_apply(None, None)
            args.Handled = True
            return
        if key == Key.Escape and not in_text:
            if self.ac_popup.IsOpen or self.palette_popup.IsOpen:
                self.ac_popup.IsOpen = False
                self.palette_popup.IsOpen = False
            else:
                self.Close()
            args.Handled = True
            return
        if in_text:
            return
        if ctrl and key == Key.Z:
            self.undo_last()
            args.Handled = True
            return
        if focused is not self.sv_preview:
            return      # arrows etc. keep working in lists and combos
        handled = True
        if ctrl and key == Key.B:
            self.toggle_style("bold")
        elif ctrl and key == Key.I:
            self.toggle_style("italic")
        elif ctrl and key == Key.U:
            self.toggle_style("underline")
        elif key == Key.Up:
            self.move_selection(-1, 0)
        elif key == Key.Down:
            self.move_selection(1, 0)
        elif key == Key.Left:
            self.move_selection(0, -1)
        elif key == Key.Right:
            self.move_selection(0, 1)
        elif key in (Key.F2, Key.Enter):
            self.start_inline()
        elif key in (Key.Delete, Key.Back):
            self.apply_text("")
        else:
            handled = False
        args.Handled = handled

    def on_text_input(self, sender, args):
        """Typing on a selected cell starts editing it in place, like a
        spreadsheet."""
        if Keyboard.FocusedElement is not self.sv_preview or not args.Text:
            return
        if args.Text.isspace() or ord(args.Text[0]) < 32:
            return
        if self.sel is not None and self.sel_editable():
            self.start_inline(initial=args.Text)
            args.Handled = True

    def on_apply(self, sender, args):
        self.commit_name()
        self.applied = True
        self.Close()

    def on_cancel(self, sender, args):
        self.applied = False
        self.Close()

    def on_closing(self, sender, args):
        if (not self.applied and self.session.history
                and not self.session.closed):
            discard = forms.alert(
                "Discard {} change(s) and close?".format(
                    len(self.session.history)),
                title=TITLE, yes=True, no=True)
            if not discard:
                args.Cancel = True
                return
        try:
            self.session.finish(keep=self.applied)
        except Exception as error:
            forms.alert("Could not finish the edit session:\n{}".format(
                error), title=TITLE, warn_icon=True)


# =============================================================================
# Settings (remembered between runs)
# =============================================================================
def load_settings():
    settings = {"autosuggest": True, "last_template": ""}
    try:
        config = script.get_config()
        settings["autosuggest"] = config.get_option("autosuggest",
                                                    "1") == "1"
        settings["last_template"] = config.get_option("last_template", "")
    except Exception:
        pass
    return settings


def save_settings(form):
    try:
        config = script.get_config()
        config.autosuggest = "1" if form.cb_autosuggest.IsChecked else "0"
        if form.template is not None:
            config.last_template = form.template.Name
        script.save_config()
    except Exception:
        pass    # remembering settings is only a convenience


# =============================================================================
# Main
# =============================================================================
def main():
    if doc is None or doc.IsFamilyDocument:
        forms.alert("Open a project (not a family) to edit panel schedule "
                    "templates.", title=TITLE, exitscript=True)
    templates = sorted(
        DB.FilteredElementCollector(doc).OfClass(PanelScheduleTemplate),
        key=lambda t: (template_kind(t), t.Name.lower()))
    if not templates:
        forms.alert("This project has no panel schedule templates.\n\n"
                    "Load or create one (Manage > Panel Schedule Templates) "
                    "and run the tool again.", title=TITLE, exitscript=True)
    form = PanelScheduleEditor(templates, load_settings())
    form.ShowDialog()
    save_settings(form)
    count = len(form.session.history)
    if form.applied and count:
        names = sorted(set(e["template_name"] for e in form.session.history))
        print("{} change(s) applied to: {}  (one Ctrl+Z in Revit undoes "
              "them all)".format(count, ", ".join(names)))


main()
