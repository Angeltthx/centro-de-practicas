# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Una sola persona: un estudiante de ingeniería que busca práctica profesional con poco tiempo. Lo usa en su computador, sobre todo para revisar qué le exige acción hoy (correos de empresas, fechas límite, entrevistas) y aprobar postulaciones.

## Product Purpose
Programa local (FastAPI + SQLite, panel en http://127.0.0.1:8765) que junta sus dos correos, clasifica y responde lo automático, agenda entrevistas, busca vacantes a diario, prepara y envía postulaciones y sigue su estado. Éxito: no volver a perder una invitación o fecha límite y conseguir práctica pronto.

## Operating Context
Se abre en el navegador de escritorio mientras el programa corre de fondo (correo cada 15 min, búsqueda 2 veces al día, envíos cada 20 min). El usuario entra varias veces al día a mirar lo urgente y a aprobar vacantes de la cola. El celular es secundario.

## Capabilities and Constraints
Secciones: Urgente (correos que requieren atención, postulaciones que necesitan clic, portales que piden sesión), Agenda, Cola de vacantes (aprobar/descartar, puntaje), Postulaciones por estado, Bandeja de correo, Preguntas de formularios, Sistema (tareas, métricas, cuentas, empresas RUES). Todo el texto de la interfaz va en español. Datos vienen de /api/* en app/main.py; no cambiar la API al rediseñar.

## Brand Commitments
Referencia visual dada por el usuario (vinculante): panel oscuro azul marino estilo admin, barra de navegación superior, fila de tarjetas de resumen de colores con minigráficas, debajo tarjetas con gráficas, listas, actividad y tablas.

## Evidence on Hand
Datos reales en la base de cada usuario, que no va en el repositorio. No inventar cifras ni datos de ejemplo en la interfaz.

## Product Principles
1. Lo urgente primero: lo que vence o espera respuesta se ve antes que cualquier métrica.
2. Nada se pierde: cada correo de empresa y cada fecha límite tiene que saltar a la vista.
3. Un clic para actuar: aprobar, abrir, marcar atendido sin navegar de más.
4. Honestidad del estado: mostrar qué está conectado y qué no.
