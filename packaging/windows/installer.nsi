; Makes dist\Audiothecary-Setup.exe out of dist\Audiothecary, see CONTRIBUTING.md.
; It installs for one user, so Windows does not ask for an administrator. With /S it asks nothing at all.

Unicode true
!include MUI2.nsh
!include FileFunc.nsh
!include nsDialogs.nsh
!searchparse /file "..\..\converter\audio\engine.py" 'VERSION = "' VERSION '"'

!define NAME "Audiothecary"
!define DATA "$LOCALAPPDATA\Audiothecary"       ; as in converter/books/data_folder.py
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${NAME}"

Name "${NAME}"
BrandingText "${NAME} ${VERSION}"
OutFile "..\..\dist\${NAME}-Setup.exe"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\${NAME}"
InstallDirRegKey HKCU "${KEY}" "InstallLocation"
SetCompressor /SOLID lzma

!define MUI_ICON "..\..\converter\icon.ico"
!define MUI_UNICON "..\..\converter\icon.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${NAME}.exe"
!insertmacro MUI_PAGE_DIRECTORY
Page custom ShowShortcuts LeaveShortcuts
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; Whether there should be such a shortcut: 1 or 0
Var InMenu
Var OnDesktop
Var MenuBox
Var DesktopBox

; An update starts with what the user has now, also with /S. So it does not bring back a shortcut that was deleted.
!macro Has WANTED VALUE FILE
    ReadRegDWORD $0 HKCU "${KEY}" "${VALUE}"
    ${If} $0 == 1
    ${AndIf} ${FileExists} "${FILE}"
        StrCpy ${WANTED} 1
    ${Else}
        StrCpy ${WANTED} 0
    ${EndIf}
!macroend

; The registry says which ones are from the installer. One that the user made has the same name, and must stay.
!macro Write WANTED VALUE FILE
    ReadRegDWORD $0 HKCU "${KEY}" "${VALUE}"
    ${If} ${WANTED} == 1
        CreateShortcut "${FILE}" "$INSTDIR\${NAME}.exe"
    ${ElseIf} $0 == 1
        Delete "${FILE}"
    ${EndIf}
    WriteRegDWORD HKCU "${KEY}" "${VALUE}" ${WANTED}
!macroend

!macro Remove VALUE FILE
    ReadRegDWORD $0 HKCU "${KEY}" "${VALUE}"
    ${If} $0 == 1
        Delete "${FILE}"
    ${EndIf}
!macroend

Function .onInit
    StrCpy $InMenu 1
    StrCpy $OnDesktop 0
    ReadRegStr $0 HKCU "${KEY}" "InstallLocation"
    ${If} $0 != ""
        !insertmacro Has $InMenu "StartMenuShortcut" "$SMPROGRAMS\${NAME}.lnk"
        !insertmacro Has $OnDesktop "DesktopShortcut" "$DESKTOP\${NAME}.lnk"
    ${EndIf}
FunctionEnd

Function ShowShortcuts
    !insertmacro MUI_HEADER_TEXT "Choose Shortcuts" "Choose where to add a shortcut to ${NAME}."
    nsDialogs::Create 1018
    Pop $0
    ${NSD_CreateCheckbox} 0 0 100% 12u "&Start menu"
    Pop $MenuBox
    ${NSD_SetState} $MenuBox $InMenu
    ${NSD_CreateCheckbox} 0 18u 100% 12u "&Desktop"
    Pop $DesktopBox
    ${NSD_SetState} $DesktopBox $OnDesktop
    nsDialogs::Show
FunctionEnd

Function LeaveShortcuts
    ${NSD_GetState} $MenuBox $InMenu
    ${NSD_GetState} $DesktopBox $OnDesktop
FunctionEnd

; Windows does not let anybody write into a program that runs.
!macro WaitUntilClosed
    ${Do}
        ${IfNot} ${FileExists} "$INSTDIR\${NAME}.exe"
            ${Break}
        ${EndIf}
        ClearErrors
        FileOpen $0 "$INSTDIR\${NAME}.exe" a
        ${IfNot} ${Errors}
            FileClose $0
            ${Break}
        ${EndIf}
        MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${NAME} is open. Close it first, then try again." /SD IDCANCEL IDRETRY +3
            SetErrorLevel 2
            Quit
    ${Loop}
!macroend

Section
    !insertmacro WaitUntilClosed
    ; Parts that a newer version no longer has would stay otherwise.
    RMDir /r "$INSTDIR\_internal"
    SetOutPath "$INSTDIR"
    File /r "..\..\dist\${NAME}\*"
    FileOpen $0 "$INSTDIR\installed" w
    FileWrite $0 "This app was installed, so it keeps its data in AppData and not here."
    FileClose $0
    !insertmacro Write $InMenu "StartMenuShortcut" "$SMPROGRAMS\${NAME}.lnk"
    !insertmacro Write $OnDesktop "DesktopShortcut" "$DESKTOP\${NAME}.lnk"
    WriteUninstaller "$INSTDIR\Uninstall.exe"

    WriteRegStr HKCU "${KEY}" "DisplayName" "${NAME}"
    WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\${NAME}.exe"
    WriteRegStr HKCU "${KEY}" "Publisher" "Rinkerbel"
    WriteRegStr HKCU "${KEY}" "URLInfoAbout" "https://github.com/Rinkerbel/Audiothecary"
    WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
    WriteRegDWORD HKCU "${KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
    ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
    WriteRegDWORD HKCU "${KEY}" "EstimatedSize" $0
SectionEnd

Section "Uninstall"
    !insertmacro WaitUntilClosed
    ; Only what the installer brought, because the folder can have something of the user too.
    RMDir /r "$INSTDIR\_internal"
    Delete "$INSTDIR\${NAME}.exe"
    Delete "$INSTDIR\installed"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
    !insertmacro Remove "StartMenuShortcut" "$SMPROGRAMS\${NAME}.lnk"
    !insertmacro Remove "DesktopShortcut" "$DESKTOP\${NAME}.lnk"
    DeleteRegKey HKCU "${KEY}"
    ${If} ${FileExists} "${DATA}\*.*"
        MessageBox MB_YESNO|MB_DEFBUTTON2|MB_ICONQUESTION "Also delete your list of books, your edits, the settings and the downloaded models for listening? The audiobooks themselves stay.$\n$\n${DATA}" /SD IDNO IDNO keep
        RMDir /r "${DATA}"
        keep:
    ${EndIf}
SectionEnd
