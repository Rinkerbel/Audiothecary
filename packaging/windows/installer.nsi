; Makes dist\Audiothecary-Setup.exe out of dist\Audiothecary, see CONTRIBUTING.md.
; It installs for one user, so Windows does not ask for an administrator. With /S it asks nothing at all.

Unicode true
!include MUI2.nsh
!include FileFunc.nsh
!include nsDialogs.nsh
!include clear.nsh
!searchparse /file "..\..\converter\audio\engine.py" 'VERSION = "' VERSION '"'

!define NAME "Audiothecary"
!define DATA "$LOCALAPPDATA\Audiothecary"       ; as in converter/books/data_folder.py
!define SPEECH "${DATA}\speech"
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
UninstPage custom un.ShowData un.LeaveData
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

; Windows does not let anybody write into a program that runs, and neither into the lock of a data folder that is in use.
!macro WaitUntilClosed FILE
    ${Do}
        ${IfNot} ${FileExists} "${FILE}"
            ${Break}
        ${EndIf}
        ClearErrors
        FileOpen $0 "${FILE}" a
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
    !insertmacro WaitUntilClosed "$INSTDIR\${NAME}.exe"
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

; Whether to delete it: 1 or 0, or empty if it is not there. What is behind a link belongs to somebody else, so that is not there.
Var Models
Var Data
Var ModelsBox
Var DataBox

!insertmacro ClearFunction "un."

!macro IsThere RESULT PATH
    StrCpy ${RESULT} ""
    !insertmacro Attributes $0 "${PATH}"
    ${If} $0 <> -1
        IntOp $0 $0 & ${LINK}
        ${If} $0 = 0
            StrCpy ${RESULT} 0
        ${EndIf}
    ${EndIf}
!macroend

; The models by default, also with /S, because they are large and can be downloaded again. The rest cannot, so it stays.
Function un.onInit
    !insertmacro IsThere $Data "${DATA}"
    ${If} $Data != ""
        !insertmacro IsThere $Models "${SPEECH}"
        ${If} $Models != ""
            StrCpy $Models 1
        ${EndIf}
    ${EndIf}
FunctionEnd

Function un.ShowData
    ${If} $Data == ""
        Abort
    ${EndIf}
    !insertmacro MUI_HEADER_TEXT "Choose What to Delete" "Choose what to delete along with ${NAME}. Your audiobooks stay."
    nsDialogs::Create 1018
    Pop $0
    StrCpy $3 0u
    ${If} $Models != ""
        ${GetSize} "${SPEECH}" "/S=0M" $0 $1 $2
        ${If} $0 >= 1000
            IntOp $0 $0 * 10
            IntOp $0 $0 / 1024
            IntOp $1 $0 % 10
            IntOp $0 $0 / 10
            StrCpy $0 "$0.$1 GB"
        ${Else}
            StrCpy $0 "$0 MB"
        ${EndIf}
        ${NSD_CreateCheckbox} 0 0 100% 12u "The downloaded &speech models ($0)"
        Pop $ModelsBox
        ${NSD_SetState} $ModelsBox $Models
        StrCpy $3 18u
    ${EndIf}
    ${NSD_CreateCheckbox} 0 $3 100% 12u "Your &list of books, your edits and the settings"
    Pop $DataBox
    ${NSD_SetState} $DataBox $Data
    nsDialogs::Show
FunctionEnd

Function un.LeaveData
    ${If} $Models != ""
        ${NSD_GetState} $ModelsBox $Models
    ${EndIf}
    ${NSD_GetState} $DataBox $Data
FunctionEnd

; Not one that the user put in the folder, because the app cannot download that again. A test compares the names with speech.py.
!macro DeleteModel KEY
    Delete "${SPEECH}\ggml-${KEY}.bin"
!macroend

Section "Uninstall"
    !insertmacro WaitUntilClosed "$INSTDIR\${NAME}.exe"
    ${If} $Models == 1
    ${OrIf} $Data == 1
        !insertmacro WaitUntilClosed "${DATA}\app.lock"
    ${EndIf}
    ; Only what the installer brought, because the folder can have something of the user too.
    RMDir /r "$INSTDIR\_internal"
    Delete "$INSTDIR\${NAME}.exe"
    Delete "$INSTDIR\installed"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
    !insertmacro Remove "StartMenuShortcut" "$SMPROGRAMS\${NAME}.lnk"
    !insertmacro Remove "DesktopShortcut" "$DESKTOP\${NAME}.lnk"
    DeleteRegKey HKCU "${KEY}"
    ${If} $Models == 1
        !insertmacro DeleteModel "base-q5_1"
        !insertmacro DeleteModel "base.en-q5_1"
        !insertmacro DeleteModel "large-v3-q5_0"
        !insertmacro DeleteModel "large-v3-turbo-q5_0"
        !insertmacro DeleteModel "large-v3-turbo"
        !insertmacro DeleteModel "medium-q5_0"
        !insertmacro DeleteModel "parakeet-tdt-0.6b-v3-q4_k"
        !insertmacro DeleteModel "small-q5_1"
        !insertmacro DeleteModel "small.en-q5_1"
        !insertmacro DeleteModel "tiny-q5_1"
        !insertmacro DeleteModel "tiny.en-q5_1"
        Delete "${SPEECH}\silero-v*.bin"
        Delete "${SPEECH}\*.zip"
        Delete "${SPEECH}\*.part"
        !insertmacro Clear "un." "${SPEECH}\program"
        !insertmacro Clear "un." "${SPEECH}\program-gpu"
        !insertmacro Clear "un." "${SPEECH}\program-vulkan"
        !insertmacro Clear "un." "${SPEECH}\unpacked"
        !insertmacro Clear "un." "${SPEECH}\deleted"
        RMDir "${SPEECH}"
    ${EndIf}
    ${If} $Data == 1
        FindFirst $0 $1 "${DATA}\*"
        ${DoWhile} $1 != ""
            ${If} $1 != "."
            ${AndIf} $1 != ".."
            ${AndIf} $1 != "speech"
                !insertmacro Clear "un." "${DATA}\$1"
            ${EndIf}
            FindNext $0 $1
        ${Loop}
        FindClose $0
        ${If} $Models == ""
            !insertmacro Clear "un." "${SPEECH}"        ; only a link, if anything
        ${EndIf}
    ${EndIf}
    RMDir "${DATA}"         ; only if nothing is left
SectionEnd
