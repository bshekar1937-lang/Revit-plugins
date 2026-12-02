# Panel Tools (pyRevit extension)

Panel schedule tools for Revit 2024 (also 2023 - 2027).

## Install

1. Copy the whole `PanelTools.extension` folder somewhere permanent,
   e.g. `C:\pyRevit-extensions\PanelTools.extension`.
2. pyRevit tab -> Settings -> Custom Extension Directories -> add the folder
   that *contains* `PanelTools.extension` (here `C:\pyRevit-extensions`).
3. Save settings and Reload. A **PanelTools** tab appears.

## Buttons

| Button | What it does |
|---|---|
| **Panel Tools** | All tools in one window with tabs (start here) |
| Template Editor | Template tools from a menu |
| Schedule Manager | Switch / create schedules, auto by panel name |
| Bulk Delete Templates | Delete templates, skip or reassign used ones |

All buttons share the code in `lib/panelsched/`:

- `editor.py` - Excel CSV export/import, column editor, copy layout, bulk
  formatting (incl. borders), grid editor, list available parameters
- `manager.py` - switch schedules, create missing, auto by panel name
- `delete.py` - bulk delete with reassign
- `hub.py` - the tabbed Panel Tools window

Every action shows its changes first and is a single Undo (Ctrl+Z).
Test on a copy of a project first.
