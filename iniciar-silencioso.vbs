Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = baseDir

' Arranca server.py en segundo plano sin ventana de consola
shell.Run "pythonw.exe """ & baseDir & "\server.py""", 0, False

' Espera un momento a que el servidor esté listo y abre el navegador
WScript.Sleep 1800
shell.Run "http://127.0.0.1:8765", 1, False
