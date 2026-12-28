# Checks one built QuickExport.dll without Revit. Used by the workflow.
param([string]$dll, [string]$tag)
$ErrorActionPreference = "Stop"
function Same($expected, $actual) { if ("$expected" -cne "$actual") { throw "expected <$expected> but got <$actual>" } }
[void][Reflection.Assembly]::LoadFrom($dll)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$used = New-Object 'System.Collections.Generic.HashSet[string]'
Same "A_ 1_2" ([QuickExport.Names]::Unique("A: 1/2", $used))
Same "a_ 1_2 (2)" ([QuickExport.Names]::Unique("a* 1/2", $used))

function Find($control, $text) {
    foreach ($child in $control.Controls) {
        if ($child.Text -eq $text) { return $child }
        $inner = Find $child $text; if ($inner) { return $inner }
    }
}
$revit = "C:\Program Files\Autodesk\Revit 2024\Revit.exe"
$job = New-Object QuickExport.Job
$job.Name = "Tower & MEP"; $job.Region = "US"; $job.Project = "p-1"; $job.Model = "m-1"
Same $false $job.IsOn
$form = New-Object QuickExport.ScheduleForm($job, $revit)
$form.Show()
(Find $form "Sheets to PDF").Checked = $true
(Find $form "Mon").Checked = $false
[System.Windows.Forms.Application]::DoEvents()
$bitmap = New-Object System.Drawing.Bitmap($form.Width, $form.Height)
$form.DrawToBitmap($bitmap, (New-Object System.Drawing.Rectangle(0, 0, $form.Width, $form.Height)))
$stream = New-Object System.IO.MemoryStream
$bitmap.Save($stream, [System.Drawing.Imaging.ImageFormat]::Png)
"PICTURE $tag " + [Convert]::ToBase64String($stream.ToArray())
(Find $form "Save schedule").PerformClick()
Same $false $form.Visible

$saved = [QuickExport.Job]::Load($job.Id)
Same "Tower & MEP US p-1 m-1 20:00" "$($saved.Name) $($saved.Region) $($saved.Project) $($saved.Model) $($saved.Time)"
Same "Schedules Sheets" "$($saved.Kinds)"
Same $true $saved.IsOn
[xml]$task = (schtasks /query /tn $saved.TaskName /xml) -join "`n"
Same "Tuesday Wednesday Thursday Friday" "$($task.Task.Triggers.CalendarTrigger.ScheduleByWeek.DaysOfWeek.ChildNodes.Name)"
Same $saved.Arguments($revit) $task.Task.Actions.Exec.Arguments
$form = New-Object QuickExport.ScheduleForm($saved, $revit)
$form.Show()
(Find $form "Turn off").PerformClick()
Same $false $saved.IsOn

# Run the exact command with a stand-in for Revit.exe that notes the variable.
$fake = Join-Path $env:TEMP "Revit & $tag"; New-Item -ItemType Directory -Force $fake | Out-Null
$seen = Join-Path $env:TEMP "seen-$tag.txt"
$source = 'class P { static void Main(string[] a) { System.IO.File.WriteAllText(@"' + $seen + '", System.Environment.GetEnvironmentVariable("QUICK_EXPORT_JOB") + " " + string.Join(" ", a)); } }'
Set-Content "$fake\p.cs" $source
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo "/out:$fake\Revit.exe" "$fake\p.cs"
Start-Process cmd.exe -ArgumentList $job.Arguments("$fake\Revit.exe") -Wait
for ($i = 0; $i -lt 50 -and -not (Test-Path $seen); $i++) { Start-Sleep -Milliseconds 200 }
Start-Sleep -Milliseconds 300
Same "$($job.Id) /nosplash" (Get-Content $seen)

[QuickExport.Names]::Log("OK test`n`nfolder")
"ALLGOOD $tag $($PSVersionTable.PSVersion)"
