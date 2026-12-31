# Plan: usuarios y sesiones en el Centro de prácticas

Versión del 18 dic 2026. Se avanza por fases; cada fase deja el programa funcionando.

## 1. Punto de partida

Todo el programa supone un solo dueño (el usuario):

| Pieza | Hoy | Problema con varios usuarios |
|---|---|---|
| Base de datos | `data/practicas.db`, ninguna tabla tiene dueño | los datos de todos se mezclan |
| Perfil | `data/profile.yaml` + `perfil_editado.json` | uno solo |
| Ajustes y estado | `piloto.json`, `jornada.json`, `conexiones.json`, `redes.json`, `cvs.json`, `publicaciones_vistas.json`, `data/cv/` | uno solo |
| Secretos | baúl `centro-practicas` con nombres fijos (`gmail_app_password`, `deepseek_api_key`, claves de portales) | se pisan entre usuarios |
| Sesiones de portales | `data/sessions/<portal>`, Chrome real en puertos fijos 9333/9334/9335 | una sola cuenta por portal |
| Config | `config.py` trae los correos del usuario escritos a mano | |
| Tareas | un reloj (APScheduler) con tareas globales | corren solo para un perfil |
| Navegador | `browser._lock` global: uno a la vez | con varios usuarios se vuelve cola |
| Panel | sin login; `/api/*` abierto a quien llegue al puerto | en un VPS, cualquiera vería todo |

A favor: el panel usa un solo envoltorio `fetch` (`web/app.js:6`) y ya escapa el contenido que muestra (`esc`, `web/app.js:3`).

## 2. Decisiones tomadas

- **Datos separados por carpeta** (ver sección 3).
- **Entrar con correo + contraseña.** "Entrar con Google" puede venir después.
- **Registro con código de invitación** mientras corra en el VPS. El admin (el usuario) genera los códigos.
- Pendiente: **clave de DeepSeek** compartida (la paga el usuario, con límite por usuario) o propia de cada usuario.

## 3. Datos: una carpeta por usuario

Carpetas normales del disco del servidor. Los usuarios nunca las ven; solo usan el panel.

```
data/
├── central.db                 ← cuentas, sesiones, invitaciones
├── targets.yaml               ← compartido: portales, agencias a descartar
├── respaldo-<fecha>/          ← copia hecha antes de migrar
└── usuarios/
    ├── 1/                     ← el usuario
    │   ├── practicas.db       ← correos, vacantes, postulaciones, pruebas
    │   ├── profile.yaml, perfil_editado.json
    │   ├── piloto.json, jornada.json, conexiones.json, redes.json, cvs.json ...
    │   ├── cv/
    │   ├── logs/
    │   └── sessions/          ← LinkedIn, Magneto, perfiles de Chrome
    └── 2/ ...
```

La cookie identifica al usuario; desde ahí todo se lee y escribe en `usuarios/<id>/`. Como cada uno tiene su propia base, no hay forma de que un filtro olvidado muestre datos de otro. Respaldar es copiar la carpeta; borrar a un usuario es borrar la suya.

Límite: sirve para decenas de usuarios en un servidor. Para miles o varios servidores se pasa a PostgreSQL más adelante, sin rehacer las sesiones.

## 4. Sesiones y seguridad

### Cómo funciona
- **Registro**: nombre, correo, contraseña (mínimo 10 caracteres) y código de invitación.
- **Contraseñas** con hash Argon2 (librería `pwdlib`); nunca se guardan tal cual.
- **Entrar**: se crea una sesión con un token aleatorio de 256 bits (`secrets.token_urlsafe(32)`). En la base se guarda solo el **hash SHA-256 del token**: si se roban la base, no sacan tokens que sirvan.
- **Cookie** `cp_sesion`: `HttpOnly`, `SameSite=Lax`, `Secure` con HTTPS, `Path=/`, solo para nuestro dominio.
- **Middleware**: todo `/api/*` exige sesión válida, salvo `/api/health` y `/api/auth/*`. Pone el usuario en un `ContextVar` que usan la carpeta, el perfil y el baúl.

### Riesgo: alguien consigue el token de otro
Un token de sesión es una llave: quien lo tenga entra sin contraseña (igual que en Gmail o LinkedIn). Por eso:

**Que no se pueda robar**
- HTTPS obligatorio en el VPS (Caddy delante de uvicorn) + cookie `Secure`: el token viaja cifrado.
- `HttpOnly`: el JavaScript de la página no puede leer la cookie, aunque alguien colara un script.
- Seguir escapando todo lo que viene de afuera (correos, vacantes, publicaciones) y agregar cabecera **Content-Security-Policy** que solo permita scripts propios.
- La cookie solo se envía a nuestro dominio: redirigir a otra página no le entrega el token.
- `SameSite=Lax` + revisar la cabecera `Origin` en POST/PUT/DELETE: otra página no puede hacer acciones en nombre del usuario (CSRF).
- Token aleatorio de 256 bits: imposible de adivinar.
- El token nunca va en la URL ni en los logs.
- Token nuevo en cada ingreso (no se reutiliza uno previo).

**Que, si lo roban, dure poco**
- Vence a los **30 días**, o a los **7 días sin uso**. Se renueva sola mientras se usa.
- **Mis sesiones** en el perfil: navegador, IP aproximada, último uso; cerrar una o todas.
- **Cambiar la contraseña cierra todas las sesiones** menos la actual.
- **Volver a pedir la contraseña** (válido 10 min) para lo delicado: cambiar contraseña o correo, ver o cambiar secretos del baúl, conectar/desconectar cuentas, borrar la cuenta.
- **Aviso de ingreso raro**: si una sesión aparece con otro navegador o desde otro país, aviso en el panel (y por correo en fase 5). No se ata a la IP exacta: en el celular cambia todo el tiempo.

**Contra fuerza bruta**
- Máximo 10 intentos fallidos por correo y por IP cada 15 min; después, espera.
- Mismo mensaje para "correo no existe" y "clave mala" (no revela quién tiene cuenta).

**Lo que ningún sistema evita**: un equipo desbloqueado en manos de otro o un virus que lea las cookies. Para eso: bloqueo del equipo, "cerrar todas las sesiones" y, más adelante, verificación en dos pasos.

### Tablas de `central.db`

```
Usuario:    id, nombre, correo (único), clave_hash, rol (admin|usuario), activo,
            creado, ultimo_ingreso, clave_cambiada
Sesion:     id, usuario_id, token_hash (único), creada, vence, ultimo_uso,
            agente (navegador), ip, reautenticada_hasta
Invitacion: id, codigo_hash, creada_por, creada, usada_por, usada_en, vence
Intento:    id, correo, ip, en, ok        (para el límite de intentos)
```

## 5. Fases

### Fase 1: entrar y sesiones — HECHA (18 dic 2026)
Archivos: `app/auth.py`, `app/main.py` (middleware `proteger` y `/api/auth/*`), `app/cli.py` (`usuario lista|clave`), `web/index.html`, `web/app.js`, `web/styles.css`, `tests/test_auth.py` (10 pruebas). Dependencia nueva: `pwdlib[argon2]`. La cookie `Secure` se activa con `COOKIE_SECURE=true` en `.env` (VPS).

- `app/auth.py`: `central.db`, hash de claves y tokens, crear/validar/renovar/cerrar sesión, límite de intentos.
- Endpoints: `POST /api/auth/registro`, `POST /api/auth/entrar`, `POST /api/auth/salir`, `GET /api/auth/yo`.
- Middleware que protege `/api/*` y revisa `Origin`.
- Panel: pantalla Entrar / Crear cuenta; el `fetch` manda ahí si recibe 401; iniciales del usuario en el círculo; "Cerrar sesión" activo.
- El primer registro (sin código) queda como `admin` y dueño de los datos actuales; después el registro queda **cerrado** hasta terminar la fase 2 (todos verían los datos del usuario).
- Comando de emergencia: `python -m app.cli usuario clave <correo>` para restablecer una clave desde la consola.
- Pruebas: registro, entrada, clave mala, límite de intentos, sesión vencida, salir, ruta protegida sin cookie, token alterado, POST con `Origin` ajeno.

### Fase 2: datos por usuario — HECHA (18 dic 2026)
Cómo quedó: `app/usuario.py` (usuario actual en un `ContextVar`, `carpeta()`, `ruta()`, `archivo()` que acepta rutas viejas
`data/...`, `hilo()` para que los hilos sigan con el mismo usuario, `por_usuario()` para estados en memoria, ajustes con los
correos, migración). El middleware fija el usuario en cada petición; el reloj y la consola trabajan para el dueño de los datos
previos (`tasks.uid_reloj`, `cli --usuario <id>`). Estados en memoria por usuario: ventanas de «Abrir y llenar», jornada en
vivo, tareas corriendo, conexiones en curso, sugerencias, duplicados, cliente de DeepSeek. Chrome real con puerto por usuario
(usuario 1 conserva 9333-9335). Plantilla de perfil en blanco: `app/perfil_plantilla.yaml`. `CP_DATA` cambia la carpeta
de datos. Invitaciones: menú de la cuenta → «Invitar a alguien», o `python -m app.cli usuario invitar`. Pruebas en
`tests/test_usuarios.py` (12) y `tests/conftest.py` aísla cada prueba en una carpeta temporal.

- `app/usuario.py`: `ContextVar` del usuario y `carpeta_usuario()`.
- Cambiar cada `DATA / ...` de datos personales por `carpeta_usuario() / ...`.
- `db.engine()` → un motor por usuario (caché por id).
- `profile.load_profile()` con caché por usuario.
- Baúl con prefijo del usuario (`u1:gmail_app_password`); migrar los secretos actuales.
- Correos de `config.py` pasan a los ajustes del usuario.
- Migración única con respaldo: copiar `data/` a `data/respaldo-<fecha>/` y mover lo del usuario a `data/usuarios/1/`.
- Invitaciones: el admin genera códigos desde el panel; se abre el registro con código.
- Pruebas: dos usuarios no ven nada el uno del otro (correos, vacantes, perfil, secretos, archivos).

### Fase 3: tareas y navegadores por usuario — HECHA (18 dic 2026)
Cómo quedó (`app/tasks.py`): las tareas generales (correo cada 15 min, postular cada 30, estados 9:30 y 17:30,
recordatorios cada hora, conexiones cada 3 h) recorren a los usuarios activos uno tras otro (`_para_todos`); si a uno le
falla, siguen los demás. Cada usuario tiene su jornada `jornada:<id>` a la hora de su piloto (`programar_usuario`; se crea al
registrarse y se mueve al cambiar la hora). `puede_correr`: correo solo con Gmail u Outlook conectado; jornada solo con el
piloto encendido y el perfil listo (`autopilot.listo`: nombre, teléfono y hoja de vida); postular y estados, perfil listo.
Además `run_task` se niega a correr jornada/postular/piloto con el perfil a medias, venga de donde venga. Cuentas nuevas
arrancan con el piloto apagado. `forms.VACANTE` y `answers._Q_ACTUAL` ahora son por hilo (`usuario.PorHilo`). Avisos de
Windows solo para el dueño del PC. Pruebas en `tests/test_reloj.py` (8); `conftest.py` usa un baúl en memoria.
Pendiente medido en uso real: si la cola de `browser._lock` (un navegador a la vez en todo el servidor) se vuelve lenta con
varios usuarios.

- El reloj recorre los usuarios activos y corre cada tarea (`correo`, `jornada`, `postular`, `estados`, `recordatorios`, `conexiones`) con su usuario fijado. La hora de la jornada sale del `piloto.json` de cada uno.
- Sesiones de portales en `usuarios/<id>/sessions/`; Chrome real con perfil y puerto por usuario.
- `browser._lock` sigue global por ahora (un navegador a la vez, menos sospechoso); se mide si la cola molesta.
- Estado global que todavía supone una sola persona llenando formularios a la vez: `forms.VACANTE`, `answers._Q_ACTUAL`,
  `adapters.AVISO/AUTO` (por hilo, bien) — pasar a por hilo/usuario antes de que dos usuarios postulen al mismo tiempo.
- `cv_builder` genera hojas de vida con el contenido del usuario escrito en el código: en otros usuarios solo sirven los PDF
  que suban (fase 4 lo generaliza).
- Tareas que necesitan Gmail/DeepSeek se saltan sin error si el usuario no los conectó.

### Fase 4: usuarios nuevos desde cero — HECHA (20 dic 2026)
Cómo quedó:
- **Primeros pasos**: `/api/primeros-pasos` (GET/PUT) y un asistente de 4 pasos en el panel (datos, estudios, qué buscas,
  hoja de vida). Se abre solo la primera vez que entra una cuenta sin datos; en Inicio queda la lista de 5 pasos (los
  otros dos: conectar correo y encender el piloto) hasta que todo esté hecho. Arma lo derivado (nombre completo,
  apellidos por separado, correo de la cuenta como correo de postulaciones, palabras de búsqueda desde las áreas).
- **Nada escrito para el usuario en el código que corre para todos.** Sección nueva `presentacion` del perfil (frase de valor,
  guía de la carta, cartas fuertes, motivos por área, textos de elempleo/Computrabajo): los textos del usuario pasaron ahí
  (su carta sin IA y su resumen de portales salen idénticos, verificado). Cartas, respuestas abiertas, asesor y redactor
  usan el nombre y los datos de cada uno (`profile.nombre_completo/nombre_pila/presentacion/con_nombre`).
  Respuestas fijas que suponían al usuario (B2, Bogotá, 8.º semestre, 6 meses, tiempo completo) salen del perfil.
- **Filtro y búsqueda por carrera y ciudad** (`filter.es_sistemas/ciudad`, `run.palabras`): las reglas de "es de sistemas"
  solo aplican si la carrera es de sistemas o afín; la ciudad del perfil reemplaza a Bogotá; otras carreras buscan
  "practicante <área o carrera>". El correo de la universidad sale del dominio del correo institucional.
- `autopilot.listo` exige además la carrera. Hojas de vida automáticas (`cv_builder`) solo para el dueño: los demás
  suben su PDF (generarlas desde el perfil de cualquiera: pendiente).
- **Seguridad y sesiones** (menú de la cuenta): lista de sesiones con dispositivo, IP y último uso; cerrar una o todas
  las otras; cambiar contraseña (cierra las demás). Esas tres acciones y guardar la clave de Gmail o DeepSeek piden la
  contraseña otra vez (vale 10 min por navegador, en memoria; mismo límite de intentos que entrar).
- **Baúl**: el nombre de cada secreto lleva una llave al azar de la carpeta del usuario (`u<id>.<llave>:<nombre>`), así
  una cuenta nueva que reciba un id repetido (si central.db se rehace) no hereda claves de otra.
- Pruebas: `tests/test_fase4.py` (8) y la del baúl con id repetido. 74 en total.

Plan original de la fase:
- Perfil en blanco desde una plantilla y asistente en el panel: datos personales, estudios, experiencia, preferencias, subir CV.
- Revisar que Conexiones no suponga al usuario.
- Quitar lo escrito para el usuario y leerlo del perfil.
- Pantalla **Mis sesiones** y reautenticación para acciones delicadas.

### Fase 5: lista para el VPS y otras personas — HECHA (20 dic 2026)
Cómo quedó:
- **DeepSeek compartido** (decisión del usuario): la clave del dueño (o del primer admin en un servidor nuevo) sirve para
  todos; cada cuenta tiene un límite diario de consultas (60 por defecto, `app/cuotas.py`, `data/admin.json`). Al
  llegar al tope sigue sin IA (plantillas). Quien pone su propia clave y el dueño no tienen límite.
- **Correos del sistema** (`app/avisos.py`) desde el Gmail del dueño: recuperar contraseña (enlace de un solo uso,
  30 min, máx. 3 por correo y 9 por IP por hora, misma respuesta exista o no la cuenta; al usarlo se cierran las
  demás sesiones) y aviso de ingreso desde una IP nueva. `URL_PUBLICA` en `.env` arma los enlaces.
- **Administrar cuentas** (admin): lista con último ingreso, sesiones abiertas y uso de IA; desactivar/activar (cierra
  sus sesiones y saca su jornada del reloj, no borra datos), cerrar sesiones, límite de IA por cuenta y por defecto.
  Todo eso pide la contraseña otra vez.
- **Respaldo diario** 3:10 a. m. (`app/respaldo.py`, `python -m app.cli respaldo`): central.db, admin.json y cada
  carpeta de usuario sin perfiles de navegador ni capturas; copia de SQLite consistente; guarda 7 días.
- **Cabeceras**: CSP (en HTML), X-Frame-Options DENY, nosniff, Referrer-Policy, Permissions-Policy, COOP, HSTS bajo
  HTTPS, `Cache-Control: no-store` en /api.
- **VPS**: `deploy/vps/servidor.sh <dominio>` (Caddy con HTTPS automático, servicio `centro-panel` con
  `--proxy-headers` solo desde 127.0.0.1, `.env` con COOKIE_SECURE y URL_PUBLICA, firewall 22/80/443),
  `Caddyfile`, `centro-panel.service`, README.
- Pruebas: `tests/test_fase5.py` (7). 81 en total.
Sin probar todavía: el envío real de los correos (SMTP de Gmail) y los scripts del VPS (no hay VPS); pasar los datos
del PC al servidor (paquete.py sigue siendo el de la prueba de humo, de una sola cuenta).

Plan original de la fase:
- HTTPS con Caddy, cookie `Secure`, cabeceras de seguridad (CSP, HSTS, X-Frame-Options).
- Recuperar contraseña por correo (enlace de un solo uso, 30 min).
- Aviso por correo de ingreso desde otro navegador o país.
- Panel de admin: usuarios, desactivar, cerrar sus sesiones, invitaciones.
- Límite de uso de DeepSeek por usuario (o clave propia).
- Respaldo diario automático de `data/`.
- Después: verificación en dos pasos y "Entrar con Google".
