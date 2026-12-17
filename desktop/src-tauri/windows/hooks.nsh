; Plexora's hooks into Tauri's NSIS installer (tauri.conf.json: bundle.windows.nsis.installerHooks).

; Install the runtime into an empty folder, never over the last one.
;
; NSIS copies files; it never removes any. Installing over an older Plexora -- by
; hand or through the in-app updater, which runs this same installer -- left every
; file the new runtime no longer has: old packages' dist-info folders and modules
; beside the new ones. Python then found two plexora distributions and reported the
; older version (0.0.70 over 0.0.31 said 0.0.30, 2026-12-17).
;
; This hook runs before Tauri checks that Plexora is closed, so it must not delete
; anything still in use. It renames the folder first: Windows refuses that while any
; program inside it runs (the server's python.exe, a segmentation worker), and the
; update path, where the app starts this installer and then quits, gets 20 seconds
; for its server to stop. If the rename never succeeds, nothing is deleted and the
; install overwrites in place, as it always did.
!macro NSIS_HOOK_PREINSTALL
  ${If} ${FileExists} "$INSTDIR\${MAINBINARYNAME}.exe"
  ${AndIf} ${FileExists} "$INSTDIR\runtime\python.exe"
    ; What an earlier install could not finish deleting.
    RMDir /r "$INSTDIR\runtime.old"
    ${IfNot} ${FileExists} "$INSTDIR\runtime.old\*.*"
      StrCpy $R9 0
      ${Do}
        ClearErrors
        Rename "$INSTDIR\runtime" "$INSTDIR\runtime.old"
        ${IfNot} ${Errors}
          ${ExitDo}
        ${EndIf}
        IntOp $R9 $R9 + 1
        ${If} $R9 >= 20
          ${ExitDo}
        ${EndIf}
        Sleep 1000
      ${Loop}
      RMDir /r "$INSTDIR\runtime.old"
    ${EndIf}
  ${EndIf}
!macroend

; The uninstaller removes the files it installed, one by one; a runtime.old an
; interrupted install left behind is not among them.
!macro NSIS_HOOK_POSTUNINSTALL
  RMDir /r "$INSTDIR\runtime.old"
!macroend
