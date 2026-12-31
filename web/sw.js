// Recibe los avisos aunque el panel esté cerrado (app/notificaciones.py los manda). No guarda datos del usuario.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("push", (e) => {
  let d = {}; try { d = e.data.json(); } catch {}
  e.waitUntil(self.registration.showNotification(d.titulo || "Centro de prácticas", {
    body: d.texto || "Tienes algo nuevo", tag: d.clave, icon: "/static/icon-192.png", badge: "/static/insignia-96.png",
    lang: "es", data: { url: d.url || "/" } }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const u = new URL(e.notification.data?.url || "/", self.location.origin);
  const url = u.origin === self.location.origin ? u.href : self.location.origin + "/";
  e.waitUntil((async () => {
    const abiertas = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const c = abiertas.find((x) => new URL(x.url).origin === self.location.origin);
    if (!c) return self.clients.openWindow(url);
    await c.focus(); c.postMessage({ ir: new URL(url).hash });
  })());
});

// Sin conexión con el programa: una pantalla que lo dice, en vez del error del navegador
const SIN_CONEXION = `<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Sin conexión</title>
<body style="margin:0;min-height:100vh;display:grid;place-content:center;gap:14px;justify-items:center;text-align:center;padding:24px;background:#0b1222;color:#e6ebf5;font:16px/1.5 system-ui">
<h1 style="margin:0;font-size:22px">No pude conectar con el Centro</h1><p style="margin:0;max-width:34ch;color:#b7c1d9">Revisa tu internet. Si el programa está en tu PC, mira que esté prendido.</p>
<button onclick="location.reload()" style="height:46px;padding:0 22px;border:0;border-radius:10px;background:#2f66ea;color:#fff;font:600 15px system-ui">Intentar de nuevo</button></body></html>`;
self.addEventListener("fetch", (e) => {
  if (e.request.mode === "navigate") e.respondWith(fetch(e.request).catch(() => new Response(SIN_CONEXION, { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } })));
});
