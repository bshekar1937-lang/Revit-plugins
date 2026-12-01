; MEP Tools for Revit - Setup.exe (per-user, no admin rights)
; Built by installer/build_addin_installer.py:
;   makensis -DVERSION=2.1.0 -DSTAGE=<stage dir> -DOUTFILE=<exe> MEPTools.nsi
Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"

!ifndef VERSION
  !define VERSION "0.0.0"
!endif
!define PRODUCT "MEP Tools for Revit"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MEPToolsRevit"
!define ADDINS "$APPDATA\Autodesk\Revit\Addins"

Name "${PRODUCT} ${VERSION}"
OutFile "${OUTFILE}"
RequestExecutionLevel user
InstallDir "${ADDINS}"
SetCompressor /SOLID lzma
BrandingText "${PRODUCT} ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${PRODUCT}"
VIAddVersionKey "FileDescription" "${PRODUCT} setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "CompanyName" "MEP Tools"
VIAddVersionKey "LegalCopyright" "MEP Tools"

!define MUI_ICON "MEPTools.ico"
!define MUI_UNICON "MEPTools.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Install ${PRODUCT}"
!define MUI_WELCOMEPAGE_TEXT "This adds the MEP Tools tab to Revit 2023 - 2027:$\r$\n$\r$\n  - Duplicate Panel Names$\r$\n  - Uncircuited Fixtures$\r$\n  - Panel Name from Room$\r$\n  - Panel Dimensions$\r$\n$\r$\nNo administrator rights and no pyRevit are needed. Please close Revit before you continue.$\r$\n$\r$\nFree for 30 days; after that ask your administrator for an activation key."
!define MUI_COMPONENTSPAGE_SMALLDESC
!define MUI_FINISHPAGE_TITLE "MEP Tools is installed"
!define MUI_FINISHPAGE_TEXT "Start Revit. When Revit asks about the MEP Tools add-in, click 'Always Load'.$\r$\n$\r$\nThe tools are on the new MEP Tools tab of the ribbon."

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  Call CheckRevit
FunctionEnd

Function CheckRevit
  retry:
  nsExec::ExecToStack 'cmd /c tasklist /FI "IMAGENAME eq Revit.exe" /NH'
  Pop $0
  Pop $1
  ${If} $0 == 0
    Push $1
    Push "Revit.exe"
    Call StrContains
    Pop $3
    ${If} $3 != ""
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Revit is running. Close Revit, then click Retry." IDRETRY retry
      Abort
    ${EndIf}
  ${EndIf}
FunctionEnd

; StrContains: push haystack, push needle -> pop result ("" if not found)
Function StrContains
  Exch $R1 ; needle
  Exch
  Exch $R2 ; haystack
  Push $R3
  Push $R4
  Push $R5
  StrLen $R3 $R1
  StrCpy $R4 0
  StrCpy $R5 ""
  loop:
    StrCpy $R0 $R2 $R3 $R4
    StrCmp $R0 "" done
    StrCmp $R0 $R1 found
    IntOp $R4 $R4 + 1
    Goto loop
  found:
    StrCpy $R5 $R1
  done:
  Pop $R4
  Pop $R3
  StrCpy $R1 $R5
  Pop $R5
  Pop $R2
  Exch $R1
FunctionEnd

!macro YEAR year
Section "Revit ${year}" SEC${year}
  SetOutPath "${ADDINS}\${year}"
  File "${STAGE}\${year}\MEPTools.addin"
  SetOutPath "${ADDINS}\${year}\MEPTools"
  File "${STAGE}\${year}\MEPTools\MEPTools.dll"
SectionEnd
!macroend

!insertmacro YEAR 2023
!insertmacro YEAR 2024
!insertmacro YEAR 2025
!insertmacro YEAR 2026
!insertmacro YEAR 2027

Section "-uninstaller"
  SetOutPath "$APPDATA\MEPTools"
  File "MEPTools.ico"
  WriteUninstaller "$APPDATA\MEPTools\Uninstall MEP Tools.exe"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "${PRODUCT}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "Publisher" "MEP Tools"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayIcon" "$APPDATA\MEPTools\MEPTools.ico"
  WriteRegStr HKCU "${UNINSTKEY}" "UninstallString" '"$APPDATA\MEPTools\Uninstall MEP Tools.exe"'
  WriteRegStr HKCU "${UNINSTKEY}" "InstallLocation" "${ADDINS}"
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoRepair" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "EstimatedSize" 1200
SectionEnd

LangString DESC_YEAR ${LANG_ENGLISH} "Install MEP Tools for this Revit version. Versions you do not have can stay ticked - they are simply not used."
!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC2023} $(DESC_YEAR)
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC2024} $(DESC_YEAR)
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC2025} $(DESC_YEAR)
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC2026} $(DESC_YEAR)
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC2027} $(DESC_YEAR)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  !macro UNYEAR year
    Delete "${ADDINS}\${year}\MEPTools.addin"
    Delete "${ADDINS}\${year}\MEPTools\MEPTools.dll"
    RMDir "${ADDINS}\${year}\MEPTools"
  !macroend
  !insertmacro UNYEAR 2023
  !insertmacro UNYEAR 2024
  !insertmacro UNYEAR 2025
  !insertmacro UNYEAR 2026
  !insertmacro UNYEAR 2027
  Delete "$APPDATA\MEPTools\MEPTools.ico"
  Delete "$APPDATA\MEPTools\Uninstall MEP Tools.exe"
  DeleteRegKey HKCU "${UNINSTKEY}"
SectionEnd
