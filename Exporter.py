# -*- coding: utf-8 -*-
import os, re, json, time, traceback, unicodedata, clr
clr.AddReference('System'); clr.AddReference('PresentationFramework')
from System import Action, Activator, Type, Array, Object
from System.Reflection import BindingFlags
from System.Collections.Generic import List
from Autodesk.Revit.DB import *
from pyrevit import revit, script, forms

doc=revit.doc; log=script.get_logger()
STORE=os.path.join(os.environ['APPDATA'],'pyRevit','ExporterProfiles.json')
BAD=re.compile(r'[<>:"/\\|?*]+'); TOK=re.compile(r'\{([^{}]+)\}')
OLE_COMMAND='Raster2OLE'; PROGIDS=['AutoCAD.Application.25.1','AutoCAD.Application.25','AutoCAD.Application.24.3','AutoCAD.Application']

def strip_unicode_controls(v):
    try: v=unicode(v or '')
    except NameError: v=str(v or '')
    return ''.join(c for c in v if unicodedata.category(c) not in ('Cc','Cf','Cs'))

def pv(e,n):
    try:
        p=e.LookupParameter(n); return (p.AsString() or p.AsValueString() or '') if p else ''
    except: return ''

def val(s,n,clean=False):
    v={'Sheet Number':s.SheetNumber,'Sheet Name':s.Name,'Project Number':doc.ProjectInformation.Number or '','Project Name':doc.ProjectInformation.Name or ''}.get(n) or pv(s,n) or pv(doc.ProjectInformation,n)
    return strip_unicode_controls(v) if clean and n=='Sheet Number' else v

def filename(s,p,clean=True):
    v=BAD.sub('_',TOK.sub(lambda m:val(s,m.group(1).strip(),clean),p or ''))
    if clean: v=strip_unicode_controls(v)
    return v.strip()[:180] or 'Unnamed'

def cg(o,n): return o.GetType().InvokeMember(n,BindingFlags.GetProperty,None,o,Array[Object]([]))
def cs(o,n,v): o.GetType().InvokeMember(n,BindingFlags.SetProperty,None,o,Array[Object]([v]))
def cc(o,n,*a): return o.GetType().InvokeMember(n,BindingFlags.InvokeMethod,None,o,Array[Object](list(a)))
def items(c):
    for i in range(int(cg(c,'Count'))):
        try: yield cc(c,'Item',i)
        except: pass

def acad_start():
    errs=[]
    for pid in PROGIDS:
        try:
            t=Type.GetTypeFromProgID(pid)
            if t is None: continue
            a=Activator.CreateInstance(t)
            try: cs(a,'Visible',True)
            except: pass
            cg(a,'Documents'); return a
        except Exception as e: errs.append('{}: {}'.format(pid,e))
    raise Exception('Could not start AutoCAD COM. '+' | '.join(errs))

def idle(d,timeout=300):
    # Two idle reads in a row, so a command that is still queued is not missed.
    st=time.time();wait=.05;quiet=0
    while time.time()-st<timeout:
        try:
            if int(cc(d,'GetVariable','CMDACTIVE'))==0:
                quiet+=1
                if quiet>=2:return
                time.sleep(.1);continue
            quiet=0
        except:quiet=0
        time.sleep(wait);wait=min(.25,wait*1.5)
    raise Exception('AutoCAD command timed out.')

def raster_refs(d):
    cols=[]
    for n in ('ModelSpace','PaperSpace'):
        try:cols.append(cg(d,n))
        except:pass
    try:cols.extend(list(items(cg(d,'Blocks'))))
    except:pass
    count=0;paths=[];seen=set()
    for c in cols:
        try:k=str(cg(c,'Name'))
        except:k=str(id(c))
        if k in seen:continue
        seen.add(k)
        for e in items(c):
            try:
                if str(cg(e,'ObjectName')).lower()!='acdbrasterimage':continue
            except:continue
            count+=1
            for prop in ('ImageFile','SourceFileName','Path'):
                try:
                    p=str(cg(e,prop) or '')
                    if p:
                        if not os.path.isabs(p):p=os.path.join(os.path.dirname(str(cg(d,'FullName'))),p)
                        p=os.path.normcase(os.path.abspath(p))
                        if p not in paths:paths.append(p)
                        break
                except:pass
    return count,paths

# Counts IMAGE entities in all layouts and block definitions INSIDE AutoCAD.
# Reading each entity over COM (raster_refs) needs thousands of slow calls.
COUNT_LISP=(
    '(setq expN 0 expS (ssget "_X" \'((0 . "IMAGE"))))',
    '(if expS (setq expN (sslength expS)))',
    '(setq expB (tblnext "BLOCK" T))',
    '(while expB (setq expE (cdr (assoc -2 expB))) (while expE (if (= (cdr (assoc 0 (entget expE))) "IMAGE") (setq expN (1+ expN))) (setq expE (entnext expE))) (setq expB (tblnext "BLOCK")))',
    '(setvar "USERS1" (strcat "@TAG@:" (itoa expN)))',
    '(setq expS nil expB nil expE nil)')

IMAGE_EXT=('.png','.jpg','.jpeg','.bmp','.tif','.tiff','.gif')

def folder_state(folder):
    """{path: (modified, size)} of the DWG and image files in a folder."""
    x={}
    for n in os.listdir(folder):
        if n.lower().endswith(IMAGE_EXT+('.dwg',)):
            p=os.path.join(folder,n)
            try:x[p]=(os.path.getmtime(p),os.path.getsize(p))
            except OSError:pass
    return x

def written_since(before,folder):
    """Files that are new or rewritten since folder_state(): (images, dwgs)."""
    new=[p for p,v in folder_state(folder).items() if before.get(p)!=v]
    return [p for p in new if p.lower().endswith(IMAGE_EXT)],[p for p in new if p.lower().endswith('.dwg')]

def image_view_ids():
    """Ids of every view/sheet that owns a raster image (one model query)."""
    try:return set(x.OwnerViewId for x in FilteredElementCollector(doc).OfCategory(BuiltInCategory.OST_RasterImages).WhereElementIsNotElementType())
    except:return set()

def sheet_has_image(s,owners):
    if not owners:return False
    if s.Id in owners:return True
    try:return any(v in owners for v in s.GetAllPlacedViews())
    except:return True

class AcadStartError(Exception):pass

class AcadSession(object):
    """One AutoCAD for the whole run, started only when a DWG needs it."""
    def __init__(self):self.app=None;self.owned=False;self.tag=0
    def start(self):
        if self.app:return
        try:self.app=acad_start()
        except Exception as e:raise AcadStartError(str(e))
        # Never quit an AutoCAD that already has the user's drawings open.
        try:self.owned=not any(str(cg(x,'FullName') or '') for x in items(cg(self.app,'Documents')))
        except:self.owned=False
    def count(self,d):
        self.tag+=1;tag='EXP{}'.format(self.tag)
        try:
            cc(d,'SendCommand','\n'.join(COUNT_LISP).replace('@TAG@',tag)+'\n')
            st=time.time()
            while time.time()-st<60:
                try:
                    v=str(cc(d,'GetVariable','USERS1'))
                    if v.startswith(tag+':'):idle(d);return int(v.split(':')[1])
                except:pass
                time.sleep(.05)
        except:pass
        return raster_refs(d)[0]  # LISP not available: slow but safe
    def convert(self,dwg):
        """Returns (detected, converted). Saves only after verification."""
        self.start();d=None
        try:
            d=cc(cg(self.app,'Documents'),'Open',os.path.abspath(dwg),False);idle(d)
            before=self.count(d)
            if not before:return 0,0
            cc(d,'SendCommand',OLE_COMMAND+'\n');idle(d)
            after=self.count(d)
            if after:raise Exception('OLE verification failed: {} raster image(s) remain.'.format(after))
            cc(d,'Save');return before,before
        finally:
            if d:
                try:cc(d,'Close',False)
                except:self.quit()  # drawing is stuck: next DWG gets a new session
    def quit(self):
        a=self.app;self.app=None
        if a and self.owned:
            try:cc(a,'Quit')
            except:pass

def export_dwgs(u,folder,op,errs):
    """Revit exports every sheet first, then AutoCAD handles only those with images."""
    r=dict(created=0,existing=0,skipped=0,found=0,converted=0,deleted=0,kept=0,revit=0.0,acad=0.0,cancelled=False)
    clean=bool(u.UnicodeClean.IsChecked);use_ole=bool(u.OLE.IsChecked);delete=bool(u.DeleteRaster.IsChecked);overwrite=bool(u.Overwrite.IsChecked)
    owners=image_view_ids() if use_ole else set();jobs=[];total=len(u.selected);st=time.time()
    with forms.ProgressBar(title='Exporting DWG {value} of {max_value}',cancellable=True) as pb:
        for i,s in enumerate(u.selected):
            if pb.cancelled:r['cancelled']=True;break
            pb.update_progress(i+1,total)
            try:
                n=filename(s,u.PatternBox.Text,clean);p=os.path.join(folder,n+'.dwg')
                if os.path.isfile(p) and not overwrite:r['existing']+=1;continue
                state=folder_state(folder) if use_ole else None
                ids=List[ElementId]();ids.Add(s.Id)
                if not doc.Export(folder,n,ids,op):errs.append('{}: Revit did not export the DWG.'.format(s.SheetNumber));continue
                r['created']+=1
                if use_ole:
                    images,dwgs=written_since(state,folder)
                    if images or sheet_has_image(s,owners):
                        # Views exported as separate DWGs may still use the images.
                        extra=any(os.path.normcase(x)!=os.path.normcase(p) for x in dwgs)
                        jobs.append((s.SheetNumber,p,images,extra))
                    else:r['skipped']+=1
            except Exception as e:errs.append('{}: {}'.format(s.SheetNumber,e))
    r['revit']=time.time()-st
    if not jobs:return r
    if r['cancelled']:
        errs.append('Cancelled: images were not converted in {} DWG file(s).'.format(len(jobs)));return r
    st=time.time();cad=AcadSession()
    try:
        with forms.ProgressBar(title='Converting images {value} of {max_value}',cancellable=True) as pb:
            for i,(number,p,images,extra) in enumerate(jobs):
                if pb.cancelled:
                    r['cancelled']=True;errs.append('Cancelled: images were not converted in {} DWG file(s).'.format(len(jobs)-i));break
                pb.update_progress(i+1,len(jobs))
                try:
                    a,b=cad.convert(p);r['found']+=a;r['converted']+=b
                    if delete and b and images:
                        if extra:r['kept']+=len(images)
                        else:
                            for x in images:os.remove(x);r['deleted']+=1
                except AcadStartError as e:
                    errs.append('{}. Images were not converted in {} DWG file(s).'.format(e,len(jobs)-i));break
                except Exception as e:errs.append('{}: {}'.format(number,e))
    finally:cad.quit()
    r['acad']=time.time()-st
    return r

class Row(object):
    def __init__(self,s): self.Sheet=s;self.Selected=False;self.Number=s.SheetNumber;self.Name=s.Name;self.File=''


class Part(object):
    def __init__(self,n,s=''):
        self.Name=n;self.Prefix='';self.Sample=s;self.Suffix='';self.Separator='-'

def load_profiles():
    try:
        with open(STORE,'r') as f:x=json.load(f)
        return x if isinstance(x,dict) and x else {'Default':'{Project Number}-{Sheet Number}-{Current Revision}'}
    except:return {'Default':'{Project Number}-{Sheet Number}-{Current Revision}'}

def save_profiles(x):
    d=os.path.dirname(STORE)
    if not os.path.isdir(d):os.makedirs(d)
    with open(STORE,'w') as f:json.dump(x,f,indent=2,sort_keys=True)

def parse_pattern(p,s):return [Part(m.group(1).strip(),val(s,m.group(1).strip()) if s else '') for m in TOK.finditer(p or '')]

# Single-script inline WPF. The existing four-step visual structure is retained.
XAML=r'''<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Title="Exporter" Width="1280" Height="780" MinWidth="1120" MinHeight="700" WindowStartupLocation="CenterScreen" Background="#F4F6F8" FontFamily="Segoe UI"><Window.Resources><SolidColorBrush x:Key="Dark" Color="#24364B"/><SolidColorBrush x:Key="Blue" Color="#0078D4"/><SolidColorBrush x:Key="Line" Color="#D0D5DD"/><Style TargetType="Button"><Setter Property="Padding" Value="12,6"/><Setter Property="Margin" Value="4"/><Setter Property="MinHeight" Value="32"/></Style><Style TargetType="CheckBox"><Setter Property="Margin" Value="4"/></Style><Style TargetType="RadioButton"><Setter Property="Margin" Value="4"/></Style><Style TargetType="GroupBox"><Setter Property="Margin" Value="5"/><Setter Property="Padding" Value="9"/></Style></Window.Resources><Grid><Grid.RowDefinitions><RowDefinition Height="62"/><RowDefinition/><RowDefinition Height="68"/></Grid.RowDefinitions><Border Background="{StaticResource Dark}"><Grid Margin="16"><TextBlock Text="EXPORTER" Foreground="White" FontSize="21" FontWeight="Bold"/><TextBlock x:Name="StepText" Foreground="#B9D9F5" HorizontalAlignment="Right"/></Grid></Border><TabControl x:Name="Tabs" Grid.Row="1" Margin="7">
<TabItem Header="Naming"><Grid Margin="14"><Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition Height="Auto"/><RowDefinition/></Grid.RowDefinitions><TextBlock Text="Naming Profile" FontSize="22" FontWeight="Bold"/><TextBlock Grid.Row="1" Text="Build and save reusable naming conventions. Parameters must be inside braces." Margin="0,5,0,8"/><Grid Grid.Row="2"><Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition/></Grid.RowDefinitions><Grid><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="160"/><ColumnDefinition Width="90"/><ColumnDefinition Width="90"/><ColumnDefinition Width="90"/><ColumnDefinition Width="90"/><ColumnDefinition Width="90"/></Grid.ColumnDefinitions><TextBox x:Name="PatternBox" Text="{}{Project Number}-{Sheet Number}-{Current Revision}" Height="31"/><ComboBox x:Name="ProfileCombo" Grid.Column="1" Margin="4"/><Button x:Name="SaveProfileButton" Grid.Column="2" Content="SAVE"/><Button x:Name="NewProfileButton" Grid.Column="3" Content="NEW"/><Button x:Name="DeleteProfileButton" Grid.Column="4" Content="DELETE"/><Button x:Name="ImportProfileButton" Grid.Column="5" Content="IMPORT"/><Button x:Name="ExportProfileButton" Grid.Column="6" Content="EXPORT"/></Grid><Grid Grid.Row="1" Margin="0,10,0,0"><Grid.ColumnDefinitions><ColumnDefinition Width="310"/><ColumnDefinition Width="55"/><ColumnDefinition/></Grid.ColumnDefinitions><GroupBox Header="Available Parameters"><DockPanel><TextBox x:Name="ParamSearch" DockPanel.Dock="Top" Height="29" Margin="0,0,0,6"/><ListBox x:Name="ParamList"/></DockPanel></GroupBox><StackPanel Grid.Column="1" VerticalAlignment="Center"><Button x:Name="AddParamButton" Content="▶"/><Button x:Name="RemoveParamButton" Content="◀"/></StackPanel><GroupBox Grid.Column="2" Header="Naming Convention"><Grid><Grid.RowDefinitions><RowDefinition/><RowDefinition Height="Auto"/></Grid.RowDefinitions><DataGrid x:Name="BuilderGrid" AutoGenerateColumns="False" CanUserAddRows="False"><DataGrid.Columns><DataGridTextColumn Header="Parameter Name" Width="190" Binding="{Binding Name}"/><DataGridTextColumn Header="Prefix" Width="100" Binding="{Binding Prefix}"/><DataGridTextColumn Header="Sample Value" Width="*" Binding="{Binding Sample}"/><DataGridTextColumn Header="Suffix" Width="100" Binding="{Binding Suffix}"/><DataGridTextColumn Header="Separator" Width="90" Binding="{Binding Separator}"/></DataGrid.Columns></DataGrid><StackPanel Grid.Row="1" Orientation="Horizontal"><Button x:Name="TopButton" Content="Top"/><Button x:Name="UpButton" Content="Up"/><Button x:Name="DownButton" Content="Down"/><Button x:Name="BottomButton" Content="Bottom"/><Button x:Name="RebuildButton" Content="Refresh"/><TextBlock x:Name="ProfileStatus" Margin="15,0" VerticalAlignment="Center" Foreground="#107C10"/></StackPanel></Grid></GroupBox></Grid></Grid></Grid></TabItem>
<TabItem Header="Selection"><Grid Margin="10"><Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition/><RowDefinition Height="Auto"/></Grid.RowDefinitions><TextBox x:Name="SearchBox" Height="30"/><DataGrid x:Name="SheetGrid" Grid.Row="1" Margin="0,8" AutoGenerateColumns="False" CanUserAddRows="False"><DataGrid.Columns><DataGridTemplateColumn Header="Select" Width="65"><DataGridTemplateColumn.CellTemplate><DataTemplate><CheckBox IsChecked="{Binding Selected,Mode=TwoWay,UpdateSourceTrigger=PropertyChanged}" HorizontalAlignment="Center"/></DataTemplate></DataGridTemplateColumn.CellTemplate></DataGridTemplateColumn><DataGridTextColumn Header="Sheet Number" Width="180" Binding="{Binding Number}"/><DataGridTextColumn Header="Sheet Name" Width="360" Binding="{Binding Name}"/><DataGridTextColumn Header="Output File Name" Width="*" Binding="{Binding File}"/></DataGrid.Columns></DataGrid><StackPanel Grid.Row="2" Orientation="Horizontal"><Button x:Name="SelectAllButton" Content="Select All Filtered"/><Button x:Name="ClearButton" Content="Clear All"/></StackPanel></Grid></TabItem>
<TabItem Header="Format"><Grid Margin="12"><Grid.RowDefinitions><RowDefinition Height="75"/><RowDefinition Height="Auto"/><RowDefinition/></Grid.RowDefinitions><Border Background="White" BorderBrush="{StaticResource Line}" BorderThickness="1" Padding="10"><StackPanel Orientation="Horizontal"><RadioButton x:Name="PdfMode" GroupName="Mode" IsChecked="True" Content="PDF SETTINGS" FontSize="17" FontWeight="Bold" Margin="20,10"/><RadioButton x:Name="DwgMode" GroupName="Mode" Content="DWG SETTINGS" FontSize="17" FontWeight="Bold" Margin="20,10"/><CheckBox x:Name="PdfCheck" Content="Export PDF" IsChecked="True" VerticalAlignment="Center" Margin="30,0,10,0"/><CheckBox x:Name="DwgCheck" Content="Export DWG" IsChecked="True" VerticalAlignment="Center"/><CheckBox x:Name="UnicodeClean" Content="Remove Unicode control characters from output names" IsChecked="True" VerticalAlignment="Center" Margin="30,0,0,0" ToolTip="Common setting for PDF and DWG. Revit Sheet Number remains unchanged."/></StackPanel></Border><TextBlock Grid.Row="1" Margin="8" Foreground="#555" Text="Choose PDF SETTINGS or DWG SETTINGS to show the related controls."/>
<Grid x:Name="PdfPanel" Grid.Row="2"><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition/><ColumnDefinition/></Grid.ColumnDefinitions><StackPanel><GroupBox Header="Paper Placement"><StackPanel><RadioButton x:Name="Center" GroupName="Place" Content="Center" IsChecked="True"/><RadioButton x:Name="Offset" GroupName="Place" Content="Offset from corner"/><StackPanel Orientation="Horizontal"><TextBlock Text="X" VerticalAlignment="Center"/><TextBox x:Name="XOff" Width="75" Text="0" Margin="5"/><TextBlock Text="Y" VerticalAlignment="Center"/><TextBox x:Name="YOff" Width="75" Text="0" Margin="5"/></StackPanel></StackPanel></GroupBox><GroupBox Header="Zoom"><StackPanel><RadioButton x:Name="Fit" GroupName="ZoomGroup" Content="Fit to Page" IsChecked="True"/><RadioButton x:Name="Zoom" GroupName="ZoomGroup" Content="Zoom"/><StackPanel Orientation="Horizontal"><TextBox x:Name="ZoomPct" Width="70" Text="100"/><TextBlock Text=" % Size" VerticalAlignment="Center"/></StackPanel></StackPanel></GroupBox><GroupBox Header="Printer"><ComboBox x:Name="Printer" SelectedIndex="0"><ComboBoxItem Content="Revit Native PDF"/><ComboBoxItem Content="PDF24"/><ComboBoxItem Content="Microsoft Print to PDF"/></ComboBox></GroupBox></StackPanel><StackPanel Grid.Column="1"><GroupBox Header="Hidden Line Views"><StackPanel><RadioButton x:Name="Vector" GroupName="Render" Content="Vector Processing" IsChecked="True"/><RadioButton x:Name="Raster" GroupName="Render" Content="Raster Processing"/></StackPanel></GroupBox><GroupBox Header="Appearance"><StackPanel><TextBlock Text="Raster Quality"/><ComboBox x:Name="Quality" SelectedIndex="1"><ComboBoxItem Content="Low"/><ComboBoxItem Content="Medium"/><ComboBoxItem Content="High"/></ComboBox><TextBlock Text="Colors" Margin="0,10,0,0"/><ComboBox x:Name="Colors" SelectedIndex="0"><ComboBoxItem Content="Color"/><ComboBoxItem Content="Gray Scale"/><ComboBoxItem Content="Black Line"/></ComboBox></StackPanel></GroupBox></StackPanel><StackPanel Grid.Column="2"><GroupBox Header="Options"><StackPanel><CheckBox x:Name="Blue" Content="View links in blue" IsChecked="True"/><CheckBox x:Name="Ref" Content="Hide ref./work planes" IsChecked="True"/><CheckBox x:Name="Tags" Content="Hide unreferenced view tags" IsChecked="True"/><CheckBox x:Name="Scopes" Content="Hide scope boxes" IsChecked="True"/><CheckBox x:Name="Crops" Content="Hide crop boundaries" IsChecked="True"/><CheckBox x:Name="Half" Content="Replace halftone with thin lines"/><CheckBox x:Name="Mask" Content="Region edges mask coincident lines"/></StackPanel></GroupBox><GroupBox Header="File"><StackPanel><RadioButton x:Name="Separate" GroupName="FileMode" Content="Create separate files" IsChecked="True"/><RadioButton x:Name="Combine" GroupName="FileMode" Content="Combine sheets into one PDF"/><CheckBox x:Name="KeepPaper" Content="Keep paper size and orientation" IsChecked="True"/></StackPanel></GroupBox></StackPanel></Grid>
<Grid x:Name="DwgPanel" Grid.Row="2" Height="0" IsEnabled="False" Opacity="0"><Grid.ColumnDefinitions><ColumnDefinition Width="520"/><ColumnDefinition/></Grid.ColumnDefinitions><StackPanel><GroupBox Header="Select Export Setup"><StackPanel><TextBlock Text="Name"/><ComboBox x:Name="Setup" Height="30"/></StackPanel></GroupBox><GroupBox Header="Important Note"><TextBlock TextWrapping="Wrap" Text="Create or modify DWG export setups in Revit DWG Export. This add-in uses the selected predefined setup."/></GroupBox><CheckBox x:Name="Merged" Content="Export views on sheets and links as external references" IsEnabled="False"/><CheckBox x:Name="Overwrite" Content="Overwrite existing DWG files" IsChecked="True"/><CheckBox x:Name="OLE" Content="Bind raster images as verified OLE objects" IsChecked="True"/><CheckBox x:Name="DeleteRaster" Content="Delete source raster after verified OLE creation"/></StackPanel><Border Grid.Column="1" Background="White" BorderBrush="{StaticResource Line}" BorderThickness="1" Margin="15" Padding="20"><StackPanel><TextBlock Text="DWG processing" FontSize="20" FontWeight="Bold"/><TextBlock TextWrapping="Wrap" Margin="0,12" Text="Raster-to-OLE conversion requires AutoCAD COM registration and the Raster2OLE command. Raster files are deleted only after verification succeeds."/></StackPanel></Border></Grid></Grid></TabItem>
<TabItem Header="Create"><StackPanel Margin="50"><TextBlock Text="Output Folder" FontSize="18"/><TextBox x:Name="FolderBox" Height="30"/><Button x:Name="BrowseButton" Content="Browse..." Width="100" HorizontalAlignment="Left"/><RadioButton x:Name="SubfoldersRadio" GroupName="O" Content="Create PDF and DWG subfolders" IsChecked="True"/><RadioButton x:Name="SameFolderRadio" GroupName="O" Content="Use same folder"/></StackPanel></TabItem></TabControl><Border Grid.Row="2" Background="White" BorderBrush="{StaticResource Line}" BorderThickness="0,1,0,0"><StackPanel Orientation="Horizontal" HorizontalAlignment="Right" VerticalAlignment="Center"><Button x:Name="BackButton" Content="&lt; Back" Width="90"/><Button x:Name="CancelButton" Content="Cancel" Width="90"/><Button x:Name="NextButton" Content="Next &gt;" Width="110" Background="{StaticResource Blue}" Foreground="White"/></StackPanel></Border></Grid></Window>
'''

class W(forms.WPFWindow):
    def __init__(self,ss,setups):
        self.rows=[Row(s) for s in ss];self.result=False;self.profiles=load_profiles();self.parts=[]
        self.params=[]
        forms.WPFWindow.__init__(self,XAML,literal_string=True)
        self.SheetGrid.ItemsSource=self.rows;self.Setup.ItemsSource=setups;self.ParamList.ItemsSource=self.params
        if setups:self.Setup.SelectedIndex=0
        self.Setup.SelectionChanged+=self.setup_changed
        self.PatternBox.TextChanged+=self.files;self.SearchBox.TextChanged+=self.search;self.ParamSearch.TextChanged+=self.filter_params
        self.UnicodeClean.Checked+=self.files;self.UnicodeClean.Unchecked+=self.files
        self.PdfMode.Checked+=self.show_pdf;self.DwgMode.Checked+=self.show_dwg
        self.SelectAllButton.Click+=self.all;self.ClearButton.Click+=self.clear;self.BrowseButton.Click+=self.browse
        self.AddParamButton.Click+=self.add_part;self.RemoveParamButton.Click+=self.remove_part
        self.TopButton.Click+=lambda s,e:self.move_part('top');self.UpButton.Click+=lambda s,e:self.move_part('up');self.DownButton.Click+=lambda s,e:self.move_part('down');self.BottomButton.Click+=lambda s,e:self.move_part('bottom');self.RebuildButton.Click+=lambda s,e:self.rebuild()
        self.ProfileCombo.SelectionChanged+=self.profile_changed;self.SaveProfileButton.Click+=self.save_profile;self.NewProfileButton.Click+=self.new_profile;self.DeleteProfileButton.Click+=self.delete_profile
        self.ImportProfileButton.Click+=self.import_profile;self.ExportProfileButton.Click+=self.export_profile
        self.BackButton.Click+=lambda s,e:self.move(-1);self.NextButton.Click+=self.next;self.CancelButton.Click+=lambda s,e:self.Close();self.Tabs.SelectionChanged+=lambda s,e:self.sync()
        self.load_params();self.reload_profile('Default');self.files();self.sync();self.show_pdf(None,None)
    def load_params(self):
        x=set()
        for r in self.rows[:5]:
            try:
                for p in r.Sheet.Parameters:
                    if p and p.Definition and p.Definition.Name:
                        x.add(p.Definition.Name)
            except:pass
        self.params=sorted(x)
        self.ParamList.ItemsSource=self.params
    def setup_changed(self,s,e):
        try:
            op=DWGExportOptions.GetPredefinedOptions(doc,str(self.Setup.SelectedItem));self.Merged.IsChecked=not bool(op.MergedViews);self.Merged.ToolTip='Controlled by selected Revit DWG export setup.'
        except:self.Merged.IsChecked=False
    def show_pdf(self,s,e):
        self.PdfPanel.Height=float('nan');self.PdfPanel.IsEnabled=True;self.PdfPanel.Opacity=1.0;self.DwgPanel.Height=0.0;self.DwgPanel.IsEnabled=False;self.DwgPanel.Opacity=0.0
    def show_dwg(self,s,e):
        self.PdfPanel.Height=0.0;self.PdfPanel.IsEnabled=False;self.PdfPanel.Opacity=0.0;self.DwgPanel.Height=float('nan');self.DwgPanel.IsEnabled=True;self.DwgPanel.Opacity=1.0
    def files(self,s=None,e=None):
        clean=bool(self.UnicodeClean.IsChecked)
        for r in self.rows:r.File=filename(r.Sheet,self.PatternBox.Text or '{Sheet Number}',clean)
        try:self.SheetGrid.Items.Refresh()
        except:pass
    def filter_params(self,s,e):
        q=self.ParamSearch.Text.lower();self.ParamList.ItemsSource=[x for x in self.params if q in x.lower()]
    def add_part(self,s,e):
        n=self.ParamList.SelectedItem
        if n:self.parts.append(Part(str(n),val(self.rows[0].Sheet,str(n)) if self.rows else ''));self.refresh_parts();self.rebuild()
    def remove_part(self,s,e):
        x=self.BuilderGrid.SelectedItem
        if x in self.parts:self.parts.remove(x);self.refresh_parts();self.rebuild()
    def move_part(self,d):
        x=self.BuilderGrid.SelectedItem
        if x not in self.parts:return
        i=self.parts.index(x);j=0 if d=='top' else len(self.parts)-1 if d=='bottom' else max(0,i-1) if d=='up' else min(len(self.parts)-1,i+1)
        self.parts.pop(i);self.parts.insert(j,x);self.refresh_parts();self.BuilderGrid.SelectedItem=x;self.rebuild()
    def refresh_parts(self):self.BuilderGrid.ItemsSource=None;self.BuilderGrid.ItemsSource=self.parts
    def rebuild(self):self.PatternBox.Text=''.join(x.Prefix+'{'+x.Name+'}'+x.Suffix+(x.Separator if i<len(self.parts)-1 else '') for i,x in enumerate(self.parts))
    def reload_profile(self,n=None):
        keys=sorted(self.profiles);self.ProfileCombo.ItemsSource=keys;self.ProfileCombo.SelectedItem=n if n in self.profiles else keys[0]
    def profile_changed(self,s,e):
        if self.ProfileCombo.SelectedItem:
            self.PatternBox.Text=self.profiles[str(self.ProfileCombo.SelectedItem)];self.parts=parse_pattern(self.PatternBox.Text,self.rows[0].Sheet if self.rows else None);self.refresh_parts()
    def save_profile(self,s,e):
        if self.ProfileCombo.SelectedItem:self.profiles[str(self.ProfileCombo.SelectedItem)]=self.PatternBox.Text;save_profiles(self.profiles);self.ProfileStatus.Text='Saved'
    def export_profile(self,s,e):
        n=self.ProfileCombo.SelectedItem
        if not n: return forms.alert('Select a naming profile to export.')
        profile=self.profiles.get(str(n))
        if profile is None: return forms.alert('The selected naming profile was not found.')
        try:
            path=forms.save_file(file_ext='json', default_name='{}_naming_profile.json'.format(str(n)))
            if not path:return
            with open(path,'w') as f:json.dump({str(n):profile},f,indent=2,sort_keys=True)
            self.ProfileStatus.Text='Exported: '+str(n)
        except Exception as e:
            forms.alert('Could not export naming profile: {}'.format(e))
    def import_profile(self,s,e):
        path=forms.pick_file(file_ext='json')
        if not path:return
        try:
            with open(path,'r') as f:data=json.load(f)
            imported={}
            if isinstance(data,dict):
                if isinstance(data.get('profiles'),dict):
                    imported={str(k):v for k,v in data['profiles'].items() if isinstance(k,basestring) and isinstance(v,basestring) and v.strip()}
                elif isinstance(data.get('pattern'),basestring):
                    name=str(data.get('name') or os.path.splitext(os.path.basename(path))[0])
                    imported={name:data['pattern']}
                else:
                    imported={str(k):v for k,v in data.items() if isinstance(k,basestring) and isinstance(v,basestring) and v.strip()}
            if not imported:raise Exception('The file contains no valid naming profiles.')
            self.profiles.update(imported);save_profiles(self.profiles);self.reload_profile(next(iter(imported)));self.ProfileStatus.Text='Imported: '+str(len(imported))
        except Exception as e:
            forms.alert('Could not import naming profile: {}'.format(e))
    def new_profile(self,s,e):
        n=forms.ask_for_string(prompt='Profile name')
        if n:self.profiles[n]=self.PatternBox.Text or '{Sheet Number}';save_profiles(self.profiles);self.reload_profile(n);self.ProfileStatus.Text='Created: '+n
    def delete_profile(self,s,e):
        n=self.ProfileCombo.SelectedItem
        if n and forms.alert('Delete profile {}?'.format(n),yes=True,no=True):self.profiles.pop(str(n),None)
        if not self.profiles:self.profiles={'Default':'{Sheet Number}'}
        save_profiles(self.profiles);self.reload_profile();self.ProfileStatus.Text='Deleted'
    def search(self,s,e):
        q=self.SearchBox.Text.lower();self.SheetGrid.ItemsSource=[r for r in self.rows if q in (r.Number+' '+r.Name+' '+r.File).lower()]
    def all(self,s,e):
        for r in list(self.SheetGrid.ItemsSource):r.Selected=True
        self.SheetGrid.Items.Refresh()
    def clear(self,s,e):
        for r in self.rows:r.Selected=False
        self.search(None,None)
    def browse(self,s,e):
        x=forms.pick_folder()
        if x:self.FolderBox.Text=x
    def move(self,d):self.Tabs.SelectedIndex=max(0,min(3,self.Tabs.SelectedIndex+d))
    def sync(self):
        i=self.Tabs.SelectedIndex
        if i<0:return
        self.StepText.Text=['1 Naming','2 Selection','3 Format','4 Create'][i];self.BackButton.IsEnabled=i>0;self.NextButton.Content='Export' if i==3 else 'Next >'
    def next(self,s,e):
        i=self.Tabs.SelectedIndex
        if i==1 and not any(r.Selected for r in self.rows):return forms.alert('Select sheets.')
        if i==2 and not(self.PdfCheck.IsChecked or self.DwgCheck.IsChecked):return forms.alert('Select PDF or DWG.')
        if i<3:return self.move(1)
        if not os.path.isdir(self.FolderBox.Text):return forms.alert('Select output folder.')
        self.selected=[r.Sheet for r in self.rows if r.Selected]
        if not self.selected:return forms.alert('Select sheets.')
        self.result=True;self.Close()

def run():
    ss=[x for x in FilteredElementCollector(doc).OfClass(ViewSheet) if not x.IsPlaceholder and x.CanBePrinted];ss.sort(key=lambda x:x.SheetNumber)
    sets=sorted(x.Name for x in FilteredElementCollector(doc).OfClass(ExportDWGSettings));u=W(ss,sets);u.ShowDialog()
    if not u.result:return
    both=u.PdfCheck.IsChecked and u.DwgCheck.IsChecked;base=u.FolderBox.Text;pd=os.path.join(base,'PDF') if both and u.SubfoldersRadio.IsChecked else base;dd=os.path.join(base,'DWG') if both and u.SubfoldersRadio.IsChecked else base
    for d in set([pd,dd]):
        if not os.path.isdir(d):os.makedirs(d)
    pc=0;r=None;errs=[]
    if u.PdfCheck.IsChecked:
        try:
            o=PDFExportOptions();o.AlwaysUseRaster=bool(u.Raster.IsChecked);o.ViewLinksInBlue=bool(u.Blue.IsChecked);o.HideReferencePlane=bool(u.Ref.IsChecked);o.HideUnreferencedViewTags=bool(u.Tags.IsChecked);o.HideScopeBoxes=bool(u.Scopes.IsChecked);o.HideCropBoundaries=bool(u.Crops.IsChecked);o.ReplaceHalftoneWithThinLines=bool(u.Half.IsChecked);o.MaskCoincidentLines=bool(u.Mask.IsChecked)
            clean=bool(u.UnicodeClean.IsChecked)
            if u.Combine.IsChecked:
                ids=List[ElementId]();[ids.Add(s.Id) for s in u.selected];o.Combine=True;o.FileName=filename(u.selected[0],u.PatternBox.Text,clean)+'_Combined';pc=1 if doc.Export(pd,ids,o) else 0
            else:
                for s in u.selected:
                    ids=List[ElementId]();ids.Add(s.Id);o.Combine=True;o.FileName=filename(s,u.PatternBox.Text,clean);pc+=1 if doc.Export(pd,ids,o) else 0
        except Exception as e:errs.append('PDF: '+str(e))
    if u.DwgCheck.IsChecked:
        try:op=DWGExportOptions.GetPredefinedOptions(doc,str(u.Setup.SelectedItem))
        except Exception as e:op=None;errs.append('DWG setup: '+str(e))
        if op:r=export_dwgs(u,dd,op,errs)
    msg='PDF files created: {}\nDWG files created: {}'.format(pc,r['created'] if r else 0)
    if r:
        msg+='\nExisting DWG files kept: {}\nDWG files without images (AutoCAD skipped): {}\nRaster images detected: {}\nRaster images converted to OLE: {}\nRaster source files deleted: {}'.format(r['existing'],r['skipped'],r['found'],r['converted'],r['deleted'])
        if r['kept']:msg+='\nRaster source files kept (used by linked view DWGs): {}'.format(r['kept'])
        msg+='\nTime: Revit export {:.0f} s, AutoCAD {:.0f} s'.format(r['revit'],r['acad'])
        if r['cancelled']:msg+='\nCancelled before all sheets were processed.'
    msg+='\nErrors: {}'.format(len(errs))
    if errs:msg+='\n\nDetails:\n'+'\n'.join('- '+x for x in errs[:10])
    forms.alert(msg,title='Exporter')
try:run()
except Exception:
    x=traceback.format_exc();log.error(x);forms.alert(x,title='Exporter Error')
