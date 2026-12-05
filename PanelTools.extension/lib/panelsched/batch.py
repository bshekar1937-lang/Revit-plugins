# -*- coding: utf-8 -*-
# =============================================================================
# BATCH EXPORT - PDF, DWG and PRINT from Revit models without opening them
# on screen
# -----------------------------------------------------------------------------
#   1. Pick the models: ACC cloud models or .rvt files (one or many).
#   2. Links: a tick list of the first model's links. Ticked links are
#      loaded (ACC links from ACC), unticked ones unloaded, in every model
#      - only in memory, the file is never saved. Remembered for next time.
#   3. Sheet sets: pick from the sets saved in the first model (or "all
#      sheets"). The same set names are used in every model.
#   4. Options: PDF (one file per sheet or one per sheet set), DWG (your
#      saved DWG export setup), PRINT (printer + saved print setting +
#      copies), output folder. Tick any mix of the three.
#   5. Every model is opened in the background (detached from central,
#      all worksets open, links not loaded), exported, and closed WITHOUT
#      saving. Models already open in Revit are used as they are.
#
# Printing: each sheet is sent to the printer in sheet-number order, using
# the print setting you pick (paper size, orientation, zoom, colour are in
# that setting - make one per paper size in Revit's Print Setup and save it
# in the model). "(Model's current print setting)" uses whatever the model
# has. The printer must be installed on this PC.
#
# QUICK PRINT button (quick_print): pick the model(s), one confirmation,
# printed - links, printer / print setting / copies / sheet sets as last
# used here ("Change settings" on the confirmation to
# pick others; with no sheet set remembered it prints all sheets).
#
# Output:  <folder>\<model>\PDF\<file name pattern>.pdf
#          <folder>\<model>\DWG\<file name pattern>.dwg
# A report lists every model, sheet set and file, and anything that failed.
# Your choices are remembered for next time. Nothing in the models is
# changed. Revit 2024 (PDF export needs Revit 2022 or later), pyRevit.
# =============================================================================

import os
import re
import shutil
import time
import uuid

from Autodesk.Revit import DB
from pyrevit import HOST_APP, forms, revit, script

VERSION = u"v18 2026-12-05"        # shown in every window title
TITLE = u"JR Tools - Batch Export / Print - " + VERSION
QP_TITLE = u"JR Tools - Quick Print - " + VERSION
PRINT_CURRENT = u"(Model's current print setting)"

# PDF / DWG file names: any sheet or project information parameter in {}.
# e.g. {Sheet Number}-{Current Revision}  ->  R04H04-...-FR-11102-T0
# Changed in the export dialog (remembered); this is the first default.
DEFAULT_NAME_PATTERN = u"{Sheet Number}-{Current Revision}"
NAME_PATTERN = [DEFAULT_NAME_PATTERN]

# ACC cloud links are loaded straight from ACC. Searching the PC's folders
# for local copies of link files is slow on Autodesk Docs folders - off.
SEARCH_LOCAL_COPIES = False
CLOUD_PREFIX = u"ACC|"      # cloud model entry: ACC|name|region|project|model
SOURCE_FILES = u"Model files (.rvt on this PC / ACCDocs)"
SOURCE_CLOUD = u"ACC cloud models - opened from ACC, links load from ACC"
CLOUD_PASTE = u"Paste an ACC link (new model)"
CLOUD_SAVED = u"Choose from ACC models used before"
CLOUD_CACHE = u"ACC models opened on this PC before"
GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                     r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
# ACC data regions tried in this order when a link is resolved
CLOUD_REGIONS = [u"US", u"EMEA", u"AUS", u"CAN", u"DEU", u"IND", u"JPN",
                 u"GBR"]
ALL_SHEETS = u"(All sheets in the model)"
# Fast export: all sheets of a set in ONE PDF call and ONE DWG call (into a
# temporary folder), then renamed to the file name pattern. Sheets that
# cannot be matched to a file are exported one by one as before.
FAST_EXPORT = True
DWG_DEFAULT = u"(Revit default DWG settings)"
PDF_PER_SHEET = u"One PDF per sheet"
PDF_PER_SET = u"One combined PDF per sheet set"

output = script.get_output()


def bind():
    global output
    output = script.get_output()


# =============================================================================
# Helpers
# =============================================================================
def safe_name(text):
    return re.sub(r'[\\/:*?"<>|]+', u"_", text or u"").strip() or u"unnamed"


def model_path(path):
    return DB.ModelPathUtils.ConvertUserVisiblePathToModelPath(path)


def element_name(element):
    try:
        return element.Name
    except Exception:
        return DB.Element.Name.GetValue(element)


def app():
    try:
        return revit.doc.Application
    except Exception:
        return HOST_APP.app


def is_cloud(path):
    return path.startswith(CLOUD_PREFIX)


def cloud_parts(path):
    """ACC|name|region|project guid|model guid -> (name, region, p, m)"""
    parts = path.split(u"|")
    return parts[1], parts[2], parts[3], parts[4]


def model_name(path):
    if is_cloud(path):
        return cloud_parts(path)[0]
    return os.path.splitext(os.path.basename(path))[0]


def doc_key(path):
    if is_cloud(path):
        return u"acc:" + cloud_parts(path)[3].lower()
    return os.path.normcase(os.path.abspath(path))


def cloud_entry(open_doc):
    """ACC entry for a cloud model open in Revit, or None."""
    try:
        if not open_doc.IsModelInCloud or open_doc.IsLinked:
            return None
        cloud = open_doc.GetCloudModelPath()
        return u"|".join([u"ACC", open_doc.Title.replace(u"|", u"_"),
                          u"{}".format(cloud.Region),
                          u"{}".format(cloud.GetProjectGUID()),
                          u"{}".format(cloud.GetModelGUID())])
    except Exception:
        return None


def saved_cloud_models():
    """Cloud models remembered here, plus any cloud model open in Revit
    now (open a model once from Revit Home and it is added)."""
    config = script.get_config()
    entries = [e for e in (config.get_option("cloud_models", u"") or u"")
               .split(u";;") if is_cloud(e) and len(e.split(u"|")) == 5]
    known = set(doc_key(e) for e in entries)
    try:
        for open_doc in app().Documents:
            entry = cloud_entry(open_doc)
            if entry and doc_key(entry) not in known:
                entries.append(entry)
                known.add(doc_key(entry))
    except Exception:
        pass
    config.cloud_models = u";;".join(entries)
    script.save_config()
    return sorted(entries, key=lambda e: cloud_parts(e)[0].lower())


def revit_version():
    try:
        return u"{} ({})".format(app().VersionName, app().VersionBuild)
    except Exception:
        return u"?"


def cache_folders():
    """Revit's own cloud model cache folders on this PC (newest Revit
    version first). Revit fills them whenever an ACC model is opened."""
    base = os.path.join(os.environ.get("LOCALAPPDATA", u""), u"Autodesk",
                        u"Revit")
    found = []
    try:
        current = u"{}".format(app().VersionNumber)
    except Exception:
        current = u""
    try:
        names = sorted(os.listdir(base), reverse=True)
    except Exception:
        return found
    names.sort(key=lambda n: 0 if current and current in n else 1)
    for name in names:
        folder = os.path.join(base, name, u"CollaborationCache")
        if os.path.isdir(folder):
            found.append(folder)
    return found


def cached_model_name(path):
    """Model name from the cached file's central path (cloud path such as
    'Autodesk Docs://Project/Model.rvt'); None when not readable."""
    try:
        central = DB.BasicFileInfo.Extract(path).CentralPath or u""
    except Exception:
        return None
    last = central.replace(u"\\", u"/").rstrip(u"/").split(u"/")[-1]
    if last.lower().endswith(u".rvt"):
        last = last[:-4]
    return last or None


def cached_cloud_models():
    """ACC models this PC has opened: ...\\CollaborationCache\\<user>\\
    <project guid>\\<model guid>.rvt -> cloud entries (region found when
    the model is opened). Read-only."""
    entries, seen = [], set()
    for root in cache_folders():
        try:
            users = os.listdir(root)
        except Exception:
            continue
        for user in users:
            user_dir = os.path.join(root, user)
            if not os.path.isdir(user_dir):
                continue
            for project in os.listdir(user_dir):
                project_dir = os.path.join(user_dir, project)
                if not GUID_RE.match(project) or \
                        not os.path.isdir(project_dir):
                    continue
                for file_name in os.listdir(project_dir):
                    model = file_name[:-4]
                    if not file_name.lower().endswith(u".rvt") or \
                            not GUID_RE.match(model) or \
                            model.lower() in seen:
                        continue
                    seen.add(model.lower())
                    name = cached_model_name(
                        os.path.join(project_dir, file_name)) or \
                        u"Model " + model[:8]
                    entries.append(u"|".join([u"ACC", name.replace(u"|", u"_"),
                                              u"?", project, model]))
    return sorted(entries, key=lambda e: cloud_parts(e)[0].lower())


def open_docs_by_path():
    found = {}
    try:
        for open_doc in app().Documents:
            try:
                entry = cloud_entry(open_doc)
                if entry:
                    found[doc_key(entry)] = open_doc
                elif open_doc.PathName:
                    found[os.path.normcase(os.path.abspath(
                        open_doc.PathName))] = open_doc
            except Exception:
                pass
    except Exception:
        pass
    return found


def open_background(path, keep_links=False):
    """Open a model without UI, detached from central. Links are skipped
    at open where this Revit supports it (OpenOptions.DoNotLoadLinks);
    otherwise they open as saved and apply_links sorts them out after."""
    options = DB.OpenOptions()
    if not keep_links:
        try:
            options.DoNotLoadLinks = True
        except Exception:
            pass                    # not in this Revit version - fine
    try:
        options.Audit = False
    except Exception:
        pass
    if is_cloud(path):
        from System import Guid
        name, region, project, model = cloud_parts(path)
        regions = [r for r in CLOUD_REGIONS if r != region]
        if region != u"?":
            regions.insert(0, region)       # known region first
        last_error = None
        for try_region in regions:
            try:
                where = DB.ModelPathUtils.ConvertCloudGUIDsToCloudPath(
                    try_region, Guid(project), Guid(model))
            except Exception as error:
                last_error = error
                continue
            detached = DB.OpenOptions()
            if not keep_links:
                try:
                    detached.DoNotLoadLinks = True
                except Exception:
                    pass
            detached.DetachFromCentralOption = \
                DB.DetachFromCentralOption.DetachAndPreserveWorksets
            detached.SetOpenWorksetsConfiguration(DB.WorksetConfiguration(
                DB.WorksetConfigurationOption.OpenAllWorksets))
            for opts in (detached, options):    # options: not workshared
                try:
                    opened_doc = app().OpenDocumentFile(where, opts)
                    if try_region != region:
                        remember_cloud(u"|".join([u"ACC", name, try_region,
                                                  project, model]))
                    return opened_doc
                except Exception as error:
                    last_error = error
        raise Exception(u"could not open '{}' from ACC: {}".format(
            name, last_error))
    try:
        info = DB.BasicFileInfo.Extract(path)
        if info.IsWorkshared:
            options.DetachFromCentralOption = \
                DB.DetachFromCentralOption.DetachAndPreserveWorksets
            options.SetOpenWorksetsConfiguration(DB.WorksetConfiguration(
                DB.WorksetConfigurationOption.OpenAllWorksets))
    except Exception:
        pass
    return app().OpenDocumentFile(model_path(path), options)


def link_key(name):
    """'ARCH.rvt : 2' or 'C:\\x\\ARCH.rvt' -> 'arch.rvt'"""
    name = (name or u"").replace(u"/", u"\\").split(u"\\")[-1].lower()
    at = name.find(u".rvt")
    return (name[:at + 4] if at >= 0 else name).strip()


_FILE_INDEX = {}            # search folder -> {file name lower: path}
SEARCH_LIMIT = 40000        # folders + files looked at per search folder


def search_roots(host_path):
    """Folders to look for link files in: for an Autodesk Docs model
    (...\\ACCDocs\\<hub>\\<project>\\...) the whole project folder,
    otherwise the model's folder and the two folders above it."""
    folder = os.path.dirname(os.path.abspath(host_path))
    parts = folder.split(os.sep)
    lowered = [x.lower() for x in parts]
    for marker in (u"accdocs", u"bim 360", u"autodesk docs"):
        if marker in lowered:
            at = lowered.index(marker)
            if len(parts) > at + 2:
                return [folder, os.sep.join(parts[:at + 3])]
    roots = [folder]
    up = folder
    for _ in range(2):
        parent = os.path.dirname(up)
        if not parent or parent == up:
            break
        roots.append(parent)
        up = parent
    return roots


def file_index(root):
    if root in _FILE_INDEX:
        return _FILE_INDEX[root]
    found, seen = {}, 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(u".")
                   and d.lower() not in (u"backup", u"_backup")]
        seen += len(dirs) + len(files)
        for name in files:
            low = name.lower()
            if low.endswith(u".rvt") and low not in found:
                found[low] = os.path.join(folder, name)
        if seen > SEARCH_LIMIT:
            break
    _FILE_INDEX[root] = found
    return found


def find_link_file(link_name, host_path):
    """A file with the link's name near the host model, or None."""
    key = link_key(link_name)
    for root in search_roots(host_path):
        hit = file_index(root).get(key)
        if hit and os.path.normcase(hit) != os.path.normcase(host_path):
            return hit
    return None


def is_link_loaded(doc, link_type):
    try:
        return DB.RevitLinkType.IsLoaded(doc, link_type.Id)
    except Exception:
        return False


def load_result_text(result):
    try:
        return u"{}".format(result.LoadResult)
    except Exception:
        return u"not loaded"


def load_one_link(doc, link_type, host_path, log):
    """ACC cloud link: loaded straight from ACC (its cloud reference).
    Otherwise from its saved path. Local folder search only when
    SEARCH_LOCAL_COPIES is on."""
    name = element_name(link_type)
    reason = u""
    cloud_ref = None
    try:
        if not link_type.IsFromLocalPath():
            cloud_ref = link_type.GetExternalResourceReference(
                DB.ExternalResourceTypes.BuiltInExternalResourceTypes
                .RevitLink)
    except Exception:
        cloud_ref = None
    if cloud_ref is not None:
        try:
            reason = load_result_text(link_type.LoadFrom(
                cloud_ref, DB.WorksetConfiguration()))
        except Exception as error:
            reason = u"{}".format(error)
        if is_link_loaded(doc, link_type):
            return True
    try:
        reason = load_result_text(link_type.Load())
    except Exception as error:
        reason = u"{}".format(error)
    if is_link_loaded(doc, link_type):
        return True
    if not SEARCH_LOCAL_COPIES:
        log.append(u"link '{}' NOT loaded ({}){}".format(
            name, reason, u" - check you are signed in to Autodesk in Revit"
            if cloud_ref is not None else u""))
        return False
    path = find_link_file(name, host_path) \
        if host_path and not is_cloud(host_path) else None
    if path:
        try:
            result = link_type.LoadFrom(model_path(path),
                                        DB.WorksetConfiguration())
            reason = load_result_text(result)
        except Exception as error:
            reason = u"{}".format(error)
        if is_link_loaded(doc, link_type):
            log.append(u"link '{}' not found at its saved path - loaded from "
                       u"{}".format(name, path))
            return True
        log.append(u"link '{}' NOT loaded (tried {}): {}".format(
            name, path, reason))
    else:
        log.append(u"link '{}' NOT loaded - file not found at its saved "
                   u"path or in the project folders ({})".format(name, reason))
    return False


def model_links(doc):
    """Top-level Revit links of a model: [(name, key)], sorted, unique."""
    found = {}
    for link_type in DB.FilteredElementCollector(doc).OfClass(
            DB.RevitLinkType):
        try:
            if link_type.IsNestedLink:
                continue
        except Exception:
            pass
        name = element_name(link_type)
        found.setdefault(link_key(name), name)
    return sorted(((n, k) for k, n in found.items()),
                  key=lambda r: r[0].lower())


def links_off():
    """Link file names (lower case) the user unticked - remembered."""
    text = script.get_config().get_option("links_off", u"") or u""
    return set(k for k in text.split(u"|") if k)


def link_summary(doc, skip):
    links = model_links(doc)
    if not links:
        return u"none in this model"
    off = [n for n, k in links if k in skip]
    if not off:
        return u"all {} loaded".format(len(links))
    return u"{} of {} loaded (not: {})".format(len(links) - len(off),
                                              len(links), u", ".join(off))


def choose_links(doc):
    """Tick list of the model's links; unticked ones are not loaded in any
    model. Returns the set of skipped link keys, or None when cancelled."""
    links = model_links(doc)
    off = links_off()
    if not links:
        return off
    items = []
    for name, key in links:
        try:
            items.append(forms.TemplateListItem(name, checked=key not in off))
        except Exception:
            items.append(name)
    chosen = forms.SelectFromList.show(
        items, title=u"Links to load - tick the ones needed on the sheets",
        multiselect=True, button_name=u"Load ticked links",
        width=600, height=500)
    if chosen is None:
        return None
    ticked = set(link_key(c) for c in as_list(chosen))
    model_keys = set(k for _, k in links)
    off = (off - model_keys) | (model_keys - ticked)
    config = script.get_config()
    config.links_off = u"|".join(sorted(off))
    script.save_config()
    return off


def apply_links(doc, skip, log, host_path=None):
    """Load every top-level link whose file name is not in `skip`, unload
    the ones in it. Only used on models this script opened, which are
    closed without saving, so the files keep their link state."""
    loaded = []
    for link_type in DB.FilteredElementCollector(doc).OfClass(
            DB.RevitLinkType):
        try:
            if link_type.IsNestedLink:
                continue            # nested links follow their parent
        except Exception:
            pass
        name = element_name(link_type)
        if link_key(name) not in skip:
            if is_link_loaded(doc, link_type) or \
                    load_one_link(doc, link_type, host_path, log):
                loaded.append(name)
        elif is_link_loaded(doc, link_type):
            try:
                link_type.Unload(None)
            except Exception as error:
                log.append(u"link '{}' could not be unloaded (it will show "
                           u"on the sheets): {}".format(name, error))
    return loaded


def sheet_sets(doc):
    return dict((element_name(s), s) for s in
                DB.FilteredElementCollector(doc).OfClass(DB.ViewSheetSet))


def all_sheets(doc):
    sheets = [s for s in DB.FilteredElementCollector(doc).OfClass(
        DB.ViewSheet) if not s.IsPlaceholder and not s.IsTemplate]
    return sorted(sheets, key=lambda s: s.SheetNumber)


def views_of_set(doc, set_name):
    """Printable views of a sheet set, sheets ordered by number."""
    if set_name == ALL_SHEETS:
        return all_sheets(doc)
    found = sheet_sets(doc).get(set_name)
    if found is None:
        return None
    views = [v for v in found.Views]
    return sorted(views, key=lambda v: (
        0, v.SheetNumber) if isinstance(v, DB.ViewSheet)
        else (1, element_name(v)))


def param_value(element, name):
    try:
        param = element.LookupParameter(name)
    except Exception:
        param = None
    if param is None or not param.HasValue:
        return None
    text = param.AsString()
    if text is None:
        text = param.AsValueString()
    return text


def name_field(view, field):
    """Value of one {field} for a sheet: built-ins, then the sheet's own
    parameters, then Project Information. Empty when not found."""
    key = field.strip().lower()
    if key == u"sheet number":
        return view.SheetNumber
    if key == u"sheet name":
        return view.Name
    if key == u"model":
        return view.Document.Title
    if key == u"current revision":
        try:
            text = view.get_Parameter(
                DB.BuiltInParameter.SHEET_CURRENT_REVISION).AsString()
            if text is not None:
                return text
        except Exception:
            pass
    for element in (view, view.Document.ProjectInformation):
        text = param_value(element, field.strip())
        if text is not None:
            return text
    return u""


def apply_pattern(view, pattern):
    text = re.sub(r"\{([^{}]+)\}",
                  lambda m: name_field(view, m.group(1)) or u"", pattern)
    text = re.sub(r"([-_.])[-_. ]*(?=[-_.])", u"", text)  # empty fields
    return text.strip(u" -_.")


def view_file_name(view):
    if isinstance(view, DB.ViewSheet):
        try:
            name = apply_pattern(view, NAME_PATTERN[0])
        except Exception:
            name = u""
        return safe_name(name or u"{} - {}".format(view.SheetNumber,
                                                    view.Name))
    return safe_name(element_name(view))


def id_int(element):
    try:
        return element.Id.Value            # Revit 2024+
    except Exception:
        return element.Id.IntegerValue


def unique_name(name, used):
    """Same name for two sheets -> 'name (2)' for the second."""
    final, n = name, 1
    while final.lower() in used:
        n += 1
        final = u"{} ({})".format(name, n)
    used.add(final.lower())
    return final


def id_list(views):
    from System.Collections.Generic import List
    ids = List[DB.ElementId]()
    for view in views:
        ids.Add(view.Id)
    return ids


def pdf_options(file_name):
    options = DB.PDFExportOptions()
    options.Combine = True
    options.FileName = file_name
    for prop, value in (
            ("PaperFormat", "ExportPaperFormat.Default"),
            ("ZoomType", "ZoomType.Zoom"),
            ("ColorDepth", "ColorDepthType.Color"),
            ("RasterQuality", "RasterQualityType.High")):
        try:
            enum_name, member = value.split(".")
            setattr(options, prop, getattr(getattr(DB, enum_name), member))
        except Exception:
            pass
    for prop, value in (("ZoomPercentage", 100), ("HideCropBoundaries", True),
                        ("HideReferencePlane", True), ("HideScopeBoxes", True),
                        ("HideUnreferencedViewTags", True),
                        ("StopOnError", False)):
        try:
            setattr(options, prop, value)
        except Exception:
            pass
    return options


def dwg_options(doc, setup_name):
    options = None
    if setup_name and setup_name != DWG_DEFAULT:
        try:
            if setup_name in list(DB.ExportDWGSettings.ListNames(doc)):
                options = DB.DWGExportOptions.GetPredefinedOptions(
                    doc, setup_name)
        except Exception:
            options = None
    if options is None:
        options = DB.DWGExportOptions()
    try:
        options.MergedViews = True       # one DWG per sheet, no xrefs
    except Exception:
        pass
    return options


def installed_printers():
    try:
        import clr
        clr.AddReference("System.Drawing")
        from System.Drawing.Printing import PrinterSettings
        names = [p for p in PrinterSettings.InstalledPrinters]
        try:
            default = PrinterSettings().PrinterName
        except Exception:
            default = None
        return names, default
    except Exception:
        return [], None


def print_settings(doc):
    return dict((element_name(s), s) for s in
                DB.FilteredElementCollector(doc).OfClass(DB.PrintSetting))


def view_set(views):
    found = DB.ViewSet()
    for view in views:
        found.Insert(view)
    return found


def setup_printer(doc, settings, result):
    """Point the model's print manager at the chosen printer and setting.
    Done in a transaction; the model is closed without saving anyway."""
    manager = doc.PrintManager
    manager.SelectNewPrintDriver(settings["printer"])
    transaction = DB.Transaction(doc, u"Batch print setup")
    transaction.Start()
    try:
        name = settings.get("print_setting")
        if name and name != PRINT_CURRENT:
            found = print_settings(doc).get(name)
            if found is None:
                result["problems"].append(
                    u"print setting '{}' not in this model - model's current"
                    u" setting used".format(name))
            else:
                manager.PrintSetup.CurrentPrintSetting = found
        manager.PrintRange = DB.PrintRange.Select
        manager.PrintToFile = False
        manager.CombinedFile = False
        try:
            manager.CopyNumber = max(1, int(settings.get("copies") or 1))
        except Exception:
            pass
        manager.Apply()
        transaction.Commit()
    except Exception:
        if transaction.HasStarted() and not transaction.HasEnded():
            transaction.RollBack()
        raise
    return manager


def as_list(chosen):
    """SelectFromList result as a list of plain names, whatever comes back
    (a list, one item, or TemplateListItem wrappers)."""
    if chosen is None:
        return []
    if not isinstance(chosen, (list, tuple)):
        chosen = [chosen]
    return [getattr(c, "item", c) for c in chosen]


def ensure_folder(path):
    if not os.path.isdir(path):
        os.makedirs(path)
    return path


# =============================================================================
# Export one model
# =============================================================================
def _norm(text):
    return re.sub(r"[^0-9a-z]", u"", (text or u"").lower())


def _temp_folder(folder):
    path = os.path.join(folder, u"_jrtools_" + uuid.uuid4().hex[:8])
    os.makedirs(path)
    return path


def _move(source, folder, name, ext):
    """Move an exported file to folder\name.ext (replacing an old one)."""
    target = os.path.join(folder, name + ext)
    if os.path.exists(target):
        os.remove(target)
    shutil.move(source, target)


def _sheet_files(tmp, ext, sheets, splitter):
    """Map files exported in tmp to sheets by sheet number:
    {sheet id: file path}. Files that match no sheet (or more than one
    sheet) are left out."""
    by_norm = {}
    for sheet in sheets:
        by_norm.setdefault(_norm(sheet.SheetNumber), []).append(sheet)
    found = {}
    for name in os.listdir(tmp):
        if not name.lower().endswith(ext):
            continue
        stem = name[:-len(ext)]
        hits = []
        for part in splitter(stem):
            hits = by_norm.get(_norm(part), [])
            if len(hits) == 1:
                break
        if len(hits) != 1:          # longest sheet number inside the name
            text = _norm(stem)
            best = sorted((k for k in by_norm if k and k in text),
                          key=len, reverse=True)
            hits = by_norm[best[0]] if best else []
        if len(hits) == 1 and id_int(hits[0]) not in found:
            found[id_int(hits[0])] = os.path.join(tmp, name)
    return found


def fast_pdf(doc, folder, sheets, used, result):
    """One PDF call for many sheets (one file each), named after the sheet
    number, then renamed. Returns the sheets still to export."""
    tmp = _temp_folder(folder)
    try:
        options = pdf_options(u"sheets")
        options.Combine = False
        from System.Collections.Generic import List
        rule = List[DB.TableCellCombinedParameterData]()
        cell = DB.TableCellCombinedParameterData.Create()
        cell.CategoryId = DB.ElementId(DB.BuiltInCategory.OST_Sheets)
        cell.ParamId = DB.ElementId(DB.BuiltInParameter.SHEET_NUMBER)
        for prop in ("Prefix", "Suffix", "Separator"):
            try:
                setattr(cell, prop, u"")
            except Exception:
                pass
        rule.Add(cell)
        options.SetNamingRule(rule)
        doc.Export(tmp, id_list(sheets), options)
        files = _sheet_files(tmp, u".pdf", sheets, lambda stem: [stem])
        left = []
        for sheet in sheets:
            path = files.get(id_int(sheet))
            if path is None:
                left.append(sheet)
                continue
            _move(path, folder, unique_name(view_file_name(sheet), used),
                  u".pdf")
            result["pdf"] += 1
        return left
    except Exception as error:
        result["problems"].append(u"fast PDF export not possible ({}) - "
                                  u"sheets exported one by one".format(error))
        return [s for s in sheets]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def fast_dwg(doc, folder, sheets, setup, used, result):
    """One DWG call for many sheets (merged views = one file per sheet),
    then renamed. Returns the sheets still to export."""
    tmp = _temp_folder(folder)
    try:
        doc.Export(tmp, u"JRT", id_list(sheets), dwg_options(doc, setup))
        files = _sheet_files(tmp, u".dwg", sheets,
                             lambda stem: stem.split(u" - "))
        left = []
        for sheet in sheets:
            path = files.get(id_int(sheet))
            if path is None:
                left.append(sheet)
                continue
            _move(path, folder, unique_name(view_file_name(sheet), used),
                  u".dwg")
            result["dwg"] += 1
        return left
    except Exception as error:
        result["problems"].append(u"fast DWG export not possible ({}) - "
                                  u"sheets exported one by one".format(error))
        return [s for s in sheets]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _clock(result, key, started):
    result["time"][key] = result["time"].get(key, 0.0) + time.time() - started


def export_model(doc, model_name, settings, result):
    root = os.path.join(settings["folder"] or u"", safe_name(model_name))
    done_pdf, done_dwg, done_print = set(), set(), set()   # once per sheet
    used_pdf, used_dwg = set(), set()           # file names already written
    NAME_PATTERN[0] = settings.get("name_pattern") or DEFAULT_NAME_PATTERN
    result.setdefault("time", {})
    printer_ready = False
    if settings.get("print"):
        try:
            setup_printer(doc, settings, result)
            printer_ready = True
        except Exception as error:
            result["problems"].append(u"printer '{}' could not be set up: {}"
                                      .format(settings["printer"], error))
    sets = list(settings["sets"])
    if settings.get("all_sheets_when_missing") and \
            all(views_of_set(doc, n) is None for n in sets):
        sets = [ALL_SHEETS]
    for set_name in sets:
        views = views_of_set(doc, set_name)
        if views is None:
            result["problems"].append(u"sheet set '{}' not in this model"
                                      .format(set_name))
            continue
        if not views:
            result["problems"].append(u"sheet set '{}' is empty"
                                      .format(set_name))
            continue
        # ---- PDF ----------------------------------------------------------
        if settings["pdf"]:
            started = time.time()
            folder = ensure_folder(os.path.join(root, u"PDF"))
            if settings["pdf_mode"] == PDF_PER_SET:
                label = u"All sheets" if set_name == ALL_SHEETS else set_name
                batches = [(safe_name(u"{} - {}".format(model_name, label)),
                            views)]
            else:
                todo = [v for v in views if id_int(v) not in done_pdf]
                for v in todo:
                    done_pdf.add(id_int(v))
                sheets = [v for v in todo if isinstance(v, DB.ViewSheet)]
                if FAST_EXPORT and len(sheets) > 1:
                    left = set(id_int(v) for v in
                               fast_pdf(doc, folder, sheets, used_pdf, result))
                    todo = [v for v in todo if id_int(v) in left
                            or not isinstance(v, DB.ViewSheet)]
                batches = [(unique_name(view_file_name(v), used_pdf), [v])
                           for v in todo]
            for file_name, batch in batches:
                try:
                    if doc.Export(folder, id_list(batch),
                                  pdf_options(file_name)):
                        result["pdf"] += 1
                    else:
                        result["problems"].append(
                            u"PDF not written: " + file_name)
                except Exception as error:
                    result["problems"].append(u"PDF {}: {}".format(
                        file_name, error))
            _clock(result, "pdf", started)
        # ---- DWG ----------------------------------------------------------
        if settings["dwg"]:
            started = time.time()
            folder = ensure_folder(os.path.join(root, u"DWG"))
            todo = [v for v in views if id_int(v) not in done_dwg]
            for v in todo:
                done_dwg.add(id_int(v))
            sheets = [v for v in todo if isinstance(v, DB.ViewSheet)]
            if FAST_EXPORT and len(sheets) > 1:
                left = set(id_int(v) for v in fast_dwg(
                    doc, folder, sheets, settings["dwg_setup"], used_dwg,
                    result))
                todo = [v for v in todo if id_int(v) in left
                        or not isinstance(v, DB.ViewSheet)]
            options = dwg_options(doc, settings["dwg_setup"])
            for view in todo:
                file_name = unique_name(view_file_name(view), used_dwg)
                try:
                    if doc.Export(folder, file_name, id_list([view]),
                                  options):
                        result["dwg"] += 1
                    else:
                        result["problems"].append(
                            u"DWG not written: " + file_name)
                except Exception as error:
                    result["problems"].append(u"DWG {}: {}".format(
                        file_name, error))
            _clock(result, "dwg", started)
        # ---- PRINT --------------------------------------------------------
        if printer_ready:
            started = time.time()
            for view in views:          # one job per sheet keeps the order
                if id_int(view) in done_print:
                    continue
                done_print.add(id_int(view))
                file_name = view_file_name(view)
                try:
                    doc.Print(view_set([view]), True)
                    result["printed"] += 1
                except Exception as error:
                    result["problems"].append(u"print {}: {}".format(
                        file_name, error))
            _clock(result, "print", started)


# =============================================================================
# Dialogs
# =============================================================================
def choose_sets(doc):
    names = sorted(sheet_sets(doc).keys(), key=lambda n: n.lower())
    config = script.get_config()
    remembered = (config.get_option("sets", u"") or u"").split(u"|")
    items = []
    for name in [ALL_SHEETS] + names:
        try:
            items.append(forms.TemplateListItem(
                name, checked=name in remembered))
        except Exception:
            items.append(name)
    chosen = forms.SelectFromList.show(
        items, title=u"Sheet sets to export (from {})".format(doc.Title),
        multiselect=True, button_name=u"Use these sheet sets",
        width=600, height=500)
    if not chosen:
        return None
    chosen = as_list(chosen)
    config.sets = u"|".join(chosen)
    script.save_config()
    return chosen


LAST = u"  (last used)"


def pick_one(options, last, title):
    """One choice from a list; last used shown first. Uses only the
    pyRevit dialogs that every version has (no FlexForm)."""
    options = list(options)
    if not options:
        return None
    if last in options:
        options.remove(last)
        options.insert(0, last)
    labels = [o + (LAST if o == last else u"") for o in options]
    if len(labels) <= 10:
        chosen = forms.CommandSwitchWindow.show(labels, message=title)
    else:
        chosen = forms.SelectFromList.show(labels, title=title,
                                           multiselect=False,
                                           button_name=u"Select",
                                           width=600, height=500)
    if not chosen:
        return None
    return options[labels.index(chosen)]


def ask_copies(last):
    text = forms.ask_for_string(default=str(last or 1), prompt=u"Copies:",
                                title=TITLE)
    if text is None:
        return None
    try:
        return max(1, int(text))
    except Exception:
        return 1


def choose_printer(doc, config):
    """Printer, print setting, copies - returns dict or None (cancelled)."""
    printers, default_printer = installed_printers()
    if not printers:
        forms.alert(u"No printers are installed on this PC.", title=TITLE)
        return None
    last = config.get_option("printer", default_printer)
    printer = pick_one(printers, last if last in printers
                       else default_printer, u"Printer:")
    if not printer:
        return None
    setting_names = [PRINT_CURRENT] + sorted(print_settings(doc).keys(),
                                             key=lambda n: n.lower())
    setting = pick_one(setting_names,
                       config.get_option("print_setting", PRINT_CURRENT),
                       u"Print setting (paper size, zoom, colour):")
    if not setting:
        return None
    copies = ask_copies(config.get_option("copies", 1))
    if copies is None:
        return None
    config.printer = printer
    config.print_setting = setting
    config.copies = copies
    script.save_config()
    return {"printer": printer, "print_setting": setting, "copies": copies}


BUILT_IN_FIELDS = [u"Sheet Number", u"Sheet Name", u"Current Revision",
                   u"Model"]
B_ADD_PARAM = u"Add a parameter"
B_ADD_TEXT = u"Add fixed text (e.g. A4, DWG)"
B_SEPARATOR = u"Separator between parameters"
B_UNDO = u"Remove last part"
B_CLEAR = u"Start again (empty)"
B_DONE = u"Done"


def sheet_parameters(doc, sheet):
    """[(field, label with example value)] - built-ins, then every sheet
    parameter, then Project Information parameters, sorted by name."""
    rows = []
    for field in BUILT_IN_FIELDS:
        rows.append((field, u"{}  =  {}".format(
            field, name_field(sheet, field) or u"(empty)")))
    seen = set(f.lower() for f in BUILT_IN_FIELDS)
    for source, element in ((u"Sheet", sheet),
                            (u"Project Info", doc.ProjectInformation)):
        found = []
        for param in element.Parameters:
            try:
                name = param.Definition.Name
            except Exception:
                continue
            if not name or name.lower() in seen or u"{" in name \
                    or u"}" in name:
                continue
            seen.add(name.lower())
            value = param_value(element, name)
            found.append((name, u"{}  =  {}   [{}]".format(
                name, value if value else u"(empty)", source)))
        rows.extend(sorted(found, key=lambda r: r[0].lower()))
    return rows


def print_sheet_parameters(rows, sheet):
    output.print_md(u"### Parameters for file names (values from sheet {})"
                    .format(sheet.SheetNumber))
    output.print_table([[r[1].split(u"  =  ")[0],
                         r[1].split(u"  =  ", 1)[1]] for r in rows],
                       columns=[u"Parameter", u"Value on this sheet"])


def build_pattern(doc, sheet, pattern):
    """Pick parameters / text one at a time with a live preview."""
    rows = sheet_parameters(doc, sheet)
    print_sheet_parameters(rows, sheet)
    labels = [r[1] for r in rows]
    separator = u"-"
    parts = re.findall(r"\{[^{}]+\}|[^{}]+", pattern) if pattern else []
    while True:
        current = u"".join(parts)
        NAME_PATTERN[0] = current or u"{Sheet Number}"
        preview = view_file_name(sheet) if current else u"(empty)"
        choice = forms.CommandSwitchWindow.show(
            [B_ADD_PARAM, B_ADD_TEXT, B_SEPARATOR, B_UNDO, B_CLEAR, B_DONE],
            message=u"Pattern:  {}\nGives:  {}.pdf\nSeparator added between "
                    u"parts: '{}'".format(current or u"(empty)", preview,
                                          separator))
        if not choice:
            return None
        if choice == B_DONE:
            return current or None
        if choice == B_UNDO:
            if parts:
                parts.pop()
            if parts and parts[-1] == separator:
                parts.pop()
        elif choice == B_CLEAR:
            parts = []
        elif choice == B_SEPARATOR:
            text = forms.ask_for_string(
                default=separator, title=TITLE,
                prompt=u"Separator put between parts (e.g. -  _  or a space;"
                       u" empty for none):")
            if text is not None:
                separator = text
        else:
            if choice == B_ADD_PARAM:
                picked = as_list(forms.SelectFromList.show(
                    labels, title=u"Pick a parameter (value from sheet {})"
                    .format(sheet.SheetNumber), multiselect=False,
                    button_name=u"Add", width=700, height=600))
                if not picked:
                    continue
                part = u"{" + rows[labels.index(picked[0])][0] + u"}"
            else:
                part = forms.ask_for_string(default=u"", title=TITLE,
                                            prompt=u"Fixed text to add:")
                if not part:
                    continue
            if parts and separator:
                parts.append(separator)
            parts.append(part)


def choose_name_pattern(doc, config):
    """File name pattern with a live example from the model's first sheet."""
    pattern = config.get_option("name_pattern", DEFAULT_NAME_PATTERN) or \
        DEFAULT_NAME_PATTERN
    sheets = all_sheets(doc)
    while True:
        example = u""
        if sheets:
            NAME_PATTERN[0] = pattern
            example = u"\n\nNow gives:  {}.pdf  (sheet {})".format(
                view_file_name(sheets[0]), sheets[0].SheetNumber)
        answer = forms.CommandSwitchWindow.show(
            [u"Use this", u"Build from sheet parameters", u"Type pattern"],
            message=u"File names:  {}{}".format(
                pattern, example.replace(u"\n\n", u"   ->   ")))
        if answer == u"Use this":
            config.name_pattern = pattern
            script.save_config()
            return pattern
        if answer == u"Build from sheet parameters":
            if not sheets:
                forms.alert(u"This model has no sheets.", title=TITLE)
                continue
            built = build_pattern(doc, sheets[0], pattern)
            if built:
                pattern = built
            continue
        if answer != u"Type pattern":
            return None
        text = forms.ask_for_string(
            default=pattern, title=TITLE,
            prompt=u"File name pattern - parameters in { }, e.g. "
                   u"{Sheet Number}-{Current Revision}")
        if text:
            pattern = text.strip()


FILE_NAMES_BUTTON = u"File names (sheet parameters)"


def choose_options(doc):
    config = script.get_config()
    switches = {u"PDF": config.get_option("pdf", True),
                u"DWG (CAD)": config.get_option("dwg", True),
                u"Print": config.get_option("send_to_printer", False)}
    name_set = False
    while True:
        picked, switches = forms.CommandSwitchWindow.show(
            [u"Next", FILE_NAMES_BUTTON], switches=switches,
            message=u"What should be made? (switch on / off, then Next)   "
                    u"File names now: {}".format(config.get_option(
                        "name_pattern", DEFAULT_NAME_PATTERN)))
        if not picked:
            return None
        if picked != FILE_NAMES_BUTTON:
            break
        if choose_name_pattern(doc, config):
            name_set = True
    want_pdf = bool(switches.get(u"PDF"))
    want_dwg = bool(switches.get(u"DWG (CAD)"))
    want_print = bool(switches.get(u"Print"))
    if not (want_pdf or want_dwg or want_print):
        return None
    settings = {"pdf": want_pdf, "dwg": want_dwg, "print": want_print,
                "pdf_mode": PDF_PER_SHEET, "dwg_setup": DWG_DEFAULT,
                "printer": None, "print_setting": PRINT_CURRENT,
                "copies": 1, "folder": None}
    if want_pdf:
        settings["pdf_mode"] = pick_one(
            [PDF_PER_SHEET, PDF_PER_SET],
            config.get_option("pdf_mode", PDF_PER_SHEET),
            u"PDF files (file name from sheet parameters - next step):")
        if not settings["pdf_mode"]:
            return None
    if want_pdf or want_dwg:
        settings["name_pattern"] = config.get_option(
            "name_pattern", DEFAULT_NAME_PATTERN) if name_set \
            else choose_name_pattern(doc, config)
        if not settings["name_pattern"]:
            return None
    if want_dwg:
        try:
            setups = sorted(DB.ExportDWGSettings.ListNames(doc),
                            key=lambda n: n.lower())
        except Exception:
            setups = []
        settings["dwg_setup"] = pick_one(
            [DWG_DEFAULT] + list(setups),
            config.get_option("dwg_setup", DWG_DEFAULT),
            u"DWG export setup:")
        if not settings["dwg_setup"]:
            return None
    if want_print:
        chosen = choose_printer(doc, config)
        if not chosen:
            return None
        settings.update(chosen)
    if want_pdf or want_dwg:
        settings["folder"] = forms.pick_folder(
            title=u"Output folder for PDF / DWG")
        if not settings["folder"]:
            return None
    if want_print:
        if not forms.alert(
                u"Send the chosen sheet sets to\n{}\nusing '{}', {} copy(ies)"
                u"?".format(settings["printer"], settings["print_setting"],
                            settings["copies"]),
                title=TITLE, yes=True, no=True):
            return None
    config.pdf = want_pdf
    config.dwg = want_dwg
    config.send_to_printer = want_print
    config.pdf_mode = settings["pdf_mode"]
    config.dwg_setup = settings["dwg_setup"]
    script.save_config()
    return settings


# =============================================================================
# Run
# =============================================================================
def run():
    """Entry point: any error is shown in full instead of failing quietly."""
    bind()
    quiet_reset()
    try:
        try:
            run_window()
        except WindowFailed as failed:
            # the window could not be built here - use the step dialogs
            output.print_md(u"JR Tools window could not open - using the "
                            u"step-by-step dialogs instead.")
            output.print_code(u"{}".format(failed))
            _run()
    except Exception:
        import traceback
        details = traceback.format_exc()
        output.print_md(u"## Batch export stopped with an error")
        output.print_code(details)
        forms.alert(u"Batch export stopped with an error. Please send a "
                    u"photo of the output window.\n\n" +
                    details.strip().split(u"\n")[-1], title=TITLE)


def unquote(text):
    try:
        from urllib import unquote as _unquote          # IronPython 2.7
    except ImportError:
        from urllib.parse import unquote as _unquote    # CPython 3
    return _unquote(text)


def parse_acc_link(link):
    """ACC / BIM 360 web link -> (project id guid, folder urn) or None.
    Works with links copied from the browser address bar while the model's
    folder or the model itself is shown in ACC Docs."""
    text = unquote(unquote((link or u"").strip()))
    project = re.search(r"projects/(?:b\.)?([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-"
                        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", text)
    folder = re.search(r"(urn:adsk\.wipprod:fs\.folder:co\.[A-Za-z0-9_-]+)",
                       text)
    if not project or not folder:
        return None
    return project.group(1).lower(), folder.group(1)


def guid_pair(result):
    """{'...project...': guid, '...model...': guid} -> (project, model)."""
    project = model = None
    try:
        pairs = [(k, result[k]) for k in result.Keys]
    except Exception:
        try:
            pairs = list(result.items())
        except Exception:
            pairs = []
    for key, value in pairs:
        low = u"{}".format(key).lower()
        if u"project" in low:
            project = u"{}".format(value)
        elif u"model" in low:
            model = u"{}".format(value)
    if not (project and model) and len(pairs) == 2:
        project, model = (u"{}".format(v) for _, v in pairs)
    return project, model


def resolve_acc_model(project_id, folder_urn, name):
    """ACC project + folder + model name -> cloud entry, or (None, reason).
    Revit looks the model up on ACC; nothing is downloaded here."""
    if not hasattr(app(), "GetCloudGUIDsByCloudModelInfo"):
        # older Revit: look the name up among the ACC models this PC has
        # opened (Revit's cloud cache), preferring the link's project
        want = name[:-4] if name.lower().endswith(u".rvt") else name
        hits = [e for e in cached_cloud_models()
                if cloud_parts(e)[0].lower() == want.lower()]
        same_project = [e for e in hits
                        if cloud_parts(e)[2].lower() == project_id.lower()]
        hits = same_project or hits
        if hits:
            return hits[0], None
        return None, (u"This Revit ({}) cannot look models up from an ACC "
                      u"link, and '{}' has not been opened on this PC yet. "
                      u"Open it once from Revit Home - after that it is "
                      u"found automatically.".format(revit_version(), want))
    names = [name]
    if name.lower().endswith(u".rvt"):
        names.append(name[:-4])
    else:
        names.insert(0, name + u".rvt")
    reason = u"not found"
    for region in CLOUD_REGIONS:
        for pid in (u"b." + project_id, project_id):
            for model_name_try in names:
                try:
                    result = app().GetCloudGUIDsByCloudModelInfo(
                        region, pid, folder_urn, model_name_try)
                except Exception as error:
                    reason = u"{}".format(error)
                    continue
                project, model = guid_pair(result)
                if project and model and not project.startswith(u"0000") \
                        and not model.startswith(u"0000"):
                    label = model_name_try[:-4] if model_name_try.lower() \
                        .endswith(u".rvt") else model_name_try
                    return u"|".join([u"ACC", label.replace(u"|", u"_"),
                                      region, project, model]), None
    return None, reason


def remember_cloud(entry):
    config = script.get_config()
    entries = [e for e in (config.get_option("cloud_models", u"") or u"")
               .split(u";;") if is_cloud(e) and len(e.split(u"|")) == 5]
    entries = [e for e in entries if doc_key(e) != doc_key(entry)]
    entries.append(entry)
    config.cloud_models = u";;".join(entries)
    script.save_config()


def add_from_links():
    """Paste ACC link(s) + model name -> cloud entries (also remembered)."""
    added = []
    last_link = u""
    while True:
        link = forms.ask_for_string(
            default=last_link,
            prompt=u"Paste the ACC link (browser address while the model's "
                   u"folder - or the model - is open in ACC Docs):",
            title=TITLE)
        if not link:
            break
        parsed = parse_acc_link(link)
        if not parsed:
            forms.alert(u"This link has no ACC project / folder in it.\n\n"
                        u"Open the folder that holds the model in ACC Docs "
                        u"(acc.autodesk.com) and copy the address from the "
                        u"browser's address bar.", title=TITLE)
            continue
        last_link = link
        name = forms.ask_for_string(
            default=u"",
            prompt=u"Model name exactly as in ACC (e.g. R04H01-...-E.rvt). "
                   u"The web link does not include it:",
            title=TITLE)
        if not name:
            break
        entry, reason = resolve_acc_model(parsed[0], parsed[1], name.strip())
        if not entry:
            forms.alert(u"Could not find '{}'.\n\n{}\n\nAlso check the "
                        u"name matches ACC exactly and Revit is signed in to "
                        u"Autodesk.".format(name, reason), title=TITLE)
            continue
        remember_cloud(entry)
        added.append(entry)
        more = forms.alert(u"Added: {}\n\nAdd another model?".format(
            cloud_parts(entry)[0]), title=TITLE, yes=True, no=True)
        if not more:
            break
    return added


def pick_cloud_models():
    entries = saved_cloud_models()
    options = [CLOUD_CACHE, CLOUD_PASTE]
    if entries:
        options.insert(1, CLOUD_SAVED)
    how = forms.CommandSwitchWindow.show(
        options, message=u"ACC cloud models: {} remembered".format(
            len(entries)))
    if not how:
        return []
    if how == CLOUD_PASTE:
        return add_from_links()
    if how == CLOUD_CACHE:
        entries = cached_cloud_models()
        if not entries:
            forms.alert(u"No ACC models found in Revit's cache on this PC "
                        u"(folders checked: {}).\n\nOpen a model once from "
                        u"Revit Home and it will be listed.".format(
                            u", ".join(cache_folders()) or u"none"),
                        title=TITLE)
            return []
    names = [cloud_parts(e)[0] for e in entries]
    labels = [n if names.count(n) == 1 else u"{}  [project {}]".format(
        n, cloud_parts(e)[2][:8]) for n, e in zip(names, entries)]
    chosen = as_list(forms.SelectFromList.show(
        labels, title=u"ACC cloud models (tick the ones to use)",
        multiselect=True, button_name=u"Use these models",
        width=600, height=500))
    return [entries[labels.index(c)] for c in chosen if c in labels]


def pick_models():
    source = forms.CommandSwitchWindow.show(
        [SOURCE_CLOUD, SOURCE_FILES], message=u"Where are the models?")
    if not source:
        return []
    if source == SOURCE_CLOUD:
        return pick_cloud_models()
    paths = forms.pick_file(file_ext="rvt", multi_file=True,
                            title=u"Revit models")
    if not paths:
        return []
    if isinstance(paths, str) or not isinstance(paths, (list, tuple)):
        try:
            paths = list(paths)
        except Exception:
            paths = [paths]
    return [p for p in paths if p.lower().endswith(u".rvt")]


# =============================================================================
# No pop-ups while models are processed: Revit warnings (e.g. "tag host
# missing" after links load / unload) are deleted before Revit shows its
# Messages dialog, errors take Revit's default fix, and any other dialog gets
# its OK / Close / Continue answer. Only switched on while models are being
# opened, exported and printed - never while the tool's own windows are up.
# Models are closed without saving, so nothing is changed in the files.
# =============================================================================
QUIET_LOG = {"warnings": 0, "errors": 0, "dialogs": {}}
_QUIET = {"depth": 0}
UNRESOLVED_REFS = u"TaskDialog_Unresolved_References"


def quiet_reset():
    QUIET_LOG["warnings"] = 0
    QUIET_LOG["errors"] = 0
    QUIET_LOG["dialogs"] = {}


def _on_failures(sender, args):
    try:
        accessor = args.GetFailuresAccessor()
        messages = list(accessor.GetFailureMessages())
        if not messages:
            return
        resolved = False
        for message in messages:
            try:
                severity = message.GetSeverity()
            except Exception:
                continue
            if severity == DB.FailureSeverity.Warning:
                accessor.DeleteWarning(message)
                QUIET_LOG["warnings"] += 1
            elif message.HasResolutions():
                accessor.ResolveFailure(message)
                QUIET_LOG["errors"] += 1
                resolved = True
        if resolved:
            args.SetProcessingResult(
                DB.FailureProcessingResult.ProceedWithCommit)
        else:
            args.SetProcessingResult(DB.FailureProcessingResult.Continue)
    except Exception:
        pass


def _on_dialog(sender, args):
    try:
        dialog_id = u"{}".format(args.DialogId or u"dialog")
        text = u""
        try:
            text = u"{}".format(args.Message or u"")
        except Exception:
            pass
        key = dialog_id + (u": " + text[:90].replace(u"\n", u" ")
                           if text else u"")
        QUIET_LOG["dialogs"][key] = QUIET_LOG["dialogs"].get(key, 0) + 1
        if dialog_id == UNRESOLVED_REFS:
            args.OverrideResult(1002)       # ignore and continue opening
            return
        for code in (1, 8, 6, 1001):        # OK, Close, Yes, first choice
            try:
                done = args.OverrideResult(code)
            except Exception:
                continue
            if done is not False:
                return
    except Exception:
        pass


class Quiet(object):
    """with Quiet(): ...  - no Revit pop-ups inside the block."""

    def __enter__(self):
        if _QUIET["depth"] == 0:
            try:
                app().FailuresProcessing += _on_failures
                _QUIET["failures"] = True
            except Exception:
                _QUIET["failures"] = False
            try:
                HOST_APP.uiapp.DialogBoxShowing += _on_dialog
                _QUIET["dialogs"] = True
            except Exception:
                _QUIET["dialogs"] = False
        _QUIET["depth"] += 1
        return self

    def __exit__(self, *exc):
        _QUIET["depth"] -= 1
        if _QUIET["depth"] == 0:
            if _QUIET.get("failures"):
                try:
                    app().FailuresProcessing -= _on_failures
                except Exception:
                    pass
            if _QUIET.get("dialogs"):
                try:
                    HOST_APP.uiapp.DialogBoxShowing -= _on_dialog
                except Exception:
                    pass
        return False


def quiet_summary():
    dialogs = QUIET_LOG["dialogs"]
    if not (QUIET_LOG["warnings"] or QUIET_LOG["errors"] or dialogs):
        return None
    lines = [u"Closed automatically (no pop-ups): {} Revit warning(s), {} "
             u"error(s) fixed with Revit's default, {} other dialog(s)."
             .format(QUIET_LOG["warnings"], QUIET_LOG["errors"],
                     sum(dialogs.values()))]
    for key in sorted(dialogs):
        lines.append(u"- {}  (x{})".format(key, dialogs[key]))
    return lines


class Opener(object):
    """Opens models in the background once; reuses models already open."""

    def __init__(self, keep_links=False):
        self.already_open = open_docs_by_path()
        self.opened = {}            # path -> document opened by this script
        self.seconds = {}           # path -> seconds it took to open
        self.keep_links = keep_links

    def get(self, path):
        key = doc_key(path)
        if key in self.already_open:
            return self.already_open[key], False
        if path not in self.opened:
            started = time.time()
            with Quiet():
                self.opened[path] = open_background(path, self.keep_links)
            self.seconds[path] = time.time() - started
        return self.opened[path], True

    def close(self, path):
        if path in self.opened:
            try:
                with Quiet():
                    self.opened.pop(path).Close(False)      # never saved
            except Exception:
                pass

    def close_all(self):
        for path in list(self.opened):
            self.close(path)


def process(paths, settings, opener, skip_links):
    """Export / print every model; links in skip_links not loaded."""
    results = []
    with forms.ProgressBar(title=u"Model {value} of {max_value}",
                           cancellable=True) as progress, Quiet():
        for index, path in enumerate(paths):
            if progress.cancelled:
                break
            progress.update_progress(index, len(paths))
            name = model_name(path)
            result = {"model": name, "pdf": 0, "dwg": 0, "printed": 0,
                      "links": [], "problems": [], "time": {}}
            results.append(result)
            try:
                doc, ours = opener.get(path)
                result["time"]["open"] = opener.seconds.get(path, 0.0)
                if not ours:
                    result["problems"].append(
                        u"already open in Revit - used as it is (links "
                        u"not changed)")
                else:
                    started = time.time()
                    result["links"] = apply_links(doc, skip_links,
                                                 result["problems"], path)
                    _clock(result, "links", started)
                export_model(doc, name, settings, result)
            except Exception as error:
                result["problems"].append(u"failed: {}".format(error))
            finally:
                opener.close(path)
        progress.update_progress(len(paths), len(paths))
    opener.close_all()
    return results


def _run():
    paths = pick_models()
    if not paths:
        return
    opener = Opener()
    # first model: read sheet sets, DWG setups and print settings
    try:
        first_doc, _ = opener.get(paths[0])
    except Exception as error:
        forms.alert(u"Cannot open {}:\n{}".format(model_name(paths[0]), error),
                    title=TITLE)
        return
    skip_links = choose_links(first_doc)
    if skip_links is None:
        opener.close_all()
        return
    sets = choose_sets(first_doc)
    if not sets:
        opener.close_all()
        return
    settings = choose_options(first_doc)
    if not settings:
        opener.close_all()
        return
    settings["sets"] = sets
    link_text = link_summary(first_doc, skip_links)
    results = process(paths, settings, opener, skip_links)
    report(results, settings, link_text)


# =============================================================================
# QUICK PRINT - pick the model(s), confirm, print
# =============================================================================
def print_defaults(doc):
    """Last used printer / print setting / copies / sheet sets, checked
    against this model and this PC."""
    config = script.get_config()
    printers, default_printer = installed_printers()
    printer = config.get_option("printer", default_printer)
    if printer not in printers:
        printer = default_printer if default_printer in printers \
            else (printers[0] if printers else None)
    setting_names = [PRINT_CURRENT] + sorted(print_settings(doc).keys(),
                                             key=lambda n: n.lower())
    setting = config.get_option("print_setting", PRINT_CURRENT)
    if setting not in setting_names:
        setting = PRINT_CURRENT
    try:
        copies = max(1, int(config.get_option("copies", 1)))
    except Exception:
        copies = 1
    in_model = set(sheet_sets(doc).keys()) | set([ALL_SHEETS])
    sets = [n for n in (config.get_option("sets", u"") or u"").split(u"|")
            if n in in_model] or [ALL_SHEETS]
    return {"printers": printers, "printer": printer,
            "setting_names": setting_names, "print_setting": setting,
            "copies": copies, "sets": sets}


def change_print(doc, current):
    sets = choose_sets(doc)
    if not sets:
        return None
    skip = choose_links(doc)
    if skip is None:
        return None
    current["skip_links"] = skip
    chosen = choose_printer(doc, script.get_config())
    if not chosen:
        return None
    current.update(chosen)
    current["sets"] = sets
    return current


def count_sheets(doc, sets):
    ids = set()
    for set_name in sets:
        for view in views_of_set(doc, set_name) or []:
            ids.add(id_int(view))
    return len(ids)


def quick_print():
    """Pick model(s) -> one confirmation -> printed. Links, printer, print
    setting, copies and sheet sets as last used ('Change settings')."""
    bind()
    quiet_reset()
    opener = None
    try:
        paths = pick_models()
        if not paths:
            return
        opener = Opener()
        try:
            first_doc, _ = opener.get(paths[0])
        except Exception as error:
            forms.alert(u"Cannot open {}:\n{}".format(model_name(paths[0]), error),
                        title=QP_TITLE)
            return
        current = print_defaults(first_doc)
        current["skip_links"] = links_off()
        if not current["printers"]:
            forms.alert(u"No printers are installed on this PC.",
                        title=QP_TITLE)
            opener.close_all()
            return
        while True:
            sheets = count_sheets(first_doc, current["sets"])
            answer = forms.alert(
                u"Print {} sheet(s){}\n\nSheet sets: {}\nLinks: {}\n"
                u"Printer: {}\nPrint setting: {}\nCopies: {}".format(
                    sheets, u" per model, {} models".format(len(paths))
                    if len(paths) > 1 else u"",
                    u", ".join(current["sets"]),
                    link_summary(first_doc, current["skip_links"]),
                    current["printer"], current["print_setting"],
                    current["copies"]),
                title=QP_TITLE,
                options=[u"Print", u"Change settings", u"Cancel"])
            if answer == u"Print":
                break
            if answer != u"Change settings":
                opener.close_all()
                return
            if change_print(first_doc, current) is None:
                opener.close_all()
                return
        settings = {"folder": None, "pdf": False, "dwg": False,
                    "pdf_mode": PDF_PER_SHEET, "dwg_setup": DWG_DEFAULT,
                    "print": True, "printer": current["printer"],
                    "print_setting": current["print_setting"],
                    "copies": current["copies"], "sets": current["sets"]}
        link_text = link_summary(first_doc, current["skip_links"])
        results = process(paths, settings, opener, current["skip_links"])
        report(results, settings, link_text)
    except Exception:
        if opener is not None:
            opener.close_all()
        import traceback
        details = traceback.format_exc()
        output.print_md(u"## Quick Print stopped with an error")
        output.print_code(details)
        forms.alert(u"Quick Print stopped with an error. Please send a "
                    u"photo of the output window.\n\n" +
                    details.strip().split(u"\n")[-1], title=QP_TITLE)


def duration(seconds):
    if not seconds:
        return u"-"
    seconds = int(round(seconds))
    return u"{}:{:02d}".format(seconds // 60, seconds % 60)


def report(results, settings, link_mode):
    output.print_md(u"## JR Tools - Batch export {} - {} model(s)".format(
        VERSION, len(results)))
    output.print_md(u"Folder: `{}`  \nSheet sets: {}  \nLinks: {}".format(
        settings["folder"] or u"-", u", ".join(settings["sets"]), link_mode))
    output.print_md(u"Revit: {}".format(revit_version()))
    quiet = quiet_summary()
    if quiet:
        output.print_md(u"  \n".join(quiet))
    if settings.get("print"):
        output.print_md(u"Printer: {} - {} - {} copy(ies)".format(
            settings["printer"], settings["print_setting"],
            settings["copies"]))
    rows = [[r["model"], r["pdf"], r["dwg"], r["printed"],
             u", ".join(r["links"]) or u"-", len(r["problems"])]
            for r in results]
    output.print_table(rows, columns=[u"Model", u"PDF files", u"DWG files",
                                      u"Sheets printed", u"Links loaded",
                                      u"Problems"])
    output.print_md(u"### Where the time went (minutes:seconds)")
    phases = [(u"Open", "open"), (u"Links", "links"), (u"PDF", "pdf"),
              (u"DWG", "dwg"), (u"Print", "print")]
    time_rows = []
    for r in results:
        times = r.get("time", {})
        time_rows.append([r["model"]] + [duration(times.get(k)) for _, k in
                                         phases] +
                         [duration(sum(times.values()))])
    if len(results) > 1:
        time_rows.append([u"TOTAL"] + [duration(sum(r.get("time", {}).get(
            k, 0) for r in results)) for _, k in phases] + [duration(sum(
                sum(r.get("time", {}).values()) for r in results))])
    output.print_table(time_rows, columns=[u"Model"] + [p for p, _ in phases]
                       + [u"Total"])
    output.print_md(u"Open = time to open the model in the background "
                    u"(also when it was opened by 'Read links and sheet "
                    u"sets'); '-' = it was already open in Revit.")
    for r in results:
        if r["problems"]:
            output.print_md(u"### {}".format(r["model"]))
            for line in r["problems"]:
                output.print_md(u"- " + line)
    total_pdf = sum(r["pdf"] for r in results)
    total_dwg = sum(r["dwg"] for r in results)
    total_print = sum(r["printed"] for r in results)
    problems = sum(len(r["problems"]) for r in results)
    message = (u"{} PDF and {} DWG file(s) written, {} sheet(s) sent to the "
               u"printer, for {} model(s).\n{} problem(s) - see the output "
               u"window.".format(total_pdf, total_dwg, total_print,
                                 len(results), problems))
    if not settings["folder"]:
        forms.alert(message, title=TITLE)
        return
    answer = forms.alert(message, title=TITLE,
                         options=[u"Open folder", u"Close"])
    if answer == u"Open folder":
        try:
            os.startfile(settings["folder"])
        except Exception:
            pass


# =============================================================================
# JR TOOLS WINDOW - everything on one screen with a live preview
# =============================================================================
BRAND = u"JR Tools"
JR_INK = u"#1F3864"
JR_HEAD = u"#DCE8F6"
JR_LINE = u"#C9D6E8"
JR_BG = u"#F4F7FB"
JR_HL = u"#FFF6D9"
JR_MUTED = u"#5B6B84"

JR_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="JR Tools - Batch Export &amp; Print" Width="1290" Height="880"
        MinWidth="1000" MinHeight="640" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" ResizeMode="CanResizeWithGrip"
        Background="#F4F7FB" FontFamily="Segoe UI" FontSize="12.5"
        Foreground="#22324D">
  <Window.Resources>
    <SolidColorBrush x:Key="Ink" Color="#1F3864"/>
    <SolidColorBrush x:Key="Head" Color="#DCE8F6"/>
    <SolidColorBrush x:Key="Line" Color="#C9D6E8"/>
    <SolidColorBrush x:Key="Muted" Color="#5B6B84"/>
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
      <Setter Property="Margin" Value="0,8,0,4"/>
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
        <TextBlock Text="BATCH EXPORT &amp; PRINT" FontSize="21"
                   FontWeight="Bold" Foreground="#1F3864"/>
        <TextBlock x:Name="subtitle_text" Foreground="#5B6B84"
                   Text="PDF  |  DWG  |  PRINTER   -   models open in the background, never saved"/>
      </StackPanel>
      <StackPanel Grid.Column="2" Orientation="Horizontal"
                  VerticalAlignment="Center">
        <Button x:Name="src_cloud_btn" Content="ACC CLOUD MODELS"
                Click="src_cloud_click" Margin="0" Padding="14,7"/>
        <Button x:Name="src_files_btn" Content=".RVT FILES"
                Click="src_files_click" Margin="0" Padding="14,7"/>
      </StackPanel>
    </Grid>

    <!-- footer -->
    <Border DockPanel.Dock="Bottom" Background="White" BorderBrush="#C9D6E8"
            BorderThickness="0,1,0,0" Padding="18,10">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
          <Button Content="Cancel" Click="cancel_click" Margin="0"
                  Padding="18,8"/>
          <Button Content="Print only" Click="print_only_click"
                  Margin="8,0,0,0" Padding="18,8"/>
          <Button x:Name="go_btn" Content="EXPORT &amp; PRINT"
                  Click="go_click" Style="{StaticResource Primary}"/>
        </StackPanel>
        <TextBlock x:Name="status_text" VerticalAlignment="Center"
                   Foreground="#5B6B84" TextWrapping="Wrap"/>
      </DockPanel>
    </Border>

    <!-- main -->
    <Grid Margin="18,0,18,8">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="430"/>
      </Grid.ColumnDefinitions>

      <!-- column 1: models, links, sheet sets -->
      <ScrollViewer Grid.Column="0" VerticalScrollBarVisibility="Auto"
                    Margin="0,0,10,0">
        <StackPanel>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}">
                <DockPanel>
                  <TextBlock x:Name="models_count" DockPanel.Dock="Right"
                             Style="{StaticResource HeadNote}"/>
                  <Border Style="{StaticResource Num}">
                    <TextBlock Text="1" Style="{StaticResource NumText}"/>
                  </Border>
                  <TextBlock Text="MODELS" Style="{StaticResource HeadText}"/>
                </DockPanel>
              </Border>
              <StackPanel Margin="10,8">
                <TextBox x:Name="model_filter" TextChanged="model_filter_changed"
                         Margin="0,0,0,6" ToolTip="Type to filter models"/>
                <ScrollViewer MaxHeight="190" VerticalScrollBarVisibility="Auto">
                  <StackPanel x:Name="models_panel"/>
                </ScrollViewer>
                <WrapPanel Margin="0,8,0,0">
                  <Button x:Name="paste_btn" Content="+ Paste ACC link"
                          Click="paste_click"/>
                  <Button x:Name="cache_btn" Content="Models opened on this PC"
                          Click="cache_click"/>
                  <Button x:Name="browse_btn" Content="+ Add .rvt files"
                          Click="browse_click"/>
                </WrapPanel>
                <Button x:Name="load_btn" Click="load_click"
                        Content="Read links and sheet sets from ALL ticked models"
                        Background="#DCE8F6" HorizontalAlignment="Stretch"
                        Margin="0,2,0,0" Padding="10,6"/>
              </StackPanel>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}">
                <DockPanel>
                  <TextBlock x:Name="links_count" DockPanel.Dock="Right"
                             Style="{StaticResource HeadNote}"/>
                  <Border Style="{StaticResource Num}">
                    <TextBlock Text="2" Style="{StaticResource NumText}"/>
                  </Border>
                  <TextBlock Text="LINKS TO LOAD" Style="{StaticResource HeadText}"/>
                </DockPanel>
              </Border>
              <ScrollViewer MaxHeight="160" Margin="10,8"
                            VerticalScrollBarVisibility="Auto">
                <StackPanel x:Name="links_panel"/>
              </ScrollViewer>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}">
                <DockPanel>
                  <TextBlock x:Name="sets_count" DockPanel.Dock="Right"
                             Style="{StaticResource HeadNote}"/>
                  <Border Style="{StaticResource Num}">
                    <TextBlock Text="3" Style="{StaticResource NumText}"/>
                  </Border>
                  <TextBlock Text="SHEET SETS" Style="{StaticResource HeadText}"/>
                </DockPanel>
              </Border>
              <ScrollViewer MaxHeight="170" Margin="10,8"
                            VerticalScrollBarVisibility="Auto">
                <StackPanel x:Name="sets_panel"/>
              </ScrollViewer>
            </StackPanel>
          </Border>
        </StackPanel>
      </ScrollViewer>

      <!-- column 2: output, file name -->
      <ScrollViewer Grid.Column="1" VerticalScrollBarVisibility="Auto"
                    Margin="0,0,10,0">
        <StackPanel>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}">
                <DockPanel>
                  <Border Style="{StaticResource Num}">
                    <TextBlock Text="4" Style="{StaticResource NumText}"/>
                  </Border>
                  <TextBlock Text="OUTPUT" Style="{StaticResource HeadText}"/>
                </DockPanel>
              </Border>
              <Grid Margin="10,8">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="78"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <Grid.RowDefinitions>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="Auto"/>
                </Grid.RowDefinitions>
                <CheckBox x:Name="pdf_check" Content="PDF" FontWeight="Bold"
                          Click="option_changed" Margin="0,4"/>
                <ComboBox x:Name="pdf_mode" Grid.Column="1" Margin="0,3"
                          SelectionChanged="option_changed"/>
                <CheckBox x:Name="dwg_check" Grid.Row="1" Content="DWG"
                          FontWeight="Bold" Click="option_changed" Margin="0,4"/>
                <ComboBox x:Name="dwg_setup" Grid.Row="1" Grid.Column="1"
                          Margin="0,3" SelectionChanged="option_changed"/>
                <CheckBox x:Name="print_check" Grid.Row="2" Content="PRINT"
                          FontWeight="Bold" Click="option_changed" Margin="0,4"/>
                <ComboBox x:Name="printer_combo" Grid.Row="2" Grid.Column="1"
                          Margin="0,3" SelectionChanged="option_changed"/>
                <DockPanel Grid.Row="3" Grid.Column="1" Margin="0,3">
                  <TextBox x:Name="copies_box" DockPanel.Dock="Right" Width="42"
                           TextChanged="option_changed" ToolTip="Copies"/>
                  <TextBlock DockPanel.Dock="Right" Text="copies" Margin="8,0,6,0"
                             VerticalAlignment="Center" Foreground="#5B6B84"/>
                  <ComboBox x:Name="print_setting_combo"
                            SelectionChanged="option_changed"/>
                </DockPanel>
                <TextBlock Grid.Row="4" Text="FOLDER" FontWeight="Bold"
                           VerticalAlignment="Center" Margin="2,4"/>
                <DockPanel Grid.Row="4" Grid.Column="1" Margin="0,3">
                  <Button DockPanel.Dock="Right" Content="..." Margin="6,0,0,0"
                          Click="folder_click" Padding="10,2"/>
                  <TextBox x:Name="folder_box" TextChanged="option_changed"/>
                </DockPanel>
              </Grid>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}">
                <DockPanel>
                  <TextBlock DockPanel.Dock="Right" Style="{StaticResource HeadNote}"
                             Text="click a parameter to add it"/>
                  <Border Style="{StaticResource Num}">
                    <TextBlock Text="5" Style="{StaticResource NumText}"/>
                  </Border>
                  <TextBlock Text="FILE NAME" Style="{StaticResource HeadText}"/>
                </DockPanel>
              </Border>
              <StackPanel Margin="10,8">
                <Border BorderBrush="#C9D6E8" BorderThickness="1"
                        CornerRadius="4" Background="#FAFCFE" Padding="6"
                        MinHeight="38">
                  <WrapPanel x:Name="chips_panel"/>
                </Border>
                <TextBox x:Name="pattern_box" Margin="0,6,0,6"
                         FontFamily="Consolas" TextChanged="pattern_changed"
                         ToolTip="The pattern - you can also type here"/>
                <WrapPanel>
                  <TextBlock Text="Separator" VerticalAlignment="Center"
                             Margin="0,0,4,6" Foreground="#5B6B84"/>
                  <TextBox x:Name="sep_box" Width="30" Text="-"
                           Margin="0,0,10,6" TextAlignment="Center"/>
                  <TextBox x:Name="fixed_box" Width="90" Margin="0,0,4,6"
                           ToolTip="Fixed text, e.g. A4 or DWG-IS-FR"/>
                  <Button Content="+ Text" Click="add_text_click"/>
                  <Button Content="Remove last" Click="undo_click"/>
                  <Button Content="Clear" Click="clear_click"/>
                </WrapPanel>
                <TextBox x:Name="param_filter" TextChanged="param_filter_changed"
                         Margin="0,2,0,6" ToolTip="Search parameters"/>
                <ListBox x:Name="param_list" Height="230" BorderBrush="#C9D6E8"
                         SelectionChanged="param_picked"/>
              </StackPanel>
            </StackPanel>
          </Border>
        </StackPanel>
      </ScrollViewer>

      <!-- column 3: preview -->
      <Border Grid.Column="2" Style="{StaticResource Card}" VerticalAlignment="Top">
        <StackPanel>
          <Border Background="#1F3864" CornerRadius="6,6,0,0" Padding="12,8">
            <TextBlock Text="PREVIEW" Foreground="White" FontWeight="Bold"/>
          </Border>
          <StackPanel Margin="12,10">
            <UniformGrid Columns="3">
              <Border Background="#F4F7FB" BorderBrush="#C9D6E8"
                      BorderThickness="1" CornerRadius="6" Margin="0,0,6,0"
                      Padding="6">
                <StackPanel>
                  <TextBlock x:Name="stat_models" Text="0" FontSize="21"
                             FontWeight="Bold" Foreground="#1F3864"
                             HorizontalAlignment="Center"/>
                  <TextBlock Text="models" Foreground="#5B6B84" FontSize="11"
                             HorizontalAlignment="Center"/>
                </StackPanel>
              </Border>
              <Border Background="#F4F7FB" BorderBrush="#C9D6E8"
                      BorderThickness="1" CornerRadius="6" Margin="3,0"
                      Padding="6">
                <StackPanel>
                  <TextBlock x:Name="stat_sheets" Text="-" FontSize="21"
                             FontWeight="Bold" Foreground="#1F3864"
                             HorizontalAlignment="Center"/>
                  <TextBlock Text="sheets / model" Foreground="#5B6B84"
                             FontSize="11" HorizontalAlignment="Center"/>
                </StackPanel>
              </Border>
              <Border Background="#FFF6D9" BorderBrush="#EBD9A3"
                      BorderThickness="1" CornerRadius="6" Margin="6,0,0,0"
                      Padding="6">
                <StackPanel>
                  <TextBlock x:Name="stat_total" Text="-" FontSize="21"
                             FontWeight="Bold" Foreground="#5C4400"
                             HorizontalAlignment="Center"/>
                  <TextBlock Text="files + prints" Foreground="#5C4400"
                             FontSize="11" HorizontalAlignment="Center"/>
                </StackPanel>
              </Border>
            </UniformGrid>
            <TextBlock Text="FILE NAMES (all ticked models)" Style="{StaticResource Sub}"/>
            <ListBox x:Name="names_list" Height="210" FontFamily="Consolas"
                     FontSize="11.5" BorderBrush="#C9D6E8"/>
            <TextBlock Text="FOLDERS" Style="{StaticResource Sub}"/>
            <Border Background="#F4F7FB" BorderBrush="#C9D6E8"
                    BorderThickness="1" CornerRadius="4" Padding="8,5">
              <TextBlock x:Name="folders_text" FontFamily="Consolas"
                         FontSize="11.5" TextWrapping="Wrap"/>
            </Border>
            <Border x:Name="warn_border" Background="#FFF6D9" BorderBrush="#EBD9A3"
                    BorderThickness="1" CornerRadius="4" Padding="8,5"
                    Margin="0,8,0,0">
              <TextBlock x:Name="warn_text" Foreground="#5C4400"
                         TextWrapping="Wrap"/>
            </Border>
            <TextBlock Text="ON THE PRINTER" Style="{StaticResource Sub}"/>
            <Border Background="#F4F7FB" BorderBrush="#C9D6E8"
                    BorderThickness="1" CornerRadius="4" Padding="8,5">
              <TextBlock x:Name="printer_text" FontFamily="Consolas"
                         FontSize="11.5" TextWrapping="Wrap"/>
            </Border>
          </StackPanel>
        </StackPanel>
      </Border>
    </Grid>
  </DockPanel>
</Window>
"""


def jr_brush(hex_colour):
    from System.Windows.Media import BrushConverter
    return BrushConverter().ConvertFromString(hex_colour)


class JRBatchWindow(forms.WPFWindow):
    """JR Tools - Batch Export & Print in one window."""

    def __init__(self):
        forms.WPFWindow.__init__(self, JR_XAML, literal_string=True)
        self.Title = u"{} - Batch Export & Print - {}".format(BRAND, VERSION)
        self.config = script.get_config()
        self.opener = Opener()
        self.result = None
        self.first_doc = None
        self.first_entry = None
        self.sheets_by_set = {}
        self.docs = []                  # [(entry, doc)] read with load_click
        self.sheets_by_model = {}       # entry -> {set name: [ViewSheet]}
        self.param_rows = []
        self.model_checks = {}          # entry/path -> CheckBox
        self.ticked = set(e for e in (self.config.get_option(
            "last_models", u"") or u"").split(u";;") if e)
        self.file_paths = [p for p in self.ticked if not is_cloud(p)
                           and os.path.isfile(p)]
        self.cloud_entries = []
        self.link_checks = {}           # link key -> CheckBox
        self.set_checks = {}            # set name -> CheckBox
        self._busy = True
        # options from last time
        self.pdf_check.IsChecked = bool(self.config.get_option("pdf", True))
        self.dwg_check.IsChecked = bool(self.config.get_option("dwg", True))
        self.print_check.IsChecked = bool(
            self.config.get_option("send_to_printer", False))
        self.pdf_mode.ItemsSource = [PDF_PER_SHEET, PDF_PER_SET]
        self.pdf_mode.SelectedItem = self.config.get_option(
            "pdf_mode", PDF_PER_SHEET)
        if self.pdf_mode.SelectedItem is None:
            self.pdf_mode.SelectedIndex = 0
        self.dwg_setup.ItemsSource = [DWG_DEFAULT]
        self.dwg_setup.SelectedIndex = 0
        printers, default_printer = installed_printers()
        self.printer_combo.ItemsSource = printers
        last = self.config.get_option("printer", default_printer)
        self.printer_combo.SelectedItem = last if last in printers \
            else default_printer
        self.print_setting_combo.ItemsSource = [PRINT_CURRENT]
        self.print_setting_combo.SelectedIndex = 0
        self.copies_box.Text = u"{}".format(self.config.get_option("copies", 1))
        self.folder_box.Text = self.config.get_option("folder", u"") or u""
        self.pattern_box.Text = self.config.get_option(
            "name_pattern", DEFAULT_NAME_PATTERN) or DEFAULT_NAME_PATTERN
        # models
        self.cloud_entries = self.merge_cloud(saved_cloud_models(), [])
        self.source = u"cloud" if (self.cloud_entries or not
                                   self.file_paths) else u"files"
        self._busy = False
        self.set_source(self.source)
        self.status(u"Tick the models, then click 'Read links and sheet "
                    u"sets'. Revit: {}".format(revit_version()))

    # ---- small helpers -----------------------------------------------------
    def status(self, text):
        self.status_text.Text = text

    def merge_cloud(self, first, second):
        seen, merged = set(), []
        for entry in list(first) + list(second):
            if doc_key(entry) not in seen:
                seen.add(doc_key(entry))
                merged.append(entry)
        return sorted(merged, key=lambda e: cloud_parts(e)[0].lower())

    def make_check(self, text, checked, tag=None, tag_colour=None):
        from System.Windows import Thickness, VerticalAlignment
        from System.Windows.Controls import (CheckBox, DockPanel, TextBlock,
                                             Border, Dock)
        box = CheckBox()
        box.IsChecked = bool(checked)
        box.Margin = Thickness(0, 2, 0, 2)
        box.HorizontalContentAlignment = \
            System_HorizontalAlignment_Stretch()
        row = DockPanel()
        row.LastChildFill = True
        if tag:
            badge = Border()
            badge.Background = jr_brush(tag_colour or u"#EEF3FA")
            badge.CornerRadius = System_CornerRadius(8)
            badge.Padding = Thickness(6, 0, 6, 1)
            badge.Margin = Thickness(8, 0, 0, 0)
            label = TextBlock()
            label.Text = tag
            label.FontSize = 10.5
            label.Foreground = jr_brush(JR_MUTED)
            badge.Child = label
            DockPanel.SetDock(badge, Dock.Right)
            row.Children.Add(badge)
        name = TextBlock()
        name.Text = text
        name.TextWrapping = System_TextWrapping_Wrap()
        name.VerticalAlignment = VerticalAlignment.Center
        row.Children.Add(name)
        box.Content = row
        box.Click += self.any_changed
        return box

    def any_changed(self, sender, args):
        if sender in self.model_checks.values():
            self.ticked = set(e for e, c in self.model_checks.items()
                              if c.IsChecked)
        self.update_counts()
        self.update_preview()

    # ---- models --------------------------------------------------------------
    def set_source(self, source):
        self.source = source
        on, off = (self.src_cloud_btn, self.src_files_btn) \
            if source == u"cloud" else (self.src_files_btn, self.src_cloud_btn)
        on.Background = jr_brush(JR_INK)
        on.Foreground = jr_brush(u"#FFFFFF")
        off.Background = jr_brush(u"#FFFFFF")
        off.Foreground = jr_brush(JR_MUTED)
        cloud = source == u"cloud"
        from System.Windows import Visibility
        self.paste_btn.Visibility = Visibility.Visible if cloud \
            else Visibility.Collapsed
        self.cache_btn.Visibility = Visibility.Visible if cloud \
            else Visibility.Collapsed
        self.browse_btn.Visibility = Visibility.Collapsed if cloud \
            else Visibility.Visible
        self.build_models()

    def src_cloud_click(self, sender, args):
        self.set_source(u"cloud")

    def src_files_click(self, sender, args):
        self.set_source(u"files")

    def model_rows(self):
        if self.source == u"cloud":
            names = [cloud_parts(e)[0] for e in self.cloud_entries]
            rows = []
            for name, entry in zip(names, self.cloud_entries):
                label = name if names.count(name) == 1 else \
                    u"{}  [{}]".format(name, cloud_parts(entry)[2][:8])
                rows.append((entry, label, u"ACC"))
            return rows
        return [(p, model_name(p), u"RVT") for p in self.file_paths]

    def build_models(self):
        self.models_panel.Children.Clear()
        self.model_checks = {}
        text = (self.model_filter.Text or u"").strip().lower()
        rows = self.model_rows()
        for entry, label, tag in rows:
            if text and text not in label.lower():
                continue
            box = self.make_check(label, entry in self.ticked, tag,
                                  u"#E4F1E8" if tag == u"ACC" else None)
            self.model_checks[entry] = box
            self.models_panel.Children.Add(box)
        if not rows:
            from System.Windows.Controls import TextBlock
            hint = TextBlock()
            hint.TextWrapping = System_TextWrapping_Wrap()
            hint.Foreground = jr_brush(JR_MUTED)
            hint.Text = (u"No ACC models yet - click 'Models opened on this "
                         u"PC' or '+ Paste ACC link'." if self.source ==
                         u"cloud" else u"Click '+ Add .rvt files'.")
            self.models_panel.Children.Add(hint)
        self.update_counts()
        self.update_preview()

    def model_filter_changed(self, sender, args):
        self.build_models()

    def ticked_models(self):
        return [entry for entry, _, _ in self.model_rows()
                if entry in self.ticked]

    def paste_click(self, sender, args):
        added = add_from_links()
        if added:
            self.cloud_entries = self.merge_cloud(self.cloud_entries, added)
            self.ticked.update(added)
            self.build_models()

    def cache_click(self, sender, args):
        found = cached_cloud_models()
        self.cloud_entries = self.merge_cloud(self.cloud_entries, found)
        self.build_models()
        self.status(u"{} ACC model(s) found in Revit's cache on this PC."
                    .format(len(found)))

    def browse_click(self, sender, args):
        paths = forms.pick_file(file_ext="rvt", multi_file=True,
                                title=u"Revit models")
        for path in as_list(paths):
            if path.lower().endswith(u".rvt") and path not in self.file_paths:
                self.file_paths.append(path)
                self.ticked.add(path)
        self.build_models()

    # ---- first model: links, sets, setups, parameters -------------------------
    def load_click(self, sender, args):
        models = self.ticked_models()
        if not models:
            forms.alert(u"Tick at least one model first.", title=self.Title)
            return
        # free models that were read before but are no longer ticked
        for entry, _ in self.docs:
            if entry not in models:
                self.opener.close(entry)
        docs, failed = [], []
        progress = None
        try:
            progress = forms.ProgressBar(
                title=u"Opening model {value} of {max_value} in the "
                      u"background...", cancellable=True)
            progress.__enter__()
        except Exception:
            progress = None
        try:
            for index, entry in enumerate(models):
                if progress is not None:
                    if progress.cancelled:
                        break
                    progress.update_progress(index, len(models))
                self.status(u"Opening {} ({} of {})...".format(
                    model_name(entry), index + 1, len(models)))
                try:
                    doc, _ = self.opener.get(entry)
                    docs.append((entry, doc))
                except Exception as error:
                    failed.append(u"{}: {}".format(model_name(entry), error))
        finally:
            if progress is not None:
                try:
                    progress.__exit__(None, None, None)
                except Exception:
                    pass
        if failed:
            forms.alert(u"Could not open:\n" + u"\n".join(failed),
                        title=self.Title)
        if not docs:
            self.status(u"No model could be opened.")
            return
        self.docs = docs
        self.first_entry, self.first_doc = docs[0]
        self.fill_from_docs(docs)
        self.status(u"Read {} model(s) - tick links and sheet sets, check the "
                    u"preview, then Export.".format(len(docs)))

    def fill_from_docs(self, docs):
        self._busy = True
        count = len(docs)
        # links: every top-level link of every model, once
        self.links_panel.Children.Clear()
        self.link_checks = {}
        off = links_off()
        names, used_by = {}, {}
        for entry, doc in docs:
            for name, key in model_links(doc):
                names.setdefault(key, name)
                used_by.setdefault(key, set()).add(entry)
        for key in sorted(names, key=lambda k: names[k].lower()):
            tag = link_tag(names[key])
            if count > 1:
                tag = u"{}  {}/{}".format(tag, len(used_by[key]), count)
            box = self.make_check(names[key], key not in off, tag)
            self.link_checks[key] = box
            self.links_panel.Children.Add(box)
        # sheet sets: by name, across the models
        self.sets_panel.Children.Clear()
        self.set_checks = {}
        remembered = set((self.config.get_option("sets", u"") or u"")
                         .split(u"|"))
        self.sheets_by_model = {}
        set_names = set()
        for entry, doc in docs:
            by_set = {}
            for name in list(sheet_sets(doc).keys()) + [ALL_SHEETS]:
                by_set[name] = [v for v in (views_of_set(doc, name) or [])
                                if isinstance(v, DB.ViewSheet)]
                set_names.add(name)
            self.sheets_by_model[entry] = by_set
        self.sheets_by_set = self.sheets_by_model[docs[0][0]]
        ordered = sorted((n for n in set_names if n != ALL_SHEETS),
                         key=lambda n: n.lower()) + [ALL_SHEETS]
        for name in ordered:
            counts = [len(self.sheets_by_model[e][name]) for e, _ in docs
                      if name in self.sheets_by_model[e]]
            tag = u"{} sheets".format(sum(counts))
            if count > 1:
                tag += u"  in {}/{}".format(len(counts), count)
            box = self.make_check(name, name in remembered, tag)
            self.set_checks[name] = box
            self.sets_panel.Children.Add(box)
        # DWG setups / print settings / parameters: from the first model
        doc = docs[0][1]
        try:
            setups = sorted(DB.ExportDWGSettings.ListNames(doc),
                            key=lambda n: n.lower())
        except Exception:
            setups = []
        self.dwg_setup.ItemsSource = [DWG_DEFAULT] + list(setups)
        last = self.config.get_option("dwg_setup", DWG_DEFAULT)
        self.dwg_setup.SelectedItem = last if last in setups else DWG_DEFAULT
        settings = [PRINT_CURRENT] + sorted(print_settings(doc).keys(),
                                            key=lambda n: n.lower())
        self.print_setting_combo.ItemsSource = settings
        last = self.config.get_option("print_setting", PRINT_CURRENT)
        self.print_setting_combo.SelectedItem = last if last in settings \
            else PRINT_CURRENT
        sheets = all_sheets(doc)
        self.param_rows = sheet_parameters(doc, sheets[0]) if sheets else []
        self._busy = False
        self.show_params()
        self.update_counts()
        self.update_preview()

    def fill_from_doc(self, doc):
        self.fill_from_docs([(self.first_entry, doc)])

    # ---- output options ----------------------------------------------------
    def option_changed(self, sender, args):
        if not getattr(self, "_busy", True):
            self.update_preview()

    def folder_click(self, sender, args):
        folder = forms.pick_folder(title=u"Output folder for PDF / DWG")
        if folder:
            self.folder_box.Text = folder

    # ---- file name -----------------------------------------------------------
    def show_params(self):
        text = (self.param_filter.Text or u"").strip().lower()
        self._shown_params = [r for r in self.param_rows
                              if not text or text in r[1].lower()]
        self.param_list.ItemsSource = [u"+  " + r[1]
                                       for r in self._shown_params]

    def param_filter_changed(self, sender, args):
        self.show_params()

    def param_picked(self, sender, args):
        index = self.param_list.SelectedIndex
        if index < 0 or not getattr(self, "_shown_params", None):
            return
        field = self._shown_params[index][0]
        self.param_list.SelectedIndex = -1
        self.append_part(u"{" + field + u"}")

    def append_part(self, part):
        current = self.pattern_box.Text or u""
        sep = self.sep_box.Text or u""
        self.pattern_box.Text = current + (sep if current and not
                                           current.endswith(sep) else u"") \
            + part

    def add_text_click(self, sender, args):
        text = (self.fixed_box.Text or u"").strip()
        if text:
            self.append_part(text)
            self.fixed_box.Text = u""

    def undo_click(self, sender, args):
        parts = re.findall(r"\{[^{}]+\}|[^{}]+", self.pattern_box.Text or u"")
        if parts:
            parts.pop()
        sep = self.sep_box.Text or u""
        text = u"".join(parts)
        if sep and text.endswith(sep):
            text = text[:-len(sep)]
        self.pattern_box.Text = text

    def clear_click(self, sender, args):
        self.pattern_box.Text = u""

    def pattern_changed(self, sender, args):
        self.draw_chips()
        if not getattr(self, "_busy", True):
            self.update_preview()

    def draw_chips(self):
        from System.Windows import Thickness
        from System.Windows.Controls import Border, TextBlock
        self.chips_panel.Children.Clear()
        parts = []
        for part in re.findall(r"\{[^{}]+\}|[^{}]+",
                               self.pattern_box.Text or u""):
            if part.startswith(u"{"):
                parts.append(part)
            else:       # fixed text: separators shown on their own
                parts.extend(p for p in re.split(r"([-_. ]+)", part) if p)
        for part in parts:
            chip = Border()
            chip.CornerRadius = System_CornerRadius(11)
            chip.Padding = Thickness(8, 1, 8, 2)
            chip.Margin = Thickness(0, 2, 4, 2)
            label = TextBlock()
            label.FontWeight = System_FontWeight_SemiBold()
            label.Foreground = jr_brush(JR_INK)
            if part.startswith(u"{"):
                chip.Background = jr_brush(JR_HEAD)
                chip.BorderBrush = jr_brush(u"#B8CBE6")
                chip.BorderThickness = Thickness(1)
                label.Text = part[1:-1]
            elif part.strip(u" -_.") == u"":
                chip.Padding = Thickness(1, 1, 1, 2)
                chip.Margin = Thickness(0, 2, 4, 2)
                label.Text = part
                label.Foreground = jr_brush(JR_MUTED)
            else:
                chip.Background = jr_brush(u"#FFFFFF")
                chip.BorderBrush = jr_brush(u"#B8CBE6")
                chip.BorderThickness = Thickness(1)
                label.Text = part
            chip.Child = label
            self.chips_panel.Children.Add(chip)

    # ---- preview ---------------------------------------------------------------
    def chosen_sets(self):
        return [n for n, c in self.set_checks.items() if c.IsChecked]

    def chosen_sheets(self, entry=None):
        """Ticked sheets of one model (default: the first read model)."""
        by_set = self.sheets_by_model.get(entry) if entry is not None \
            else self.sheets_by_set
        seen, sheets = set(), []
        for name in sorted((by_set or {}).keys(), key=lambda n: n.lower()):
            box = self.set_checks.get(name)
            if not box or not box.IsChecked:
                continue
            for view in by_set[name]:
                if id_int(view) not in seen:
                    seen.add(id_int(view))
                    sheets.append(view)
        return sorted(sheets, key=lambda v: v.SheetNumber)

    def read_entries(self):
        """Ticked models that were read, in order."""
        ticked = self.ticked_models()
        return [e for e, _ in self.docs if e in ticked]

    def update_counts(self):
        rows = self.model_rows()
        self.models_count.Text = u"{} of {} ticked".format(
            len([1 for e, _, _ in rows if e in self.ticked]), len(rows))
        if self.link_checks:
            self.links_count.Text = u"{} of {}{}".format(
                len([1 for c in self.link_checks.values() if c.IsChecked]),
                len(self.link_checks),
                u"  -  {} model(s)".format(len(self.docs))
                if len(self.docs) > 1 else u"  -  from ACC" if self.first_entry and
                is_cloud(self.first_entry) else u"")
        else:
            self.links_count.Text = u"read from the ticked models" \
                if self.first_doc is None else u"no links"
        self.sets_count.Text = u"{} of {}".format(
            len(self.chosen_sets()), len(self.set_checks)) \
            if self.set_checks else u"read from the ticked models"

    def update_preview(self):
        if getattr(self, "_busy", True):
            return
        models = self.ticked_models()
        pdf = bool(self.pdf_check.IsChecked)
        dwg = bool(self.dwg_check.IsChecked)
        prn = bool(self.print_check.IsChecked)
        per_set = self.pdf_mode.SelectedItem == PDF_PER_SET
        self.go_btn.Content = u"EXPORT & PRINT" if (pdf or dwg) and prn \
            else (u"PRINT" if prn else u"EXPORT")
        self.stat_models.Text = u"{}".format(len(models))
        NAME_PATTERN[0] = (self.pattern_box.Text or u"").strip() or \
            DEFAULT_NAME_PATTERN
        read = self.read_entries() if self.first_doc is not None else []
        sheets = []
        for entry in read:
            sheets.extend(self.chosen_sheets(entry))
        if self.first_doc is None:
            self.stat_sheets.Text = u"-"
            self.stat_total.Text = u"-"
            self.names_list.ItemsSource = [
                u"Click 'Read links and sheet sets'", u"to see the file names."]
        else:
            sets = len(self.chosen_sets())
            total, names = 0, []
            ext = (u".pdf" if pdf and not per_set else u"") + \
                (u" .dwg" if dwg else u"")
            for entry in read:
                model_sheets = self.chosen_sheets(entry)
                n = len(model_sheets)
                total += (sets if per_set else n) * pdf + n * dwg + n * prn
                if len(read) > 1:
                    names.append(u"--- {}  ({} sheets) ---".format(
                        model_name(entry), n))
                if per_set and pdf:
                    names.append(u"{} - {}.pdf".format(
                        model_name(entry), u", ".join(self.chosen_sets())))
                used = set()
                for view in model_sheets:
                    names.append(u"{}   {}".format(
                        unique_name(view_file_name(view), used), ext.strip()))
            self.stat_sheets.Text = u"{}".format(len(sheets))
            self.stat_total.Text = u"{}".format(total)
            self.names_list.ItemsSource = names[:200] + (
                [u"... {} more".format(len(names) - 200)]
                if len(names) > 200 else [])
        # folders
        folder = (self.folder_box.Text or u"").strip()
        if pdf or dwg:
            lines = [(folder or u"(choose a folder)") + u"\\"]
            for index, entry in enumerate(models[:6]):
                lines.append(u" {} {}\\  {}{}".format(
                    u"L" if index == len(models[:6]) - 1 else u"|-",
                    model_name(entry)[:34], u"PDF\\ " if pdf else u"",
                    u"DWG\\" if dwg else u""))
            if len(models) > 6:
                lines.append(u"    ... {} more".format(len(models) - 6))
            self.folders_text.Text = u"\n".join(lines)
        else:
            self.folders_text.Text = u"(no files - printing only)"
        # warnings
        warnings = []
        if (pdf or dwg) and not folder:
            warnings.append(u"Choose an output folder.")
        if models and self.first_doc is None:
            warnings.append(u"Click 'Read links and sheet sets' to open the "
                            u"ticked models.")
        unread = [e for e in models if e not in set(x for x, _ in self.docs)]
        if self.first_doc is not None and unread:
            warnings.append(u"{} ticked model(s) not read yet - click 'Read "
                            u"links and sheet sets' again (or they use the "
                            u"same sets by name).".format(len(unread)))
        for entry in read:
            missing = [n for n in self.chosen_sets()
                       if n not in self.sheets_by_model.get(entry, {})]
            if missing:
                warnings.append(u"{}: no set {}".format(
                    model_name(entry), u", ".join(missing)))
        if self.first_doc is not None and not self.chosen_sets():
            warnings.append(u"Tick at least one sheet set.")
        if sheets and u"{current revision}" in NAME_PATTERN[0].lower():
            empty = len([v for v in sheets
                         if not name_field(v, u"Current Revision")])
            if empty:
                warnings.append(u"{} sheet(s) have no revision - their names "
                                u"skip it.".format(empty))
        if sheets:
            clash = 0
            for entry in read:
                raw = [view_file_name(v).lower()
                       for v in self.chosen_sheets(entry)]
                clash += len(raw) - len(set(raw))
            if clash:
                warnings.append(u"{} sheet(s) get the same name - '(2)' is "
                                u"added. Add a parameter like Sheet "
                                u"Number.".format(clash))
        from System.Windows import Visibility
        self.warn_border.Visibility = Visibility.Visible if warnings \
            else Visibility.Collapsed
        self.warn_text.Text = u"\n".join(u"! " + w for w in warnings)
        # printer
        if prn:
            self.printer_text.Text = u"{}  |  {}  |  {} copy(ies)\n{} sheet(s) " \
                u"in total, in sheet-number order".format(
                    self.printer_combo.SelectedItem or u"(no printer)",
                    self.print_setting_combo.SelectedItem or PRINT_CURRENT,
                    self.copies(), len(sheets) if sheets else u"-")
        else:
            self.printer_text.Text = u"(printing is off)"

    def copies(self):
        try:
            return max(1, int(self.copies_box.Text))
        except Exception:
            return 1

    # ---- go ------------------------------------------------------------------
    def collect(self, print_only):
        models = self.ticked_models()
        pdf = bool(self.pdf_check.IsChecked) and not print_only
        dwg = bool(self.dwg_check.IsChecked) and not print_only
        prn = bool(self.print_check.IsChecked) or print_only
        problems = []
        if not models:
            problems.append(u"Tick at least one model.")
        if self.first_doc is None:
            problems.append(u"Click 'Read links and sheet sets' first.")
        elif not self.chosen_sets():
            problems.append(u"Tick at least one sheet set.")
        if not (pdf or dwg or prn):
            problems.append(u"Switch on PDF, DWG or Print.")
        folder = (self.folder_box.Text or u"").strip()
        if (pdf or dwg) and not folder:
            problems.append(u"Choose an output folder.")
        if prn and not self.printer_combo.SelectedItem:
            problems.append(u"Choose a printer.")
        if problems:
            forms.alert(u"\n".join(problems), title=self.Title)
            return None
        pattern = (self.pattern_box.Text or u"").strip() or \
            DEFAULT_NAME_PATTERN
        settings = {"pdf": pdf, "dwg": dwg, "print": prn,
                    "pdf_mode": self.pdf_mode.SelectedItem or PDF_PER_SHEET,
                    "dwg_setup": self.dwg_setup.SelectedItem or DWG_DEFAULT,
                    "printer": self.printer_combo.SelectedItem,
                    "print_setting": self.print_setting_combo.SelectedItem
                    or PRINT_CURRENT,
                    "copies": self.copies(),
                    "folder": folder if (pdf or dwg) else None,
                    "name_pattern": pattern, "sets": self.chosen_sets()}
        if prn and not forms.alert(
                u"Send {} sheet(s) from {} model(s) to\n{}\nusing "
                u"'{}', {} copy(ies)?".format(
                    sum(len(self.chosen_sheets(e)) for e in
                        self.read_entries()) or len(self.chosen_sheets()),
                    len(models),
                    settings["printer"], settings["print_setting"],
                    settings["copies"]), title=self.Title, yes=True, no=True):
            return None
        # remember everything
        skip = set(k for k, c in self.link_checks.items() if not c.IsChecked)
        off = (links_off() - set(self.link_checks.keys())) | skip
        config = self.config
        config.links_off = u"|".join(sorted(off))
        config.sets = u"|".join(settings["sets"])
        config.pdf = bool(self.pdf_check.IsChecked)
        config.dwg = bool(self.dwg_check.IsChecked)
        config.send_to_printer = bool(self.print_check.IsChecked)
        config.pdf_mode = settings["pdf_mode"]
        config.dwg_setup = settings["dwg_setup"]
        config.printer = settings["printer"] or u""
        config.print_setting = settings["print_setting"]
        config.copies = settings["copies"]
        config.folder = folder
        config.name_pattern = pattern
        config.last_models = u";;".join(models)
        script.save_config()
        for entry in models:
            if is_cloud(entry):
                remember_cloud(entry)
        return models, settings, skip

    def go_click(self, sender, args):
        self.finish(False)

    def print_only_click(self, sender, args):
        self.finish(True)

    def finish(self, print_only):
        collected = self.collect(print_only)
        if collected:
            self.result = collected
            self.Close()

    def cancel_click(self, sender, args):
        self.Close()


def link_tag(name):
    """Short discipline tag for a link name (ARCH, STR, MECH...)."""
    upper = name.upper()
    for words, tag in (((u"-ARC", u"ARCH", u"-AR-"), u"ARCH"),
                       ((u"-STR", u"-ST-", u"STRUCT"), u"STR"),
                       ((u"-ME-", u"MECH", u"-HVAC", u"-MEP"), u"MECH"),
                       ((u"-PL-", u"PLUMB", u"-PH-"), u"PLUMB"),
                       ((u"-EL-", u"ELEC"), u"ELEC"),
                       ((u"-FP-", u"-FR-", u"FIRE"), u"FIRE"),
                       ((u"COORD", u"-CO-"), u"COORD"),
                       ((u"CIVIL", u"-CI-", u"-CV-"), u"CIVIL")):
        if any(w in upper for w in words):
            return tag
    return u"LINK"


def System_CornerRadius(value):
    from System.Windows import CornerRadius
    return CornerRadius(value)


def System_TextWrapping_Wrap():
    from System.Windows import TextWrapping
    return TextWrapping.Wrap


def System_FontWeight_SemiBold():
    from System.Windows import FontWeights
    return FontWeights.SemiBold


def System_HorizontalAlignment_Stretch():
    from System.Windows import HorizontalAlignment
    return HorizontalAlignment.Stretch


class WindowFailed(Exception):
    pass


def run_window():
    """Open the JR Tools window; run the export after it closes."""
    try:
        window = JRBatchWindow()
    except Exception:
        import traceback
        raise WindowFailed(traceback.format_exc())
    window.ShowDialog()
    if not window.result:
        window.opener.close_all()
        return
    models, settings, skip = window.result
    link_text = u"; ".join(u"{}: {}".format(model_name(e), link_summary(d, skip))
                           for e, d in window.docs) or \
        link_summary(window.first_doc, skip)
    results = process(models, settings, window.opener, skip)
    report(results, settings, link_text)
