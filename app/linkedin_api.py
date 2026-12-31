"""Publicar en LinkedIn por su vía oficial (OAuth y API «Share on LinkedIn»), sin robots en la página.

Cada usuario conecta su propia aplicación de LinkedIn (Client ID y Client Secret) y da permiso una vez; el permiso dura
60 días y se renueva con un clic. Los secretos van al baúl, nunca a un archivo.
"""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
import urllib.parse
from datetime import datetime, timedelta

import httpx

from app import usuario, vault

log = logging.getLogger(__name__)

AUTORIZAR = "https://www.linkedin.com/oauth/v2/authorization"
CANJEAR = "https://www.linkedin.com/oauth/v2/accessToken"
QUIEN = "https://api.linkedin.com/v2/userinfo"
PUBLICAR = "https://api.linkedin.com/v2/ugcPosts"
SUBIR = "https://api.linkedin.com/v2/assets?action=registerUpload"
PERMISOS = "openid profile w_member_social"
RUTA = "/api/linkedin/autorizado"

_estados: dict[str, tuple[int, str, float]] = {}       # state -> (usuario, dirección de regreso, vence)
_guard = threading.Lock()


class NoSalio(RuntimeError):
    """LinkedIn no la recibió: es seguro volver a intentar. `reconectar`: el permiso ya no sirve."""
    def __init__(self, msg: str, reconectar: bool = False, luego: bool = False):
        super().__init__(msg)
        self.reconectar, self.luego = reconectar, luego


class NoSeSabe(RuntimeError):
    """Se cortó a la mitad: pudo haber salido. No se reintenta sola, para no publicar dos veces."""


def _app() -> dict:
    try:
        return json.loads(vault.get_secret("linkedin_app") or "{}")
    except ValueError:
        return {}


def _permiso() -> dict:
    try:
        return json.loads(vault.get_secret("linkedin_permiso") or "{}")
    except ValueError:
        return {}


def estado() -> dict:
    p = _permiso()
    vence = datetime.fromisoformat(p["vence"]) if p.get("vence") else None
    ok = bool(p.get("token") and (vault.get_secret("linkedin_token") or "")) and vence > datetime.now()
    return {"ok": ok, "app": bool(_app()), "nombre": p.get("nombre"), "vence": p.get("vence"),
            "dias": max(0, (vence - datetime.now()).days) if vence else None}


def empezar(regreso: str, client_id: str = "", client_secret: str = "") -> str:
    """Guarda la aplicación (si la mandan) y devuelve la dirección donde el usuario da el permiso."""
    client_id, client_secret = client_id.strip(), client_secret.strip()
    if client_id or client_secret:
        if not (client_id.isalnum() and 8 <= len(client_id) <= 40 and 8 <= len(client_secret) <= 200):
            raise ValueError("Revisa el Client ID y el Client Secret: cópialos completos desde la pestaña Auth")
        vault.set_secret("linkedin_app", json.dumps({"id": client_id, "secreto": client_secret}))
    a = _app()
    if not a:
        raise ValueError("Falta el Client ID y el Client Secret de tu aplicación de LinkedIn")
    st = secrets.token_urlsafe(32)
    with _guard:
        for k in [k for k, v in _estados.items() if v[2] < time.time()]:
            del _estados[k]
        _estados[st] = (usuario.actual_id(), regreso, time.time() + 1800)
    return AUTORIZAR + "?" + urllib.parse.urlencode({"response_type": "code", "client_id": a["id"], "redirect_uri": regreso,
                                                     "state": st, "scope": PERMISOS})


def dueno_de(state: str) -> tuple[int, str] | None:
    """De quién es este permiso. Cada `state` sirve una sola vez."""
    with _guard:
        v = _estados.pop(state or "", None)
    return (v[0], v[1]) if v and v[2] > time.time() else None


def terminar(code: str, regreso: str) -> str:
    """Cambia el código por el permiso y averigua a nombre de quién se publica."""
    a = _app()
    try:
        r = httpx.post(CANJEAR, data={"grant_type": "authorization_code", "code": code, "client_id": a.get("id"),
                                      "client_secret": a.get("secreto"), "redirect_uri": regreso}, timeout=30)
        if r.status_code != 200:
            log.warning("LinkedIn, permiso: %s", r.status_code)
            raise ValueError("LinkedIn no aceptó la conexión: revisa el Client Secret y la dirección de regreso")
        d = r.json()
        if "w_member_social" not in str(d.get("scope", "")):
            raise ValueError("A tu aplicación le falta el producto Share on LinkedIn")
        q = httpx.get(QUIEN, headers={"Authorization": f"Bearer {d['access_token']}"}, timeout=30)
        q.raise_for_status()
        yo = q.json()
        sub, token = yo["sub"], d["access_token"]
    except (httpx.HTTPError, KeyError) as e:
        log.warning("LinkedIn, conexión: %s", e.__class__.__name__)
        raise ValueError("LinkedIn no respondió bien, intenta de nuevo")
    vence = datetime.now() + timedelta(seconds=int(d.get("expires_in") or 5184000))
    vault.set_secret("linkedin_token", token)              # aparte: el baúl de Windows limita el tamaño de cada secreto
    vault.set_secret("linkedin_permiso", json.dumps({"token": True, "autor": f"urn:li:person:{sub}", "nombre": yo.get("name"),
                                                     "vence": vence.isoformat(timespec="seconds")}))
    return yo.get("name") or ""


def _subir_imagen(b: bytes) -> str:
    """Sube la foto a LinkedIn sin publicar nada todavía. Si algo falla aquí, es seguro que no salió ninguna publicación."""
    cab = {"Authorization": f"Bearer {vault.get_secret('linkedin_token')}"}
    try:
        r = httpx.post(SUBIR, timeout=40, headers={**cab, "X-Restli-Protocol-Version": "2.0.0"}, json={"registerUploadRequest": {
            "recipes": ["urn:li:digitalmediaRecipe:feedshare-image"], "owner": _permiso()["autor"],
            "serviceRelationships": [{"relationshipType": "OWNER", "identifier": "urn:li:userGeneratedContent"}]}})
        if r.status_code in (200, 201):
            v = r.json()["value"]
            url = v["uploadMechanism"]["com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest"]["uploadUrl"]
            u = urllib.parse.urlsplit(url)
            if u.scheme != "https" or not (u.hostname or "").endswith(".linkedin.com"):      # el permiso solo se le manda a LinkedIn
                raise NoSalio("LinkedIn no recibió la imagen")
            r = httpx.put(url, content=b, headers=cab, timeout=90)
            if r.status_code in (200, 201):
                return v["asset"]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        log.warning("LinkedIn, imagen: %s", e.__class__.__name__)
        raise NoSalio("LinkedIn no recibió la imagen", luego=True)
    log.warning("LinkedIn, imagen: %s %s", r.status_code, r.text[:300])
    if r.status_code == 401:
        raise NoSalio("El permiso para publicar venció: renuévalo", reconectar=True)
    raise NoSalio("LinkedIn no recibió la imagen", luego=r.status_code == 429 or r.status_code >= 500)


def publicar(texto: str, articulo: dict | None = None) -> str:
    """Publica en su perfil, visible para todos. Devuelve el identificador que da LinkedIn.
    articulo (url, titulo, resumen, imagen): con imagen sale como foto grande y el enlace, si lleva, va al final del texto, porque LinkedIn
    achica la vista previa de los enlaces. Sin imagen sale como tarjeta."""
    if not estado()["ok"]:
        raise NoSalio("Falta el permiso de LinkedIn para publicar", reconectar=True)
    contenido = {"shareCommentary": {"text": texto}, "shareMediaCategory": "NONE"}
    if articulo and articulo.get("imagen"):
        contenido = {"shareCommentary": {"text": f"{texto}\n\n{articulo['url']}" if articulo["url"] else texto}, "shareMediaCategory": "IMAGE", "media": [{
            "status": "READY", "media": _subir_imagen(articulo["imagen"]), "title": {"text": articulo["titulo"][:200]}}]}
    elif articulo:
        contenido |= {"shareMediaCategory": "ARTICLE", "media": [{
            "status": "READY", "originalUrl": articulo["url"], "title": {"text": articulo["titulo"][:200]},
            **({"description": {"text": articulo["resumen"][:200]}} if articulo.get("resumen") else {})}]}
    cuerpo = {"author": _permiso()["autor"], "lifecycleState": "PUBLISHED",
              "specificContent": {"com.linkedin.ugc.ShareContent": contenido},
              "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"}}
    try:
        r = httpx.post(PUBLICAR, json=cuerpo, timeout=40, headers={
            "Authorization": f"Bearer {vault.get_secret('linkedin_token')}", "X-Restli-Protocol-Version": "2.0.0"})
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise NoSalio("No hay conexión con LinkedIn", luego=True)
    except httpx.HTTPError:
        raise NoSeSabe("Se cortó la conexión mientras publicaba")
    if r.status_code in (200, 201):
        urn = r.headers.get("x-restli-id") or ""
        if not urn:
            try:
                urn = r.json().get("id") or ""
            except ValueError:
                pass
        return urn or "sin-id"
    log.warning("LinkedIn, publicar: %s %s", r.status_code, r.text[:300])
    if r.status_code == 401:
        raise NoSalio("El permiso para publicar venció: renuévalo", reconectar=True)
    if r.status_code == 429:
        raise NoSalio("LinkedIn pidió esperar un rato", luego=True)
    if r.status_code >= 500:
        raise NoSeSabe("LinkedIn falló mientras publicaba")
    if "duplicate" in r.text.lower():
        raise NoSalio("LinkedIn dice que ya publicaste ese mismo texto")
    raise NoSalio(f"LinkedIn no la aceptó (código {r.status_code})")


def desconectar() -> None:
    for k in ("linkedin_token", "linkedin_permiso"):
        vault.set_secret(k, "")
