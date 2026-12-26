// Corre en el navegador aunque la página esté cerrada: recibe el toque del servidor y muestra el aviso.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));

self.addEventListener("push", e => e.waitUntil((async () => {
  let aviso = { titulo: "Cambió el tranque", texto: "Toca para ver la gráfica" };
  try {
    aviso = await (await fetch("/aviso.json", { cache: "no-store" })).json();
  } catch (_) {}   // sin internet en ese momento: sale el texto de arriba
  await self.registration.showNotification(aviso.titulo, {
    body: aviso.texto, tag: "tranque", renotify: true, lang: "es" });   // el nuevo reemplaza al anterior
})()));

self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil((async () => {
    const abiertas = await self.clients.matchAll({ type: "window" });
    return abiertas.length ? abiertas[0].focus() : self.clients.openWindow("/");
  })());
});
