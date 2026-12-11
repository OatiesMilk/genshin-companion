Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
repoDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = repoDir & "\backend\.venv\Scripts\pythonw.exe"
launcher = repoDir & "\backend\tray_launcher.py"
shell.CurrentDirectory = repoDir & "\backend"
shell.Run """" & pythonw & """ """ & launcher & """", 0, False
