"""Tablas de la base de datos. Una sola base SQLite para todo el sistema."""
from datetime import datetime
from enum import Enum
from typing import Optional

from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now()


class AppStatus(str, Enum):
    encontrada = "encontrada"
    en_cola = "en_cola"
    enviada = "enviada"
    vista = "vista"
    prueba = "prueba"
    entrevista = "entrevista"
    oferta = "oferta"
    rechazada = "rechazada"
    sin_respuesta = "sin_respuesta"
    retirada = "retirada"


class Email(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    account: str = Field(index=True)                 # gmail | outlook
    message_id: str = Field(unique=True, index=True)
    thread_id: Optional[str] = None
    sender: str = ""
    sender_name: str = ""
    to_address: str = ""
    subject: str = ""
    body_text: str = ""
    links_json: str = "[]"                           # enlaces encontrados en el correo
    ics: Optional[str] = None                        # invitación de calendario adjunta
    is_noreply: bool = False
    received_at: datetime = Field(index=True)
    # Clasificación
    category: Optional[str] = Field(default=None, index=True)
    confidence: Optional[float] = None
    summary: Optional[str] = None
    company: Optional[str] = None
    deadline: Optional[datetime] = Field(default=None, index=True)
    needs_attention: bool = Field(default=False, index=True)
    attention_reason: Optional[str] = None
    action_taken: Optional[str] = None               # respondido, ignorado, agendado...
    reply_sent: Optional[str] = None
    application_id: Optional[int] = Field(default=None, foreign_key="application.id")
    processed_at: Optional[datetime] = None
    done: bool = False                               # el usuario lo marcó como atendido
    pinned: bool = Field(default=False, index=True)  # el usuario lo fijó arriba para que no se le olvide


class Company(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)
    legal_name: Optional[str] = None
    nit: Optional[str] = None
    rues_status: Optional[str] = None                # activa | no_encontrada | por_verificar
    employees_co: Optional[int] = None
    pays_legal: Optional[bool] = None
    ats_type: Optional[str] = None                   # workday, successfactors, greenhouse...
    careers_url: Optional[str] = None
    verified_at: Optional[datetime] = None
    notes: Optional[str] = None


class Job(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    source: str = Field(index=True)                  # linkedin, computrabajo, magneto, workday...
    url: str = Field(unique=True, index=True)
    title: str
    company_name: str = Field(index=True)
    company_id: Optional[int] = Field(default=None, foreign_key="company.id")
    location: Optional[str] = None
    modality: Optional[str] = None
    salary: Optional[str] = None
    description: Optional[str] = None
    posted_at: Optional[datetime] = None
    closes_at: Optional[datetime] = None
    score: Optional[float] = Field(default=None, index=True)
    filter_status: Optional[str] = Field(default=None, index=True)  # apta, descartada, por_verificar, confidencial
    filter_reason: Optional[str] = None
    found_at: datetime = Field(default_factory=now)
    # Cola: nuevo | aprobada | enviando | enviada | manual | descartada_angel | error
    queue_state: str = Field(default="nuevo", index=True)
    queue_note: Optional[str] = None
    prepared_json: Optional[str] = None              # respuestas preparadas para el formulario
    cover_letter: Optional[str] = None
    ats_type: Optional[str] = None


class Application(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: Optional[int] = Field(default=None, foreign_key="job.id")
    company_name: str = Field(index=True)
    title: str
    portal: str                                      # linkedin, workday, pandape, greenhouse...
    portal_url: Optional[str] = None
    status: AppStatus = Field(default=AppStatus.enviada, index=True)
    applied_at: Optional[datetime] = None
    last_update_at: datetime = Field(default_factory=now)
    last_checked_at: Optional[datetime] = None
    notes: Optional[str] = None


class ApplicationEvent(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    application_id: int = Field(foreign_key="application.id", index=True)
    at: datetime = Field(default_factory=now)
    status: AppStatus
    source: str                                      # email | portal | manual | seed
    detail: Optional[str] = None
    email_id: Optional[int] = Field(default=None, foreign_key="email.id")


class CalendarEvent(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    title: str
    company: Optional[str] = None
    start: datetime = Field(index=True)
    end: Optional[datetime] = None
    link: Optional[str] = None
    location: Optional[str] = None
    email_id: Optional[int] = Field(default=None, foreign_key="email.id")
    application_id: Optional[int] = Field(default=None, foreign_key="application.id")
    confirmed: bool = False
    tipo: Optional[str] = None                       # ver app/agenda.py; None = lo agregó el usuario


class PortalAccount(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    portal_key: str = Field(unique=True, index=True) # p. ej. workday:bancolombia, magneto, computrabajo
    ats_type: str
    login_url: Optional[str] = None
    username: Optional[str] = None
    # desconocido | creada | existia | reset_hecho | requiere_angel | ok
    status: str = "desconocido"
    vault_key: Optional[str] = None                  # nombre del secreto en el baúl
    last_login_at: Optional[datetime] = None
    last_error: Optional[str] = None


class TaskRun(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    started_at: datetime = Field(default_factory=now)
    finished_at: Optional[datetime] = None
    ok: Optional[bool] = None
    message: Optional[str] = None


class Answer(SQLModel, table=True):
    """Preguntas de formularios ya respondidas. Se pregunta una vez y queda guardada."""
    id: Optional[int] = Field(default=None, primary_key=True)
    question_norm: str = Field(unique=True, index=True)
    question_raw: str
    answer: Optional[str] = None                     # null = pendiente de que el usuario responda
    source: str = "angel"                            # perfil | angel
    created_at: datetime = Field(default_factory=now)
    answered_at: Optional[datetime] = None
