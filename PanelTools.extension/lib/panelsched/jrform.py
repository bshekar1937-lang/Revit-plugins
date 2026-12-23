# -*- coding: utf-8 -*-
"""JR Tools window - the look of Batch Export & Print for any tool.

    form = JRForm(u"SCHEMATICS", u"Panel schedules -> summary sheet + DXF",
                  u"CREATE SCHEMATICS", version=VERSION)
    body = form.card(u"BOARDS", key=u"boards_note")         # card 1, left
    form.checklist(body, u"boards", [(id, label, ticked, tag), ...],
                   groups=[u"SMDB", u"MDB", u"DB"])
    body = form.card(u"OUTPUT", column=1)                     # card 2, middle
    form.check(body, u"excel", u"Excel summary sheet", True)
    form.path(body, u"folder", u"Folder", folder, browse=pick)
    form.stat(u"boards", u"boards")                           # preview tiles
    form.preview_box(u"files", u"FILES")
    form.on_change = refresh        # refresh(form) - fill the preview
    form.validate = check           # check(form) -> problem text or None
    if form.show() == u"go":
        form.value(u"excel") ...

Controls are made in code (not in the XAML), so no event names have to
match. A button can close the window with its own result (form.finish).
In the stand-alone build this file is copied into the script.
"""
from pyrevit import forms

JR_BRAND = u"JR Tools"
JR_INK = u"#1F3864"
JR_HEAD = u"#DCE8F6"
JR_LINE = u"#C9D6E8"
JR_BG = u"#F4F7FB"
JR_HL = u"#FFF6D9"
JR_HL_LINE = u"#EBD9A3"
JR_HL_INK = u"#5C4400"
JR_MUTED = u"#5B6B84"

JR_FORM_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="JR Tools" Width="1180" Height="820"
        MinWidth="820" MinHeight="560" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" ResizeMode="CanResizeWithGrip"
        Background="#F4F7FB" FontFamily="Segoe UI" FontSize="12.5"
        Foreground="#22324D">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#C9D6E8"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="6"/>
      <Setter Property="Margin" Value="0,0,0,10"/>
    </Style>
    <Style x:Key="CardHead" TargetType="Border">
      <Setter Property="Background" Value="#DCE8F6"/>
      <Setter Property="CornerRadius" Value="6,6,0,0"/>
      <Setter Property="Padding" Value="10,7"/>
    </Style>
    <Style x:Key="HeadText" TargetType="TextBlock">
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Foreground" Value="#1F3864"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="Margin" Value="8,0,0,0"/>
    </Style>
    <Style x:Key="HeadNote" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#5B6B84"/>
      <Setter Property="FontSize" Value="11.5"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Num" TargetType="Border">
      <Setter Property="Background" Value="#1F3864"/>
      <Setter Property="Width" Value="20"/>
      <Setter Property="Height" Value="20"/>
      <Setter Property="CornerRadius" Value="10"/>
    </Style>
    <Style x:Key="NumText" TargetType="TextBlock">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="HorizontalAlignment" Value="Center"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Sub" TargetType="TextBlock">
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Foreground" Value="#1F3864"/>
      <Setter Property="FontSize" Value="11.5"/>
      <Setter Property="Margin" Value="0,10,0,4"/>
    </Style>
    <Style TargetType="Button">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#C9D6E8"/>
      <Setter Property="Foreground" Value="#1F3864"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Padding" Value="10,4"/>
      <Setter Property="Margin" Value="0,0,6,6"/>
      <Setter Property="Cursor" Value="Hand"/>
    </Style>
    <Style x:Key="Primary" TargetType="Button">
      <Setter Property="Background" Value="#1F3864"/>
      <Setter Property="BorderBrush" Value="#1F3864"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Padding" Value="20,8"/>
      <Setter Property="Margin" Value="8,0,0,0"/>
      <Setter Property="Cursor" Value="Hand"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="BorderBrush" Value="#C9D6E8"/>
      <Setter Property="Padding" Value="5,3"/>
    </Style>
    <Style TargetType="CheckBox">
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="Margin" Value="0,3,0,3"/>
    </Style>
  </Window.Resources>

  <DockPanel>
    <!-- header -->
    <Grid DockPanel.Dock="Top" Margin="18,14,18,10">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <StackPanel Orientation="Horizontal" VerticalAlignment="Center">
        <Grid Width="44" Height="44">
          <Border Background="#1F3864" CornerRadius="9"/>
          <TextBlock Text="JR" Foreground="White" FontSize="18"
                     FontWeight="ExtraBold" HorizontalAlignment="Center"
                     VerticalAlignment="Center"/>
          <Border Background="#F2C14E" Width="9" Height="9" CornerRadius="2"
                  HorizontalAlignment="Right" VerticalAlignment="Bottom"
                  Margin="0,0,5,5"/>
        </Grid>
        <StackPanel Margin="10,0,16,0" VerticalAlignment="Center">
          <TextBlock Text="JR TOOLS" FontSize="17" FontWeight="Bold"
                     Foreground="#1F3864"/>
          <TextBlock Text="FOR REVIT" FontSize="10.5" Foreground="#5B6B84"/>
        </StackPanel>
        <Border Width="1" Background="#C9D6E8" Margin="0,2,16,2"/>
      </StackPanel>
      <StackPanel Grid.Column="1" VerticalAlignment="Center">
        <TextBlock x:Name="title_text" FontSize="21" FontWeight="Bold"
                   Foreground="#1F3864"/>
        <TextBlock x:Name="subtitle_text" Foreground="#5B6B84"
                   TextWrapping="Wrap"/>
      </StackPanel>
      <Border Grid.Column="2" Background="White" BorderBrush="#C9D6E8"
              BorderThickness="1" CornerRadius="10" Padding="10,3"
              VerticalAlignment="Center">
        <TextBlock x:Name="version_text" Foreground="#5B6B84"
                   FontSize="11"/>
      </Border>
    </Grid>

    <!-- footer -->
    <Border DockPanel.Dock="Bottom" Background="White" BorderBrush="#C9D6E8"
            BorderThickness="0,1,0,0" Padding="18,10">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
          <Button x:Name="cancel_btn" Content="Cancel" Margin="0"
                  Padding="18,8"/>
          <Button x:Name="go_btn" Content="OK"
                  Style="{StaticResource Primary}"/>
        </StackPanel>
        <TextBlock x:Name="status_text" VerticalAlignment="Center"
                   Foreground="#5B6B84" TextWrapping="Wrap"
                   Margin="0,0,12,0"/>
      </DockPanel>
    </Border>

    <!-- main -->
    <Grid x:Name="main_grid" Margin="18,0,18,8">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="380"/>
      </Grid.ColumnDefinitions>
      <ScrollViewer x:Name="left_scroll" Grid.Column="0"
                    VerticalScrollBarVisibility="Auto" Margin="0,0,10,0">
        <StackPanel x:Name="left_panel"/>
      </ScrollViewer>
      <ScrollViewer x:Name="mid_scroll" Grid.Column="1"
                    VerticalScrollBarVisibility="Auto" Margin="0,0,10,0">
        <StackPanel x:Name="mid_panel"/>
      </ScrollViewer>
      <Border Grid.Column="2" Style="{StaticResource Card}"
              VerticalAlignment="Stretch">
        <DockPanel>
          <Border DockPanel.Dock="Top" Background="#1F3864"
                  CornerRadius="6,6,0,0" Padding="12,8">
            <TextBlock Text="PREVIEW" Foreground="White" FontWeight="Bold"/>
          </Border>
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel Margin="12,10">
              <UniformGrid x:Name="stats_grid" Rows="1"/>
              <StackPanel x:Name="preview_panel"/>
            </StackPanel>
          </ScrollViewer>
        </DockPanel>
      </Border>
    </Grid>
  </DockPanel>
</Window>
"""


def jr_brush(hex_colour):
    from System.Windows.Media import BrushConverter
    return BrushConverter().ConvertFromString(hex_colour)


def jr_version_short(version):
    """'2026-12-16 v24 (board box ...)' -> 'v24  2026-12-16'"""
    text = u"{}".format(version or u"").split(u" (")[0].strip()
    parts = text.split()
    if len(parts) == 2 and parts[1].startswith(u"v"):
        return u"{}  {}".format(parts[1], parts[0])
    return text


class JRForm(forms.WPFWindow):
    """JR Tools window: numbered cards left / middle, preview right,
    status + Cancel + the main button at the bottom."""

    def __init__(self, title, subtitle=u"", go_text=u"OK", version=u"",
                 tool=u"", columns=2, width=1180, height=820):
        forms.WPFWindow.__init__(self, JR_FORM_XAML, literal_string=True)
        self.Title = u"{} - {}{}".format(
            JR_BRAND, tool or title.title(),
            u" - " + jr_version_short(version) if version else u"")
        try:
            self.Width, self.Height = width, height
        except Exception:
            pass
        self.title_text.Text = title
        self.subtitle_text.Text = subtitle
        self.version_text.Text = jr_version_short(version) or JR_BRAND
        self.version_text.ToolTip = version or JR_BRAND
        self.go_btn.Content = go_text
        self.go_btn.Click += self._go
        self.cancel_btn.Click += self._cancel
        self.result = None
        self.on_change = None           # on_change(form): fill the preview
        self.validate = None            # validate(form) -> text or None
        self.controls = {}              # key -> (kind, control)
        self.lists = {}                 # key -> checklist state
        self.stats = {}                 # key -> value TextBlock
        self.texts = {}                 # key -> TextBlock (notes, boxes)
        self.boxes = {}                 # key -> Border of a preview box
        self._cards = 0
        self._busy = False
        if columns < 2:
            from System.Windows import GridLength, Visibility
            self.main_grid.ColumnDefinitions[1].Width = GridLength(0)
            self.mid_scroll.Visibility = Visibility.Collapsed

    # ---- window ------------------------------------------------------------
    def show(self):
        """'go' (main button), a finish() result, or None (Cancel / Esc)"""
        self.refresh()
        self.ShowDialog()
        return self.result

    def finish(self, result):
        self.result = result
        self.Close()

    def _go(self, sender, args):
        if self.validate is not None:
            try:
                problem = self.validate(self)
            except Exception as error:
                problem = u"{}".format(error)
            if problem:
                self.status(problem, warn=True)
                forms.alert(problem, title=JR_BRAND)
                return
        self.finish(u"go")

    def _cancel(self, sender, args):
        self.finish(None)

    def status(self, text, warn=False):
        self.status_text.Text = text or u""
        self.status_text.Foreground = jr_brush(u"#A33A2B" if warn
                                               else JR_MUTED)

    def refresh(self, *args):
        if self._busy or self.on_change is None:
            return
        self._busy = True
        try:
            self.on_change(self)
        except Exception as error:
            self.status(u"Preview: {}".format(error), warn=True)
        finally:
            self._busy = False

    def _changed(self, sender, args):
        self.refresh()

    # ---- cards ---------------------------------------------------------------
    def card(self, heading, note=u"", column=0, key=None):
        """a numbered card in the left (0) or middle (1) column -> its body
        (a StackPanel to add controls to)"""
        from System.Windows import Thickness
        from System.Windows.Controls import (Border, DockPanel, StackPanel,
                                             TextBlock, Dock)
        self._cards += 1
        card = Border()
        card.Style = self.FindResource(u"Card")
        inner = StackPanel()
        head = Border()
        head.Style = self.FindResource(u"CardHead")
        row = DockPanel()
        note_text = TextBlock()
        note_text.Style = self.FindResource(u"HeadNote")
        note_text.Text = note or u""
        DockPanel.SetDock(note_text, Dock.Right)
        row.Children.Add(note_text)
        num = Border()
        num.Style = self.FindResource(u"Num")
        num_text = TextBlock()
        num_text.Style = self.FindResource(u"NumText")
        num_text.Text = u"{}".format(self._cards)
        num.Child = num_text
        DockPanel.SetDock(num, Dock.Left)
        row.Children.Add(num)
        head_text = TextBlock()
        head_text.Style = self.FindResource(u"HeadText")
        head_text.Text = heading
        row.Children.Add(head_text)
        head.Child = row
        inner.Children.Add(head)
        body = StackPanel()
        body.Margin = Thickness(10, 8, 10, 10)
        inner.Children.Add(body)
        card.Child = inner
        (self.mid_panel if column else self.left_panel).Children.Add(card)
        if key:
            self.texts[key] = note_text
        return body

    def sub(self, body, text):
        from System.Windows.Controls import TextBlock
        label = TextBlock()
        label.Style = self.FindResource(u"Sub")
        label.Text = text
        body.Children.Add(label)
        return label

    def note(self, body, text, key=None, mono=False):
        """small grey text (help) in a card"""
        from System.Windows import Thickness, TextWrapping
        from System.Windows.Controls import TextBlock
        label = TextBlock()
        label.Text = text or u""
        label.TextWrapping = TextWrapping.Wrap
        label.Foreground = jr_brush(JR_MUTED)
        label.FontSize = 11.5
        label.Margin = Thickness(0, 2, 0, 6)
        if mono:
            from System.Windows.Media import FontFamily
            label.FontFamily = FontFamily(u"Consolas")
        body.Children.Add(label)
        if key:
            self.texts[key] = label
        return label

    def check(self, body, key, label, value, tip=None, indent=0):
        from System.Windows import Thickness, TextWrapping
        from System.Windows.Controls import CheckBox, TextBlock
        box = CheckBox()
        text = TextBlock()
        text.Text = label
        text.TextWrapping = TextWrapping.Wrap
        box.Content = text
        box.IsChecked = bool(value)
        box.Margin = Thickness(indent, 3, 0, 3)
        if tip:
            box.ToolTip = tip
        box.Click += self._changed
        body.Children.Add(box)
        self.controls[key] = (u"check", box)
        return box

    def _label_row(self, body, label, width=120):
        """a row: label left, the control fills the rest -> DockPanel"""
        from System.Windows import Thickness, VerticalAlignment
        from System.Windows.Controls import DockPanel, TextBlock, Dock
        row = DockPanel()
        row.Margin = Thickness(0, 3, 0, 3)
        if label:
            text = TextBlock()
            text.Text = label
            text.FontWeight = _bold()
            text.Width = width
            text.VerticalAlignment = VerticalAlignment.Center
            DockPanel.SetDock(text, Dock.Left)
            row.Children.Add(text)
        body.Children.Add(row)
        return row

    def text(self, body, key, label, value, tip=None, width=120,
             box_width=None):
        from System.Windows.Controls import TextBox
        row = self._label_row(body, label, width)
        box = TextBox()
        box.Text = value or u""
        if box_width:
            from System.Windows import HorizontalAlignment
            box.Width = box_width
            box.HorizontalAlignment = HorizontalAlignment.Left
        if tip:
            box.ToolTip = tip
        box.TextChanged += self._changed
        row.Children.Add(box)
        self.controls[key] = (u"text", box)
        return box

    def path(self, body, key, label, value, browse, tip=None, width=120,
             button=u"...", on_pick=None):
        """a path box with a browse button: browse(current) -> new path or
        None; on_pick(form, path) after a new one (e.g. finish('reload'))"""
        from System.Windows import Thickness
        from System.Windows.Controls import Button, DockPanel, TextBox, Dock
        row = self._label_row(body, label, width)
        pick = Button()
        pick.Content = button
        pick.Margin = Thickness(6, 0, 0, 0)
        pick.Padding = Thickness(10, 2, 10, 2)
        DockPanel.SetDock(pick, Dock.Right)
        row.Children.Add(pick)
        box = TextBox()
        box.Text = value or u""
        if tip:
            box.ToolTip = tip
        box.TextChanged += self._changed
        row.Children.Add(box)
        self.controls[key] = (u"text", box)

        def clicked(sender, args):
            try:
                found = browse(box.Text)
            except Exception as error:
                self.status(u"{}".format(error), warn=True)
                return
            if found:
                box.Text = found
                if on_pick is not None:
                    on_pick(self, found)
        pick.Click += clicked
        return box

    def buttons(self, body, items, light=False):
        """[(label, callback(form))] in a row"""
        from System.Windows.Controls import Button, WrapPanel
        row = WrapPanel()
        row.Margin = _thickness(0, 4, 0, 0)
        for label, callback in items:
            button = Button()
            button.Content = label
            if light:
                button.Background = jr_brush(JR_HEAD)

            button.Click += self._button_handler(callback)
            row.Children.Add(button)
        body.Children.Add(row)
        return row

    # ---- tick list -----------------------------------------------------------
    def checklist(self, body, key, rows, height=300, groups=None,
                  search=True, all_label=u"All", type_boxes=False):
        """rows: [(id, label, ticked, tag)]; groups: tag names for a
        drop-down (All / SMDB / MDB ...). All / None tick what is shown.
        type_boxes: a tick box per group too - ticks / unticks all rows
        with that tag (half ticked when only some are)"""
        from System.Windows import Thickness
        from System.Windows.Controls import (Border, ComboBox, DockPanel,
                                             ScrollViewer, StackPanel,
                                             TextBox, Dock,
                                             ScrollBarVisibility)
        state = {u"rows": list(rows), u"ticks": dict(
            (r[0], bool(r[2])) for r in rows), u"boxes": {}}
        top = DockPanel()
        top.Margin = Thickness(0, 0, 0, 6)
        if groups:
            combo = ComboBox()
            combo.Width = 130
            combo.Margin = Thickness(0, 0, 6, 0)
            names = [u"{} ({})".format(all_label, len(rows))]
            for group in groups:
                count = len([r for r in rows if r[3] == group])
                if count:
                    names.append(u"{} ({})".format(group, count))
            combo.ItemsSource = names
            combo.SelectedIndex = 0
            DockPanel.SetDock(combo, Dock.Left)
            top.Children.Add(combo)
            state[u"group"] = combo
            combo.SelectionChanged += lambda s, a: self._fill(key)
        if search:
            box = TextBox()
            box.Text = u""
            box.ToolTip = u"Type to filter"
            top.Children.Add(box)
            state[u"filter"] = box
            box.TextChanged += lambda s, a: self._fill(key)
        if groups or search:
            body.Children.Add(top)
        if groups and type_boxes:
            from System.Windows.Controls import CheckBox, WrapPanel
            wrap = WrapPanel()
            wrap.Margin = Thickness(0, 0, 0, 6)
            state[u"types"] = {}
            for group in groups:
                count = len([r for r in rows if r[3] == group])
                if not count:
                    continue
                box = CheckBox()
                box.Content = u"{} ({})".format(group, count)
                box.Margin = Thickness(0, 2, 14, 2)
                box.Click += self._type_handler(key, group)
                wrap.Children.Add(box)
                state[u"types"][group] = box
            body.Children.Add(wrap)
        frame = Border()
        frame.BorderBrush = jr_brush(JR_LINE)
        frame.BorderThickness = Thickness(1)
        frame.CornerRadius = _corner(4)
        frame.Background = jr_brush(u"#FAFCFE")
        scroll = ScrollViewer()
        scroll.MaxHeight = height
        scroll.VerticalScrollBarVisibility = ScrollBarVisibility.Auto
        panel = StackPanel()
        panel.Margin = Thickness(8, 4, 8, 4)
        scroll.Content = panel
        frame.Child = scroll
        body.Children.Add(frame)
        state[u"panel"] = panel
        self.lists[key] = state
        self.controls[key] = (u"list", None)
        self.buttons(body, [(u"Tick all shown",
                             lambda form: self._tick_shown(key, True)),
                            (u"Untick all shown",
                             lambda form: self._tick_shown(key, False))])
        self._fill(key)
        self._sync_types(state)
        return panel

    def _button_handler(self, callback):
        def clicked(sender, args):
            try:
                callback(self)
            except Exception as error:
                self.status(u"{}".format(error), warn=True)
            self.refresh()
        return clicked

    def _tick_handler(self, state, row_id):
        def clicked(sender, args):
            state[u"ticks"][row_id] = bool(sender.IsChecked)
            self._sync_types(state)
            self.refresh()
        return clicked

    def _type_handler(self, key, group):
        """a type box: all of the type ticked -> untick them, else tick
        all"""
        def clicked(sender, args):
            state = self.lists[key]
            ids = [r[0] for r in state[u"rows"] if r[3] == group]
            value = not all(state[u"ticks"].get(i, False) for i in ids)
            for i in ids:
                state[u"ticks"][i] = value
            for row_id, box in state[u"boxes"].items():
                box.IsChecked = state[u"ticks"].get(row_id, False)
            self._sync_types(state)
            self.refresh()
        return clicked

    def _sync_types(self, state):
        """type boxes: ticked (all), empty (none) or half (some)"""
        for group, box in state.get(u"types", {}).items():
            ticks = [state[u"ticks"].get(r[0], False)
                     for r in state[u"rows"] if r[3] == group]
            box.IsChecked = True if all(ticks) else (
                False if not any(ticks) else None)

    def _shown_rows(self, key):
        state = self.lists[key]
        text = u""
        if u"filter" in state:
            text = (state[u"filter"].Text or u"").strip().lower()
        group = None
        if u"group" in state and state[u"group"].SelectedIndex > 0:
            group = u"{}".format(state[u"group"].SelectedItem).rsplit(
                u" (", 1)[0]
        return [r for r in state[u"rows"]
                if (not text or text in r[1].lower()) and
                (group is None or r[3] == group)]

    def _fill(self, key):
        from System.Windows import Thickness, TextWrapping, VerticalAlignment
        from System.Windows.Controls import (Border, CheckBox, DockPanel,
                                             TextBlock, Dock)
        state = self.lists[key]
        panel = state[u"panel"]
        panel.Children.Clear()
        state[u"boxes"] = {}
        shown = self._shown_rows(key)
        for row_id, label, _, tag in shown:
            box = CheckBox()
            box.IsChecked = state[u"ticks"].get(row_id, False)
            box.Margin = Thickness(0, 2, 0, 2)
            line = DockPanel()
            if tag:
                badge = Border()
                badge.Background = jr_brush(u"#EEF3FA")
                badge.CornerRadius = _corner(8)
                badge.Padding = Thickness(6, 0, 6, 1)
                badge.Margin = Thickness(8, 0, 0, 0)
                tag_text = TextBlock()
                tag_text.Text = tag
                tag_text.FontSize = 10.5
                tag_text.Foreground = jr_brush(JR_MUTED)
                badge.Child = tag_text
                DockPanel.SetDock(badge, Dock.Right)
                line.Children.Add(badge)
            name = TextBlock()
            name.Text = label
            name.TextWrapping = TextWrapping.Wrap
            name.VerticalAlignment = VerticalAlignment.Center
            line.Children.Add(name)
            box.Content = line

            box.Click += self._tick_handler(state, row_id)
            panel.Children.Add(box)
            state[u"boxes"][row_id] = box
        if not shown:
            empty = TextBlock()
            empty.Text = u"(nothing to show)"
            empty.Foreground = jr_brush(JR_MUTED)
            panel.Children.Add(empty)
        self.refresh()

    def _tick_shown(self, key, value):
        state = self.lists[key]
        for row in self._shown_rows(key):
            state[u"ticks"][row[0]] = value
        for box in state[u"boxes"].values():
            box.IsChecked = value
        self._sync_types(state)

    def tick(self, key, ids, only=True):
        """tick these ids (only=True: untick the others)"""
        state = self.lists[key]
        ids = set(ids)
        for row in state[u"rows"]:
            if row[0] in ids:
                state[u"ticks"][row[0]] = True
            elif only:
                state[u"ticks"][row[0]] = False
        for row_id, box in state[u"boxes"].items():
            box.IsChecked = state[u"ticks"].get(row_id, False)
        self._sync_types(state)
        self.refresh()

    # ---- preview -------------------------------------------------------------
    def stat(self, key, label, highlight=False):
        """a number tile at the top of the preview"""
        from System.Windows import HorizontalAlignment, Thickness
        from System.Windows.Controls import Border, StackPanel, TextBlock
        tile = Border()
        tile.Background = jr_brush(JR_HL if highlight else JR_BG)
        tile.BorderBrush = jr_brush(JR_HL_LINE if highlight else JR_LINE)
        tile.BorderThickness = Thickness(1)
        tile.CornerRadius = _corner(6)
        tile.Margin = Thickness(3, 0, 3, 0)
        tile.Padding = Thickness(6)
        stack = StackPanel()
        value = TextBlock()
        value.Text = u"-"
        value.FontSize = 21
        value.FontWeight = _bold()
        value.Foreground = jr_brush(JR_HL_INK if highlight else JR_INK)
        value.HorizontalAlignment = HorizontalAlignment.Center
        name = TextBlock()
        name.Text = label
        name.FontSize = 11
        name.Foreground = jr_brush(JR_HL_INK if highlight else JR_MUTED)
        name.HorizontalAlignment = HorizontalAlignment.Center
        stack.Children.Add(value)
        stack.Children.Add(name)
        tile.Child = stack
        self.stats_grid.Children.Add(tile)
        self.stats_grid.Columns = self.stats_grid.Children.Count
        self.stats[key] = value
        return value

    def preview_box(self, key, heading=None, warn=False, mono=True):
        """a framed text in the preview (warn: yellow, hidden when empty)"""
        from System.Windows import Thickness, TextWrapping
        from System.Windows.Controls import Border, TextBlock
        if heading:
            label = TextBlock()
            label.Style = self.FindResource(u"Sub")
            label.Text = heading
            self.preview_panel.Children.Add(label)
        frame = Border()
        frame.Background = jr_brush(JR_HL if warn else JR_BG)
        frame.BorderBrush = jr_brush(JR_HL_LINE if warn else JR_LINE)
        frame.BorderThickness = Thickness(1)
        frame.CornerRadius = _corner(4)
        frame.Padding = Thickness(8, 5, 8, 5)
        frame.Margin = Thickness(0, 8 if warn else 0, 0, 0)
        text = TextBlock()
        text.TextWrapping = TextWrapping.Wrap
        text.FontSize = 11.5
        if mono:
            from System.Windows.Media import FontFamily
            text.FontFamily = FontFamily(u"Consolas")
        if warn:
            text.Foreground = jr_brush(JR_HL_INK)
        frame.Child = text
        self.preview_panel.Children.Add(frame)
        self.texts[key] = text
        self.boxes[key] = (frame, warn)
        return text

    def set_stat(self, key, value):
        if key in self.stats:
            self.stats[key].Text = u"{}".format(value)

    def set_text(self, key, text):
        if key not in self.texts:
            return
        self.texts[key].Text = text or u""
        if key in self.boxes and self.boxes[key][1]:
            from System.Windows import Visibility
            self.boxes[key][0].Visibility = Visibility.Visible if text \
                else Visibility.Collapsed

    # ---- values --------------------------------------------------------------
    def value(self, key):
        kind, control = self.controls[key]
        if kind == u"check":
            return bool(control.IsChecked)
        if kind == u"text":
            return (control.Text or u"").strip()
        state = self.lists[key]
        return [r[0] for r in state[u"rows"] if state[u"ticks"].get(r[0])]

    def set_value(self, key, value):
        kind, control = self.controls[key]
        if kind == u"check":
            control.IsChecked = bool(value)
        elif kind == u"text":
            control.Text = value or u""
        else:
            self.tick(key, value)

    def enable(self, key, on=True):
        kind, control = self.controls[key]
        if control is not None:
            control.IsEnabled = bool(on)


def _bold():
    from System.Windows import FontWeights
    return FontWeights.Bold


def _thickness(left, top, right, bottom):
    from System.Windows import Thickness
    return Thickness(left, top, right, bottom)


def _corner(radius):
    from System.Windows import CornerRadius
    return CornerRadius(radius)
