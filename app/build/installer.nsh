; StreamCut: extra uninstall steps (included by electron-builder, see electron-builder.yml nsis.include).
; Saved as UTF-8 with BOM so NSIS reads the Cyrillic text correctly.
; Asks whether to delete user data. Never during an auto-update (the old version's uninstaller runs
; silently then: ${isUpdated}) and never in silent mode; the default answer is "No".
; Finished clips (Видео\StreamCut\клипы) are never deleted.

!macro customUnInstall
  ${ifNot} ${isUpdated}
    IfSilent sc_skip_data
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Удалить также настройки, логи и скачанные модели распознавания речи?$\r$\n$\r$\n$APPDATA\StreamCut$\r$\n$LOCALAPPDATA\StreamCut" /SD IDNO IDNO sc_skip_data
      RMDir /r "$APPDATA\StreamCut"
      RMDir /r "$LOCALAPPDATA\StreamCut"
    sc_skip_data:
    IfSilent sc_skip_projects
    IfFileExists "$PROFILE\Videos\StreamCut\проекты\*.*" 0 sc_skip_projects
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Удалить проекты StreamCut (скачанные VOD, найденные моменты, правки)?$\r$\n$\r$\n$PROFILE\Videos\StreamCut\проекты$\r$\n$\r$\nГотовые клипы в папке «клипы» останутся." /SD IDNO IDNO sc_skip_projects
      RMDir /r "$PROFILE\Videos\StreamCut\проекты"
    sc_skip_projects:
  ${endIf}
!macroend
