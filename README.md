# Revit plugins

| Tool | What it does |
|---|---|
| `CableTray_AutoRoute_Pro.py` | pyRevit: multi-size, multi-tier cable trays from detail lines, with tees and crossings. |
| `PanelSchedule_Export_To_AutoCAD.py` + `PanelSchematic.lsp` | Panel schedules in Revit → panel schematic diagrams in AutoCAD, drawn with the blocks already in your DWG. |

---

## Panel schedules → AutoCAD schematics

![Example output](docs/panel_schematic_preview.png)

*Output with test blocks. Your own breaker symbols and attributes are used instead.*

### Workflow

**1. Revit (pyRevit button `PanelSchedule_Export_To_AutoCAD.py`)**

1. Pick the panel schedules to export. The schedule you have open is ticked.
2. Pick the phase labels: `L1/L2/L3`, `R/Y/B` or `A/B/C`.
3. Save the CSV.

You get one row per circuit, spare and space, in schedule order. The Revit model is not changed.

**2. AutoCAD (open the DWG that holds your blocks)**

1. `APPLOAD` → `PanelSchematic.lsp`. Add it to the Startup Suite so it loads every time.
2. `PSBLOCKS` lists every block in the drawing with its attribute tags and size.
3. `PSCHEM` → pick the CSV → tick the panels → pick a point.

A block named in the settings that is not in your drawing is asked for once. Answer with one of your blocks (name or number), or press Enter to draw a box. Your answer is remembered on this computer; `PSRESET` clears it.

One `UNDO` removes everything a `PSCHEM` run drew. `PSCOLS` lists every CSV column you can use.

### What gets drawn per panel

- **Incomer:** "FROM *Supply From*" and the feeder cable size, taken from the circuit that feeds the panel.
- **Main breaker block:** chosen by `*PS:MAIN-RULES*`. Its attributes are filled with the MCB rating, or the mains rating when there is no MCB rating.
- **Busbar:** with its rating and distribution system.
- **One breaker block per circuit:** chosen by `*PS:BREAKER-RULES*`. By default the rules go by the number of poles. Its attributes are filled from the circuit: circuit number, rating, poles, phase, cable, load, description.
- **Table under the breakers:** circuit no., phase, breaker, cable size, load (kVA) and description.
- **Below the table:** the panel name, "SCHEMATIC DIAGRAM", location, supply and total loads. An optional title block (`*PS:TITLE-BLOCK*`) goes under them.

### Setting it up for your blocks

Open `PanelSchematic.lsp` in a text editor. Everything you need is in the **SETTINGS** section at the top.

**Which block for which circuit.** Rules are tried top to bottom and the first match wins. Each rule is `(TEMPLATE PATTERN BLOCK)`, and patterns use AutoCAD wildcards:

```lisp
(setq *PS:BREAKER-RULES*
  '(("{Load Name}" "*SOCKET*" "RCBO-1P")   ; any column can be tested
    ("{Kind}"      "SPARE"    "MCB-SPARE")
    ("{Poles}"     "1"        "MCB-1P")
    ("{Poles}"     "3,4"      "MCB-3P")
    (nil           nil        "MCB-1P")))   ; everything else
```

To force a block for one circuit, give the circuit a Revit text parameter **`Schematic Block`**. It is exported to the `Block` column, which overrides the rules.

**Attribute values.** Each entry is `(TAG . TEMPLATE)`. Tags a block doesn't have are skipped, so one list can serve all your blocks.

```lisp
(setq *PS:BREAKER-ATTRIBUTES*
  '(("CKT"    . "{Circuit Number}")
    ("RATING" . "{Rating (A)}A")
    ("CABLE"  . "{Wire Size}")
    ("DESC"   . "{Load Name}")))
```

**Templates.**
- `{Column}` is replaced by the value of that CSV column. Column names are not case sensitive.
- `{A|B}` uses column B when A is empty.
- A word whose columns are all empty is dropped. So `{Rating (A)}A {Poles}P` prints `1P`, not `A 1P`, when the rating is blank.
- Write units straight after the token, as in `{Rating (A)}A`.

**Breaker blocks.** Draw them upright with the base point on the wire. The routine measures each block's geometry to join the wires to its top and bottom. Text and attributes are ignored for this.

**Sizes.** All sizes are given for a breaker about 10 units tall. They scale automatically to your real block size (`*PS:SCALE* nil`). Spacing, row heights, text height, panels per row and layer names can all be changed in the same section.

### CSV columns (main ones)

| Panel | Circuit |
|---|---|
| Panel Name, Panel Mains (A), Panel MCB Rating (A), Panel Voltage, Panel Distribution System, Panel Phases, Panel Wires, Panel Supply From, Panel Location, Panel Total Connected / Demand Load (+ kVA), Feeder Circuit / Rating (A) / Wire Size / Length | Seq, Kind (CIRCUIT / SPARE / SPACE), Slot, Circuit Number, Load Name, Phase, Poles, Rating, Rating (A), Frame (A), Voltage (V), Apparent Load (kVA), True Load (kW), Wire Size, Wire Type, Length, Block |

Two kinds of extra columns are added automatically:
- **Every circuit parameter**, shared parameters included, under its own name.
- **Every panel parameter**, as `Panel: <name>`.

So custom parameters such as cable tags or breaker types can be used in templates without changing any code. You can also correct values in Excel before running `PSCHEM`; save as **CSV UTF-8**.

### Compatibility

- **Revit:** 2023–2027, with pyRevit.
- **AutoCAD:** 2015 and later (Windows and Mac) and AutoCAD LT 2024 and later. Plain AutoLISP: no ActiveX, no .NET.
