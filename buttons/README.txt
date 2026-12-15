pyRevit buttons with icons - same pattern as the other buttons
(<Name>.pushbutton folder = script.py + icon.png + icon.dark.png)

Electrical Cleanup.pushbutton            - complete button
Restore Load Classifications.pushbutton  - complete button
    Your ribbon has this one in a folder called LCBACK.pushbutton:
    delete that folder and put this one in its place (or copy only
    icon.png + icon.dark.png into LCBACK.pushbutton).
Exporter.pulldown, Placement.pulldown    - icons only
    Copy icon.png + icon.dark.png into your own Exporter.pulldown and
    Plac....pulldown folders (next to their bundle.yaml / buttons) - your
    buttons inside them stay as they are.

Then pyRevit > Reload. icon.dark.png is used with Revit's dark theme.
Icons are drawn by tools/build_icons.py.
