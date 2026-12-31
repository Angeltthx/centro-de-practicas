' Centro de practicas: arranca el programa oculto (si no esta corriendo) y abre el panel.
' Con el argumento /silencioso (lo usa el inicio de Windows) solo arranca, sin abrir el navegador.
Option Explicit
Const URL = "http://127.0.0.1:8765/"
Dim fso, sh, dir, i, silencioso
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
silencioso = (WScript.Arguments.Count > 0)

Function Corriendo()
    Dim http
    Corriendo = False
    On Error Resume Next
    Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
    http.setTimeouts 1000, 1000, 2000, 2000
    http.Open "GET", URL & "api/health", False
    http.Send
    If Err.Number = 0 Then
        If http.Status = 200 Then Corriendo = True
    End If
    On Error GoTo 0
End Function

If Not Corriendo() Then
    If Not fso.FolderExists(dir & "\data\logs") Then fso.CreateFolder dir & "\data\logs"
    sh.CurrentDirectory = dir
    sh.Run "cmd /c "".venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765 >> data\logs\servidor.log 2>&1""", 0, False
    For i = 1 To 30
        WScript.Sleep 1000
        If Corriendo() Then Exit For
    Next
End If

' Abre el panel en Chrome como aplicación (ventana propia, sin barra de direcciones).
' Si Chrome no está instalado, usa el navegador por defecto.
Function RutaChrome()
    Dim c, candidatos
    RutaChrome = ""
    candidatos = Array(sh.ExpandEnvironmentStrings("%ProgramFiles%\Google\Chrome\Application\chrome.exe"), _
                       sh.ExpandEnvironmentStrings("%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"), _
                       sh.ExpandEnvironmentStrings("%LocalAppData%\Google\Chrome\Application\chrome.exe"))
    For Each c In candidatos
        If fso.FileExists(c) Then
            RutaChrome = c
            Exit Function
        End If
    Next
End Function

If Not silencioso Then
    Dim chrome
    chrome = RutaChrome()
    If chrome <> "" Then
        sh.Run """" & chrome & """ --app=" & URL & " --window-size=1440,920", 1, False
    Else
        sh.Run URL
    End If
End If
