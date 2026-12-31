// Modo de prueba: solo se activa con ?demo en la dirección. Datos inventados, nada toca la base real.
(() => {
  if (!new URLSearchParams(location.search).has("demo")) return;
  const now = new Date();
  // Fechas en hora local, sin zona (igual que las que manda el programa)
  const iso = (x) => { const z = (n) => String(n).padStart(2, "0");
    return `${x.getFullYear()}-${z(x.getMonth() + 1)}-${z(x.getDate())}T${z(x.getHours())}:${z(x.getMinutes())}:00`; };
  const at = (dias, h = 9, m = 0) => { const x = new Date(now); x.setDate(x.getDate() + dias); x.setHours(h, m, 0, 0); return iso(x); };
  const enH = (horas) => iso(new Date(now.getTime() + horas * 36e5));

  const correos = [
    { id: 1, subject: "Prueba técnica: Practicante de Ciberseguridad", sender: "talento@ejemplo.com", sender_name: "Talento Banco Cóndor", account: "outlook",
      received_at: at(0, 8, 12), category: "prueba_tecnica", company: "Banco Cóndor", deadline: enH(20), needs_attention: true, done: false,
      summary: "Te envían el enlace de HackerRank. Tienes 90 minutos y debes terminarla antes de mañana a las 6 p. m.",
      attention_reason: "Prueba técnica con fecha límite", body_text: "Hola Ana,\n\nGracias por tu interés. Como siguiente paso te compartimos la prueba técnica...\n\nÉxitos,\nEquipo de Talento", links: ["Iniciar prueba | https://www.hackerrank.com/test/demo"] },
    { id: 2, subject: "Documentos para continuar tu proceso", sender: "seleccion@ejemplo.com", sender_name: "Selección Clínica Central", account: "outlook",
      received_at: at(-1, 16, 40), category: "documentos", company: "Clínica Central", deadline: enH(54), needs_attention: true, done: false,
      summary: "Piden certificado de notas y carta de aval de la universidad.", attention_reason: "Piden documentos", body_text: "Buenas tardes Ana...", links: [] },
    { id: 3, subject: "¿Tienes disponibilidad esta semana?", sender: "laura@ejemplo.com", sender_name: "Laura Díaz", account: "outlook",
      received_at: at(0, 7, 5), category: "disponibilidad", company: "Autos Norte", deadline: null, needs_attention: true, done: false,
      summary: "Quiere agendar una llamada corta y pide tus horarios.", attention_reason: "Respondió Autos Norte, a quien le enviaste la hoja de vida", body_text: "Hola Ana...", links: [] },
  ];
  const agenda = [
    { id: 1, title: "Entrevista Practicante TI", company: "Morral Co", start: at(1, 10, 0), end: at(1, 11, 0), link: "https://teams.microsoft.com/l/demo", location: "Microsoft Teams", confirmed: true, tipo: "entrevista", email_id: 3 },
    { id: 2, title: "Entrevista técnica", company: "Andina Redes", start: at(3, 15, 30), end: at(3, 16, 30), link: "https://meet.google.com/demo", location: "Google Meet", confirmed: false, tipo: "entrevista", email_id: 3 },
    { id: 3, title: "Assessment grupal", company: "Café Sierra", start: at(5, 8, 0), end: at(5, 10, 0), link: null, location: "Presencial, Calle 100", confirmed: true, email_id: null },
  ];
  const emp = [["Banco Aurora", "enviada"], ["Andina Redes", "entrevista"], ["Café Sierra", "entrevista"], ["Autos Norte", "vista"],
    ["Morral Co", "entrevista"], ["Llevamos", "enviada"], ["Juego Grupo", "rechazada"], ["Clínica Central", "prueba"], ["Salud Uno", "enviada"],
    ["Servicios Uno", "sin_respuesta"], ["Lingua Tech", "vista"], ["Banco Cóndor", "prueba"], ["Pagos Claros", "enviada"], ["Software Sur", "vista"],
    ["Consultora Delta", "rechazada"], ["Cómputo Azul", "enviada"], ["Nube Roja", "enviada"], ["Billetera Fácil", "oferta"], ["Domicilios Ya", "enviada"], ["Industria Verde", "sin_respuesta"],
    ["Energía Local", "enviada"], ["Banco del Valle", "vista"], ["Telefonía Uno", "enviada"], ["Código Global", "enviada"]];
  const portales = ["correo", "linkedin", "greenhouse", "pandape", "workday", "computrabajo"];
  const postulaciones = emp.map(([n, s], i) => ({ id: 100 + i, company_name: n, title: ["Practicante de Ingeniería de Sistemas", "Practicante TI", "Practicante Ciberseguridad", "Practicante Desarrollo"][i % 4],
    portal: portales[i % portales.length], portal_url: null, status: s, last_update_at: at(-Math.floor(i / 2), 9 + (i % 8)), applied_at: at(-3 - i),
    notes: null, eventos: [{ at: at(-3 - i), status: "enviada", source: "demo", detail: "Postulación enviada" }, ...(s !== "enviada" ? [{ at: at(-Math.floor(i / 2)), status: s, source: "email", detail: "Detectado en el correo" }] : [])] }))
    .sort((a, b) => b.last_update_at.localeCompare(a.last_update_at));
  const cnt = {}; postulaciones.forEach((p) => (cnt[p.status] = (cnt[p.status] || 0) + 1));
  const vac = [["Semillero Ciberseguridad", "Seguridad Digital", 88, "apta"], ["Practicante Desarrollo Backend", "Billetera Fácil", 82, "apta"], ["Aprendiz TI", "Banco del Valle", 76, "apta"],
    ["AI Engineering Intern", "Pagos Claros", 71, "apta"], ["Practicante Soporte", "Telefonía Uno", 64, "por_verificar"], ["Practicante Datos", "Domicilios Ya", 58, "por_verificar"], ["Aprendiz Infraestructura", "Fluido Tech", 52, "por_verificar"]]
    .map(([t, c, s, f], i) => ({ id: 500 + i, title: t, company_name: c, score: s, filter_status: f, queue_state: "nuevo", location: "Bogotá", source: ["linkedin", "computrabajo", "elempleo", "greenhouse"][i % 4],
      url: "https://example.com/vacante", posted_at: at(-i), salary: i % 3 === 0 ? "$1,4 a $1,8 millones" : null, filter_reason: f === "apta" ? "Perfil de sistemas, empresa verificada" : "Empresa sin verificar en RUES", queue_note: null }));
  const manual = [{ ...vac[2], id: 600, queue_state: "manual", queue_note: "El formulario pide una pregunta nueva, respóndela en Preguntas" }];
  const historial = [
    { id: 9, name: "correo", started_at: at(0, now.getHours(), Math.max(0, now.getMinutes() - 4)), ok: true, message: '{"gmail": "2 nuevos", "outlook": "5 nuevos"}, procesados 7' },
    { id: 8, name: "postular", started_at: at(0, now.getHours(), Math.max(0, now.getMinutes() - 20)), ok: true, message: '{"enviadas": 3}' },
    { id: 7, name: "buscar", started_at: at(0, 7, 5), ok: true, message: '{"nuevas": 18}' },
    { id: 6, name: "estados", started_at: at(-1, 17, 30), ok: false, message: "LinkedIn pidió verificación" },
  ];
  const DB = {
    "/resumen": { atencion: correos.length, vencen_72h: 2, agenda_7d: agenda.length, cola: vac.length, manuales: manual.length, preguntas: 2, postulaciones: cnt,
      config: { deepseek: true, gmail: true, outlook: true, linkedin: true, cv: true, pendientes_perfil: [] }, tareas_en_curso: ["buscar"] },
    "/conexiones": { revisando: false, conexiones: [
      ["gmail", "Gmail", "ok", "Entró al buzón"], ["outlook", "Outlook de la U", "ok", "Bandeja de entrada visible"],
      ["linkedin", "LinkedIn", "ok", "Sesión activa"], ["computrabajo", "Computrabajo", "caida", "La sesión venció: Computrabajo pide iniciar sesión"],
      ["elempleo", "elempleo", "sin_respuesta", "El sitio no respondió a tiempo"], ["magneto", "Magneto", "manual", "Se maneja desde tu Chrome"],
      ["deepseek", "DeepSeek", "ok", "Responde"]].map(([k, n, estado, detalle]) => ({ k, n, estado, detalle, para: "", como: "",
        revisado: enH(-1), ultimo_ok: enH(-20), caida_desde: estado === "caida" ? enH(-5) : null, correo: k === "gmail" || k === "outlook" })) },
    "/tareas": { disponibles: { correo: "Leer y clasificar correos", clasificar: "Reclasificar pendientes", buscar: "Buscar vacantes", rues: "Verificar empresas en RUES",
      postular: "Enviar postulaciones aprobadas", estados: "Revisar estados en portales" }, en_curso: ["buscar"], historial },
    "/atencion": { correos, postulaciones_manuales: manual, cuentas: [] },
    "/agenda": agenda,
    "/notificaciones": { llave: "", ajustes: { tipos: { entrevistas: true, pruebas: true, respuestas: true, posts: true, pendientes: true, resumen: false }, silencio: true, desde_h: 22, hasta_h: 7, resumen_h: 19 },
      tipos: { entrevistas: "Entrevistas", pruebas: "Pruebas", respuestas: "Empresas que te escriben", posts: "Posts de LinkedIn por aprobar", pendientes: "Cuentas caídas y preguntas", resumen: "Resumen del día" },
      aparatos: [{ id: 1, nombre: "Celular Android, app instalada", creado_at: at(-2, 9), endpoint: "x" }],
      recientes: [{ titulo: "Morral Co te citó a entrevista", texto: "Mañana a las 10:00 a. m. Tienes el enlace en Inicio", creada_at: enH(-3) }] },
    "/pruebas": [{ id: 1, empresa: "Banco Cóndor", vacante: "Practicante de Ciberseguridad", plataforma: "HackerRank", fecha_limite: enH(20), duracion: "90 minutos",
      requisitos: "Cámara encendida", enlace: "https://example.com/prueba", usuario: "demo", tiene_clave: false, email_id: 1 },
      { id: 2, empresa: "Clínica Central", vacante: "Practicante Desarrollo", plataforma: "Nawaiam", fecha_limite: null, duracion: "15 minutos", requisitos: "Audífonos y un lugar tranquilo", enlace: "https://example.com/prueba", usuario: null, tiene_clave: false, email_id: null }],
    "/piloto": { config: { activo: true, max_por_dia: 15, hora: 9, minuto: 0, puntaje_minimo: 35, portales: ["elempleo", "linkedin"] },
      portales_disponibles: { elempleo: "elempleo", computrabajo: "Computrabajo", linkedin: "LinkedIn" }, enviadas_hoy: 4, en_curso: [], jornada: {},
      hoy: { enviadas: postulaciones.slice(0, 4).map((p) => ({ empresa: p.company_name, cargo: p.title, portal: p.portal, hora: at(0, 9, 12) })), aprobadas: [] },
      proximas: { jornada: at(1, 9) }, listo: { ok: true, motivo: "" } },
    "/postulaciones": postulaciones,
    "/metricas": { por_semana: { "2026-S43": 2, "2026-S44": 4, "2026-S45": 3, "2026-S46": 7, "2026-S47": 5, "2026-S48": 11 }, total: postulaciones.length,
      con_respuesta: postulaciones.filter((p) => !["enviada", "sin_respuesta"].includes(p.status)).length,
      tasa_respuesta: Math.round(1000 * postulaciones.filter((p) => !["enviada", "sin_respuesta"].includes(p.status)).length / postulaciones.length) / 10,
      vacantes_por_fuente: { elempleo: 81, computrabajo: 61, greenhouse: 46, linkedin: 38 }, por_portal: {}, vacantes_por_filtro: {} },
    "/preguntas": [{ id: 1, question_raw: "¿Cuál es tu aspiración salarial?" }, { id: 2, question_raw: "¿Tienes disponibilidad para trabajar presencial en Chía?" }],
    "/cuentas": [{ portal_key: "workday:empresa", status: "activa", last_error: null }, { portal_key: "pandape", status: "activa", last_error: null }],
    "/empresas": [{ id: 1, name: "Banco Cóndor", nit: "900000000", rues_status: "activa" }, { id: 2, name: "Fluido Tech", nit: null, rues_status: null }],
  };
  const dia = (n) => at(n).slice(0, 10);
  const gente = [["Persona Uno", "Ingeniera de seguridad en la nube", "Trabaja en ciberseguridad, justo lo que estudias"], ["Persona Dos", "Reclutador de tecnología", "Busca perfiles de desarrollo en Colombia"], ["Persona Con Un Nombre Bien Largo", "Líder técnico de backend con Python", "Lidera un equipo y usa tus mismas herramientas"],
    ["Persona Cuatro", "Ingeniero de IA", "Pone modelos nuevos a trabajar en productos reales"], ["Persona Cinco", "Fundadora de una startup", "Está armando equipo de tecnología"], ["Persona Seis", "Analista de datos", "Hace proyectos parecidos a los tuyos"], ["Persona Siete", "DevOps", "Trabaja con AWS y contenedores"]]
    .concat([["Compañera de la U", "Estudiante de Ingeniería de Sistemas", "Estudia en tu misma universidad"], ["Egresado de la U", "Desarrollador junior", "Salió de tu misma carrera"], ["Empresa Uno", "Practicante de desarrollo", "Tiene 2 vacantes para ti"], ["Empresa Dos", "Analista de seguridad junior", "Tiene una vacante para ti"]])
    .map(([nombre, cargo, por_que], i) => ({ id: i + 1, grupo: i < 7 ? "area" : i < 9 ? "cerca" : "empresa", nombre, cargo, por_que, mensaje: "Hola, vi en qué trabajas y me gustaría tenerte en mi red", foto: false, url: "https://www.linkedin.com/" }));
  const linkedin = { personas: { nuevas: gente.filter((p) => p.id !== 7), enviadas: [gente[6]], universidad: "Universidad Ejemplo", semana: 1, buscando: false, buscado: true, error: null }, faltan: 0, preparando: false, error: null, ia: true, perfil: null, vigilado: at(0, 7),
    rutina: [{ dia: 0, hora: "09:00", idioma: "en" }, { dia: 2, hora: "09:00" }, { dia: 4, hora: "17:30", idioma: "en", articulo: true }, { dia: 6, hora: "09:00", fondo: true }], conexion: { ok: false, app: false, nombre: null, dias: null },
    huecos: [at(3)],
    pendientes: [
      { id: 1, cuando: at(2), tema: "Un modelo abierto que corre en el portátil", estado: "borrador", idioma: "en", articulo: true, imagen: true, fuente_titulo: "A headline from the article it quotes, long enough to take two lines", fuente_url: "https://example.com", aviso: null,
        texto: "There's an open model that runs on a normal laptop and answers almost like last year's big ones, and what I like is that you can try it without sending anything to the cloud\n\nHonestly I'd wait to see how it handles long documents before trusting it with real code" },
      { id: 2, cuando: at(4), tema: "Agentes que revisan código", estado: "aprobada", fuente_titulo: "Otro titular", fuente_url: "https://example.com", aviso: null, texto: "Texto de ejemplo ya aprobado\n\nOtra línea de ejemplo" },
      { id: 4, cuando: at(6), tema: "Un titular largo sobre un ataque a servidores que nadie había visto venir en meses", estado: "borrador", fuente_titulo: "Otro titular", fuente_url: "https://example.com", aviso: null, texto: "Texto de ejemplo" },
      { id: 3, cuando: at(8, 17, 30), tema: "Un paquete de npm con malware", estado: "revisar", fuente_titulo: "Titular", fuente_url: "https://example.com", aviso: "Se cortó la conexión mientras publicaba. Mira en tu perfil si salió", texto: "Texto de ejemplo" }],
    ideas: ["Un modelo encuentra una falla de 27 años en OpenBSD", "Cómo autenticar agentes de IA que usan herramientas", "Código generado por IA que funciona pero no es seguro"].map((t, i) => ({ id: i + 1, titulo_es: t, fuente: ["GitHub", "Stack Overflow", "ESET"][i], url: "https://example.com", por_que: "Tiene que ver con lo que estudias y es un debate de esta semana" })),
    publicadas: [{ id: 9, tema: "Primer tema publicado", estado: "publicada", publicada_at: at(-6), urn: "urn:li:share:1", texto: "Texto de ejemplo publicado" }],
    ajustes: { temas: ["Modelos de IA nuevos", "Nuevas tecnologías", "Ciberseguridad"], nunca: ["Empresa Ejemplo"], opciones: ["Modelos de IA nuevos", "Nuevas tecnologías", "Ciberseguridad", "Desarrollo de software", "Nube e infraestructura", "Datos"] } };
  window.DEMO_API = async (path, opts = {}) => {
    if (opts.method && opts.method !== "GET") return { msg: "Modo de prueba: no se guardó nada", iniciada: false };
    const p = path.split("?")[0];
    if (p.startsWith("/cola")) return vac;
    if (p === "/linkedin") return linkedin;
    if (p.startsWith("/correos/")) return correos.find((e) => e.id === +p.split("/")[2]) || correos[0];
    if (p.startsWith("/correos")) return correos;
    if (p.startsWith("/vacantes/")) return { ...vac[0], cover_letter: "Carta de ejemplo.", prepared: { Nombre: "Ana Pérez" }, description: "Descripción de ejemplo." };
    return structuredClone(DB[p]);
  };
  addEventListener("DOMContentLoaded", () => {
    const b = document.createElement("div");
    b.className = "demo-bar";
    b.innerHTML = `Estás viendo <b>datos de prueba</b>, nada de esto es real. <a href="/">Volver a mis datos</a>`;
    document.body.prepend(b);
  });
})();
