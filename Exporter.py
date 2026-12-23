# -*- coding: utf-8 -*-
import os, re, json, time, traceback, unicodedata, clr
clr.AddReference('System'); clr.AddReference('PresentationFramework'); clr.AddReference('PresentationCore'); clr.AddReference('WindowsBase')
from System import Action, Activator, Type, Array, Object
from System.Reflection import BindingFlags
from System.Collections.Generic import List
from System.Windows import RoutedEventHandler, SystemParameters
from System.Windows.Controls.Primitives import ButtonBase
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

def parse_pattern(p,s):
    """Split a pattern into parts, keeping all text between the parameters."""
    p=p or '';ms=list(TOK.finditer(p));parts=[]
    for i,m in enumerate(ms):
        n=m.group(1).strip();x=Part(n,val(s,n) if s else '')
        if i==0:x.Prefix=p[:m.start()]
        if i<len(ms)-1:x.Separator=p[m.end():ms[i+1].start()]
        else:x.Suffix=p[m.end():]
        parts.append(x)
    return parts

def pdf_options(u):
    o=PDFExportOptions()
    o.AlwaysUseRaster=bool(u.Raster.IsChecked);o.ViewLinksInBlue=bool(u.Blue.IsChecked);o.HideReferencePlane=bool(u.Ref.IsChecked);o.HideUnreferencedViewTags=bool(u.Tags.IsChecked);o.HideScopeBoxes=bool(u.Scopes.IsChecked);o.HideCropBoundaries=bool(u.Crops.IsChecked);o.ReplaceHalftoneWithThinLines=bool(u.Half.IsChecked);o.MaskCoincidentLines=bool(u.Mask.IsChecked)
    o.RasterQuality=[RasterQualityType.Low,RasterQualityType.Medium,RasterQualityType.High][u.Quality.SelectedIndex]
    o.ColorDepth=[ColorDepthType.Color,ColorDepthType.GrayScale,ColorDepthType.BlackLine][u.Colors.SelectedIndex]
    o.PaperFormat=ExportPaperFormat.Default;o.PaperOrientation=PageOrientationType.Auto
    if u.Offset.IsChecked:
        # Revit stores the offsets in feet.
        o.PaperPlacement=PaperPlacementType.LowerLeft;o.OriginOffsetX=number(u.XOff.Text)/304.8;o.OriginOffsetY=number(u.YOff.Text)/304.8
    else:o.PaperPlacement=PaperPlacementType.Center
    if u.Zoom.IsChecked:o.ZoomType=ZoomType.Zoom;o.ZoomPercentage=int(number(u.ZoomPct.Text))
    else:o.ZoomType=ZoomType.FitToPage
    return o

def number(t):
    """Number typed in the dialog, or None."""
    try:return float((t or '').strip().replace(',','.'))
    except ValueError:return None

# Dialog in the house style of Cable Tray Auto Route Pro.
XAML=r'''<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Exporter 2.0" Width="1100" Height="790" MinWidth="980" MinHeight="680"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False" Background="#F1F4F9"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="18,16"/>
      <Setter Property="Margin" Value="0,0,0,14"/>
    </Style>
    <Style x:Key="Badge" TargetType="Border">
      <Setter Property="Width" Value="24"/>
      <Setter Property="Height" Value="24"/>
      <Setter Property="CornerRadius" Value="12"/>
      <Setter Property="Background" Value="#DBEAFE"/>
      <Setter Property="Margin" Value="0,0,10,0"/>
    </Style>
    <Style x:Key="BadgeText" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#1D4ED8"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="HorizontalAlignment" Value="Center"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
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
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Margin" Value="0,5,0,0"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="32"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="TextBox">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}"
                    BorderThickness="1" CornerRadius="6">
              <Grid>
                <TextBlock x:Name="prompt" Margin="11,0,0,0" Foreground="#94A3B8"
                           VerticalAlignment="Center" Visibility="Collapsed"
                           IsHitTestVisible="False"
                           Text="{Binding Tag, RelativeSource={RelativeSource TemplatedParent}}"/>
                <ScrollViewer x:Name="PART_ContentHost"
                              Margin="{TemplateBinding Padding}"
                              VerticalAlignment="Center"/>
              </Grid>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="Text" Value="">
                <Setter TargetName="prompt" Property="Visibility" Value="Visible"/>
              </Trigger>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#93C5FD"/>
              </Trigger>
              <Trigger Property="IsKeyboardFocused" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#2563EB"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Background" Value="#F1F5F9"/>
                <Setter Property="Foreground" Value="#94A3B8"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="32"/>
      <Setter Property="Foreground" Value="#1E293B"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ComboBox">
            <Grid>
              <ToggleButton Focusable="False" ClickMode="Press"
                            IsChecked="{Binding IsDropDownOpen, Mode=TwoWay, RelativeSource={RelativeSource TemplatedParent}}">
                <ToggleButton.Template>
                  <ControlTemplate TargetType="ToggleButton">
                    <Border x:Name="bd" Background="White" BorderBrush="#CBD5E1"
                            BorderThickness="1" CornerRadius="6">
                      <Path Data="M 0,0 L 4,4 L 8,0" Stroke="#475569" StrokeThickness="1.5"
                            HorizontalAlignment="Right" VerticalAlignment="Center"
                            Margin="0,0,11,0"/>
                    </Border>
                    <ControlTemplate.Triggers>
                      <Trigger Property="IsMouseOver" Value="True">
                        <Setter TargetName="bd" Property="BorderBrush" Value="#93C5FD"/>
                      </Trigger>
                      <Trigger Property="IsChecked" Value="True">
                        <Setter TargetName="bd" Property="BorderBrush" Value="#2563EB"/>
                      </Trigger>
                      <Trigger Property="IsEnabled" Value="False">
                        <Setter TargetName="bd" Property="Background" Value="#F1F5F9"/>
                      </Trigger>
                    </ControlTemplate.Triggers>
                  </ControlTemplate>
                </ToggleButton.Template>
              </ToggleButton>
              <ContentPresenter Margin="10,0,28,0" VerticalAlignment="Center"
                                IsHitTestVisible="False"
                                Content="{TemplateBinding SelectionBoxItem}"
                                ContentTemplate="{TemplateBinding SelectionBoxItemTemplate}"/>
              <Popup x:Name="PART_Popup" Placement="Bottom" AllowsTransparency="True" Focusable="False"
                     IsOpen="{TemplateBinding IsDropDownOpen}">
                <Border Background="White" BorderBrush="#CBD5E1" BorderThickness="1"
                        CornerRadius="6" Padding="4" Margin="0,2,0,0"
                        MinWidth="{TemplateBinding ActualWidth}"
                        MaxHeight="{TemplateBinding MaxDropDownHeight}">
                  <ScrollViewer VerticalScrollBarVisibility="Auto">
                    <ItemsPresenter KeyboardNavigation.DirectionalNavigation="Contained"/>
                  </ScrollViewer>
                </Border>
              </Popup>
            </Grid>
            <ControlTemplate.Triggers>
              <Trigger Property="IsEnabled" Value="False">
                <Setter Property="Foreground" Value="#94A3B8"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="PrimaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="20,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    CornerRadius="8" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#1D4ED8"/>
              </Trigger>
              <Trigger Property="IsPressed" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#1E40AF"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="SecondaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="20,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="#CBD5E1" BorderThickness="1"
                    CornerRadius="8" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#F1F5F9"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter Property="Opacity" Value="0.4"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Segment" TargetType="RadioButton">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="RadioButton">
            <Border x:Name="bd" Background="White" BorderBrush="#CBD5E1"
                    BorderThickness="1" CornerRadius="8" Padding="8,8">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#93C5FD"/>
              </Trigger>
              <Trigger Property="IsChecked" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#EFF6FF"/>
                <Setter TargetName="bd" Property="BorderBrush" Value="#2563EB"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.5"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="SmallButton" TargetType="Button" BasedOn="{StaticResource SecondaryButton}">
      <Setter Property="Height" Value="32"/>
      <Setter Property="Padding" Value="13,0"/>
      <Setter Property="Margin" Value="8,0,0,0"/>
    </Style>
    <Style x:Key="Check" TargetType="CheckBox">
      <Setter Property="Margin" Value="0,0,0,10"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="Foreground" Value="#1E293B"/>
    </Style>
    <Style TargetType="ListBox">
      <Setter Property="BorderThickness" Value="0"/>
      <Setter Property="ScrollViewer.HorizontalScrollBarVisibility" Value="Disabled"/>
    </Style>
    <Style TargetType="ListBoxItem">
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ListBoxItem">
            <Border x:Name="bd" Background="Transparent" CornerRadius="6" Padding="9,6">
              <ContentPresenter/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#F1F5F9"/>
              </Trigger>
              <Trigger Property="IsSelected" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#DBEAFE"/>
                <Setter Property="Foreground" Value="#1D4ED8"/>
                <Setter Property="FontWeight" Value="SemiBold"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style TargetType="DataGrid">
      <Setter Property="AutoGenerateColumns" Value="False"/>
      <Setter Property="CanUserAddRows" Value="False"/>
      <Setter Property="CanUserDeleteRows" Value="False"/>
      <Setter Property="CanUserSortColumns" Value="False"/>
      <Setter Property="CanUserResizeRows" Value="False"/>
      <Setter Property="HeadersVisibility" Value="Column"/>
      <Setter Property="SelectionMode" Value="Single"/>
      <Setter Property="GridLinesVisibility" Value="Horizontal"/>
      <Setter Property="HorizontalGridLinesBrush" Value="#E2E8F0"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="RowHeight" Value="32"/>
    </Style>
    <Style TargetType="DataGridColumnHeader">
      <Setter Property="Background" Value="#F8FAFC"/>
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="0,0,0,1"/>
    </Style>
    <Style TargetType="DataGridCell">
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="DataGridCell">
            <Border x:Name="bd" Background="Transparent" Padding="6,0">
              <ContentPresenter VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsSelected" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#DBEAFE"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style TargetType="TabItem">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="TabItem">
            <Border x:Name="bd" Background="White" BorderBrush="#CBD5E1"
                    BorderThickness="1" CornerRadius="8" Padding="12,8" Margin="5,0">
              <StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Badge}">
                  <TextBlock Style="{StaticResource BadgeText}"
                             Text="{Binding Tag, RelativeSource={RelativeSource TemplatedParent}}"/>
                </Border>
                <ContentPresenter x:Name="head" ContentSource="Header"
                                  VerticalAlignment="Center"
                                  TextElement.FontWeight="SemiBold"
                                  TextElement.Foreground="#334155"/>
              </StackPanel>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#93C5FD"/>
              </Trigger>
              <Trigger Property="IsSelected" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#EFF6FF"/>
                <Setter TargetName="bd" Property="BorderBrush" Value="#2563EB"/>
                <Setter TargetName="head" Property="TextElement.Foreground" Value="#1D4ED8"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style TargetType="TabControl">
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="TabControl">
            <Grid>
              <Grid.RowDefinitions>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="*"/>
              </Grid.RowDefinitions>
              <UniformGrid Rows="1" IsItemsHost="True" Margin="15,14,15,14"/>
              <Border Grid.Row="1" Margin="20,0">
                <ContentPresenter ContentSource="SelectedContent"/>
              </Border>
            </Grid>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>
<Grid><Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition Height="*"/><RowDefinition Height="Auto"/></Grid.RowDefinitions>
<Border Padding="24,16"><Border.Background><LinearGradientBrush StartPoint="0,0" EndPoint="1,0"><GradientStop Color="#1E3A8A" Offset="0"/><GradientStop Color="#2563EB" Offset="1"/></LinearGradientBrush></Border.Background>
<DockPanel><Border DockPanel.Dock="Left" Width="46" Height="46" CornerRadius="10" Background="#33FFFFFF" Margin="0,0,14,0"><Path Stroke="White" StrokeThickness="2.4" StrokeLineJoin="Round" StrokeStartLineCap="Round" StrokeEndLineCap="Round" HorizontalAlignment="Center" VerticalAlignment="Center" Data="M 10,0 L 0,0 L 0,22 L 16,22 L 16,6 Z M 10,0 L 10,6 L 16,6 M 8,10 L 8,17 M 5,14.5 L 8,17.5 L 11,14.5"/></Border>
<StackPanel VerticalAlignment="Center"><TextBlock Text="Exporter" FontSize="20" FontWeight="SemiBold" Foreground="White"/><TextBlock Text="Batch PDF and DWG export with saved naming profiles" Foreground="#DBEAFE" Margin="0,2,0,0"/></StackPanel></DockPanel></Border>
<TabControl x:Name="Tabs" Grid.Row="1">
<TabItem Tag="1" Header="Naming"><Grid><Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition Height="*"/></Grid.RowDefinitions><Border Style="{StaticResource Card}"><StackPanel><TextBlock Text="Naming profile" Style="{StaticResource CardTitle}" Margin="0,0,0,12"/><DockPanel><StackPanel DockPanel.Dock="Right" Orientation="Horizontal"><Button x:Name="SaveProfileButton" Content="Save" Style="{StaticResource SmallButton}"/><Button x:Name="NewProfileButton" Content="New" Style="{StaticResource SmallButton}"/><Button x:Name="DeleteProfileButton" Content="Delete" Style="{StaticResource SmallButton}"/><Button x:Name="ImportProfileButton" Content="Import" Style="{StaticResource SmallButton}"/><Button x:Name="ExportProfileButton" Content="Export" Style="{StaticResource SmallButton}"/></StackPanel><ComboBox x:Name="ProfileCombo"/></DockPanel></StackPanel></Border>
<Grid Grid.Row="1"><Grid.ColumnDefinitions><ColumnDefinition Width="270"/><ColumnDefinition Width="16"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions><Border Style="{StaticResource Card}"><DockPanel><TextBlock DockPanel.Dock="Top" Text="Available parameters" Style="{StaticResource CardTitle}" Margin="0,0,0,12"/><TextBox x:Name="ParamSearch" DockPanel.Dock="Top" Tag="Search parameters" Margin="0,0,0,8"/><ListBox x:Name="ParamList"/></DockPanel></Border>
<Border Style="{StaticResource Card}" Grid.Column="2"><Grid><Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition Height="*"/><RowDefinition Height="Auto"/></Grid.RowDefinitions><DockPanel Margin="0,0,0,12"><StackPanel DockPanel.Dock="Right" Orientation="Horizontal"><Button x:Name="AddParamButton" Content="Add" Style="{StaticResource SmallButton}"/><Button x:Name="RemoveParamButton" Content="Remove" Style="{StaticResource SmallButton}"/><Button x:Name="TopButton" Content="Top" Style="{StaticResource SmallButton}"/><Button x:Name="UpButton" Content="Up" Style="{StaticResource SmallButton}"/><Button x:Name="DownButton" Content="Down" Style="{StaticResource SmallButton}"/><Button x:Name="BottomButton" Content="Bottom" Style="{StaticResource SmallButton}"/><Button x:Name="RebuildButton" Content="Refresh" Style="{StaticResource SmallButton}"/></StackPanel><TextBlock Text="File name parts" Style="{StaticResource CardTitle}"/></DockPanel>
<DataGrid x:Name="BuilderGrid" Grid.Row="1" MinHeight="90"><DataGrid.Columns><DataGridTextColumn Header="Parameter" Width="170" IsReadOnly="True" Binding="{Binding Name}"/><DataGridTextColumn Header="Prefix" Width="85" Binding="{Binding Prefix}"/><DataGridTextColumn Header="Sample value" Width="*" IsReadOnly="True" Binding="{Binding Sample}"/><DataGridTextColumn Header="Suffix" Width="85" Binding="{Binding Suffix}"/><DataGridTextColumn Header="Separator" Width="85" Binding="{Binding Separator}"/></DataGrid.Columns></DataGrid>
<StackPanel Grid.Row="2" Margin="0,12,0,0"><TextBlock Text="Pattern" Style="{StaticResource Label}"/><TextBox x:Name="PatternBox" Text="{}{Project Number}-{Sheet Number}-{Current Revision}"/><Border Background="#F0FDF4" CornerRadius="6" Padding="10,8" Margin="0,10,0,0"><DockPanel><TextBlock x:Name="ProfileStatus" DockPanel.Dock="Right" Foreground="#166534" Margin="12,0,0,0"/><TextBlock x:Name="ResultText" Foreground="#166534" FontWeight="SemiBold" TextTrimming="CharacterEllipsis"/></DockPanel></Border></StackPanel></Grid></Border></Grid></Grid></TabItem>
<TabItem Tag="2" Header="Selection"><Border Style="{StaticResource Card}"><Grid><Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition Height="Auto"/><RowDefinition Height="*"/></Grid.RowDefinitions><DockPanel Margin="0,0,0,12"><TextBlock x:Name="CountText" DockPanel.Dock="Right" Foreground="#1D4ED8" FontWeight="SemiBold" VerticalAlignment="Center"/><TextBlock Text="Sheets to export" Style="{StaticResource CardTitle}"/></DockPanel><DockPanel Grid.Row="1" Margin="0,0,0,12"><StackPanel DockPanel.Dock="Right" Orientation="Horizontal"><Button x:Name="SelectAllButton" Content="Select all filtered" Style="{StaticResource SmallButton}"/><Button x:Name="ClearButton" Content="Clear all" Style="{StaticResource SmallButton}"/></StackPanel><TextBox x:Name="SearchBox" Tag="Search by number, name or file name"/></DockPanel>
<DataGrid x:Name="SheetGrid" Grid.Row="2"><DataGrid.Columns><DataGridTemplateColumn Width="44"><DataGridTemplateColumn.CellTemplate><DataTemplate><CheckBox IsChecked="{Binding Selected,Mode=TwoWay,UpdateSourceTrigger=PropertyChanged}" HorizontalAlignment="Center" VerticalAlignment="Center"/></DataTemplate></DataGridTemplateColumn.CellTemplate></DataGridTemplateColumn><DataGridTextColumn Header="Sheet number" Width="200" IsReadOnly="True" Binding="{Binding Number}"/><DataGridTextColumn Header="Sheet name" Width="*" IsReadOnly="True" Binding="{Binding Name}"/><DataGridTextColumn Header="Output file name" Width="*" IsReadOnly="True" Binding="{Binding File}"/></DataGrid.Columns></DataGrid></Grid></Border></TabItem>
<TabItem Tag="3" Header="Format"><ScrollViewer VerticalScrollBarVisibility="Auto"><Grid><Grid.ColumnDefinitions><ColumnDefinition Width="*"/><ColumnDefinition Width="16"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions><Border Style="{StaticResource Card}"><StackPanel><DockPanel Margin="0,0,0,14"><CheckBox x:Name="PdfCheck" DockPanel.Dock="Right" Content="Export PDF" IsChecked="True" FontWeight="SemiBold" VerticalContentAlignment="Center"/><TextBlock Text="PDF" Style="{StaticResource CardTitle}"/></DockPanel><StackPanel x:Name="PdfPanel" IsEnabled="{Binding IsChecked, ElementName=PdfCheck}">
<Grid Margin="0,0,0,12"><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="14"/><ColumnDefinition/></Grid.ColumnDefinitions><StackPanel Grid.Column="0"><TextBlock Text="Paper placement" Style="{StaticResource Label}"/><Grid><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="10"/><ColumnDefinition/></Grid.ColumnDefinitions><RadioButton x:Name="Center" Grid.Column="0" GroupName="Place" Style="{StaticResource Segment}" Content="Center" IsChecked="True"/><RadioButton x:Name="Offset" Grid.Column="2" GroupName="Place" Style="{StaticResource Segment}" Content="Offset"/></Grid></StackPanel><StackPanel Grid.Column="2"><TextBlock Text="Zoom" Style="{StaticResource Label}"/><Grid><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="10"/><ColumnDefinition/></Grid.ColumnDefinitions><RadioButton x:Name="Fit" Grid.Column="0" GroupName="ZoomGroup" Style="{StaticResource Segment}" Content="Fit to page" IsChecked="True"/><RadioButton x:Name="Zoom" Grid.Column="2" GroupName="ZoomGroup" Style="{StaticResource Segment}" Content="Zoom %"/></Grid></StackPanel></Grid>
<Grid Margin="0,0,0,12"><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="14"/><ColumnDefinition/><ColumnDefinition Width="14"/><ColumnDefinition/></Grid.ColumnDefinitions><StackPanel Grid.Column="0" IsEnabled="{Binding IsChecked, ElementName=Offset}"><TextBlock Text="Offset X (mm)" Style="{StaticResource Label}"/><TextBox x:Name="XOff" Text="0"/></StackPanel><StackPanel Grid.Column="2" IsEnabled="{Binding IsChecked, ElementName=Offset}"><TextBlock Text="Offset Y (mm)" Style="{StaticResource Label}"/><TextBox x:Name="YOff" Text="0"/></StackPanel><StackPanel Grid.Column="4" IsEnabled="{Binding IsChecked, ElementName=Zoom}"><TextBlock Text="Zoom (%)" Style="{StaticResource Label}"/><TextBox x:Name="ZoomPct" Text="100"/></StackPanel></Grid>
<Grid Margin="0,0,0,12"><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="14"/><ColumnDefinition/></Grid.ColumnDefinitions><StackPanel Grid.Column="0"><TextBlock Text="Hidden line views" Style="{StaticResource Label}"/><Grid><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="10"/><ColumnDefinition/></Grid.ColumnDefinitions><RadioButton x:Name="Vector" Grid.Column="0" GroupName="Render" Style="{StaticResource Segment}" Content="Vector" IsChecked="True"/><RadioButton x:Name="Raster" Grid.Column="2" GroupName="Render" Style="{StaticResource Segment}" Content="Raster"/></Grid></StackPanel><StackPanel Grid.Column="2"><TextBlock Text="Files" Style="{StaticResource Label}"/><Grid><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="10"/><ColumnDefinition/></Grid.ColumnDefinitions><RadioButton x:Name="Separate" Grid.Column="0" GroupName="FileMode" Style="{StaticResource Segment}" Content="Separate" IsChecked="True"/><RadioButton x:Name="Combine" Grid.Column="2" GroupName="FileMode" Style="{StaticResource Segment}" Content="Combined"/></Grid></StackPanel></Grid>
<Grid Margin="0,0,0,12"><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="14"/><ColumnDefinition/></Grid.ColumnDefinitions><StackPanel Grid.Column="0"><TextBlock Text="Raster quality" Style="{StaticResource Label}"/><ComboBox x:Name="Quality" SelectedIndex="1"><ComboBoxItem Content="Low"/><ComboBoxItem Content="Medium"/><ComboBoxItem Content="High"/></ComboBox></StackPanel><StackPanel Grid.Column="2"><TextBlock Text="Colors" Style="{StaticResource Label}"/><ComboBox x:Name="Colors" SelectedIndex="0"><ComboBoxItem Content="Color"/><ComboBoxItem Content="Gray Scale"/><ComboBoxItem Content="Black Line"/></ComboBox></StackPanel></Grid>
<TextBlock Text="Options" Style="{StaticResource Label}" Margin="0,2,0,8"/><Grid><Grid.ColumnDefinitions><ColumnDefinition Width="*"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions><StackPanel><CheckBox x:Name="Blue" Style="{StaticResource Check}" Content="View links in blue" IsChecked="True"/><CheckBox x:Name="Ref" Style="{StaticResource Check}" Content="Hide ref./work planes" IsChecked="True"/><CheckBox x:Name="Tags" Style="{StaticResource Check}" Content="Hide unreferenced view tags" IsChecked="True"/><CheckBox x:Name="Scopes" Style="{StaticResource Check}" Content="Hide scope boxes" IsChecked="True"/></StackPanel><StackPanel Grid.Column="1"><CheckBox x:Name="Crops" Style="{StaticResource Check}" Content="Hide crop boundaries" IsChecked="True"/><CheckBox x:Name="Half" Style="{StaticResource Check}" Content="Halftone as thin lines"/><CheckBox x:Name="Mask" Style="{StaticResource Check}" Content="Mask coincident lines"/></StackPanel></Grid><TextBlock Style="{StaticResource Hint}" Margin="0,2,0,0" Text="Each PDF page uses its sheet's own size and orientation."/></StackPanel></StackPanel></Border>
<StackPanel Grid.Column="2"><Border Style="{StaticResource Card}"><StackPanel><DockPanel Margin="0,0,0,14"><CheckBox x:Name="DwgCheck" DockPanel.Dock="Right" Content="Export DWG" IsChecked="True" FontWeight="SemiBold" VerticalContentAlignment="Center"/><TextBlock Text="DWG" Style="{StaticResource CardTitle}"/></DockPanel><StackPanel x:Name="DwgPanel" IsEnabled="{Binding IsChecked, ElementName=DwgCheck}"><TextBlock Text="Revit export setup" Style="{StaticResource Label}"/><ComboBox x:Name="Setup"/><TextBlock Style="{StaticResource Hint}" Margin="0,5,0,14" Text="Layers, lineweights and text styles come from this setup. Edit it in Revit under Export, DWG."/><CheckBox x:Name="Overwrite" Style="{StaticResource Check}" Content="Overwrite existing DWG files" IsChecked="True"/><CheckBox x:Name="Merged" Style="{StaticResource Check}" Content="Export views and links as external references (set by the setup)" IsEnabled="False" Opacity="0.6"/><CheckBox x:Name="OLE" Style="{StaticResource Check}" Content="Convert raster images to OLE objects" IsChecked="True"/><CheckBox x:Name="DeleteRaster" Style="{StaticResource Check}" Content="Delete source images after verified conversion" IsEnabled="{Binding IsChecked, ElementName=OLE}"/><Border Background="#EFF6FF" CornerRadius="6" Padding="10,8" Margin="0,4,0,0"><TextBlock TextWrapping="Wrap" Foreground="#1E3A8A" FontSize="11.5" Text="AutoCAD opens once, and only for sheets that contain images. Sheets without images skip it."/></Border></StackPanel></StackPanel></Border>
<Border Style="{StaticResource Card}"><StackPanel><TextBlock Text="File names" Style="{StaticResource CardTitle}" Margin="0,0,0,12"/><CheckBox x:Name="UnicodeClean" Style="{StaticResource Check}" Content="Remove Unicode control characters from file names" IsChecked="True" ToolTip="Used for PDF and DWG. The Revit sheet number is not changed."/></StackPanel></Border></StackPanel></Grid></ScrollViewer></TabItem>
<TabItem Tag="4" Header="Create"><Grid><Grid.ColumnDefinitions><ColumnDefinition Width="*"/><ColumnDefinition Width="16"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions><Border Style="{StaticResource Card}" VerticalAlignment="Top"><StackPanel><TextBlock Text="Output folder" Style="{StaticResource CardTitle}" Margin="0,0,0,12"/><DockPanel Margin="0,0,0,14"><Button x:Name="BrowseButton" Content="Browse" Style="{StaticResource SmallButton}" DockPanel.Dock="Right"/><TextBox x:Name="FolderBox" Tag="Choose a folder"/></DockPanel><TextBlock Text="Folder layout" Style="{StaticResource Label}"/><Grid><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="10"/><ColumnDefinition/></Grid.ColumnDefinitions><RadioButton x:Name="SubfoldersRadio" Grid.Column="0" GroupName="O" Style="{StaticResource Segment}" Content="PDF and DWG subfolders" IsChecked="True"/><RadioButton x:Name="SameFolderRadio" Grid.Column="2" GroupName="O" Style="{StaticResource Segment}" Content="Same folder"/></Grid></StackPanel></Border><Border Style="{StaticResource Card}" Grid.Column="2" VerticalAlignment="Top"><StackPanel><TextBlock Text="Ready to export" Style="{StaticResource CardTitle}" Margin="0,0,0,12"/><Grid><Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition Height="Auto"/><RowDefinition Height="Auto"/><RowDefinition Height="Auto"/><RowDefinition Height="Auto"/></Grid.RowDefinitions><Grid.ColumnDefinitions><ColumnDefinition Width="110"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions><TextBlock Grid.Row="0" Text="Sheets" Foreground="#64748B" Margin="0,7"/><TextBlock x:Name="SumSheets" Grid.Row="0" Grid.Column="1" FontWeight="SemiBold" Margin="0,7" TextTrimming="CharacterEllipsis"/><TextBlock Grid.Row="1" Text="Naming" Foreground="#64748B" Margin="0,7"/><TextBlock x:Name="SumNaming" Grid.Row="1" Grid.Column="1" FontWeight="SemiBold" Margin="0,7" TextTrimming="CharacterEllipsis"/><TextBlock Grid.Row="2" Text="PDF" Foreground="#64748B" Margin="0,7"/><TextBlock x:Name="SumPdf" Grid.Row="2" Grid.Column="1" FontWeight="SemiBold" Margin="0,7" TextTrimming="CharacterEllipsis"/><TextBlock Grid.Row="3" Text="DWG" Foreground="#64748B" Margin="0,7"/><TextBlock x:Name="SumDwg" Grid.Row="3" Grid.Column="1" FontWeight="SemiBold" Margin="0,7" TextTrimming="CharacterEllipsis"/><TextBlock Grid.Row="4" Text="Images" Foreground="#64748B" Margin="0,7"/><TextBlock x:Name="SumImages" Grid.Row="4" Grid.Column="1" FontWeight="SemiBold" Margin="0,7" TextTrimming="CharacterEllipsis"/></Grid></StackPanel></Border></Grid></TabItem>
</TabControl>
<Border Grid.Row="2" Background="White" BorderBrush="#E2E8F0" BorderThickness="0,1,0,0" Padding="20,14"><DockPanel><StackPanel DockPanel.Dock="Right" Orientation="Horizontal"><Button x:Name="BackButton" Content="Back" Style="{StaticResource SecondaryButton}" Margin="0,0,10,0"/><Button x:Name="CancelButton" Content="Cancel" Style="{StaticResource SecondaryButton}" Margin="0,0,10,0" IsCancel="True"/><Button x:Name="NextButton" Content="Next" Style="{StaticResource PrimaryButton}"/></StackPanel><TextBlock x:Name="HintText" VerticalAlignment="Center" TextWrapping="Wrap" Foreground="#64748B" FontSize="11" Margin="0,0,16,0"/></DockPanel></Border></Grid></Window>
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
        self.SheetGrid.AddHandler(ButtonBase.ClickEvent,RoutedEventHandler(lambda s,e:self.show_count()))
        self.MaxHeight=max(self.MinHeight,SystemParameters.WorkArea.Height)
        self.SelectAllButton.Click+=self.all;self.ClearButton.Click+=self.clear;self.BrowseButton.Click+=self.browse
        self.AddParamButton.Click+=self.add_part;self.RemoveParamButton.Click+=self.remove_part
        self.TopButton.Click+=lambda s,e:self.move_part('top');self.UpButton.Click+=lambda s,e:self.move_part('up');self.DownButton.Click+=lambda s,e:self.move_part('down');self.BottomButton.Click+=lambda s,e:self.move_part('bottom');self.RebuildButton.Click+=lambda s,e:self.rebuild()
        self.ProfileCombo.SelectionChanged+=self.profile_changed;self.SaveProfileButton.Click+=self.save_profile;self.NewProfileButton.Click+=self.new_profile;self.DeleteProfileButton.Click+=self.delete_profile
        self.ImportProfileButton.Click+=self.import_profile;self.ExportProfileButton.Click+=self.export_profile
        self.BackButton.Click+=lambda s,e:self.move(-1);self.NextButton.Click+=self.next;self.CancelButton.Click+=lambda s,e:self.Close();self.Tabs.SelectionChanged+=lambda s,e:self.sync()
        self.load_params();self.reload_profile('Default');self.files();self.setup_changed(None,None);self.sync()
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
    def show_count(self):self.CountText.Text='{} of {} selected'.format(sum(1 for r in self.rows if r.Selected),len(self.rows))
    def files(self,s=None,e=None):
        clean=bool(self.UnicodeClean.IsChecked)
        for r in self.rows:r.File=filename(r.Sheet,self.PatternBox.Text or '{Sheet Number}',clean)
        self.ResultText.Text='Result: '+self.rows[0].File if self.rows else ''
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
        self.SheetGrid.Items.Refresh();self.show_count()
    def clear(self,s,e):
        for r in self.rows:r.Selected=False
        self.search(None,None);self.show_count()
    def browse(self,s,e):
        x=forms.pick_folder()
        if x:self.FolderBox.Text=x
    def move(self,d):self.Tabs.SelectedIndex=max(0,min(3,self.Tabs.SelectedIndex+d))
    def sync(self):
        i=self.Tabs.SelectedIndex
        if i<0:return
        self.BackButton.IsEnabled=i>0;self.NextButton.Content='Export' if i==3 else 'Next'
        self.HintText.Text=['Profiles are saved on this computer and can be shared with Import and Export.','File names use the profile from step 1.','Image conversion needs AutoCAD with the Raster2OLE command.','A progress bar with Cancel is shown during the DWG export. The summary reports Revit and AutoCAD time.'][i]
        self.show_count()
        if i==3:
            dwg=bool(self.DwgCheck.IsChecked)
            self.SumSheets.Text=str(sum(1 for r in self.rows if r.Selected));self.SumNaming.Text=self.PatternBox.Text
            self.SumPdf.Text=('Combined file' if self.Combine.IsChecked else 'Separate files')+(', raster' if self.Raster.IsChecked else ', vector') if self.PdfCheck.IsChecked else 'Off'
            self.SumDwg.Text=str(self.Setup.SelectedItem or 'No setup found') if dwg else 'Off'
            self.SumImages.Text=('Convert to OLE' if self.OLE.IsChecked else 'Keep as linked images') if dwg else 'Off'
    def next(self,s,e):
        i=self.Tabs.SelectedIndex
        if i==1 and not any(r.Selected for r in self.rows):return forms.alert('Select sheets.')
        if i==2 and not(self.PdfCheck.IsChecked or self.DwgCheck.IsChecked):return forms.alert('Select PDF or DWG.')
        if i==2 and self.PdfCheck.IsChecked:
            if self.Offset.IsChecked and (number(self.XOff.Text) is None or number(self.YOff.Text) is None):return forms.alert('Enter the paper offsets as numbers.')
            if self.Zoom.IsChecked and not 1<=(number(self.ZoomPct.Text) or 0)<=1000:return forms.alert('Enter a zoom between 1 and 1000 %.')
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
            o=pdf_options(u)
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
