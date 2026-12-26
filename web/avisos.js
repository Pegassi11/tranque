// El botón "Avisarme". Si el navegador no puede recibir avisos, el botón no aparece.
(async () => {
  const LLAVE = "BANkbO_kQQBMhd3bvD8IauY2aksjEhNCuB5QC11fnP7zhJXBJq1bna5z0sGVyzN0Ui_YoutGGACku126qhr6Kzw";   // pública: solo dice de qué servidor vienen los avisos
  const boton = document.getElementById("avisarme"), nota = document.getElementById("avisarme-nota");
  if (!("serviceWorker" in navigator && "PushManager" in window && "Notification" in window)) return;

  const mandar = (ruta, sub) => fetch(ruta, { method: "POST",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ endpoint: sub.endpoint }) });

  let registro, sub;
  try {
    registro = await navigator.serviceWorker.register("/sw.js");
    await navigator.serviceWorker.ready;
    sub = await registro.pushManager.getSubscription();
  } catch (_) { return; }

  const pintar = () => { boton.textContent = sub ? "Quitar avisos" : "Avisarme"; boton.hidden = false; };
  pintar();

  boton.onclick = async () => {
    boton.disabled = true;
    nota.textContent = "";
    try {
      if (sub) {
        await mandar("/desuscribir", sub).catch(() => {});
        await sub.unsubscribe();
        sub = null;
        nota.textContent = "Listo, ya no te aviso.";
      } else if (await Notification.requestPermission() !== "granted") {
        nota.textContent = "El navegador tiene bloqueadas las notificaciones de esta página.";
      } else {
        const nueva = await registro.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: LLAVE });
        const r = await mandar("/suscribir", nueva).catch(() => null);
        if (!r || !r.ok) { await nueva.unsubscribe(); throw new Error("no se guardó"); }
        sub = nueva;
        nota.textContent = "Listo. Te aviso cuando se ponga feo, cuando haya tranque y cuando se despeje.";
      }
    } catch (_) {
      nota.textContent = "No se pudo activar. Prueba otra vez en un rato.";
    }
    pintar();
    boton.disabled = false;
  };
})();
