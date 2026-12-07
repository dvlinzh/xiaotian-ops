Option Explicit
Dim shell, fso, root, electron
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
electron = root & "\node_modules\electron\dist\electron.exe"
If Not fso.FileExists(electron) Then
  MsgBox "Electron is not installed. Run npm install in the project folder first.", 16, "Xiaotian Ops"
  WScript.Quit 1
End If
shell.CurrentDirectory = root
shell.Run """" & electron & """ .", 1, False
