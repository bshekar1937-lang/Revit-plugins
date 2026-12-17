Attribute VB_Name = "JRSchematics"
' =============================================================================
' JR Tools - Create Schematics straight from this Excel (Revit not needed)
'
' CreateSchematics          all boards of the workbook
' CreateSchematicsSelected  only the boards whose names you selected
'                           (select their cells in column A first)
'
' Writes into a folder "Schematics" next to the workbook: a DXF per board,
' one DXF with all boards, the summary sheet and "schematics report.html"
' (previews + notes). Needs:
'   - Python 3 from python.org (one-time install)
'   - schematics_from_excel.py next to this workbook, or in
'     Documents\JR Tools\ (else you are asked for it once)
' Settings (your CAD blocks DXF, demand factor, busbar width, kVA / kW):
' schematics_settings.txt next to schematics_from_excel.py - empty values
' use what you set in the Revit Schematics button.
' =============================================================================
Option Explicit

Private Const SCRIPT_NAME As String = "schematics_from_excel.py"

Public Sub CreateSchematics()
    RunSchematics ""
End Sub

Public Sub CreateSchematicsSelected()
    Dim cell As Range, names As String, txt As String
    If TypeName(Selection) <> "Range" Then
        MsgBox "Select the board names (column A) first.", vbExclamation, "Schematics"
        Exit Sub
    End If
    For Each cell In Selection.Cells
        txt = Trim(CStr(cell.Value))
        If Len(txt) > 0 And InStr(txt, """") = 0 Then
            names = names & " """ & txt & """"
        End If
    Next cell
    If Len(names) = 0 Then
        MsgBox "Select the board names (column A) first.", vbExclamation, "Schematics"
        Exit Sub
    End If
    RunSchematics names
End Sub

Private Sub RunSchematics(ByVal boardNames As String)
    Dim wb As Workbook, scriptPath As String, python As String
    Dim sh As Object, code As Long, ext As String
    Set wb = ActiveWorkbook
    If wb Is Nothing Then Exit Sub
    If Len(wb.Path) = 0 Then
        MsgBox "Save the workbook first (as .xlsx or .xlsm).", vbExclamation, "Schematics"
        Exit Sub
    End If
    ext = LCase(Mid(wb.Name, InStrRev(wb.Name, ".") + 1))
    If ext <> "xlsx" And ext <> "xlsm" Then
        MsgBox "Save the workbook as .xlsm (or .xlsx) first - " & UCase(ext) & _
               " files can not be read.", vbExclamation, "Schematics"
        Exit Sub
    End If
    If Not wb.Saved Then wb.Save        ' the script reads the saved file

    scriptPath = FindScript(wb)
    If Len(scriptPath) = 0 Then Exit Sub
    python = FindPython()
    If Len(python) = 0 Then
        MsgBox "Python 3 was not found." & vbCrLf & vbCrLf & _
               "Install it once from python.org (Downloads > Windows), tick" & _
               " 'Add python.exe to PATH', then click the button again.", _
               vbExclamation, "Schematics"
        Exit Sub
    End If

    Set sh = CreateObject("WScript.Shell")
    Application.StatusBar = "Schematics: drawing the boards ..."
    code = sh.Run(python & " """ & scriptPath & """ """ & wb.FullName & """" & _
                     boardNames, 1, True)
    Application.StatusBar = False
    If code <> 0 Then
        MsgBox "Schematics stopped with a problem - see the black window" & _
               " (and 'schematics report.html' in the Schematics folder).", _
               vbExclamation, "Schematics"
    End If
End Sub

Private Function FindScript(wb As Workbook) As String
    Dim candidates(2) As String, i As Integer, picked As Variant
    candidates(0) = wb.Path & "\" & SCRIPT_NAME
    candidates(1) = Environ("USERPROFILE") & "\Documents\JR Tools\" & SCRIPT_NAME
    candidates(2) = GetSetting("JRTools", "Schematics", "Script", "")
    For i = 0 To 2
        If Len(candidates(i)) > 0 Then
            If Len(Dir(candidates(i))) > 0 Then
                FindScript = candidates(i)
                Exit Function
            End If
        End If
    Next i
    MsgBox "Where is " & SCRIPT_NAME & "? (asked once - it is remembered)", _
           vbInformation, "Schematics"
    picked = Application.GetOpenFilename("Python script (*.py),*.py", , _
                                         "Find " & SCRIPT_NAME)
    If VarType(picked) = vbBoolean Then Exit Function
    SaveSetting "JRTools", "Schematics", "Script", CStr(picked)
    FindScript = CStr(picked)
End Function

Private Function FindPython() As String
    Dim sh As Object, tries As Variant, i As Integer
    Set sh = CreateObject("WScript.Shell")
    tries = Array("py -3", "python")
    For i = LBound(tries) To UBound(tries)
        On Error Resume Next
        Err.Clear
        If sh.Run(tries(i) & " --version", 0, True) = 0 Then
            If Err.Number = 0 Then
                FindPython = tries(i)
                On Error GoTo 0
                Exit Function
            End If
        End If
        On Error GoTo 0
    Next i
End Function
