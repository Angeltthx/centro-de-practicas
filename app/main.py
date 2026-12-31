import json
import logging
import re
import os
import threading
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from urllib.parse import urlparse

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, col, or_, select
from starlette.concurrency import run_in_threadpool

from app import auth, linkedin, linkedin_api, personas, profile, tasks, usuario, vault
from app.config import ROOT, get_settings
from app.db import engine, get_session
from app.agenda import visibles
from app.models import (Answer, Application, ApplicationEvent, AppStatus, CalendarEvent, Company, Email, Job,
                        PortalAccount)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
WEB = ROOT / "web"


@asynccontextmanager
async def lifespan(_: FastAPI):
    auth.engine()                 # cuentas y sesiones
    usuario.al_arrancar()         # termina de mover a su dueño los datos de antes de las cuentas, si quedó algo
    sch = None
    if os.environ.get("CP_NO_SCHEDULER") != "1":
        sch = tasks.start_scheduler()
    yield
    if sch:
        sch.shutdown(wait=False)


app = FastAPI(title="Centro de prácticas", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB), name="static")
# versión del panel: si cambia, las pestañas que estaban abiertas se recargan solas (web/app.js: revisarVersion)
PANEL = str(max(int(f.stat().st_mtime) for f in WEB.glob("*.*")))


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


# El panel usa onclick="..." en el HTML, por eso script-src permite 'unsafe-inline'; lo demás queda cerrado: nada se
# carga de otros sitios, ninguna página ajena puede meter el panel en un marco y los formularios solo van aquí.
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; frame-src 'self'; object-src 'none'; "
       "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


@app.middleware("http")
async def no_cache(request, call_next):
    """El panel cambia seguido: que el navegador nunca muestre una versión vieja guardada. Y cabeceras de seguridad."""
    resp = await call_next(request)
    if not request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    else:
        resp.headers["X-Panel"] = PANEL
        resp.headers.setdefault("Cache-Control", "no-store")        # datos personales: no guardarlos en caché
    h = resp.headers
    if "text/html" in h.get("content-type", ""):
        h["Content-Security-Policy"] = CSP          # no en los PDF: el visor del navegador puede romperse
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "same-origin"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    if request.url.scheme == "https":
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return resp


@app.get("/sw.js")
def service_worker():
    """Va en la raíz: solo así puede recibir los avisos y atender todo el panel."""
    return FileResponse(WEB / "sw.js", media_type="text/javascript")


@app.get("/favicon.ico")
def favicon():
    return FileResponse(WEB / "favicon.ico")


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------- Cuentas y sesiones (app/auth.py, PLAN_SESIONES.md) ----------
_PUBLICAS = {"/api/health", "/api/auth/estado", "/api/auth/entrar", "/api/auth/registro", "/api/auth/recuperar",
             "/api/auth/restablecer", linkedin_api.RUTA}
_SEGUROS = {"GET", "HEAD", "OPTIONS"}


def _en_pc(request: Request) -> bool:
    """El panel abierto en el mismo PC donde corre el programa (no en un servidor con dominio)."""
    return request.url.hostname in ("127.0.0.1", "localhost") and _ip(request) in ("127.0.0.1", "::1")


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


@app.middleware("http")
async def proteger(request: Request, call_next):
    """Todo /api exige sesión válida, y las peticiones que cambian algo deben venir de este mismo sitio."""
    path = request.url.path
    if not path.startswith("/api/"):
        return await call_next(request)
    if request.method not in _SEGUROS:
        origin = request.headers.get("origin")
        if origin and urlparse(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Origen no permitido"}, status_code=403)
    if path in _PUBLICAS:
        return await call_next(request)
    u = await run_in_threadpool(auth.validar, request.cookies.get(auth.COOKIE), _en_pc(request))
    if not u:
        return JSONResponse({"detail": "Inicia sesión"}, status_code=401)
    request.state.usuario = u
    token = usuario.fijar(u.id)   # desde aquí, todo lo que lea o escriba datos va a la carpeta de este usuario
    try:
        return await call_next(request)
    finally:
        usuario.soltar(token)


def _poner_cookie(request: Request, resp: Response, token: str) -> None:
    dura = auth.COOKIE_PC if _en_pc(request) else auth.DURACION
    resp.set_cookie(auth.COOKIE, token, max_age=int(dura.total_seconds()), httponly=True, samesite="lax",
                    secure=request.url.scheme == "https" or get_settings().cookie_secure, path="/")


def _entrar(request: Request, u) -> JSONResponse:
    token = auth.crear_sesion(u.id, request.headers.get("user-agent", ""), _ip(request), _en_pc(request))
    resp = JSONResponse(auth.publico(u))
    _poner_cookie(request, resp, token)
    return resp


@app.get("/api/auth/estado")
def auth_estado():
    """registro_abierto: aún no hay cuentas (la primera no pide código). Las demás piden invitación."""
    return {"registro_abierto": auth.registro_abierto()}


@app.post("/api/auth/registro")
def auth_registro(request: Request, body: dict = Body(...)):
    try:
        u = auth.registrar(body.get("nombre", ""), body.get("correo", ""), body.get("clave", ""),
                           body.get("codigo", ""))
    except auth.AuthError as e:
        raise HTTPException(e.status, e.msg) from None
    if u.rol == "admin" and usuario.dueno_id() is None and usuario.hay_datos_previos():
        usuario.migrar_datos_previos(u.id)      # la primera cuenta recibe los datos que ya había
    else:
        usuario.preparar(u.id)
    tasks.programar_usuario(u.id)               # su jornada diaria, a la hora de su piloto
    return _entrar(request, u)


def _solo_admin(request: Request) -> None:
    if request.state.usuario.rol != "admin":
        raise HTTPException(403, "Solo el administrador puede hacer esto")


@app.get("/api/auth/invitaciones")
def invitaciones_ver(request: Request):
    _solo_admin(request)
    return auth.invitaciones()


@app.post("/api/auth/invitaciones")
def invitaciones_crear(request: Request, body: dict = Body(default={})):
    _solo_admin(request)
    return {"codigo": auth.crear_invitacion(request.state.usuario.id, body.get("nota", "")),
            "vence_dias": auth.INVITACION_DURA.days}


@app.delete("/api/auth/invitaciones/{inv_id}")
def invitaciones_borrar(request: Request, inv_id: int):
    _solo_admin(request)
    auth.borrar_invitacion(inv_id)
    return {"ok": True}


@app.post("/api/auth/entrar")
def auth_entrar(request: Request, body: dict = Body(...)):
    try:
        u = auth.autenticar(body.get("correo", ""), body.get("clave", ""), _ip(request))
    except auth.AuthError as e:
        raise HTTPException(e.status, e.msg) from None
    if auth.ip_nueva(u.correo, _ip(request)):
        from app import avisos
        disp = auth._dispositivo(request.headers.get("user-agent", ""))
        avisos.enviar_luego(u.correo, "Nuevo ingreso a tu Centro de prácticas", (
            f"Hola, {u.nombre.split()[0]}.\n\nAlguien entró a tu cuenta desde {disp} (IP {_ip(request)}) el "
            f"{datetime.now():%d/%m/%Y a las %H:%M}.\n\nSi fuiste tú, no tienes que hacer nada. Si no, entra, cambia tu "
            "contraseña en Seguridad y sesiones y cierra las sesiones que no reconozcas.\n"))
    return _entrar(request, u)


@app.post("/api/auth/recuperar")
def auth_recuperar(request: Request, body: dict = Body(...)):
    """Siempre responde lo mismo: no revela si el correo tiene cuenta."""
    r = auth.pedir_recuperacion(body.get("correo", ""), _ip(request))
    if r:
        from app import avisos
        u, token = r
        enlace = f"{get_settings().url_publica.rstrip('/')}/?restablecer={token}"
        avisos.enviar_luego(u.correo, "Pon una contraseña nueva en tu Centro de prácticas", (
            f"Hola, {u.nombre.split()[0]}.\n\nPara poner una contraseña nueva abre este enlace (sirve una sola vez y "
            f"vence en 30 minutos):\n\n{enlace}\n\nSi no lo pediste tú, ignora este correo: tu contraseña sigue igual.\n"))
    return {"ok": True}


@app.post("/api/auth/restablecer")
def auth_restablecer(request: Request, body: dict = Body(...)):
    from app import notificaciones
    try:
        u = auth.restablecer(body.get("token", ""), body.get("clave", ""))
    except auth.AuthError as e:
        raise HTTPException(e.status, e.msg) from None
    notificaciones.baja_todos(u.id)
    return _entrar(request, u)          # entra de una con la contraseña nueva (las demás sesiones quedaron cerradas)


def _callando(uid: int, fn):
    """Corre algo que cierra sesiones y les quita los avisos a los aparatos de las que se cerraron."""
    from app import notificaciones
    antes = auth.huellas(uid)
    r = fn()
    notificaciones.baja_sesiones(uid, antes - auth.huellas(uid))
    return r


@app.post("/api/auth/salir")
def auth_salir(request: Request):
    _callando(request.state.usuario.id, lambda: auth.cerrar_sesion(request.cookies.get(auth.COOKIE)))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE, path="/")
    return resp


def _confirmado(request: Request) -> None:
    """Acciones delicadas: piden la contraseña otra vez (vale 10 minutos en este navegador)."""
    if not auth.confirmada(request.cookies.get(auth.COOKIE)):
        raise HTTPException(403, "confirmar_clave")


@app.post("/api/auth/confirmar")
def auth_confirmar(request: Request, body: dict = Body(...)):
    try:
        auth.confirmar(request.state.usuario.id, request.cookies.get(auth.COOKIE), body.get("clave", ""), _ip(request))
    except auth.AuthError as e:
        raise HTTPException(400 if e.status == 401 else e.status, e.msg) from None   # 401 cerraría el panel
    return {"ok": True}


@app.get("/api/auth/sesiones")
def auth_sesiones(request: Request):
    return auth.sesiones(request.state.usuario.id, request.cookies.get(auth.COOKIE))


@app.delete("/api/auth/sesiones/{sid}")
def auth_sesion_cerrar(request: Request, sid: int):
    _confirmado(request)
    if not _callando(request.state.usuario.id, lambda: auth.cerrar_sesion_id(request.state.usuario.id, sid)):
        raise HTTPException(404, "Esa sesión ya no existe")
    return {"ok": True}


@app.post("/api/auth/sesiones/cerrar-otras")
def auth_cerrar_otras(request: Request):
    _confirmado(request)
    return {"cerradas": _callando(request.state.usuario.id, lambda: auth.cerrar_todas(request.state.usuario.id, salvo_token=request.cookies.get(auth.COOKIE)))}


@app.post("/api/auth/clave")
def auth_cambiar_clave(request: Request, body: dict = Body(...)):
    _confirmado(request)
    try:
        n = _callando(request.state.usuario.id, lambda: auth.cambiar_mi_clave(request.state.usuario.id, body.get("nueva", ""), request.cookies.get(auth.COOKIE)))
    except auth.AuthError as e:
        raise HTTPException(e.status, e.msg) from None
    return {"cerradas": n}


# ---------- Administración (solo admin) ----------
@app.get("/api/admin/usuarios")
def admin_usuarios(request: Request):
    from app import cuotas
    _solo_admin(request)
    from app import llm
    dueno, paga = usuario.dueno_id(), llm.uid_compartida()
    return {"usuarios": [{**auth.publico(u), "activo": u.activo, "creado": u.creado.isoformat(),
                          "ultimo_ingreso": u.ultimo_ingreso.isoformat() if u.ultimo_ingreso else None,
                          "sesiones": auth.sesiones_activas(u.id), "dueno": u.id == dueno,
                          "uso_ia": cuotas.uso_ia(u.id), "limite_ia": None if u.id == paga else cuotas.limite_ia(u.id),
                          "tu": u.id == request.state.usuario.id} for u in auth.usuarios()],
            "ia_limite_diario": cuotas.ajustes().get("ia_limite_diario", cuotas.LIMITE_IA)}


@app.put("/api/admin/usuarios/{uid}")
def admin_usuario_cambiar(request: Request, uid: int, body: dict = Body(...)):
    from app import cuotas
    _solo_admin(request)
    _confirmado(request)
    if not auth.usuario_por_id(uid):
        raise HTTPException(404, "Esa cuenta no existe")
    if "activo" in body:
        if uid == request.state.usuario.id:
            raise HTTPException(400, "No puedes desactivar tu propia cuenta")
        activo = bool(body["activo"])
        auth.poner_activo(uid, activo)
        tasks.programar_usuario(uid) if activo else tasks.quitar_usuario(uid)
    if "limite_ia" in body:
        n = body["limite_ia"]
        if n is not None and (not str(n).isdigit() or int(n) > 10000):
            raise HTTPException(400, "El límite va de 0 a 10000 consultas al día")
        cuotas.poner_limite_ia(uid, None if n is None else int(n))
    return {"ok": True}


@app.post("/api/admin/usuarios/{uid}/cerrar-sesiones")
def admin_cerrar_sesiones(request: Request, uid: int):
    _solo_admin(request)
    _confirmado(request)
    salvo = request.cookies.get(auth.COOKIE) if uid == request.state.usuario.id else None
    return {"cerradas": _callando(uid, lambda: auth.cerrar_todas(uid, salvo_token=salvo))}


@app.put("/api/admin/ajustes")
def admin_ajustes(request: Request, body: dict = Body(...)):
    from app import cuotas
    _solo_admin(request)
    n = body.get("ia_limite_diario")
    if not str(n).isdigit() or int(n) > 10000:
        raise HTTPException(400, "El límite va de 0 a 10000 consultas al día")
    cuotas.guardar({"ia_limite_diario": int(n)})
    return {"ok": True}


@app.get("/api/auth/yo")
def auth_yo(request: Request, response: Response):
    if _en_pc(request):                       # al abrir el panel, la cookie vuelve a empezar su plazo
        _poner_cookie(request, response, request.cookies[auth.COOKIE])
    g = usuario.gmail_address()
    buzon = g.replace("@gmail.com", "+practicas@gmail.com") if g.lower().endswith("@gmail.com") else None
    ciudad = (profile.load_profile().get("personal") or {}).get("ciudad") or ""
    return {**auth.publico(request.state.usuario), "buzon": buzon, "ciudad": ciudad}


# ---------- Resumen y configuración ----------
def config_status() -> dict:
    s = get_settings()
    cv = profile.load_profile().get("documentos", {}).get("cv")
    return {
        "deepseek": __import__("app.llm", fromlist=["x"]).disponible(),
        "gmail": bool(vault.get_secret("gmail_app_password")),
        "outlook": usuario.ruta("sessions", "outlook").exists(),
        "linkedin": usuario.ruta("sessions", "linkedin").exists(),
        "cv": bool(cv and usuario.archivo(cv).exists()),
        "pendientes_perfil": profile.pending(),
    }


@app.get("/api/resumen")
def resumen(s: Session = Depends(get_session)):
    now = datetime.now()
    att = s.exec(select(Email).where(Email.needs_attention, Email.done == False)).all()  # noqa: E712
    apps = s.exec(select(Application)).all()
    return {
        "atencion": len(att),
        "vencen_72h": sum(1 for e in att if e.deadline and now <= e.deadline <= now + timedelta(hours=72)),
        "agenda_7d": len(s.exec(select(CalendarEvent).where(visibles(), CalendarEvent.start >= now,
                                                            CalendarEvent.start <= now + timedelta(days=7))).all()),
        "cola": len(s.exec(select(Job).where(Job.queue_state == "nuevo",
                                             col(Job.filter_status).in_(["apta", "por_verificar"]))).all()),
        "manuales": len(s.exec(select(Job).where(col(Job.queue_state).in_(["manual", "error"]))).all()),
        "preguntas": len(s.exec(select(Answer).where(Answer.answer.is_(None))).all()),
        "linkedin": linkedin.por_aprobar(s),
        "postulaciones": dict(Counter(str(a.status.value if hasattr(a.status, "value") else a.status) for a in apps)),
        "config": config_status(),
        "tareas_en_curso": tasks.running(),
    }


# ---------- LinkedIn: borradores de publicaciones ----------
def _linkedin_ia(fn):
    """Corre algo que le pide un texto a la IA y traduce sus fallos a mensajes del panel."""
    from app import llm
    try:
        return fn()
    except LookupError:
        raise HTTPException(404)
    except llm.LLMNotConfigured as e:
        raise HTTPException(503, str(e))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("LinkedIn, escribir")
        raise HTTPException(502, "La IA no respondió; intenta de nuevo")


@app.get("/api/linkedin")
def linkedin_panel(s: Session = Depends(get_session)):
    return {**linkedin.panel(s), "personas": personas.panel(s)}


@app.put("/api/linkedin/ajustes")
def linkedin_ajustes(data: dict = Body(...)):
    try:
        return linkedin.guardar_ajustes(data.get("temas"), data.get("nunca"))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/linkedin/ideas/{iid}/escribir")
def linkedin_escribir(iid: int, s: Session = Depends(get_session)):
    return _linkedin_ia(lambda: linkedin.escribir_de(s, iid))


@app.delete("/api/linkedin/ideas/{iid}")
def linkedin_quitar_idea(iid: int, s: Session = Depends(get_session)):
    try:
        linkedin.quitar_idea(s, iid)
    except LookupError:
        raise HTTPException(404)
    return {"ok": True}


@app.post("/api/linkedin/perfil")
def linkedin_perfil(data: dict = Body(...)):
    import base64
    try:
        raw = base64.b64decode(data.get("contenido", ""), validate=True)
    except ValueError:
        raise HTTPException(400, "Archivo dañado")
    if len(raw) > 30 * 1024 * 1024:
        raise HTTPException(400, "El archivo pesa más de 30 MB")
    try:
        return linkedin.importar_perfil(raw)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/linkedin/preparar")
def linkedin_preparar():
    return {"iniciada": tasks.run_async("linkedin")}


@app.post("/api/linkedin/personas")
def linkedin_buscar_personas():
    return {"iniciada": tasks.run_async("personas")}


@app.put("/api/linkedin/personas/{pid}")
def linkedin_persona(pid: int, data: dict = Body(...), s: Session = Depends(get_session)):
    try:
        p = personas.cambiar(s, pid, str(data.get("estado") or ""))
        if p.estado == "siguiendo":
            tasks.run_async("seguir")
    except LookupError:
        raise HTTPException(404)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.get("/api/linkedin/personas/{pid}/foto")
def linkedin_persona_foto(pid: int, s: Session = Depends(get_session)):
    try:
        b, tipo = personas.foto(s, pid)
    except LookupError:
        raise HTTPException(404)
    return Response(b, media_type=tipo, headers={"Cache-Control": "private, max-age=86400"})


@app.put("/api/linkedin/rutina")
def linkedin_rutina(data: list[dict] = Body(...), s: Session = Depends(get_session)):
    try:
        return linkedin.guardar_rutina(s, data)
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, str(e) if type(e) is ValueError else "Esa rutina no es válida")


@app.put("/api/linkedin/orden")
def linkedin_orden(data: list[dict] = Body(...), s: Session = Depends(get_session)):
    try:
        linkedin.ordenar(s, data)
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, str(e) if "Recarga" in str(e) else "Ese orden no es válido")
    return {"ok": True}


@app.put("/api/linkedin/idioma")
def linkedin_idioma(data: dict = Body(...), s: Session = Depends(get_session)):
    """Rutina y pendientes, todo en español o todo en inglés."""
    try:
        return linkedin.todo_en(s, str(data.get("idioma")))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.put("/api/linkedin/publicaciones/{pid}")
def linkedin_editar(pid: int, data: dict = Body(...), s: Session = Depends(get_session)):
    """Un cambio a la vez: `texto`, `idioma`, `articulo` (con su enlace o sin él), `imagen` (con o sin ella), `cuando` (fecha y hora) o `estado`."""
    try:
        if data.get("texto") is not None:
            return linkedin.editar(s, pid, str(data["texto"]))
        if data.get("idioma"):
            return _linkedin_ia(lambda: linkedin.cambiar_idioma(s, pid, str(data["idioma"])))
        if data.get("articulo") is not None or data.get("imagen") is not None:
            return linkedin.adornar(s, pid, **{k: bool(data[k]) for k in ("articulo", "imagen") if data.get(k) is not None})
        if data.get("cuando"):
            return linkedin.mover(s, pid, datetime.fromisoformat(str(data["cuando"])))
        return linkedin.cambiar_estado(s, pid, str(data.get("estado") or ""))
    except LookupError:
        raise HTTPException(404)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/linkedin/publicaciones/{pid}/imagen")
def linkedin_imagen(pid: int, s: Session = Depends(get_session)):
    try:
        b, tipo = linkedin.imagen(s, pid)
    except LookupError:
        raise HTTPException(404)
    return Response(b, media_type=tipo, headers={"Cache-Control": "private, max-age=86400"})


@app.post("/api/linkedin/publicaciones/{pid}/publicar")
def linkedin_publicar_ya(pid: int, s: Session = Depends(get_session)):
    if not linkedin_api.estado()["ok"]:
        raise HTTPException(409, "Falta el permiso de LinkedIn para publicar")
    try:
        return linkedin.publicar_una(s, pid, ("borrador", "aprobada"))
    except ValueError as e:
        raise HTTPException(400, str(e))


def _linkedin_regreso(request: Request) -> str:
    """Dirección a la que LinkedIn devuelve a la persona; debe ser idéntica a la registrada en su aplicación."""
    base = f"http://localhost:{request.url.port or 80}" if _en_pc(request) else get_settings().url_publica.rstrip("/")
    return base + linkedin_api.RUTA


@app.get("/api/linkedin/conexion")
def linkedin_conexion(request: Request):
    return {**linkedin_api.estado(), "regreso": _linkedin_regreso(request)}


@app.post("/api/linkedin/conexion")
def linkedin_conectar(request: Request, data: dict = Body(default={})):
    if data.get("id") or data.get("secreto"):
        _confirmado(request)                     # guarda un secreto en el baúl
    try:
        return {"url": linkedin_api.empezar(_linkedin_regreso(request), str(data.get("id") or ""), str(data.get("secreto") or ""))}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/linkedin/conexion")
def linkedin_desconectar():
    linkedin_api.desconectar()
    return {"ok": True}


@app.get(linkedin_api.RUTA)
def linkedin_autorizado(request: Request, code: str = "", state: str = "", error: str = ""):
    """Regreso de LinkedIn. Llega sin sesión cuando el panel está en 127.0.0.1 (esta dirección es localhost), por eso el
    dueño sale del `state`, que solo conoce quien empezó. Con dominio propio, además debe ser la misma sesión."""
    dueno = linkedin_api.dueno_de(state)
    if dueno and not _en_pc(request):
        u = auth.validar(request.cookies.get(auth.COOKIE), False)
        dueno = dueno if u and u.id == dueno[0] else None
    res = "error"
    if dueno and code and not error:
        with usuario.como(dueno[0]):
            try:
                linkedin_api.terminar(code, dueno[1])
                res = "ok"
            except ValueError as e:
                logging.getLogger(__name__).warning("LinkedIn, conectar: %s", e)
                res = "producto" if "producto" in str(e) else "error"
    elif error:
        res = "cancelado"
    base = f"http://127.0.0.1:{request.url.port or 80}" if _en_pc(request) else ""
    return Response(status_code=303, headers={"Location": f"{base}/?linkedin={res}#linkedin"})


@app.post("/api/linkedin/publicaciones/{pid}/otra")
def linkedin_otra(pid: int, data: dict = Body(default={}), s: Session = Depends(get_session)):
    return _linkedin_ia(lambda: linkedin.otra_version(s, pid, str(data.get("instruccion") or "")))


# ---------- Urgente ----------
@app.get("/api/atencion")
def atencion(s: Session = Depends(get_session)):
    emails = s.exec(select(Email).where(or_(Email.pinned == True,  # noqa: E712
                                            (Email.needs_attention == True) & (Email.done == False)))).all()  # noqa: E712
    far = datetime(2100, 1, 1)
    # los fijados primero; luego por fecha límite
    emails.sort(key=lambda e: (not e.pinned, e.deadline or far, -e.received_at.timestamp()))
    return {
        "correos": [_email_out(e, _titulos(s)) for e in emails],
        "postulaciones_manuales": [_job_out(j) for j in s.exec(
            select(Job).where(col(Job.queue_state).in_(["manual", "error"]) | col(Job.id).in_(_ventanas_vivas()))
            .order_by(Job.score.desc())).all()],
        "cuentas": s.exec(select(PortalAccount).where(PortalAccount.status == "requiere_angel")).all(),
    }


def _titulos(s: Session) -> dict:
    return {a.id: a.title for a in s.exec(select(Application)).all()}


def _email_out(e: Email, titulos: dict | None = None) -> dict:
    from app.areas import area_of
    d = e.model_dump(exclude={"body_text", "links_json", "ics"})
    cargo = (titulos or {}).get(e.application_id) if e.application_id else None
    d["area"] = area_of(cargo, "") if cargo else None
    d["area"] = d["area"] or area_of(e.subject or "", e.body_text or "")
    d["preview"] = (e.body_text or "")[:600]
    d["links"] = json.loads(e.links_json or "[]")[:15]
    return d


@app.get("/api/correos/{eid}")
def correo(eid: int, s: Session = Depends(get_session)):
    e = s.get(Email, eid)
    if not e:
        raise HTTPException(404)
    d = _email_out(e)
    d["body_text"] = e.body_text
    return d


@app.post("/api/correos/{eid}/hecho")
def correo_hecho(eid: int, s: Session = Depends(get_session)):
    e = s.get(Email, eid)
    if not e:
        raise HTTPException(404)
    e.done = True
    s.add(e)
    s.commit()
    return {"ok": True}


@app.get("/api/correos")
def correos(categoria: str | None = None, cuenta: str | None = None, q: str | None = None,
            todos: bool = False, limit: int = 3000, s: Session = Depends(get_session)):
    st = select(Email).order_by(Email.received_at.desc()).limit(limit)
    if not todos:
        st = st.where(col(Email.category).not_in(["otro", "alerta_empleo"]))
    if categoria:
        st = st.where(Email.category == categoria)
    if cuenta:
        st = st.where(Email.account == cuenta)
    if q:
        st = st.where(or_(col(Email.subject).contains(q), col(Email.sender).contains(q), col(Email.company).contains(q)))
    tit = _titulos(s)
    return [_email_out(e, tit) for e in s.exec(st).all()]


# ---------- Agenda ----------
@app.get("/api/agenda")
def agenda(dias: int = 21, s: Session = Depends(get_session)):
    now = datetime.now() - timedelta(hours=2)
    return s.exec(select(CalendarEvent).where(visibles(), CalendarEvent.start >= now,
                                              CalendarEvent.start <= now + timedelta(days=dias))
                  .order_by(CalendarEvent.start)).all()


@app.post("/api/agenda")
def agenda_nuevo(data: dict = Body(...), s: Session = Depends(get_session)):
    ev = CalendarEvent(title=data["title"], start=datetime.fromisoformat(data["start"]),
                       end=datetime.fromisoformat(data["end"]) if data.get("end") else None,
                       link=data.get("link"), company=data.get("company"), confirmed=True)
    s.add(ev)
    s.commit()
    s.refresh(ev)
    return ev


@app.delete("/api/agenda/{evid}")
def agenda_borrar(evid: int, s: Session = Depends(get_session)):
    ev = s.get(CalendarEvent, evid)
    if ev:
        s.delete(ev)
        s.commit()
    return {"ok": True}


# ---------- Cola ----------
def _job_out(j: Job) -> dict:
    from app.areas import area_of
    d = j.model_dump(exclude={"description"})
    d["area"] = area_of(j.title or "", j.description or "")
    d["prepared"] = json.loads(j.prepared_json) if j.prepared_json else None
    d["description_preview"] = (j.description or "")[:500]
    from app.queue import ventanas
    from app import duplicados
    d["ventana"] = ventanas().get(j.id)
    d["portal"] = duplicados.portal_txt(j.source)
    d["ya_en"] = duplicados.mismas(j.company_name or "", j.title or "", excluir_job=j.id)
    return d


def _ventanas_vivas() -> list[int]:
    from app.queue import revisar_ventanas, ventanas
    revisar_ventanas()
    return [k for k, v in ventanas().items() if v["estado"] in ("abriendo", "abierta", "tu_turno")]


@app.get("/api/ventanas")
def ventanas_abiertas():
    from app.queue import revisar_ventanas, ventanas
    revisar_ventanas()
    return ventanas()


@app.get("/api/cola")
def cola(filtro: str = "apta,por_verificar,confidencial", estado: str = "nuevo", limit: int = 5000,
         s: Session = Depends(get_session)):
    st = (select(Job).where(col(Job.filter_status).in_(filtro.split(",")), col(Job.queue_state).in_(estado.split(",")))
          .order_by(Job.score.desc(), Job.found_at.desc()).limit(limit))
    return [_job_out(j) for j in s.exec(st).all()]


@app.post("/api/cola/{jid}/{accion}")
def cola_accion(jid: int, accion: str, s: Session = Depends(get_session)):
    j = s.get(Job, jid)
    if not j:
        raise HTTPException(404)
    if accion == "aprobar":
        j.queue_state = "aprobada"
    elif accion == "descartar":
        j.queue_state = "descartada_angel"
    elif accion == "volver":
        j.queue_state = "nuevo"
    elif accion == "enviada_a_mano":
        from app.queue import _register
        j.queue_state = "enviada"
        _register(s, j, AppStatus.enviada, "Enviada a mano por el usuario")
    elif accion == "preparar":
        from app.queue import prepare
        prepare(s, j)
    elif accion == "abrir":
        # Ventana visible: llena el formulario y espera tu clic final
        from app.queue import abrir
        ok = abrir(jid)
        return {"ok": ok, "msg": "Abriendo el navegador…" if ok else "Esa vacante ya tiene una ventana abierta"}
    else:
        raise HTTPException(400, "acción desconocida")
    s.add(j)
    s.commit()
    s.refresh(j)
    return _job_out(j)


@app.post("/api/cola/lote")
def cola_lote(data: dict = Body(...), s: Session = Depends(get_session)):
    accion = {"aprobar": "aprobada", "descartar": "descartada_angel"}[data["accion"]]
    for jid in data["ids"]:
        j = s.get(Job, jid)
        if j:
            j.queue_state = accion
            s.add(j)
    s.commit()
    if data["accion"] == "aprobar":
        tasks.run_async("postular")
    return {"ok": True, "n": len(data["ids"])}


@app.get("/api/redes/cuentas")
def redes_cuentas():
    from app.jobs import publicaciones
    return {"cuentas": publicaciones.cuentas_redes()}


@app.post("/api/redes/cuentas")
def redes_cuentas_guardar(data: dict):
    from app.jobs import publicaciones
    return {"cuentas": publicaciones.guardar_cuentas_redes(data.get("cuentas") or [])}


@app.post("/api/publicaciones")
def publicacion(data: dict, s: Session = Depends(get_session)):
    """Buzón: el usuario pega texto, un enlace o un pantallazo (Instagram, Facebook, TikTok, WhatsApp…). El programa
    saca las vacantes, las pasa por los filtros y, si traen enlace a un formulario, el piloto las envía."""
    from app.jobs import publicaciones
    from app.jobs.run import upsert
    texto, url, img = (data.get("texto") or "").strip(), (data.get("url") or "").strip() or None, data.get("imagen")
    if not (texto or url or img):
        raise HTTPException(400, "Pega un texto, un enlace o sube un pantallazo")
    if not url:
        m = re.search(r"https?://\S+", texto)
        url = m.group(0) if m and len(texto) < len(m.group(0)) + 20 else None   # solo pegó el enlace
    posts = publicaciones.desde_buzon(texto, url, img)
    antes = {j.url for j in s.exec(select(Job)).all()}
    stats = upsert(s, posts)
    nuevas = [_job_out(j) for j in s.exec(select(Job).where(Job.url.in_([p.url for p in posts]))).all()]
    for j in nuevas:
        j["ya_estaba"] = j["url"] in antes
    if any(j["filter_status"] in ("apta", "por_verificar") for j in nuevas):
        tasks.run_async("postular")
    return {"encontradas": len(posts), "stats": stats, "vacantes": nuevas}


@app.get("/api/vacantes/{jid}")
def vacante(jid: int, s: Session = Depends(get_session)):
    j = s.get(Job, jid)
    if not j:
        raise HTTPException(404)
    d = _job_out(j)
    d["description"] = j.description
    return d


# ---------- Postulaciones ----------
@app.get("/api/postulaciones")
def postulaciones(s: Session = Depends(get_session)):
    apps = s.exec(select(Application).order_by(Application.last_update_at.desc())).all()
    events = s.exec(select(ApplicationEvent).order_by(ApplicationEvent.at.desc())).all()
    by_app: dict[int, list] = {}
    for ev in events:
        by_app.setdefault(ev.application_id, []).append(ev.model_dump())
    from app.areas import area_of
    from app import duplicados
    duplicados.olvidar()
    return [{**a.model_dump(), "eventos": by_app.get(a.id, [])[:20], "area": area_of(a.title or ""),
             "portal_txt": duplicados.portal_txt(a.portal),
             "tambien": duplicados.mismas(a.company_name, a.title, excluir_app=a.id, excluir_job=a.job_id, session=s)}
            for a in apps]


@app.patch("/api/postulaciones/{aid}")
def postulacion_editar(aid: int, data: dict = Body(...), s: Session = Depends(get_session)):
    a = s.get(Application, aid)
    if not a:
        raise HTTPException(404)
    if "status" in data:
        a.status = AppStatus(data["status"])
        s.add(ApplicationEvent(application_id=a.id, status=a.status, source="manual", detail=data.get("detalle")))
    for k in ("notes", "title", "company_name", "portal_url"):
        if k in data:
            setattr(a, k, data[k])
    a.last_update_at = datetime.now()
    s.add(a)
    s.commit()
    s.refresh(a)
    return a


@app.post("/api/postulaciones")
def postulacion_nueva(data: dict = Body(...), s: Session = Depends(get_session)):
    a = Application(company_name=data["company_name"], title=data["title"], portal=data.get("portal", "manual"),
                    portal_url=data.get("portal_url"), status=AppStatus(data.get("status", "enviada")),
                    applied_at=datetime.now(), notes=data.get("notes"))
    s.add(a)
    s.flush()
    s.add(ApplicationEvent(application_id=a.id, status=a.status, source="manual", detail="Agregada a mano"))
    s.commit()
    s.refresh(a)
    return a


# ---------- Preguntas nuevas ----------
@app.get("/api/preguntas")
def preguntas(todas: bool = False, s: Session = Depends(get_session)):
    st = select(Answer).order_by(Answer.created_at.desc())
    if not todas:
        st = st.where(Answer.answer.is_(None))
        from app.portals.answers import es_pregunta
        return [a for a in s.exec(st).all() if es_pregunta(a.question_norm)]
    return s.exec(st).all()


@app.post("/api/preguntas/{qid}")
def responder_pregunta(qid: int, data: dict = Body(...), s: Session = Depends(get_session)):
    a = s.get(Answer, qid)
    if not a:
        raise HTTPException(404)
    a.answer, a.answered_at = data["answer"].strip(), datetime.now()
    a.source = data.get("fuente") or "angel"          # angel | deepseek_aprobada | deepseek_editada
    s.add(a)
    _sug().pop(qid, None)
    # las vacantes que quedaron manuales por preguntas sin respuesta vuelven a intentarse
    for j in s.exec(select(Job).where(Job.queue_state == "manual", or_(
            col(Job.queue_note).contains("Preguntas nuevas"), col(Job.queue_note).contains("Pregunta nueva")))).all():
        j.queue_state = "aprobada"
        s.add(j)
    s.commit()
    s.refresh(a)
    return a


_SUGERENCIAS: dict[int, dict] = {}     # usuario -> pregunta -> sugerencia


def _sug() -> dict:
    return usuario.por_usuario(_SUGERENCIAS)


@app.post("/api/preguntas/{qid}/sugerir")
def sugerir_pregunta(qid: int, data: dict = Body(default={}), s: Session = Depends(get_session)):
    from app import asesor
    if qid in _sug() and not data.get("otra"):
        return _sug()[qid]
    try:
        _sug()[qid] = asesor.sugerir_respuesta(s, qid)
    except ValueError:
        raise HTTPException(404)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"DeepSeek no respondió ({e.__class__.__name__})")
    return _sug()[qid]


@app.delete("/api/preguntas/{qid}")
def quitar_pregunta(qid: int, s: Session = Depends(get_session)):
    """Pregunta sin sentido (texto suelto del formulario): se quita y no se vuelve a guardar."""
    a = s.get(Answer, qid)
    if not a:
        raise HTTPException(404)
    a.answer, a.source, a.answered_at = "", "descartada", datetime.now()   # vacía = el programa la ignora
    s.add(a)
    s.commit()
    _sug().pop(qid, None)
    return {"ok": True}


# ---------- Cuentas, empresas y tareas ----------
@app.get("/api/cuentas")
def cuentas(s: Session = Depends(get_session)):
    return s.exec(select(PortalAccount).order_by(PortalAccount.portal_key)).all()


@app.get("/api/empresas")
def empresas(s: Session = Depends(get_session)):
    vac: dict[int, int] = {}
    for cid in s.exec(select(Job.company_id)).all():
        if cid is not None:
            vac[cid] = vac.get(cid, 0) + 1
    post: dict[str, int] = {}
    for a in s.exec(select(Application)).all():
        k = (a.company_name or "").strip().lower()
        post[k] = post.get(k, 0) + 1
    out = []
    for c in s.exec(select(Company).order_by(Company.name)).all():
        d = c.model_dump()
        d["vacantes"] = vac.get(c.id, 0)
        d["postulaciones"] = post.get((c.name or "").strip().lower(), 0)
        out.append(d)
    return out


@app.post("/api/empresas/{cid}/verificar")
def empresa_verificar(cid: int, data: dict = Body(default={}), s: Session = Depends(get_session)):
    c = s.get(Company, cid)
    if not c:
        raise HTTPException(404)
    c.rues_status = data.get("rues_status", "activa")
    c.notes = data.get("notes", "Verificada a mano por el usuario")
    c.verified_at = datetime.now()
    s.add(c)
    for j in s.exec(select(Job).where(Job.company_id == cid, Job.filter_status == "por_verificar")).all():
        j.filter_status = "apta"
        s.add(j)
    s.commit()
    s.refresh(c)
    return c


@app.get("/api/conexiones")
def conexiones_estado():
    from app import connections
    return {"conexiones": connections.for_panel(), "revisando": "conexiones" in tasks.running(),
            "conectando": connections.conectando()}


@app.post("/api/conexiones/{key}/conectar")
def conexion_conectar(request: Request, key: str, data: dict = Body(default={})):
    """Gmail y DeepSeek: con los datos del formulario. El resto: abre una ventana para iniciar sesión."""
    from app import connections
    if key in ("gmail", "deepseek"):
        _confirmado(request)                     # guarda una clave en el baúl: pide la contraseña de la cuenta
    if key == "gmail":
        ok, msg = connections.conectar_gmail(data.get("correo", ""), data.get("clave", ""))
    elif key == "deepseek":
        ok, msg = connections.conectar_deepseek(data.get("clave", ""))
    elif key == "magneto":
        ok = connections.conectar_magneto()
        msg = ("Se abrió Google Chrome: entra a Magneto con tu cuenta de Google" if ok
               else "No pude abrir Google Chrome (o ya hay una ventana esperando)")
    elif key == "redes":
        ok = connections.conectar_redes()
        msg = ("Se abrió Google Chrome con Instagram y Facebook: inicia sesión" if ok
               else "No pude abrir Google Chrome (o ya hay una ventana esperando)")
    elif key in connections.VENTANA:
        ok = connections.conectar_ventana(key)
        msg = "Se abrió una ventana: inicia sesión ahí" if ok else "Ya hay una ventana abierta para esa cuenta"
    else:
        raise HTTPException(400, "Esa conexión no se puede hacer desde aquí")
    if not ok and key in ("gmail", "deepseek"):
        raise HTTPException(400, msg)
    return {"ok": ok, "msg": msg}


@app.post("/api/conexiones/revisar")
def conexiones_revisar():
    return {"iniciada": tasks.run_async("conexiones")}


@app.get("/api/tareas")
def tareas(s: Session = Depends(get_session)):
    return {"disponibles": {k: v[0] for k, v in tasks.TASKS.items()}, "en_curso": tasks.running(),
            "historial": tasks.last_runs(s, n=1000)}


@app.post("/api/tareas/{name}")
def tarea_correr(name: str):
    if name not in tasks.TASKS:
        raise HTTPException(404)
    return {"iniciada": tasks.run_async(name)}


# ---------- Métricas ----------
@app.get("/api/metricas")
def metricas(s: Session = Depends(get_session)):
    apps = s.exec(select(Application)).all()
    per_week: Counter = Counter()
    for a in apps:
        if a.applied_at:
            y, w, _ = a.applied_at.isocalendar()
            per_week[f"{y}-S{w:02d}"] += 1
    responded = [a for a in apps if str(getattr(a.status, "value", a.status)) not in ("enviada", "sin_respuesta", "en_cola", "encontrada")]
    jobs = s.exec(select(Job)).all()
    return {
        "por_semana": dict(sorted(per_week.items())),
        "total": len(apps),
        "con_respuesta": len(responded),
        "tasa_respuesta": round(100 * len(responded) / len(apps), 1) if apps else 0,
        "por_portal": dict(Counter(a.portal for a in apps)),
        "vacantes_por_fuente": dict(Counter(j.source for j in jobs)),
        "vacantes_por_filtro": dict(Counter(j.filter_status for j in jobs)),
    }



# ---------- Notificaciones al celular ----------
@app.get("/api/notificaciones")
def notificaciones_ver(s: Session = Depends(get_session)):
    from app import notificaciones
    return notificaciones.panel(s)


@app.post("/api/notificaciones/aparatos")
def notificaciones_activar(request: Request, body: dict = Body(...), s: Session = Depends(get_session)):
    from app import notificaciones
    try:
        d = notificaciones.agregar(s, body.get("suscripcion") or {}, str(body.get("nombre") or ""), auth.huella(request.cookies.get(auth.COOKIE)))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return {"id": d.id}


@app.delete("/api/notificaciones/aparatos/{did}")
def notificaciones_quitar(did: int, s: Session = Depends(get_session)):
    from app import notificaciones
    if not notificaciones.quitar(s, notificaciones.Dispositivo.id == did):
        raise HTTPException(404)
    return {"ok": True}


@app.put("/api/notificaciones/ajustes")
def notificaciones_ajustes(body: dict = Body(...)):
    from app import notificaciones
    try:
        return notificaciones.guardar_ajustes(body)
    except (TypeError, ValueError) as e:
        raise HTTPException(400, str(e)) from None


@app.post("/api/notificaciones/probar")
def notificaciones_probar(s: Session = Depends(get_session)):
    from app import notificaciones
    n = notificaciones.avisar(s, notificaciones.Aviso("prueba-de-aviso", "", "Las notificaciones funcionan", "Así te va a llegar lo importante"))
    if not n:
        raise HTTPException(502, "No pude mandarla. Revisa el internet o activa los avisos otra vez")
    return {"enviadas": n}


# ---------- Pruebas que mandan las empresas ----------
@app.get("/api/pruebas")
def pruebas_lista(s: Session = Depends(get_session)):
    from app import pruebas
    return pruebas.lista(s)


@app.post("/api/pruebas/{pid}/presentada")
def pruebas_presentada(pid: int, s: Session = Depends(get_session)):
    from app import pruebas
    if not pruebas.marcar_presentada(s, pid):
        raise HTTPException(404)
    return {"ok": True}


@app.get("/api/pruebas/{pid}/clave")
def pruebas_clave(pid: int):
    """Solo para el botón «Copiar clave» del panel local (127.0.0.1)."""
    from app import vault
    c = vault.get_secret(f"prueba:{pid}")
    if not c:
        raise HTTPException(404)
    return {"clave": c}


# ---------- Piloto automático (ajustes desde el panel) ----------
@app.get("/api/piloto")
def piloto_estado(s: Session = Depends(get_session)):
    from app import autopilot
    cfg = autopilot.config()
    hoy = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    enviadas = s.exec(select(Application).where(Application.applied_at >= hoy)).all()
    aprobadas = s.exec(select(Job).where(col(Job.queue_state).in_(["aprobada", "enviando"]))).all()
    ult = s.exec(select(tasks.TaskRun).where(col(tasks.TaskRun.name).in_(["buscar", "piloto"]))
                 .order_by(tasks.TaskRun.started_at.desc()).limit(1)).first()
    return {
        "config": cfg, "portales_disponibles": autopilot.PORTALES,
        "hoy": {"enviadas": [{"empresa": a.company_name, "cargo": a.title, "portal": a.portal,
                              "hora": a.applied_at.isoformat()} for a in enviadas],
                "aprobadas": [{"id": j.id, "empresa": j.company_name, "cargo": j.title, "portal": j.ats_type or j.source}
                              for j in aprobadas]},
        "proximas": tasks.next_runs(), "en_curso": tasks.running(),
        "ultima": ult.model_dump() if ult else None,
        "jornada": __import__("app.jornada", fromlist=["estado"]).estado(),
        "enviadas_hoy": len(enviadas),
        "listo": dict(zip(("ok", "motivo"), autopilot.listo(requiere_activo=False))),
    }


@app.put("/api/piloto")
def piloto_guardar(cambios: dict = Body(...)):
    from app import autopilot
    try:
        cfg = autopilot.save_config(cambios)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    tasks.apply_schedule()
    return {"config": cfg, "proximas": tasks.next_runs()}


@app.post("/api/piloto/ejecutar")
def piloto_ejecutar(que: dict = Body(default={})):
    """completo: busca, aprueba y envía. aprobar: solo aprueba con lo ya encontrado. enviar: solo envía las aprobadas."""
    from app import autopilot
    if que.get("modo", "completo") == "completo":
        return {"iniciada": tasks.run_async("jornada")}
    cadena = {"aprobar": ["piloto", "postular"], "enviar": ["postular"]}
    return {"iniciada": tasks.run_chain(cadena.get(que.get("modo"), cadena["aprobar"]))}


# ---------- Asesor (DeepSeek explica correos y sugiere qué hacer) ----------
@app.post("/api/correos/{eid}/asesor")
def correo_asesor(eid: int, data: dict = Body(default={}), s: Session = Depends(get_session)):
    from app import asesor
    try:
        return asesor.consultar(s, eid, data.get("historial") or [], (data.get("pregunta") or "").strip() or None)
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"El asesor no respondió: {e.__class__.__name__}")


@app.post("/api/correos/{eid}/redactar")
def correo_redactar(eid: int, data: dict = Body(default={}), s: Session = Depends(get_session)):
    """DeepSeek escribe (o reescribe con las instrucciones del usuario) una respuesta. No envía nada."""
    from app import redactor
    try:
        return redactor.redactar(s, eid, (data.get("borrador") or "").strip() or None,
                                 (data.get("instruccion") or "").strip() or None)
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"DeepSeek no respondió: {e.__class__.__name__}")


@app.post("/api/correos/{eid}/responder")
def correo_responder(eid: int, data: dict = Body(...), s: Session = Depends(get_session)):
    """Envía la respuesta que el usuario revisó, desde su cuenta y en el mismo hilo (solo cuando él le da Enviar)."""
    from app import redactor
    try:
        mid = redactor.enviar(s, eid, data.get("cuerpo") or "", bool(data.get("adjuntar_cv")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"No se pudo enviar: {e.__class__.__name__}: {e}")
    return {"ok": True, "message_id": mid}


@app.post("/api/correos/{eid}/marcar")
def correo_marcar(eid: int, data: dict = Body(...), s: Session = Depends(get_session)):
    e = s.get(Email, eid)
    if not e:
        raise HTTPException(404)
    acc = data.get("accion")
    if acc == "fijar":
        e.pinned = True
    elif acc == "desfijar":
        e.pinned = False
    elif acc == "no_relevante":
        e.pinned, e.needs_attention, e.done, e.category, e.action_taken = False, False, True, "otro", "no_relevante"
    elif acc == "hecho":
        e.done, e.pinned = True, False
    else:
        raise HTTPException(400, "acción desconocida")
    s.add(e)
    s.commit()
    return {"ok": True}


# ---------- Primeros pasos (cuenta nueva: asistente para dejar el perfil listo) ----------
def _pasos() -> list[dict]:
    from app import autopilot
    p = profile.reload_profile()
    per, ed = p.get("personal") or {}, p.get("educacion") or {}
    cv = usuario.archivo((p.get("documentos") or {}).get("cv"))
    return [
        {"k": "datos", "titulo": "Tus datos", "hecho": bool(per.get("nombre_completo") and per.get("telefono") and per.get("ciudad"))},
        {"k": "estudios", "titulo": "Tus estudios", "hecho": bool(ed.get("carrera") and ed.get("universidad") and ed.get("semestre"))},
        {"k": "cv", "titulo": "Tu hoja de vida", "hecho": bool(cv and cv.exists())},
        {"k": "correo", "titulo": "Conectar tu correo", "hecho": tasks.puede_correr("correo")[0]},
        {"k": "piloto", "titulo": "Encender el piloto", "hecho": bool(autopilot.config().get("activo"))},
    ]


@app.get("/api/primeros-pasos")
def primeros_pasos():
    from app import autopilot
    pasos = _pasos()
    p = profile.load_profile()
    per, ed, bu = p.get("personal") or {}, p.get("educacion") or {}, p.get("busqueda") or {}
    exp = (p.get("experiencia") or [{}])[0] if p.get("experiencia") else {}
    return {"pasos": pasos, "listo": autopilot.listo(requiere_activo=False)[0],
            "datos": {"nombres": per.get("nombres"), "apellidos": per.get("apellidos"), "telefono": per.get("telefono"),
                      "ciudad": per.get("ciudad"), "departamento": per.get("departamento"), "linkedin": per.get("linkedin"),
                      "universidad": ed.get("universidad"), "carrera": ed.get("carrera"), "semestre": ed.get("semestre"),
                      "grado_estimado": ed.get("grado_estimado"), "correo_institucional": per.get("correo_institucional"),
                      "ingles": (p.get("habilidades") or {}).get("ingles"),
                      "areas": [x.get("area") for x in bu.get("prioridades") or [] if x.get("area")],
                      "aspiracion": bu.get("aspiracion_salarial_cop"),
                      "exp_empresa": exp.get("empresa"), "exp_cargo": exp.get("cargo"), "exp_inicio": exp.get("inicio")}}


def _txt(d: dict, k: str, largo: int = 120) -> str | None:
    v = d.get(k)
    v = " ".join(str(v).split())[:largo] if v not in (None, "") else None
    return v or None


@app.put("/api/primeros-pasos")
def primeros_pasos_guardar(d: dict = Body(...)):
    """Guarda lo que el asistente pidió en un paso (datos, estudios o busqueda) y arma los campos que se derivan."""
    paso, c = d.get("paso"), {}
    if paso == "datos":
        nombres, apellidos = _txt(d, "nombres", 60), _txt(d, "apellidos", 60)
        tel = _txt(d, "telefono", 20)
        if not (nombres and apellidos and tel and _txt(d, "ciudad")):
            raise HTTPException(400, "Llena nombres, apellidos, teléfono y ciudad")
        if not re.fullmatch(r"\+?[\d\s-]{7,20}", tel):
            raise HTTPException(400, "El teléfono no se ve bien")
        ap = apellidos.split()
        c.update({"personal.nombres": nombres, "personal.apellidos": apellidos, "personal.nombre_completo": f"{nombres} {apellidos}",
                  "personal.primer_apellido": ap[0], "personal.segundo_apellido": " ".join(ap[1:]) or None,
                  "personal.telefono": tel, "personal.ciudad": _txt(d, "ciudad", 60),
                  "personal.departamento": _txt(d, "departamento", 60), "personal.linkedin": _txt(d, "linkedin", 200),
                  "personal.pais": "Colombia"})
        cuenta = auth.usuario_por_id(usuario.actual_id())
        p = profile.load_profile().get("personal") or {}
        for k in ("correo_personal", "correo_postulaciones"):
            if not p.get(k) and cuenta:
                c[f"personal.{k}"] = cuenta.correo
    elif paso == "estudios":
        if not (_txt(d, "universidad") and _txt(d, "carrera") and str(d.get("semestre") or "").isdigit()):
            raise HTTPException(400, "Llena universidad, carrera y semestre")
        grado = _txt(d, "grado_estimado", 7)
        if grado and not re.fullmatch(r"\d{4}-\d{2}", grado):
            raise HTTPException(400, "La fecha de grado va como año-mes, por ejemplo 2027-06")
        correo_u = _txt(d, "correo_institucional", 120)
        if correo_u and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", correo_u):
            raise HTTPException(400, "El correo de la universidad no se ve bien")
        c.update({"educacion.universidad": _txt(d, "universidad"), "educacion.carrera": _txt(d, "carrera"),
                  "educacion.semestre": int(d["semestre"]), "educacion.estado": "En curso",
                  "educacion.grado_estimado": grado, "educacion.titulo_obtenido": False,
                  "personal.correo_institucional": correo_u,
                  "habilidades.ingles": _txt(d, "ingles", 20)})
    elif paso == "busqueda":
        areas = [a.strip() for a in (d.get("areas") or []) if isinstance(a, str) and a.strip()][:6]
        c["busqueda.prioridades"] = [{"area": a, "palabras": [a], "peso": 1.0} for a in areas]
        if areas:
            c["busqueda.palabras_portales"] = [f"practicante {a.lower()}" for a in areas]
            c["busqueda.palabras_linkedin"] = [f"practicante {a.lower()}" for a in areas]
        asp = str(d.get("aspiracion") or "").replace(".", "").replace(",", "").strip()
        if asp:
            if not asp.isdigit():
                raise HTTPException(400, "La aspiración salarial va en pesos, solo números")
            c["busqueda.aspiracion_salarial_cop"] = c["busqueda.salario_preferido_cop"] = int(asp)
        if _txt(d, "exp_empresa"):
            c.update({"experiencia.0.empresa": _txt(d, "exp_empresa"), "experiencia.0.cargo": _txt(d, "exp_cargo"),
                      "experiencia.0.inicio": _txt(d, "exp_inicio", 7), "experiencia.0.fin": None,
                      "experiencia.0.profesional": True})
    else:
        raise HTTPException(400, "Paso desconocido")
    profile.save_changes(c)
    return primeros_pasos()


# ---------- Perfil (lo que la app sabe del usuario, editable desde el panel) ----------
DOCS = {"cv": ("Hoja de vida", "Se adjunta en todas las postulaciones", "Hoja_de_vida"),
        "certificado_notas": ("Certificado de notas", "Algunas empresas lo piden obligatorio",
                              "Certificado_de_notas")}


@app.get("/api/perfil")
def perfil_ver():
    p = profile.reload_profile()
    docs = []
    for k, (nombre, para, _) in DOCS.items():
        f = usuario.archivo((p.get("documentos") or {}).get(k))
        ok = bool(f and f.exists())
        docs.append({"k": k, "nombre": nombre, "para": para, "ok": ok, "archivo": f.name if ok else None,
                     "fecha": datetime.fromtimestamp(f.stat().st_mtime).isoformat() if ok else None})
    secciones = {k: p.get(k) for k in ("personal", "educacion", "experiencia", "proyecto_grado", "habilidades",
                                         "busqueda", "banco_respuestas", "presentacion", "horario") if p.get(k) is not None}
    return {"secciones": secciones, "documentos": docs, "pendientes": profile.pending()}


@app.put("/api/perfil")
def perfil_guardar(cambios: dict = Body(...)):
    if not cambios or any(not isinstance(k, str) or k.split(".")[0] in ("documentos", "pendientes") for k in cambios):
        raise HTTPException(400, "Cambios no válidos")
    profile.save_changes(cambios)
    return {"ok": True, "pendientes": profile.pending()}


@app.post("/api/perfil/documento/{tipo}")
def perfil_subir(tipo: str, data: dict = Body(...)):
    """El panel manda el PDF en base64 (sin dependencias extra para subir archivos)."""
    import base64
    if tipo not in DOCS:
        raise HTTPException(404)
    try:
        raw = base64.b64decode(data.get("contenido", ""), validate=True)
    except ValueError:
        raise HTTPException(400, "Archivo dañado")
    if not raw.startswith(b"%PDF"):
        raise HTTPException(400, "El archivo debe ser un PDF")
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(400, "El PDF pesa más de 10 MB")
    destino = usuario.ruta("cv", f"{DOCS[tipo][2]}.pdf")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(raw)
    rel = usuario.relativa(destino)
    profile.save_changes({f"documentos.{tipo}": rel})
    # quedan 'manual' las vacantes que solo esperaban este documento: vuelven a la fila
    if tipo == "certificado_notas":
        with Session(engine()) as s:
            for j in s.exec(select(Job).where(Job.queue_state == "manual")).all():
                if "certificado de notas" in (j.queue_note or "").lower():
                    j.queue_state, j.queue_note = "aprobada", "Reintento: ya está el certificado de notas"
                    s.add(j)
            s.commit()
    return {"ok": True, "archivo": destino.name, "pendientes": profile.pending()}


@app.get("/api/perfil/documento/{tipo}")
def perfil_doc(tipo: str):
    f = usuario.archivo((profile.load_profile().get("documentos") or {}).get(tipo))
    if tipo not in DOCS or not f or not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="application/pdf", filename=f.name, content_disposition_type="inline")


# ---------- Hojas de vida por enfoque ----------
def _slot(sid: str) -> dict:
    from app import cv_builder
    x = next((x for x in cv_builder.slots() if x["id"] == sid), None)
    if not x:
        raise HTTPException(404, "Esa hoja de vida no existe")
    return x


@app.get("/api/cvs")
def cvs_listar():
    from app import cv_builder
    auto = {k: v["nombre"] for k, v in cv_builder.variantes().items()}
    return {"cvs": cv_builder.slots(), "auto": auto}


@app.post("/api/cvs")
def cvs_crear(data: dict = Body(...)):
    import re as _re
    from app import cv_builder
    nombre = (data.get("nombre") or "").strip()
    if not nombre:
        raise HTTPException(400, "Ponle un nombre")
    todos = cv_builder.slots()
    sid = _re.sub(r"[^a-z0-9]+", "_", cv_builder._norm(nombre)).strip("_") or "cv"
    while any(x["id"] == sid for x in todos):
        sid += "_2"
    todos.append({"id": sid, "nombre": nombre, "auto": None, "archivo": None,
                  "enfoque": (data.get("enfoque") or "").strip(),
                  "palabras": [p.strip() for p in data.get("palabras") or [] if p.strip()]})
    cv_builder.save_slots(todos)
    return _slot(sid)


@app.put("/api/cvs/{sid}")
def cvs_editar(sid: str, data: dict = Body(...)):
    from app import cv_builder
    todos = cv_builder.slots()
    x = next((x for x in todos if x["id"] == sid), None)
    if not x:
        raise HTTPException(404)
    for k in ("nombre", "enfoque"):
        if k in data:
            x[k] = str(data[k]).strip() or x[k]
    if "palabras" in data:
        x["palabras"] = [p.strip() for p in data["palabras"] if p.strip()]
    cv_builder.save_slots(todos)
    return _slot(sid)


@app.delete("/api/cvs/{sid}")
def cvs_borrar(sid: str):
    from app import cv_builder
    if sid == "general":
        raise HTTPException(400, "La hoja de vida general no se puede quitar")
    cv_builder.save_slots([x for x in cv_builder.slots() if x["id"] != sid])
    return {"ok": True}


@app.post("/api/cvs/{sid}/archivo")
def cvs_subir(sid: str, data: dict = Body(...)):
    import base64
    from app import cv_builder
    x = _slot(sid)
    try:
        raw = base64.b64decode(data.get("contenido", ""), validate=True)
    except ValueError:
        raise HTTPException(400, "Archivo dañado")
    if not raw.startswith(b"%PDF"):
        raise HTTPException(400, "El archivo debe ser un PDF")
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(400, "El PDF pesa más de 10 MB")
    destino = usuario.ruta("cv", "Hoja_de_vida.pdf" if sid == "general" else f"CV_{sid}.pdf")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(raw)
    todos = cv_builder.slots()
    y = next(t for t in todos if t["id"] == sid)
    y["archivo"] = usuario.relativa(destino)
    y["auto"] = None if sid != "general" else y.get("auto")   # subida a mano: ya no se regenera sola
    cv_builder.save_slots(todos)
    if sid == "general":
        profile.save_changes({"documentos.cv": y["archivo"]})
    return _slot(sid)


@app.post("/api/cvs/{sid}/regenerar")
def cvs_regenerar(sid: str):
    from app import cv_builder
    x = _slot(sid)
    if not x.get("auto") or not cv_builder.disponible():
        raise HTTPException(400, "Esta hoja de vida la subiste tú; reemplázala con un PDF nuevo")
    cv_builder.generar(x["auto"])
    return _slot(sid)


@app.get("/api/cvs/{sid}/archivo")
def cvs_ver(sid: str):
    x = _slot(sid)
    f = usuario.archivo(x.get("archivo"))
    if not f or not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="application/pdf", filename=f.name, content_disposition_type="inline")
