# Centro de prácticas

Programa local que junta los dos correos, clasifica y responde solo, agenda entrevistas, busca prácticas
todos los días, las filtra con tus reglas, prepara las postulaciones y sigue su estado en los portales.

## Arrancar

```
iniciar.bat
```
Abre el dashboard en http://127.0.0.1:8765. Mientras esté abierto, el programa trabaja solo:

| Tarea | Cuándo |
|---|---|
| Leer y clasificar correos, responder lo automático | cada 15 minutos |
| Buscar vacantes (LinkedIn, Computrabajo, elempleo, Greenhouse) y verificar en RUES | 7:05 a. m. y 1:05 p. m. |
| Enviar las postulaciones que aprobaste | cada 20 minutos |
| Revisar estados en LinkedIn y portales | 9:30 a. m. y 5:30 p. m. |

Cualquiera se puede correr ya desde el dashboard (pestaña Sistema) o con `python -m app.cli tarea <nombre>`.

## Configuración (una sola vez)

Todo desde la carpeta del proyecto con `.venv\Scripts\python -m app.cli ...`

1. **DeepSeek**: copia `.env.example` como `.env` y pon `DEEPSEEK_API_KEY`. Prueba: `app.cli llm`.
   Sin clave el sistema funciona con reglas, pero no responde correos solo (por seguridad exige la IA).
2. **Gmail**: contraseña de aplicación en myaccount.google.com/apppasswords, luego
   `app.cli secreto guardar gmail_app_password`.
3. **Outlook de la U**: `app.cli login outlook` abre una ventana, inicias sesión una vez y queda guardada.
   Alternativa: regla de reenvío de Outlook a Gmail, el programa reconoce esos correos como de la U.
4. **LinkedIn** (para leer "Solicitados" y llenar Easy Apply): `app.cli login linkedin`.
5. **Computrabajo y Magneto**: `app.cli login computrabajo` y `app.cli login magneto`.
6. **CV**: copia `tu-hoja-de-vida.pdf` en `data\cv\`.
7. **Tu horario** para entrevistas: sección `horario` de `data\profile.yaml`.

## Archivos que editas tú

- `data/profile.yaml`: tu perfil, banco de respuestas, filtro, horario y datos pendientes.
- `data/targets.yaml`: tableros de empresas (Greenhouse, Lever, Ashby), portales propios y agencias a descartar.

## Reglas que el programa nunca rompe

- No responde a direcciones noreply, no acepta ofertas ni habla de salario por correo.
- Pruebas técnicas, ofertas y pedidos de documentos siempre van a Urgente.
- No inventa datos: si una pregunta no está en tu perfil o está pendiente, la deja para ti en Preguntas
  y la recuerda para siempre cuando la respondas.
- CAPTCHA: se detiene, deja la ventana abierta y espera a que lo resuelvas.
- Cuentas en portales: intenta registrarse con el correo de la U; si ya existe usa "olvidé mi contraseña",
  lee el correo de restablecimiento y guarda la nueva contraseña en el Administrador de credenciales de Windows.

## Estructura

```
app/mail        lectura de Gmail (IMAP) y Outlook Web, envío de respuestas
app/classify    reglas, clasificador DeepSeek, invitaciones .ics y el proceso de cada correo
app/jobs        fuentes de vacantes, filtro duro y puntaje, búsqueda diaria
app/portals     motor de formularios, cuentas, adaptadores por portal, RUES
app/queue.py    carta, respuestas preparadas y envío de lo aprobado
app/tasks.py    tareas programadas
web/            dashboard
```

Pruebas: `.venv\Scripts\python -m pytest -q`
