Var starManagerUpdateDirectory
Var starManagerUpdateScope

; Inputs: $0 is the optional /D path, $1 is the all-users registration,
; $2 is the current-user registration. Returns the chosen directory and scope.
Function StarManagerResolveUpdateInstall
  StrCpy $starManagerUpdateDirectory ""
  StrCpy $starManagerUpdateScope ""
  ${If} $0 != ""
    ; Node quotes the entire /D argument when the path contains spaces.
    StrCpy $3 $0 1 -1
    ${If} $3 == '$\"'
      StrCpy $0 $0 -1
    ${EndIf}
    GetFullPathName $0 "$0\."
  ${EndIf}
  StrCpy $3 ""
  StrCpy $4 ""
  ${If} $1 != ""
  ${AndIf} ${FileExists} "$1\${APP_EXECUTABLE_FILENAME}"
    GetFullPathName $3 "$1\."
    ${If} $0 != ""
    ${AndIf} $0 != $3
      StrCpy $3 ""
    ${EndIf}
  ${EndIf}
  ${If} $2 != ""
  ${AndIf} ${FileExists} "$2\${APP_EXECUTABLE_FILENAME}"
    GetFullPathName $4 "$2\."
    ${If} $0 != ""
    ${AndIf} $0 != $4
      StrCpy $4 ""
    ${EndIf}
  ${EndIf}
  ${If} $3 != ""
  ${AndIf} $4 == ""
    StrCpy $starManagerUpdateDirectory $3
    StrCpy $starManagerUpdateScope "all"
  ${ElseIf} $4 != ""
  ${AndIf} $3 == ""
    StrCpy $starManagerUpdateDirectory $4
    StrCpy $starManagerUpdateScope "CurrentUser"
  ${EndIf}
FunctionEnd
