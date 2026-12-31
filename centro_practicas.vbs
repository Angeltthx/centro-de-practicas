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

' Perfil de Chrome donde se abre el panel. Cada perfil guarda sus propias sesiones: si se abriera en el ultimo
' usado, pediria entrar otra vez al cambiar de perfil. Queda fijo en data\perfil_chrome.txt (p. ej. "Profile 18").
Function PerfilChrome()
    Dim base, archivo, f, texto, re, m
    PerfilChrome = ""
    On Error Resume Next
    base = sh.ExpandEnvironmentStrings("%LocalAppData%\Google\Chrome\User Data")
    archivo = dir & "\data\perfil_chrome.txt"
    If fso.FileExists(archivo) Then
        Set f = fso.OpenTextFile(archivo, 1)
        texto = Trim(Replace(Replace(f.ReadAll, vbCr, ""), vbLf, ""))
        f.Close
        If texto <> "" And fso.FolderExists(base & "\" & texto) Then
            PerfilChrome = texto
            Exit Function
        End If
    End If
    texto = ""
    Set f = fso.OpenTextFile(base & "\Local State", 1)
    texto = f.ReadAll
    f.Close
    Set re = New RegExp
    re.Pattern = """last_used"":""([^""\\/]+)"""
    Set m = re.Execute(texto)
    If m.Count > 0 Then
        If fso.FolderExists(base & "\" & m(0).SubMatches(0)) Then
            PerfilChrome = m(0).SubMatches(0)
            Set f = fso.CreateTextFile(archivo, True)
            f.Write PerfilChrome
            f.Close
        End If
    End If
End Function

If Not silencioso Then
    Dim chrome, perfil
    chrome = RutaChrome()
    If chrome <> "" Then
        perfil = PerfilChrome()
        If perfil <> "" Then perfil = " --profile-directory=""" & perfil & """"
        sh.Run """" & chrome & """" & perfil & " --app=" & URL & " --window-size=1440,920", 1, False
    Else
        sh.Run URL
    End If
End If
