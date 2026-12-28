& {
$code = @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

namespace QuickExport
{
    public class App : IExternalApplication
    {
        public Result OnStartup(UIControlledApplication app)
        {
            RibbonPanel panel = app.CreateRibbonPanel("Quick Export");
            string dll = typeof(App).Assembly.Location;
            panel.AddItem(new PushButtonData("QESchedules", "Schedules\nto CSV", dll, "QuickExport.Schedules"));
            panel.AddItem(new PushButtonData("QESheets", "Sheets\nto PDF", dll, "QuickExport.Sheets"));
            panel.AddItem(new PushButtonData("QEHealth", "Health\nReport", dll, "QuickExport.Health"));
            return Result.Succeeded;
        }
        public Result OnShutdown(UIControlledApplication app) { return Result.Succeeded; }
    }

    public static class Names
    {
        // Text that Windows accepts as a file name, never the same one twice.
        public static string Unique(string text, HashSet<string> used)
        {
            string start = new string(text.Select(c => c < 32 || "\\/:*?\"<>|".IndexOf(c) >= 0 ? '_' : c).ToArray());
            if (start.Length > 80) start = start.Substring(0, 80);
            start = start.Trim(' ', '.');
            if (start.Length == 0) start = "unnamed";
            string name = start;
            for (int n = 2; !used.Add(name.ToLowerInvariant()); n++) name = start + " (" + n + ")";
            return name;
        }
    }

    // Exports from the open model. Never changes, saves or syncs it.
    public abstract class Export : IExternalCommand
    {
        protected Document Doc;
        protected string Folder;
        protected List<string> Problems = new List<string>();
        protected HashSet<string> Used = new HashSet<string>();
        protected abstract string Run();

        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            try
            {
                Doc = data.Application.ActiveUIDocument.Document;
                Folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
                    "Revit Exports", Names.Unique(Doc.Title, new HashSet<string>()),
                    DateTime.Now.ToString("yyyy-MM-dd_HHmmss") + " " + GetType().Name);
                Directory.CreateDirectory(Folder);
                string text = Run();
                if (Problems.Count > 0)
                    text += "\n\nProblems: " + Problems.Count + "\n" + string.Join("\n", Problems.Take(15));
                TaskDialog.Show("Quick Export", text + "\n\n" + Folder);
                Process.Start("explorer.exe", "\"" + Folder + "\"");
                return Result.Succeeded;
            }
            catch (Exception error) { message = error.Message; return Result.Failed; }
        }

        protected List<T> All<T>() where T : Element
        {
            return new FilteredElementCollector(Doc).OfClass(typeof(T)).Cast<T>().ToList();
        }
    }

    [Transaction(TransactionMode.Manual)]
    public class Schedules : Export
    {
        protected override string Run()
        {
            int count = 0;
            foreach (ViewSchedule view in All<ViewSchedule>())
            {
                if (view.IsTemplate || view.IsTitleblockRevisionSchedule) continue;
                ViewScheduleExportOptions options = new ViewScheduleExportOptions();
                options.FieldDelimiter = ",";
                options.Title = false;
                try { view.Export(Folder, Names.Unique(view.Name, Used) + ".csv", options); count++; }
                catch (Exception error) { Problems.Add(view.Name + ": " + error.Message); }
            }
            return count + " schedule(s) exported.";
        }
    }

    [Transaction(TransactionMode.Manual)]
    public class Sheets : Export
    {
        protected override string Run()
        {
            int count = 0;
            foreach (ViewSheet sheet in All<ViewSheet>().OrderBy(s => s.SheetNumber))
            {
                if (sheet.IsPlaceholder || !sheet.CanBePrinted) continue;
                string title = sheet.SheetNumber + " - " + sheet.Name;
                PDFExportOptions options = new PDFExportOptions();
                options.Combine = true;     // needed for FileName to be used
                options.FileName = Names.Unique(title, Used);
                try
                {
                    if (Doc.Export(Folder, new List<ElementId> { sheet.Id }, options)) count++;
                    else Problems.Add(title + ": not exported");
                }
                catch (Exception error) { Problems.Add(title + ": " + error.Message); }
            }
            return count + " sheet(s) exported.";
        }
    }

    [Transaction(TransactionMode.Manual)]
    public class Health : Export
    {
        protected override string Run()
        {
            IList<FailureMessage> warnings = Doc.GetWarnings();
            StringBuilder csv = new StringBuilder("Check,Count\r\n");
            Add(csv, "Sheets", All<ViewSheet>().Count);
            Add(csv, "CAD files imported (better linked)", All<ImportInstance>().Count(i => !i.IsLinked));
            Add(csv, "Revit links", All<RevitLinkType>().Count);
            Add(csv, "In-place families", All<Family>().Count(f => f.IsInPlace));
            Add(csv, "Groups placed", All<Group>().Count);
            Add(csv, "Warnings", warnings.Count);
            foreach (IGrouping<string, FailureMessage> g in warnings.GroupBy(w => w.GetDescriptionText()).OrderByDescending(g => g.Count()))
                Add(csv, "Warning: " + g.Key, g.Count());
            File.WriteAllText(Path.Combine(Folder, "Health report.csv"), csv.ToString(), Encoding.UTF8);
            return warnings.Count + " warning(s) found.";
        }

        static void Add(StringBuilder csv, string name, int count)
        {
            csv.Append("\"" + name.Replace("\"", "\"\"") + "\"," + count + "\r\n");
        }
    }
}
'@
$manifest = @'
<?xml version="1.0" encoding="utf-8"?>
<RevitAddIns>
  <AddIn Type="Application">
    <Name>Quick Export</Name>
    <Assembly>QuickExport\QuickExport.dll</Assembly>
    <AddInId>b3a1c7de-52f4-4c1e-8a86-2f9d0e6b7c44</AddInId>
    <FullClassName>QuickExport.App</FullClassName>
    <VendorId>QEXP</VendorId>
  </AddIn>
</RevitAddIns>
'@
$net = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$found = $false
foreach ($year in 2023..2027) {
    $revit = "$env:ProgramFiles\Autodesk\Revit $year"
    if (-not (Test-Path "$revit\RevitAPI.dll")) { continue }
    $found = $true
    $lines = @('/nologo', '/noconfig', '/target:library', '/platform:x64', '/nowarn:1701,1702')
    if ($year -lt 2025) {
        $refs = 'System.dll', 'System.Core.dll', 'WPF\PresentationCore.dll', 'WPF\WindowsBase.dll' | ForEach-Object { "$net\$_" }
    } else {
        # Revit 2025 and later run on the newer .NET that Revit itself installs.
        $major = if ($year -ge 2027) { 10 } else { 8 }
        $lines += '/nostdlib'
        $refs = foreach ($part in 'NETCore', 'WindowsDesktop') {
            $dir = Get-ChildItem "$env:ProgramFiles\dotnet\shared\Microsoft.$part.App" -Directory -Filter "$major.*" -ErrorAction SilentlyContinue |
                Sort-Object { [version]($_.Name -replace '-.*') } | Select-Object -Last 1
            if ($dir) { Get-ChildItem $dir.FullName -Filter *.dll | Where-Object {
                try { [void][Reflection.AssemblyName]::GetAssemblyName($_.FullName); $true } catch { $false } } |
                ForEach-Object { $_.FullName } }
        }
    }
    $addins = "$env:APPDATA\Autodesk\Revit\Addins\$year"
    $work = Join-Path $env:TEMP "QuickExport$year"
    New-Item -ItemType Directory -Force $work, "$addins\QuickExport" | Out-Null
    $lines += "/out:`"$work\QuickExport.dll`""
    $lines += @($refs) + "$revit\RevitAPI.dll" + "$revit\RevitAPIUI.dll" | ForEach-Object { "/reference:`"$_`"" }
    $lines += "`"$work\QuickExport.cs`""
    Set-Content "$work\QuickExport.cs" $code -Encoding UTF8
    Set-Content "$work\build.rsp" $lines -Encoding UTF8
    & "$net\csc.exe" /noconfig "@$work\build.rsp"
    if ($LASTEXITCODE -ne 0) { Write-Host "Revit ${year}: could NOT be built. Copy the red or error text above." -ForegroundColor Red; continue }
    try {
        Copy-Item "$work\QuickExport.dll" "$addins\QuickExport\" -Force -ErrorAction Stop
        Set-Content "$addins\QuickExport.addin" $manifest -Encoding UTF8 -ErrorAction Stop
        Write-Host "Revit ${year}: Quick Export is installed. Start Revit and choose Always Load." -ForegroundColor Green
    } catch { Write-Host "Revit ${year}: close Revit, then paste this again. $_" -ForegroundColor Red }
}
if (-not $found) { Write-Host "No Revit 2023-2027 was found in $env:ProgramFiles\Autodesk." -ForegroundColor Red }
}
