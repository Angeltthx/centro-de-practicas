import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("CP_DATA") or ROOT / "data")   # CP_DATA: otra carpeta (pruebas, servidor)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    deepseek_base_url: str = "https://api.deepseek.com"

    # Solo para migrar los datos de antes de las cuentas: ahora cada usuario tiene sus correos en
    # data/usuarios/<id>/ajustes.json (ver app/usuario.py: gmail_address, outlook_address, portal_email).
    gmail_address: str = ""
    outlook_address: str = ""
    portal_email: str = ""

    url_publica: str = "http://127.0.0.1:8765"   # dirección con la que se abre el panel (para los enlaces de los correos)
    cookie_secure: bool = False                 # True detrás de HTTPS (VPS): la cookie de sesión solo viaja cifrada

    timezone: str = "America/Bogota"


@lru_cache
def get_settings() -> Settings:
    return Settings()
