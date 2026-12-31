"""Cuentas y sesiones de entrada al panel.

Base aparte (data/central.db): solo usuarios, sesiones e intentos de entrada. Los datos de cada usuario
(correos, vacantes, perfil) siguen en su propia base; ver PLAN_SESIONES.md.

Seguridad:
- Contraseñas con hash Argon2 (pwdlib). Nunca se guardan tal cual.
- Token de sesión aleatorio de 256 bits; en la base se guarda solo su SHA-256, así que robar la base
  no entrega tokens que sirvan.
- La sesión vence a los 30 días (se renueva con el uso) o a los 7 días sin uso. En el mismo PC donde corre el
  programa (127.0.0.1) no vence: dura hasta «Cerrar sesión» (decisión del usuario, 30 dic 2026).
- Máximo 10 intentos fallidos por correo y por IP cada 15 minutos.
- El mismo error para "correo no existe" y "clave mala", con el mismo tiempo de respuesta.
"""
import hashlib
import re
import secrets
import threading
from datetime import datetime, timedelta
from typing import Optional

from pwdlib import PasswordHash
from sqlalchemy.orm import registry
from sqlmodel import Field, Session, SQLModel, create_engine, func, or_, select

from app.config import DATA

COOKIE = "cp_sesion"
DURACION = timedelta(days=30)
INACTIVIDAD = timedelta(days=7)
DURACION_PC = timedelta(days=36500)           # en este PC: hasta que se cierre a mano
COOKIE_PC = timedelta(days=400)               # lo máximo que acepta Chrome; se renueva cada vez que se abre el panel
RENOVAR_CADA = timedelta(minutes=5)       # no escribir en la base en cada petición
VENTANA_INTENTOS = timedelta(minutes=15)
MAX_INTENTOS = 10
CLAVE_MIN = 10

_hasher = PasswordHash.recommended()
_HASH_FALSO = _hasher.hash("clave-que-nadie-usa-para-igualar-tiempos")
CORREO_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def now() -> datetime:
    return datetime.now()


class CentralModel(SQLModel, registry=registry()):
    """Tablas de central.db, separadas de las de practicas.db."""


class Usuario(CentralModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    nombre: str
    correo: str = Field(unique=True, index=True)
    clave_hash: str
    rol: str = "usuario"                          # admin | usuario
    activo: bool = True
    creado: datetime = Field(default_factory=now)
    ultimo_ingreso: Optional[datetime] = None
    clave_cambiada: Optional[datetime] = None


class Sesion(CentralModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    usuario_id: int = Field(foreign_key="usuario.id", index=True)
    token_hash: str = Field(unique=True, index=True)
    creada: datetime = Field(default_factory=now)
    vence: datetime
    ultimo_uso: datetime = Field(default_factory=now)
    agente: str = ""
    ip: str = ""


class Intento(CentralModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    correo: str = Field(index=True)
    ip: str = Field(index=True)
    en: datetime = Field(default_factory=now, index=True)
    ok: bool = False


class Invitacion(CentralModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    codigo_hash: str = Field(unique=True, index=True)
    pista: str = ""                               # últimos 4 caracteres, para reconocerla en la lista
    nota: str = ""                                # para quién es (lo escribe el admin)
    creada_por: int = Field(foreign_key="usuario.id")
    creada: datetime = Field(default_factory=now)
    vence: datetime
    usada_por: Optional[int] = Field(default=None, foreign_key="usuario.id")
    usada_en: Optional[datetime] = None


class Recuperacion(CentralModel, table=True):
    """Enlace de un solo uso para poner una contraseña nueva (llega por correo)."""
    id: Optional[int] = Field(default=None, primary_key=True)
    usuario_id: Optional[int] = Field(default=None, foreign_key="usuario.id", index=True)
    correo: str = Field(index=True)              # lo que escribieron (exista o no la cuenta): para el límite
    ip: str = Field(default="", index=True)
    token_hash: str = Field(default="", index=True)
    creada: datetime = Field(default_factory=now)
    vence: datetime
    usada: Optional[datetime] = None


class AuthError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.msg, self.status = msg, status


_engine = None
_engine_lock = threading.Lock()


def engine():
    global _engine
    with _engine_lock:
        if _engine is None:
            DATA.mkdir(exist_ok=True)
            _engine = create_engine(f"sqlite:///{(DATA / 'central.db').as_posix()}",
                                    connect_args={"check_same_thread": False, "timeout": 30})
            CentralModel.metadata.create_all(_engine)
    return _engine


def usar_engine(eng) -> None:
    """Para pruebas: usar otra base (p. ej. en memoria)."""
    global _engine
    CentralModel.metadata.create_all(eng)
    _engine = eng


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def huella(token: Optional[str]) -> str:
    return _hash_token(token) if token else ""


def normalizar_correo(correo: str) -> str:
    return (correo or "").strip().lower()


def hay_usuarios() -> bool:
    with Session(engine()) as s:
        return s.exec(select(func.count()).select_from(Usuario)).one() > 0


def registro_abierto() -> bool:
    """Sin código solo se puede crear la primera cuenta (la del admin). Las demás necesitan invitación."""
    return not hay_usuarios()


INVITACION_DURA = timedelta(days=7)
_ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"     # sin 0/O ni 1/I para que no se confundan al dictarlo


def _norm_codigo(codigo: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (codigo or "").upper())


def crear_invitacion(admin_id: int, nota: str = "") -> str:
    """Devuelve el código (solo se muestra esta vez; en la base queda su hash)."""
    crudo = "".join(secrets.choice(_ALFABETO) for _ in range(12))
    with Session(engine()) as s:
        s.add(Invitacion(codigo_hash=_hash_token(crudo), pista=crudo[-4:], nota=(nota or "").strip()[:80],
                         creada_por=admin_id, vence=now() + INVITACION_DURA))
        s.commit()
    return "-".join(crudo[i:i + 4] for i in range(0, 12, 4))


def invitaciones() -> list[dict]:
    with Session(engine()) as s:
        out = []
        for i in s.exec(select(Invitacion).order_by(Invitacion.id.desc())).all():
            quien = s.get(Usuario, i.usada_por) if i.usada_por else None
            estado = "usada" if i.usada_por else ("vencida" if i.vence <= now() else "vigente")
            out.append({"id": i.id, "pista": i.pista, "nota": i.nota, "creada": i.creada, "vence": i.vence,
                        "estado": estado, "usada_por": quien.nombre if quien else None, "usada_en": i.usada_en})
        return out


def borrar_invitacion(inv_id: int) -> None:
    with Session(engine()) as s:
        i = s.get(Invitacion, inv_id)
        if i and not i.usada_por:
            s.delete(i)
            s.commit()


def _validar_clave(clave: str) -> None:
    if len(clave or "") < CLAVE_MIN:
        raise AuthError(f"La contraseña debe tener al menos {CLAVE_MIN} caracteres.")


def registrar(nombre: str, correo: str, clave: str, codigo: str = "") -> Usuario:
    nombre, correo = (nombre or "").strip(), normalizar_correo(correo)
    if not nombre:
        raise AuthError("Escribe tu nombre.")
    if not CORREO_RE.match(correo):
        raise AuthError("Ese correo no parece válido.")
    _validar_clave(clave)
    with Session(engine()) as s:
        primero = s.exec(select(func.count()).select_from(Usuario)).one() == 0
        inv = None
        if not primero:
            c = _norm_codigo(codigo)
            inv = s.exec(select(Invitacion).where(Invitacion.codigo_hash == _hash_token(c))).first() if c else None
            if not inv or inv.usada_por or inv.vence <= now():
                raise AuthError("Necesitas un código de invitación vigente para crear una cuenta.", 403)
        if s.exec(select(Usuario).where(Usuario.correo == correo)).first():
            raise AuthError("Ya hay una cuenta con ese correo: entra con tu contraseña.", 409)
        u = Usuario(nombre=nombre, correo=correo, clave_hash=_hasher.hash(clave), rol="admin" if primero else "usuario",
                    ultimo_ingreso=now())          # crear la cuenta ya la deja adentro
        s.add(u)
        s.flush()
        if inv:
            inv.usada_por, inv.usada_en = u.id, now()
            s.add(inv)
        s.commit()
        s.refresh(u)
        s.expunge(u)
        return u


def _bloqueado(s: Session, correo: str, ip: str) -> bool:
    desde = now() - VENTANA_INTENTOS
    fallos = lambda cond: s.exec(select(func.count()).select_from(Intento)  # noqa: E731
                                 .where(Intento.en >= desde, Intento.ok == False, cond)).one()  # noqa: E712
    return fallos(Intento.correo == correo) >= MAX_INTENTOS or fallos(Intento.ip == ip) >= MAX_INTENTOS


def autenticar(correo: str, clave: str, ip: str = "") -> Usuario:
    correo = normalizar_correo(correo)
    with Session(engine()) as s:
        if _bloqueado(s, correo, ip):
            raise AuthError("Demasiados intentos. Espera 15 minutos e intenta de nuevo.", 429)
        u = s.exec(select(Usuario).where(Usuario.correo == correo)).first()
        if u:
            ok = _hasher.verify(clave or "", u.clave_hash) and u.activo
        else:
            _hasher.verify(clave or "", _HASH_FALSO)   # mismo tiempo de respuesta: no revela si el correo existe
            ok = False
        s.add(Intento(correo=correo, ip=ip, ok=ok))
        if not ok:
            s.commit()
            raise AuthError("Correo o contraseña incorrectos.", 401)
        u.ultimo_ingreso = now()
        s.add(u)
        s.commit()
        s.refresh(u)
        return u


def _fija(ses: "Sesion") -> bool:
    """Sesión de este PC: no vence por tiempo ni por falta de uso."""
    return ses.vence - ses.ultimo_uso > DURACION * 2


def crear_sesion(usuario_id: int, agente: str = "", ip: str = "", en_pc: bool = False) -> str:
    """Devuelve el token (solo existe aquí y en la cookie)."""
    token = secrets.token_urlsafe(32)
    with Session(engine()) as s:
        s.add(Sesion(usuario_id=usuario_id, token_hash=_hash_token(token), vence=now() + (DURACION_PC if en_pc else DURACION),
                     agente=(agente or "")[:300], ip=ip or ""))
        s.commit()
    return token


def validar(token: Optional[str], en_pc: bool = False) -> Optional[Usuario]:
    """Usuario dueño del token, o None si no existe, venció, lleva 7 días sin uso o la cuenta está inactiva.
    en_pc: la petición viene de este mismo PC, y su sesión pasa a ser fija."""
    if not token or len(token) > 200:
        return None
    with Session(engine()) as s:
        ses = s.exec(select(Sesion).where(Sesion.token_hash == _hash_token(token))).first()
        if not ses:
            return None
        t = now()
        fija = _fija(ses)
        if ses.vence <= t or (not fija and t - ses.ultimo_uso > INACTIVIDAD):
            s.delete(ses)
            s.commit()
            return None
        u = s.get(Usuario, ses.usuario_id)
        if not u or not u.activo:
            return None
        if t - ses.ultimo_uso > RENOVAR_CADA or (en_pc and not fija):
            ses.ultimo_uso, ses.vence = t, t + (DURACION_PC if fija or en_pc else DURACION)
            s.add(ses)
            s.commit()
            s.refresh(u)
        s.expunge(u)
        return u


def cerrar_sesion(token: Optional[str]) -> None:
    if not token:
        return
    with Session(engine()) as s:
        ses = s.exec(select(Sesion).where(Sesion.token_hash == _hash_token(token))).first()
        if ses:
            s.delete(ses)
            s.commit()


def cerrar_todas(usuario_id: int, salvo_token: Optional[str] = None) -> int:
    salvo = _hash_token(salvo_token) if salvo_token else None
    with Session(engine()) as s:
        n = 0
        for ses in s.exec(select(Sesion).where(Sesion.usuario_id == usuario_id)).all():
            if ses.token_hash != salvo:
                s.delete(ses)
                n += 1
        s.commit()
        return n


def cambiar_clave(correo: str, clave: str) -> Usuario:
    """Para el comando de consola: pone una clave nueva y cierra todas las sesiones de esa cuenta."""
    _validar_clave(clave)
    with Session(engine()) as s:
        u = s.exec(select(Usuario).where(Usuario.correo == normalizar_correo(correo))).first()
        if not u:
            raise AuthError("No hay una cuenta con ese correo.", 404)
        u.clave_hash, u.clave_cambiada = _hasher.hash(clave), now()
        s.add(u)
        s.commit()
        s.refresh(u)
        s.expunge(u)
    cerrar_todas(u.id)
    return u


def usuario_por_id(uid: int) -> Optional[Usuario]:
    with Session(engine()) as s:
        u = s.get(Usuario, uid)
        if u:
            s.expunge(u)
        return u


def usuarios() -> list[Usuario]:
    with Session(engine()) as s:
        return list(s.exec(select(Usuario).order_by(Usuario.id)).all())


def publico(u: Usuario) -> dict:
    partes = [p for p in u.nombre.split() if p]
    iniciales = "".join(p[0] for p in (partes[:1] + partes[-1:] if len(partes) > 1 else partes)).upper() or "?"
    return {"id": u.id, "nombre": u.nombre, "correo": u.correo, "rol": u.rol, "iniciales": iniciales}


# ---------- Mis sesiones y confirmación con contraseña (acciones delicadas) ----------
REAUTH_DURA = timedelta(minutes=10)
_confirmadas: dict[str, datetime] = {}       # hash del token -> hasta cuándo vale la confirmación (en memoria)


def confirmar(usuario_id: int, token: Optional[str], clave: str, ip: str = "") -> None:
    """Vuelve a pedir la contraseña antes de algo delicado. Cuenta como intento (mismo límite que entrar)."""
    with Session(engine()) as s:
        u = s.get(Usuario, usuario_id)
        if not u or not token:
            raise AuthError("Inicia sesión de nuevo.", 401)
        if _bloqueado(s, u.correo, ip):
            raise AuthError("Demasiados intentos. Espera 15 minutos e intenta de nuevo.", 429)
        ok = _hasher.verify(clave or "", u.clave_hash)
        s.add(Intento(correo=u.correo, ip=ip, ok=ok))
        s.commit()
    if not ok:
        raise AuthError("Contraseña incorrecta.", 401)
    _confirmadas[_hash_token(token)] = now() + REAUTH_DURA


def confirmada(token: Optional[str]) -> bool:
    if not token:
        return False
    hasta = _confirmadas.get(_hash_token(token))
    return bool(hasta and hasta > now())


def _dispositivo(agente: str) -> str:
    a = agente or ""
    nav = next((n for k, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"),
                               ("Safari/", "Safari")) if k in a), "Navegador")
    so = next((n for k, n in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"),
                              ("Mac OS", "Mac"), ("Linux", "Linux")) if k in a), "")
    return f"{nav} en {so}" if so else nav


def huellas(usuario_id: int) -> set[str]:
    """Las sesiones abiertas, para saber cuáles se cerraron y callar sus aparatos (app/notificaciones.py)."""
    with Session(engine()) as s:
        return set(s.exec(select(Sesion.token_hash).where(Sesion.usuario_id == usuario_id)).all())


def sesiones(usuario_id: int, token_actual: Optional[str]) -> list[dict]:
    actual = _hash_token(token_actual) if token_actual else None
    with Session(engine()) as s:
        filas = s.exec(select(Sesion).where(Sesion.usuario_id == usuario_id).order_by(Sesion.ultimo_uso.desc())).all()
        return [{"id": x.id, "dispositivo": _dispositivo(x.agente), "ip": x.ip, "creada": x.creada.isoformat(),
                 "ultimo_uso": x.ultimo_uso.isoformat(), "actual": x.token_hash == actual} for x in filas]


def cerrar_sesion_id(usuario_id: int, sesion_id: int) -> bool:
    with Session(engine()) as s:
        ses = s.get(Sesion, sesion_id)
        if not ses or ses.usuario_id != usuario_id:     # nunca cerrar sesiones de otra cuenta
            return False
        s.delete(ses)
        s.commit()
        return True


def cambiar_mi_clave(usuario_id: int, nueva: str, token_actual: Optional[str]) -> int:
    """Clave nueva desde el panel: cierra todas las demás sesiones (devuelve cuántas)."""
    _validar_clave(nueva)
    with Session(engine()) as s:
        u = s.get(Usuario, usuario_id)
        if not u:
            raise AuthError("Esa cuenta no existe.", 404)
        u.clave_hash, u.clave_cambiada = _hasher.hash(nueva), now()
        s.add(u)
        s.commit()
    return cerrar_todas(usuario_id, salvo_token=token_actual)



# ---------- Recuperar contraseña y aviso de ingreso nuevo ----------
RECUPERACION_DURA = timedelta(minutes=30)
MAX_RECUPERACIONES = 3                        # por correo y por hora (por IP: el triple)


def pedir_recuperacion(correo: str, ip: str = "") -> tuple[Usuario, str] | None:
    """Crea el enlace si la cuenta existe y no se pasó del límite. Siempre deja rastro, exista o no la cuenta,
    para que el límite también frene a quien prueba correos al azar. None = no se envía nada."""
    correo = normalizar_correo(correo)
    desde = now() - timedelta(hours=1)
    with Session(engine()) as s:
        n_correo = s.exec(select(func.count()).select_from(Recuperacion)
                          .where(Recuperacion.correo == correo, Recuperacion.creada >= desde)).one()
        n_ip = s.exec(select(func.count()).select_from(Recuperacion)
                      .where(Recuperacion.ip == ip, Recuperacion.creada >= desde)).one()
        u = s.exec(select(Usuario).where(Usuario.correo == correo)).first()
        token = secrets.token_urlsafe(32)
        s.add(Recuperacion(usuario_id=u.id if u else None, correo=correo, ip=ip or "",
                           token_hash=_hash_token(token) if u else "", vence=now() + RECUPERACION_DURA))
        s.commit()
        if not u or not u.activo or n_correo >= MAX_RECUPERACIONES or n_ip >= MAX_RECUPERACIONES * 3:
            return None
        s.refresh(u)
        s.expunge(u)
        return u, token


def restablecer(token: str, clave: str) -> Usuario:
    if not token or len(token) > 200:
        raise AuthError("El enlace no sirve. Pide otro.", 400)
    _validar_clave(clave)
    with Session(engine()) as s:
        r = s.exec(select(Recuperacion).where(Recuperacion.token_hash == _hash_token(token))).first()
        if not r or r.usada or r.vence <= now() or not r.usuario_id:
            raise AuthError("El enlace venció o ya se usó. Pide otro.", 400)
        u = s.get(Usuario, r.usuario_id)
        if not u or not u.activo:
            raise AuthError("El enlace no sirve. Pide otro.", 400)
        u.clave_hash, u.clave_cambiada = _hasher.hash(clave), now()
        for otro in s.exec(select(Recuperacion).where(Recuperacion.usuario_id == u.id,
                                                      Recuperacion.usada == None)).all():  # noqa: E711
            otro.usada = now()                     # este y cualquier otro enlace pendiente dejan de servir
            s.add(otro)
        s.add(u)
        s.commit()
        s.refresh(u)
        s.expunge(u)
    cerrar_todas(u.id)
    return u


def ip_nueva(correo: str, ip: str) -> bool:
    """¿Es la primera vez que esta cuenta entra desde esta IP (y no la primera vez que entra)? Se llama justo
    después de autenticar, que ya anotó este ingreso."""
    correo = normalizar_correo(correo)
    with Session(engine()) as s:
        ok = lambda cond: s.exec(select(func.count()).select_from(Intento)  # noqa: E731
                                 .where(Intento.correo == correo, Intento.ok == True, cond)).one()  # noqa: E712
        return ok(Intento.id != None) > 1 and ok(Intento.ip == ip) <= 1  # noqa: E711


# ---------- Administración ----------
def sesiones_activas(usuario_id: int) -> int:
    t = now()
    with Session(engine()) as s:
        return s.exec(select(func.count()).select_from(Sesion).where(
            Sesion.usuario_id == usuario_id, Sesion.vence > t,
            or_(Sesion.ultimo_uso > t - INACTIVIDAD, Sesion.vence > t + DURACION * 2))).one()


def poner_activo(usuario_id: int, activo: bool) -> Usuario:
    """Desactivar no borra nada: la cuenta no puede entrar, sus sesiones se cierran y el reloj deja de trabajar por ella."""
    with Session(engine()) as s:
        u = s.get(Usuario, usuario_id)
        if not u:
            raise AuthError("Esa cuenta no existe.", 404)
        u.activo = activo
        s.add(u)
        s.commit()
        s.refresh(u)
        s.expunge(u)
    if not activo:
        cerrar_todas(usuario_id)
    return u
