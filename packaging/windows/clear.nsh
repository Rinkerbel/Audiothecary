; Clear "folder" deletes a folder with all in it, but never what is behind a link: of a link to another folder, only the link
; goes. RMDir /r does not promise that, and the folder with the speech models can be a link to one that other data uses too.

!define LINK 0x400      ; FILE_ATTRIBUTE_REPARSE_POINT
!define FOLDER 0x10     ; FILE_ATTRIBUTE_DIRECTORY

; ATTRIBUTES is -1 if there is nothing.
!macro Attributes ATTRIBUTES PATH
    System::Call 'kernel32::GetFileAttributesW(w "${PATH}") i .s'
    Pop ${ATTRIBUTES}
!macroend

!macro ClearFunction UN
Function ${UN}Clear
    Exch $0
    Push $1
    Push $2
    Push $3
    !insertmacro Attributes $1 "$0"
    ${If} $1 <> -1
        IntOp $2 $1 & ${FOLDER}
        IntOp $3 $1 & ${LINK}
        ${If} $2 = 0
            Delete "$0"
        ${Else}
            ${If} $3 = 0
                FindFirst $1 $2 "$0\*"
                ${DoWhile} $2 != ""
                    ${If} $2 != "."
                    ${AndIf} $2 != ".."
                        Push "$0\$2"
                        Call ${UN}Clear
                    ${EndIf}
                    FindNext $1 $2
                ${Loop}
                FindClose $1
            ${EndIf}
            RMDir "$0"
        ${EndIf}
    ${EndIf}
    Pop $3
    Pop $2
    Pop $1
    Pop $0
FunctionEnd
!macroend

!macro Clear UN PATH
    Push "${PATH}"
    Call ${UN}Clear
!macroend
