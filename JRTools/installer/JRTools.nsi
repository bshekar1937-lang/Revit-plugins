; JR Tools for Revit - Windows installer (NSIS 3)
; Built by ../build.sh:  makensis -DVERSION=1.0.0 JRTools.nsi
; Installs JRTools.dll per Revit version into Program Files\JR Tools\<year>
; and the add-in manifest into ProgramData\Autodesk\Revit\Addins\<year>.

Unicode true
!ifndef VERSION
  !define VERSION "1.0.0"
!endif
!define PRODUCT "JR Tools for Revit"
!define COMPANY "JR Tools"
!define ADDIN_GUID "e12728c5-6f5c-4482-a792-c92356ecfbc4"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\JRTools"
!define DIST "..\dist"

Name "${PRODUCT}"
OutFile "${DIST}\JRTools-Setup-${VERSION}.exe"
InstallDir "$PROGRAMFILES64\JR Tools"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
BrandingText "${COMPANY} ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${PRODUCT}"
VIAddVersionKey "CompanyName" "${COMPANY}"
VIAddVersionKey "FileDescription" "${PRODUCT} setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "${COMPANY}"

!include "MUI2.nsh"
!include "x64.nsh"
!include "LogicLib.nsh"

!define MUI_ICON "jrtools.ico"
!define MUI_UNICON "jrtools.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "welcome.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "welcome.bmp"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_RIGHT
!define MUI_HEADERIMAGE_BITMAP "header.bmp"
!define MUI_ABORTWARNING

!define MUI_WELCOMEPAGE_TITLE "Welcome to ${PRODUCT} ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "This installs the JR Tools tab in Autodesk Revit:$\r$\n$\r$\n  - Batch Export: PDF, DWG and print from many models$\r$\n  - Quick Print: print models with your last settings$\r$\n$\r$\nPlease close Revit before you continue."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "licence.txt"
!define MUI_COMPONENTSPAGE_TEXT_TOP "Tick the Revit versions to add JR Tools to. Versions found on this PC are ticked."
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "JR Tools is installed"
!define MUI_FINISHPAGE_TEXT "Open Revit and look for the JR Tools tab.$\r$\n$\r$\nThe first time you click Batch Export or Quick Print you are asked for your product key (it starts with JRT-). You can also enter it with JR Tools > Licence."
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

; ---- write one add-in manifest -------------------------------------------
!macro WriteAddin YEAR
  SetShellVarContext all
  CreateDirectory "$APPDATA\Autodesk\Revit\Addins\${YEAR}"
  FileOpen $0 "$APPDATA\Autodesk\Revit\Addins\${YEAR}\JRTools.addin" w
  FileWrite $0 '<?xml version="1.0" encoding="utf-8"?>$\r$\n'
  FileWrite $0 '<RevitAddIns>$\r$\n'
  FileWrite $0 '  <AddIn Type="Application">$\r$\n'
  FileWrite $0 '    <Name>JR Tools</Name>$\r$\n'
  FileWrite $0 '    <Assembly>$INSTDIR\${YEAR}\JRTools.dll</Assembly>$\r$\n'
  FileWrite $0 '    <AddInId>${ADDIN_GUID}</AddInId>$\r$\n'
  FileWrite $0 '    <FullClassName>JRTools.App</FullClassName>$\r$\n'
  FileWrite $0 '    <VendorId>JRTL</VendorId>$\r$\n'
  FileWrite $0 '    <VendorDescription>JR Tools</VendorDescription>$\r$\n'
  FileWrite $0 '  </AddIn>$\r$\n'
  FileWrite $0 '</RevitAddIns>$\r$\n'
  FileClose $0
!macroend

!macro RevitSection YEAR SEC
  Section "Revit ${YEAR}" ${SEC}
    SetOutPath "$INSTDIR\${YEAR}"
    File "${DIST}\${YEAR}\JRTools.dll"
    !insertmacro WriteAddin ${YEAR}
  SectionEnd
!macroend

!insertmacro RevitSection 2024 SEC2024
!insertmacro RevitSection 2025 SEC2025
!insertmacro RevitSection 2026 SEC2026

Section "-common"
  SetOutPath "$INSTDIR"
  File "jrtools.ico"
  File "licence.txt"
  WriteUninstaller "$INSTDIR\Uninstall JR Tools.exe"
  SetRegView 64
  WriteRegStr HKLM "${UNINST_KEY}" "DisplayName" "${PRODUCT}"
  WriteRegStr HKLM "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${UNINST_KEY}" "Publisher" "${COMPANY}"
  WriteRegStr HKLM "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\jrtools.ico"
  WriteRegStr HKLM "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall JR Tools.exe"'
  WriteRegDWORD HKLM "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINST_KEY}" "NoRepair" 1
SectionEnd

LangString DESC_2024 ${LANG_ENGLISH} "JR Tools for Autodesk Revit 2024"
LangString DESC_2025 ${LANG_ENGLISH} "JR Tools for Autodesk Revit 2025"
LangString DESC_2026 ${LANG_ENGLISH} "JR Tools for Autodesk Revit 2026"
!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC2024} $(DESC_2024)
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC2025} $(DESC_2025)
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC2026} $(DESC_2026)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

; tick only the Revit versions installed on this PC (all if none found)
!macro Detect YEAR SEC
  ${If} ${FileExists} "$PROGRAMFILES64\Autodesk\Revit ${YEAR}\Revit.exe"
    IntOp $1 $1 + 1
  ${Else}
    SectionSetFlags ${SEC} 0
  ${EndIf}
!macroend

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "JR Tools needs 64-bit Windows (as Revit does)."
    Abort
  ${EndIf}
  SetRegView 64
  StrCpy $1 0
  !insertmacro Detect 2024 ${SEC2024}
  !insertmacro Detect 2025 ${SEC2025}
  !insertmacro Detect 2026 ${SEC2026}
  ${If} $1 == 0
    SectionSetFlags ${SEC2024} ${SF_SELECTED}
    SectionSetFlags ${SEC2025} ${SF_SELECTED}
    SectionSetFlags ${SEC2026} ${SF_SELECTED}
  ${EndIf}
FunctionEnd

Section "Uninstall"
  SetShellVarContext all
  Delete "$APPDATA\Autodesk\Revit\Addins\2024\JRTools.addin"
  Delete "$APPDATA\Autodesk\Revit\Addins\2025\JRTools.addin"
  Delete "$APPDATA\Autodesk\Revit\Addins\2026\JRTools.addin"
  Delete "$INSTDIR\2024\JRTools.dll"
  Delete "$INSTDIR\2025\JRTools.dll"
  Delete "$INSTDIR\2026\JRTools.dll"
  RMDir "$INSTDIR\2024"
  RMDir "$INSTDIR\2025"
  RMDir "$INSTDIR\2026"
  Delete "$INSTDIR\jrtools.ico"
  Delete "$INSTDIR\licence.txt"
  Delete "$INSTDIR\Uninstall JR Tools.exe"
  RMDir "$INSTDIR"
  SetRegView 64
  DeleteRegKey HKLM "${UNINST_KEY}"
  ; the product key / licence state stays on the PC on purpose
SectionEnd
