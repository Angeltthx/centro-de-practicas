---
version: 1
slug: "web"
primary_target: "web"
related_targets: []
---

# Panel del Centro de prácticas

Scope: web/ (index.html, styles.css, app.js), todas las pestañas. Mode: Operate.
Audience/job: el usuario, en su computador, entra varias veces al día a ver qué le exige acción hoy y a aprobar vacantes.
Constraints: español, misma API /api/*, ningún dato inventado; desktop primero, se adapta a móvil.
Memorable moment: la franja "Próximos 7 días" donde cada vencimiento y entrevista es un punto en el tiempo.

## Direction contract

THESIS: Un tablero de mando nocturno donde lo que vence manda; rechaza el panel de métricas genérico donde los números de vanidad van primero y lo urgente queda enterrado en una pestaña.

OWN-WORLD: Títulos y cifras en Figtree (autoalojada), texto de interfaz en Segoe UI. Fondo azul marino profundo (#0b1222), paneles #131c33 con borde hairline azulado, texto #e6ebf5. Cuatro tarjetas de resumen con degradados saturados (azul cobalto, coral-naranja, verde esmeralda, magenta-violeta) como la referencia. Estados: rojo coral urgente, ámbar pendiente, verde hecho. Iconos SVG de trazo 1.75. Cifras tabulares. Avatares de iniciales con color por empresa.

STORY: el usuario abre y en un vistazo sabe si algo vence o espera respuesta, qué entrevistas vienen, cuántas postulaciones siguen vivas y qué falta conectar; actúa con un clic (leer, marcar atendido, aprobar, unirse).

FIRST VIEWPORT: Barra superior (marca, navegación con contadores, estado de conexiones). Saludo con fecha y acciones de tarea a la derecha. Fila de 4 tarjetas de degradado: Requieren atención, Vencen en 72 h, Entrevistas 7 días, Postulaciones activas (esta con barras reales por semana). Debajo, a la izquierda (2/3) "Requiere tu atención"; a la derecha (1/3) franja "Próximos 7 días" y embudo de postulaciones.

FORM: Dashboard admin oscuro de la referencia del usuario, barra superior. seed: none (pinned) — "usala como ejemplo de como quiero la interfaz" (ejemplo de interfaz.jpeg: panel oscuro azul marino, tarjetas de colores con minigráficas, gráficas, listas, tablas). Primera superficie confirmada por el usuario: "Lo urgente: correos que requieren respuesta, fechas límite y entrevistas próximas arriba; métricas de postulaciones debajo", uso principal en computador.

SIGNATURE: Franja de 7 días: un riel horizontal por día donde cada vencimiento (coral) y entrevista (verde) cae en su hora; hover/focus muestra el detalle.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
