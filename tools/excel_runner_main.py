

# =============================================================================
# Schematics from Excel - run outside Revit (the Excel button / double-click)
# =============================================================================
RUNNER_VERSION = VERSION + u" - Excel runner"
SETTINGS_FILE = u"schematics_settings.txt"
SETTINGS_TEXT = u"""# Schematics from Excel - settings (KEY = value, # = comment)
# Empty values: as set in the Revit Schematics button (pyRevit settings),
# else the default.

# Your CAD blocks file (your schematic drawing saved as DXF from AutoCAD)
BLOCKS =

# Demand factor for boards whose Excel row has no MDL:
# 0.8 (or 80%) for all, or by the start of the board name: SMDB=0.6; DB=0.8
DEMAND =

# Busbar width as AutoCAD shows it (empty = as your drawing, 0 = a line)
BUS_WIDTH =

# TCL / MDL on the drawing in kVA or kW
LOAD_UNIT = kVA

# Ways to USMDB / UPS fed boards: 2 feeders (UPS input + bypass) or 1
UPS_FEEDERS = 2

# Folder for the files (empty = a folder 'Schematics' next to the Excel)
OUTPUT =

# All boards file in frames: rows, a new frame when one is full, your
# table top right in each (frame / table: blocks of your BLOCKS file)
SHEETS = yes

# Also write the summary sheet (yes / no) and open the folder when done
SUMMARY = yes
OPEN_FOLDER = yes
"""


class RunnerConfig(object):
    """get_option() like pyRevit's config, from the settings file and the
    Revit button's own pyRevit settings"""

    def __init__(self, values):
        self.values = values

    def get_option(self, key, default=None):
        value = self.values.get(key)
        return default if value in (None, u"") else value


def pyrevit_settings():
    """the Schematics button's settings in pyRevit's config file (blocks
    file, block matching, busbar width, demand factor, kVA) - {} if none"""
    import ast
    path = os.path.join(os.environ.get("APPDATA", u""), u"pyRevit",
                        u"pyRevit_config.ini")
    if not os.path.isfile(path):
        return {}
    best = {}
    section = {}
    try:
        with io.open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except Exception:
        return {}
    for line in lines + [u"[end]"]:
        text = line.strip()
        if text.startswith(u"[") and text.endswith(u"]"):
            if len([k for k in section if k.startswith(u"sch_")]) > \
                    len([k for k in best if k.startswith(u"sch_")]):
                best = section
            section = {}
            continue
        if u"=" not in text or text.startswith((u"#", u";")):
            continue
        key, value = [t.strip() for t in text.split(u"=", 1)]
        try:
            value = ast.literal_eval(value)
        except Exception:
            pass
        section[key] = value
    return best


def runner_settings(script_dir):
    """settings file next to the script (written when missing) over the
    Revit button's settings"""
    values = dict(pyrevit_settings())
    path = os.path.join(script_dir, SETTINGS_FILE)
    if not os.path.isfile(path):
        try:
            with io.open(path, "w", encoding="utf-8") as f:
                f.write(SETTINGS_TEXT)
        except Exception:
            pass
    own = {}
    if os.path.isfile(path):
        with io.open(path, "r", encoding="utf-8-sig") as f:
            for line in f.read().splitlines():
                text = line.strip()
                if not text or text.startswith(u"#") or u"=" not in text:
                    continue
                key, value = [t.strip() for t in text.split(u"=", 1)]
                own[key.upper()] = value
    keys = {u"BLOCKS": u"sch_library", u"DEMAND": u"sch_demand",
            u"BUS_WIDTH": u"sch_bus_width"}
    for key, name in keys.items():
        if own.get(key):
            values[name] = own[key]
            if key == u"BLOCKS":
                values.setdefault(u"sch_use_library", True)
    if own.get(u"LOAD_UNIT"):
        values[u"sch_kva"] = u"kw" not in own[u"LOAD_UNIT"].lower()
    if own.get(u"UPS_FEEDERS"):
        values[u"sch_ups_one"] = own[u"UPS_FEEDERS"].strip() == u"1"
    values[u"output"] = own.get(u"OUTPUT", u"")
    values[u"sch_sheets"] = own.get(u"SHEETS", u"yes").lower() not in (
        u"no", u"n", u"0", u"false")
    values[u"summary"] = own.get(u"SUMMARY", u"yes").lower() not in (
        u"no", u"n", u"0", u"false")
    values[u"open"] = own.get(u"OPEN_FOLDER", u"yes").lower() not in (
        u"no", u"n", u"0", u"false")
    return RunnerConfig(values), path


def ask_excel_path():
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        return None
    root = tkinter.Tk()
    root.withdraw()
    path = filedialog.askopenfilename(
        title=u"Your Excel with the boards and their ways",
        filetypes=[(u"Excel", u"*.xlsx *.xlsm"), (u"CSV", u"*.csv")])
    root.destroy()
    return path or None


def report_html(boards, problems, files, excel, symbols):
    parts = [u"<html><head><meta charset='utf-8'><title>Schematics</title>"
             u"<style>body{font-family:Segoe UI,Arial;background:#F4F7FB;"
             u"color:#1F3864;margin:24px}h1{font-size:20px}h2{font-size:16px;"
             u"background:#DCE8F6;padding:6px 10px}.n{color:#8a5a00}"
             u"svg{background:#2b2f3a;width:760px;max-width:100%;height:auto}"
             u"</style></head><body>",
             u"<h1>Schematics from Excel</h1><p>{}<br>{}<br>Symbols: {}</p>"
             .format(xml_escape(RUNNER_VERSION), xml_escape(excel),
                     xml_escape(symbols.describe()))]
    for text in problems:
        parts.append(u"<p class='n'>{}</p>".format(xml_escape(text)))
    for board in boards:
        parts.append(u"<h2>{} - {} ways, fed from {}</h2>".format(
            xml_escape(board[u"name"]), len(board[u"rows"]),
            xml_escape(board[u"fed"] or u"?")))
        parts.append(u"<p>{}</p>".format(xml_escape(board.get(u"demand")
                                                    or u"")))
        for note in board[u"notes"]:
            parts.append(u"<p class='n'>- {}</p>".format(xml_escape(note)))
        try:
            parts.append(preview_svg([board], symbols))
        except Exception:
            parts.append(u"<pre>{}</pre>".format(xml_escape(
                traceback.format_exc())))
    parts.append(u"<h2>Files</h2><ul>" + u"".join(
        u"<li>{}</li>".format(xml_escape(f)) for f in files) + u"</ul>")
    parts.append(u"</body></html>")
    return u"\n".join(parts)


def run_excel(argv):
    import datetime
    import sys
    script_dir = os.path.dirname(os.path.abspath(argv[0]))
    config, settings_path = runner_settings(script_dir)
    excel = argv[1] if len(argv) > 1 and argv[1] else ask_excel_path()
    if not excel:
        print(u"No Excel chosen.")
        return 1
    excel = os.path.abspath(excel)
    print(u"Schematics from Excel - {}".format(RUNNER_VERSION))
    print(u"Excel   : {}".format(excel))
    print(u"Settings: {}".format(settings_path))
    set_load_unit(config)
    folder = config.get_option(u"output") or os.path.join(
        os.path.dirname(excel), u"Schematics")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    boards, problems = excel_boards(excel, demand_setting(config))
    wanted = [a for a in argv[2:] if a]
    if wanted:                           # board names given: only those
        keys = set(w.upper() for w in wanted)
        boards = [b for b in boards if b[u"name"].upper() in keys]
    for text in problems:
        print(u"  ! " + text)
    symbols = Symbols()
    library_path = config.get_option(u"sch_library", u"") or u""
    if library_path and os.path.isfile(library_path) and \
            config.get_option(u"sch_use_library", True):
        try:
            library = load_library(library_path)
            symbols = Symbols(library, resolve_mapping(
                library, saved_mapping(config)))
        except Exception:
            problems.append(u"CAD blocks file {} not read:\n{}".format(
                library_path, traceback.format_exc()))
    elif library_path:
        problems.append(u"CAD blocks file not found: {} - built-in symbols "
                        u"used".format(library_path))
    symbols.bus_setting = bus_setting(config)
    print(u"Symbols : {}".format(symbols.describe()))
    files = []
    stamp = datetime.date.today().strftime("%Y%m%d")
    if boards:
        jobs = [([b], u"{} - schematic.dxf".format(safe_file_name(
            b[u"name"]))) for b in boards]
        if len(boards) > 1:
            jobs.append((boards, u"schematics-{}.dxf".format(stamp)))
        for group, name in jobs:
            path = free_path(os.path.join(folder, name))
            try:
                write_dxf(group, path, symbols, sheets=bool(
                    config.get_option(u"sch_sheets", True)) and
                    name.startswith(u"schematics-"))
                files.append(path)
            except Exception:
                problems.append(u"{}:\n{}".format(name,
                                                  traceback.format_exc()))
        if config.get_option(u"summary", True):
            path = free_path(os.path.join(
                folder, u"summary-schematics-{}.xlsx".format(stamp)))
            try:
                table, strong = summary_table(boards)
                write_xlsx(path, [(SUMMARY_SHEET, table, strong)])
                files.append(path)
            except Exception:
                problems.append(u"summary sheet:\n" + traceback.format_exc())
    for board in boards:
        print(u"\n{} - {} ways, fed from {}".format(
            board[u"name"], len(board[u"rows"]), board[u"fed"] or u"?"))
        print(u"  " + (board.get(u"demand") or u""))
        for note in board[u"notes"]:
            print(u"  - " + note)
    report = free_path(os.path.join(folder, u"schematics report.html"))
    try:
        with io.open(report, "w", encoding="utf-8") as f:
            f.write(report_html(boards, problems, files, excel, symbols))
        files.append(report)
    except Exception:
        problems.append(u"report:\n" + traceback.format_exc())
    print(u"\n{} board(s), {} file(s) in {}".format(len(boards), len(files),
                                                   folder))
    for text in problems:
        print(u"\nPROBLEM: " + text)
    if config.get_option(u"open", True) and hasattr(os, "startfile"):
        try:
            os.startfile(report)
            os.startfile(folder)
        except Exception:
            pass
    if problems or not boards:
        try:
            input(u"\nPress Enter to close ...")
        except Exception:
            pass
        return 1 if not boards else 0
    sys.stdout.flush()
    return 0
