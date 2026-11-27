!include FileFunc.nsh
!include WinMessages.nsh

; Used only by the interactive directory page. Silent updates must retain the
; exact registered installation path passed by electron-updater.
Function StarManagerNormalizeInstallDirectory
  Push $0
  Push $1
  ; Remove trailing separators before comparing the final component. Keep a
  ; drive root intact so D:\ becomes D:\Star_Manager, never D:Star_Manager.
  ${Do}
    StrLen $0 $INSTDIR
    ${If} $0 <= 3
      ${ExitDo}
    ${EndIf}
    StrCpy $1 $INSTDIR 1 -1
    ${If} $1 != "\"
    ${AndIf} $1 != "/"
      ${ExitDo}
    ${EndIf}
    StrCpy $INSTDIR $INSTDIR -1
  ${Loop}
  ${GetFileName} "$INSTDIR" $0
  ${If} $0 != "Star_Manager"
    StrCpy $1 $INSTDIR 1 -1
    ${If} $1 == "\"
    ${OrIf} $1 == "/"
      StrCpy $INSTDIR $INSTDIR -1
    ${EndIf}
    StrCpy $INSTDIR "$INSTDIR\Star_Manager"
  ${EndIf}
  Pop $1
  Pop $0
FunctionEnd

Function StarManagerDirectoryShow
  Call StarManagerNormalizeInstallDirectory
  SendMessage $mui.DirectoryPage.Directory ${WM_SETTEXT} 0 "STR:$INSTDIR"
FunctionEnd

Function StarManagerDirectoryLeave
  ; NSIS commits the edit control after this callback. Update both values so
  ; that it cannot replace our normalized path with the selected parent.
  SendMessage $mui.DirectoryPage.Directory ${WM_GETTEXT} ${NSIS_MAX_STRLEN} "STR:$INSTDIR"
  Call StarManagerNormalizeInstallDirectory
  SendMessage $mui.DirectoryPage.Directory ${WM_SETTEXT} 0 "STR:$INSTDIR"
FunctionEnd
