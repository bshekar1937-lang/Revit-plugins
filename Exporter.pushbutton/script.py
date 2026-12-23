# -*- coding: utf-8 -*-
import os, re, json, time, shutil, tempfile, traceback, unicodedata, clr
clr.AddReference('System'); clr.AddReference('PresentationFramework'); clr.AddReference('PresentationCore'); clr.AddReference('WindowsBase')
from System import Action, Activator, Type, Array, Object
from System.IO import File as IOFile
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

# Export settings that only add weight to a DWG. None of them changes the
# visible model lines, text, dimensions or hatches.
LIGHT_OPTIONS=(('HideReferencePlane',True),('HideScopeBox',True),('HideUnreferenceViewTags',True),('ExportingAreas',False),('PreserveCoincidentLines',False))

def light_options(op):
    for n,v in LIGHT_OPTIONS:
        try:setattr(op,n,v)
        except Exception as e:log.debug('Light DWG: {} not set: {}'.format(n,e))

def deliver(src,folder,skip=()):
    """Copy one sheet's finished files from its work folder to the output folder."""
    for n in sorted(os.listdir(src)):
        p=os.path.join(src,n)
        if n.lower().endswith(('.bak','.dwl','.dwl2')) or p in skip:continue
        for k in range(5):
            try:IOFile.Copy(p,os.path.join(folder,n),True);break
            except Exception:
                if k==4:raise
                time.sleep(.3)  # AutoCAD can hold a closed file for a moment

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

def hide_heavy(sheets,links,cad,errs):
    """Hide linked models / CAD in the sheets' views. Returns the open
    TransactionGroup; the caller MUST roll it back after the export."""
    g=TransactionGroup(doc,'Exporter: temporary view changes');g.Start();tx=None
    try:
        tx=Transaction(doc,'Exporter: hide links');tx.Start();rvt=ElementId(BuiltInCategory.OST_RvtLinks);seen=set();failed=[]
        for s in sheets:
            for vid in s.GetAllPlacedViews():
                if vid in seen:continue
                seen.add(vid);v=doc.GetElement(vid)
                try:
                    do_links=links and v.CanCategoryBeHidden(rvt) and not v.GetCategoryHidden(rvt)
                    do_cad=cad and v.ViewType!=ViewType.Legend and not v.AreImportCategoriesHidden
                    if not(do_links or do_cad):continue
                    if doc.IsWorkshared and WorksharingUtils.GetCheckoutStatus(doc,vid)==CheckoutStatus.OwnedByOtherUser:failed.append(v.Name);continue
                    # A template would lock these settings. The view keeps its look when detached.
                    if v.ViewTemplateId!=ElementId.InvalidElementId:v.ViewTemplateId=ElementId.InvalidElementId
                    if do_links:v.SetCategoryHidden(rvt,True)
                    if do_cad:v.AreImportCategoriesHidden=True
                except Exception as e:log.debug('{}: {}'.format(vid,e));failed.append(v.Name if v else str(vid))
        if tx.Commit()!=TransactionStatus.Committed:raise Exception('Revit rejected the temporary view changes')
        if failed:errs.append('Links/CAD could not be left out of {} view(s): {}'.format(len(failed),', '.join(failed[:3])))
        return g
    except:
        if tx and tx.HasStarted() and not tx.HasEnded():tx.RollBack()
        g.RollBack();raise

def export_dwgs(u,folder,op,errs):
    """Revit exports every sheet first, then AutoCAD handles only those with images.

    With image conversion on, each sheet is exported to its own local work
    folder. The files found there show exactly whether the DWG has images, and
    AutoCAD opens and saves on the local disk instead of a network folder.
    """
    r=dict(created=0,existing=0,skipped=0,found=0,converted=0,deleted=0,kept=0,revit=0.0,acad=0.0,cancelled=False,slow=[])
    clean=bool(u.UnicodeClean.IsChecked);use_ole=bool(u.OLE.IsChecked);delete=bool(u.DeleteRaster.IsChecked);overwrite=bool(u.Overwrite.IsChecked)
    if u.Light.IsChecked:light_options(op)
    work=tempfile.mkdtemp(prefix='exp') if use_ole else None
    try:_export_dwgs(u,folder,op,errs,r,clean,delete,overwrite,work)
    finally:
        if work:shutil.rmtree(work,ignore_errors=True)
    return r

def _revit_export(u,folder,op,errs,r,clean,overwrite,work):
    """Revit part. Returns the DWGs that need AutoCAD."""
    jobs=[];total=len(u.selected)
    with forms.ProgressBar(title='Exporting DWG {value} of {max_value}',cancellable=True) as pb:
        for i,s in enumerate(u.selected):
            if pb.cancelled:r['cancelled']=True;break
            pb.update_progress(i+1,total)
            try:
                n=filename(s,u.PatternBox.Text,clean)
                if os.path.isfile(os.path.join(folder,n+'.dwg')) and not overwrite:r['existing']+=1;continue
                out=folder
                if work:out=os.path.join(work,str(i));os.mkdir(out)
                ids=List[ElementId]();ids.Add(s.Id);t0=time.time();ok=doc.Export(out,n,ids,op)
                r['slow'].append((time.time()-t0,s.SheetNumber))
                if not ok:errs.append('{}: Revit did not export the DWG.'.format(s.SheetNumber));continue
                if work and any(x.lower().endswith(IMAGE_EXT) for x in os.listdir(out)):
                    jobs.append((s.SheetNumber,out,n+'.dwg'));continue
                if work:deliver(out,folder);r['skipped']+=1
                r['created']+=1
            except Exception as e:errs.append('{}: {}'.format(s.SheetNumber,e))
    return jobs

def _export_dwgs(u,folder,op,errs,r,clean,delete,overwrite,work):
    st=time.time();group=None;links=bool(u.NoLinks.IsChecked);cad=bool(u.NoCad.IsChecked)
    if links or cad:
        try:group=hide_heavy(u.selected,links,cad,errs)
        except Exception as e:errs.append('Links/CAD were not left out: {}'.format(e))
    try:jobs=_revit_export(u,folder,op,errs,r,clean,overwrite,work)
    finally:
        if group:group.RollBack()
    r['revit']=time.time()-st
    if not jobs:return
    st=time.time();cad=AcadSession();stop=''
    if r['cancelled']:stop='Cancelled'
    left=0
    try:
        with forms.ProgressBar(title='Converting images {value} of {max_value}',cancellable=True) as pb:
            for i,(number,out,name) in enumerate(jobs):
                if not stop and pb.cancelled:r['cancelled']=True;stop='Cancelled'
                pb.update_progress(i+1,len(jobs));done=();b=0
                if not stop:
                    try:
                        a,b=cad.convert(os.path.join(out,name));r['found']+=a;r['converted']+=b
                    except AcadStartError as e:stop=str(e)
                    except Exception as e:errs.append('{}: {}'.format(number,e))
                if stop:left+=1
                # The DWG is delivered even when its images were not converted.
                try:
                    if delete and b:
                        files=os.listdir(out);images=[os.path.join(out,x) for x in files if x.lower().endswith(IMAGE_EXT)]
                        # Views exported as separate DWGs may still use the images.
                        if any(x.lower().endswith('.dwg') and x.lower()!=name.lower() for x in files):r['kept']+=len(images)
                        else:done=images
                    deliver(out,folder,done);r['created']+=1;r['deleted']+=len(done)
                except Exception as e:errs.append('{}: {}'.format(number,e))
    finally:cad.quit()
    if left:errs.append('{}: images were not converted in {} DWG file(s).'.format(stop,left))
    r['acad']=time.time()-st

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

# Dialog layout: ui.xaml, in the same folder as this script.
XAML=script.get_bundle_file('ui.xaml')

class W(forms.WPFWindow):
    def __init__(self,ss,setups):
        self.rows=[Row(s) for s in ss];self.result=False;self.profiles=load_profiles();self.parts=[]
        self.params=[]
        forms.WPFWindow.__init__(self,XAML)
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
    pc=0;r=None;errs=[];pt=time.time()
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
    pt=time.time()-pt
    if u.DwgCheck.IsChecked:
        try:op=DWGExportOptions.GetPredefinedOptions(doc,str(u.Setup.SelectedItem))
        except Exception as e:op=None;errs.append('DWG setup: '+str(e))
        if op:r=export_dwgs(u,dd,op,errs)
    msg='PDF files created: {}\nDWG files created: {}'.format(pc,r['created'] if r else 0)
    if u.PdfCheck.IsChecked:msg+='\nPDF time: {:.0f} s'.format(pt)
    if r:
        msg+='\nExisting DWG files kept: {}\nDWG files without images (AutoCAD skipped): {}\nRaster images detected: {}\nRaster images converted to OLE: {}\nRaster source files deleted: {}'.format(r['existing'],r['skipped'],r['found'],r['converted'],r['deleted'])
        if r['kept']:msg+='\nRaster source files kept (used by linked view DWGs): {}'.format(r['kept'])
        msg+='\nDWG time: Revit export {:.0f} s, AutoCAD {:.0f} s'.format(r['revit'],r['acad'])
        if r['slow']:msg+='\nSlowest sheets in Revit: '+', '.join('{} ({:.0f} s)'.format(n,x) for x,n in sorted(r['slow'],reverse=True)[:3])
        if r['cancelled']:msg+='\nCancelled before all sheets were processed.'
    msg+='\nErrors: {}'.format(len(errs))
    if errs:msg+='\n\nDetails:\n'+'\n'.join('- '+x for x in errs[:10])
    forms.alert(msg,title='Exporter')
try:
    if XAML and os.path.isfile(XAML):run()
    else:forms.alert('ui.xaml was not found. Put it in the same folder as script.py.',title='Exporter')
except Exception:
    x=traceback.format_exc();log.error(x);forms.alert(x,title='Exporter Error')
