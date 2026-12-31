"""Categorías de correo y qué significa cada una para el sistema."""

CATEGORIES = {
    "confirmacion_postulacion": "La empresa o el portal confirma que la postulación se recibió",
    "completar_postulacion": "Falta un paso para que la postulación cuente (confirmar identidad, terminar formulario)",
    "rechazo": "No continúa en el proceso",
    "entrevista": "Invitación o agenda de entrevista o reunión con fecha y hora",
    "disponibilidad": "Piden horarios disponibles para agendar",
    "prueba_tecnica": "Prueba técnica, assessment, test psicotécnico, Wonderlic, HackerRank, caso",
    "documentos": "Piden documentos (certificado de notas, cédula, aval de la universidad, carta)",
    "oferta": "Oferta laboral, contrato, salario, carta oferta",
    "avance_proceso": "Avanzó de etapa sin acción concreta (perfil preseleccionado, en revisión)",
    "mensaje_reclutador": "Una persona de selección escribe y espera respuesta, no encaja en lo anterior",
    "verificacion_cuenta": "Verificar correo o activar cuenta en un portal de empleo",
    "reset_password": "Restablecer contraseña en un portal",
    "alerta_empleo": "Alerta o recomendación de vacantes (LinkedIn, Computrabajo, elempleo...)",
    "universidad": "Correos de la universidad (grados, aval de prácticas, trámites)",
    "otro": "Todo lo demás: bancos, compras, publicidad, redes sociales",
}

# Siempre van a "Requiere tu atención"
ATTENTION = {"completar_postulacion", "prueba_tecnica", "documentos", "oferta", "mensaje_reclutador"}

# Cambian el estado de la postulación
STATUS_FROM_CATEGORY = {
    "confirmacion_postulacion": "enviada",
    "avance_proceso": "vista",
    "rechazo": "rechazada",
    "entrevista": "entrevista",
    "disponibilidad": "entrevista",
    "prueba_tecnica": "prueba",
    "oferta": "oferta",
}

JOB_RELATED = set(CATEGORIES) - {"alerta_empleo", "universidad", "otro", "verificacion_cuenta", "reset_password"}
