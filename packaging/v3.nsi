Unicode True
!include "MUI2.nsh"
!include "x64.nsh"
!define NAME "Bodyweight Coach V3"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\BodyweightCoachV3"
Name "${NAME}"
OutFile "BodyweightCoach_V3_Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\BodyweightCoachV3"
RequestExecutionLevel user
SetCompressor zlib
ShowInstDetails show
VIProductVersion "3.0.0.0"
VIAddVersionKey "ProductName" "${NAME}"
VIAddVersionKey "FileDescription" "Bodyweight Coach V3 Setup"
VIAddVersionKey "FileVersion" "3.0.0"
VIAddVersionKey "LegalCopyright" "Bodyweight Coach project contributors"
!define MUI_ICON "packaging/coach.ico"
!define MUI_UNICON "packaging/coach.ico"
!define MUI_WELCOMEPAGE_TEXT "Install Bodyweight Coach V3 for your Windows account. Camera tracking, workout history and Boss Battle run locally. Microsoft Edge WebView2 Runtime is required.$\r$\n$\r$\nOptional AI models can be installed later inside Coach. You can train without them."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\BodyweightCoach.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!macro checkRunning
  System::Call 'kernel32::OpenMutexW(i 0x100000,i 0,w "Local\NTHUBodyweightCoachV3") p.r0'
  StrCmp $0 0 ready
  System::Call 'kernel32::CloseHandle(p r0)'
  MessageBox MB_OK "Close Bodyweight Coach V3 and try again."
  Abort
  ready:
!macroend
Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK "This installer needs 64-bit Windows."
    Abort
  ${EndIf}
  !insertmacro checkRunning
FunctionEnd
Function un.onInit
  !insertmacro checkRunning
FunctionEnd
Section "Bodyweight Coach"
  SetOutPath "$INSTDIR"
  File /r "win/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\${NAME}.lnk" "$INSTDIR\BodyweightCoach.exe"
  CreateShortcut "$SMPROGRAMS\${NAME}.lnk" "$INSTDIR\BodyweightCoach.exe"
  WriteRegStr HKCU "${KEY}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "3.0.0"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\BodyweightCoach.exe"
  WriteRegStr HKCU "${KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
SectionEnd
Section "Uninstall"
  Delete "$DESKTOP\${NAME}.lnk"
  Delete "$SMPROGRAMS\${NAME}.lnk"
  DeleteRegKey HKCU "${KEY}"
  !include "remove-files.nsh"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
