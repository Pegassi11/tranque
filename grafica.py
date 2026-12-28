"""Genera la página web del tranque (index.html) a partir del CSV.

Corre después de tranque.py. No abre ningún puerto: solo escribe un archivo.

La página tiene 2 partes:
  1. Las últimas 100 lecturas (lo que está pasando).
  2. Matriz día x hora (mapa de calor), con una fila de promedio por hora
     abajo y una columna de promedio por día a la derecha.
"""
import collections, csv, datetime, html, json, os, sys

REGISTRO = os.path.expanduser("~/tranque_registro.csv")
SALIDA = "/var/www/tranque/index.html"  # carpeta que nginx publica
LINEA = 0.45      # la misma línea que tranque.py
# El color de cada lectura lo decide tranque.py (columna "color" del CSV); aquí solo se pinta.
COLORES = {"verde": "#0aac23", "amarilla": "#fbb315", "roja": "#dc3c3d", "": "#b4b2a9"}  # "" = lecturas de antes del 16/12
TEXTOS = {"verde": "🟢 Fluido", "amarilla": "🟡 Se está poniendo feo", "roja": "🔴 Tranque"}
MAX_PUNTOS = 100  # la gráfica de arriba muestra solo las últimas 100 lecturas
DIAS_SEMANA = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]  # weekday(): lunes = 0
# Columnas de la matriz = el horario de cron (13:00 a 18:56, desde el 28/12; antes 12:00 a 18:55).
# La columna "18" cubre de 18:00 a 18:56. Lecturas fuera de este horario (las de 12 hasta el 27/12,
# las de 19 hasta el 19/12, las de 11:00 del 10 al 12/12 y las de 20 del 9/12) siguen en el CSV pero no salen aquí.
HORAS = list(range(13, 19))


def leer():
    """Todas las lecturas del CSV como (fecha_hora, ratio, color, km/h), en orden.
    km/h es None en las lecturas de antes del 16/12 14:15 (no se guardaba)."""
    filas = []
    with open(REGISTRO, newline="") as f:
        for r in csv.DictReader(f):
            try:
                kmh = float(r["kmh"]) if r.get("kmh") else None
                filas.append((datetime.datetime.fromisoformat(r["fecha_hora"]), float(r["google"]),
                              r.get("color") or "", kmh))
            except (ValueError, KeyError):
                continue  # filas vacías o raras: se saltan
    filas.sort()  # por si alguna fila quedó fuera de orden
    return filas


def promedio(lista):
    return round(sum(lista) / len(lista), 2) if lista else None


def serie_reciente(filas):
    """Últimas MAX_PUNTOS lecturas. Si hay más de 30 min sin datos (la noche),
    mete un hueco (None) para cortar la línea en vez de unir un día con otro."""
    etiquetas, valores, colores, cambios, velocidades, anterior = [], [], [], [], [], None
    color_previo = ""
    for t, g, c, v in filas[-MAX_PUNTOS:]:
        if anterior and t - anterior > datetime.timedelta(minutes=30):
            etiquetas.append("")
            valores.append(None)
            colores.append("")
            cambios.append(False)
            velocidades.append(None)
        etiquetas.append(f"{DIAS_SEMANA[t.weekday()]} {t:%H:%M}")
        valores.append(g)
        colores.append(c)
        velocidades.append(v)
        # Punto grande = la primera lectura de un color nuevo (el momento en que sale el correo)
        cambios.append(bool(c) and bool(color_previo) and c != color_previo)
        if c:
            color_previo = c
        anterior = t
    return etiquetas, valores, colores, cambios, velocidades


def matriz(filas):
    """Agrupa las lecturas del horario HORAS por (día de la semana, hora)."""
    celda = collections.defaultdict(list)
    for t, g, _, _ in filas:
        if t.hour in HORAS:
            celda[(t.weekday(), t.hour)].append(g)
    return celda


def mezcla(v, rango):
    """Color (r, g, b) según los valores de la matriz: el más bajo = rojo suave, el más alto = blanco."""
    bajo, alto = rango
    x = max(0.0, min(1.0, (alto - v) / (alto - bajo))) if alto > bajo else 0.0  # más alto -> 0, más bajo -> 1
    # mezcla de blanco (255,255,255) a rojo suave (238,128,128)
    return round(255 - x * 17), round(255 - x * 127), round(255 - x * 127)


def tinta(rgb):
    """Letra blanca o negra, la que mejor se lea sobre ese fondo (luminancia WCAG)."""
    r, g, b = [c / 3294.6 if c <= 10 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb]
    return "#fff" if 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.2 else "#1a1a1a"


def td(v, rango, n=None, clase="", rango2=None):
    """Una celda: el valor, su color y, al pasar el mouse, cuántas lecturas tiene detrás."""
    texto = "" if v is None else f"{v:.2f}"
    if v is None:
        fondo, letra = "#f1efe8", "#1a1a1a"  # sin datos: gris, para no confundirlo con el blanco
    else:
        rgb = mezcla(v, rango)
        if rango2:  # esquina: pertenece a 2 escalas, así que lleva la mitad de cada color
            rgb = tuple(round((a + b) / 2) for a, b in zip(rgb, mezcla(v, rango2)))
        fondo, letra = f"rgb({rgb[0]},{rgb[1]},{rgb[2]})", tinta(rgb)
    titulo = f' title="{n} lecturas"' if n else ""
    return f'<td class="{clase}" style="background:{fondo};color:{letra}"{titulo}>{texto}</td>'


def extremos(valores):
    """(más bajo, más alto) de un grupo de celdas, sin contar las vacías."""
    valores = [v for v in valores if v is not None]
    return (min(valores), max(valores)) if valores else (0.0, 1.0)


def tabla(filas):
    """Los "Prom." se calculan con las CELDAS que se ven en la matriz, no con las lecturas
    sueltas. Así cada día (y cada hora) pesa igual, tenga más o menos lecturas."""
    celda = matriz(filas)
    prom_celda = {k: promedio(v) for k, v in celda.items()}
    prom_dia = [promedio([prom_celda[(d, h)] for h in HORAS if (d, h) in prom_celda]) for d in range(7)]
    prom_hora = [promedio([prom_celda[(d, h)] for d in range(7) if (d, h) in prom_celda]) for h in HORAS]
    # Tres escalas de color independientes: las celdas, la columna "Prom." y la fila "Prom."
    rango, rango_dia, rango_hora = extremos(prom_celda.values()), extremos(prom_dia), extremos(prom_hora)
    cab = "".join(f"<th>{h}</th>" for h in HORAS) + '<th class="prom">Prom.</th>'
    html_filas = []
    for d in range(7):
        valores = [prom_celda.get((d, h)) for h in HORAS]
        celdas = "".join(td(v, rango, len(celda[(d, h)])) for v, h in zip(valores, HORAS))
        celdas += td(prom_dia[d], rango_dia, clase="prom")  # promedio del día
        html_filas.append(f'<tr><th>{DIAS_SEMANA[d]}</th>{celdas}</tr>')
    # Fila de abajo: promedio de cada hora = promedio de las celdas de esa columna
    fila_prom = "".join(td(v, rango_hora, clase="prom") for v in prom_hora)
    # Esquina: promedio de todas las celdas de la matriz
    fila_prom += td(promedio(list(prom_celda.values())), rango_hora, clase="prom total", rango2=rango_dia)
    html_filas.append(f'<tr class="prom"><th class="prom">Prom.</th>{fila_prom}</tr>')
    return f'<table class="calor"><tr><th></th>{cab}</tr>{"".join(html_filas)}</table>'


def main():
    filas = leer()
    if not filas:
        print("sin datos todavía")
        return
    etiquetas, valores, colores, cambios, velocidades = serie_reciente(filas)
    ultimo_t, ultimo_g, ultimo_c, ultimo_v = filas[-1]
    estado = TEXTOS.get(ultimo_c, "Sin color todavía") + (f" · {ultimo_v:.0f} km/h" if ultimo_v else "") + f" ({ultimo_g:.2f})"
    cuando = f"{DIAS_SEMANA[ultimo_t.weekday()]} {ultimo_t:%H:%M}"
    generado = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")

    pagina = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="300">
<title>¿Hay tranque?</title>
<style>
 body {{ font-family: system-ui, sans-serif; margin: 1rem auto; max-width: 900px; padding: 0 1rem; color:#1a1a1a; }}
 h2 {{ font-size: 1.1rem; margin: 2rem 0 .3rem; }}
 .estado {{ font-size: 1.3rem; margin: .5rem 0 1rem; }}
 .nota {{ color:#666; font-size:.85rem; margin:.3rem 0; }}
 #avisarme {{ font: inherit; padding: .5rem 1rem; border: 1px solid #888780; border-radius: 8px; background: #fff; color: #1a1a1a; cursor: pointer; }}
 #avisarme:disabled {{ opacity: .5; }}
 .caja {{ position:relative; height:300px; }}
 .scroll {{ overflow-x:auto; }}
 .calor {{ border-collapse: collapse; font-size:.85rem; width:100%; }}
 .calor th, .calor td {{ border:2px solid #fff; padding:8px 3px; text-align:center; }}
 .calor th {{ color:#666; font-weight:500; white-space:nowrap; }}
 .calor td.prom, .calor th.prom {{ font-weight:600; }}
 .calor td.prom {{ border-left:3px solid #ccc; }}
 .calor tr.prom td, .calor tr.prom th {{ border-top:3px solid #ccc; border-left:2px solid #fff; }}
 .calor tr.prom td.total {{ border-left:3px solid #ccc; }}  /* la raya vertical también en la fila de promedio */
 @media (max-width: 600px) {{   /* celular: todo más compacto */
   body {{ padding: 0 .5rem; }}
   h1 {{ font-size: 1.4rem; }}
   .caja {{ height:240px; }}
   .calor {{ font-size:.7rem; }}
   .calor th, .calor td {{ padding:6px 1px; border-width:1px; }}
 }}
</style></head><body>
<h1>¿Hay tranque?</h1>
<div class="estado">{cuando}: <b>{html.escape(estado)}</b></div>
<div><button id="avisarme" hidden></button> <span id="avisarme-nota" class="nota" role="status"></span></div>

<h2 id="titulo">Últimas {MAX_PUNTOS} lecturas</h2>
<div class="caja"><canvas id="g1"></canvas></div>
<p class="nota">1.0 = fluido · debajo de {LINEA} = tranque</p>

<h2>Día y hora</h2>
<div class="scroll">{tabla(filas)}</div>
<p class="nota">Más rojo = más tranque</p>

<p class="nota" style="margin-top:2rem">Domingo Díaz, sentido Tocumen</p>

<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<script>
const COL = {json.dumps(COLORES)};
let e1 = {json.dumps(etiquetas)}, v1 = {json.dumps(valores)}, c1 = {json.dumps(colores)}, k1 = {json.dumps(cambios)}, s1 = {json.dumps(velocidades)};
// En celular (pantalla angosta) solo las últimas 10 lecturas. Los huecos se quedan, para no unir un día con otro.
if (matchMedia("(max-width: 600px)").matches) {{
  let ini = v1.length, n = 0;
  while (ini > 0 && n < 10) if (v1[--ini] !== null) n++;   // cuenta 10 lecturas de verdad, sin contar los huecos
  const ult = e1.map((e, i) => [e, v1[i], c1[i], k1[i], s1[i]]).slice(ini);
  e1 = ult.map(p => p[0].split(" ")[1] || ""); v1 = ult.map(p => p[1]); c1 = ult.map(p => p[2]); k1 = ult.map(p => p[3]); s1 = ult.map(p => p[4]);   // solo la hora: "16:05"
  document.getElementById("titulo").textContent = "Últimas 10 lecturas";
}}
new Chart(document.getElementById("g1"), {{ type: "line",
  data: {{ labels: e1, datasets: [
    {{ label: "Ratio", data: v1, borderColor: "#888780", borderWidth: 2, spanGaps: false,
       pointRadius: k1.map(k => k ? 6 : 3),
       pointBorderColor: "#fff", pointBorderWidth: 1,
       pointBackgroundColor: c1.map(c => COL[c] || COL[""]) }},
    {{ label: "{LINEA}", data: Array(e1.length).fill({LINEA}), borderColor: "#666", borderDash: [6,4],
       borderWidth: 1.5, pointRadius: 0 }} ]}},
  options: {{ responsive: true, maintainAspectRatio: false,
    plugins: {{ legend: {{ display: false }},
      // Al tocar un punto: ratio y, si ya se guardaba, la velocidad
      tooltip: {{ filter: t => t.datasetIndex === 0, callbacks: {{ label: t =>
        "ratio " + t.parsed.y.toFixed(2) + (s1[t.dataIndex] ? " · " + Math.round(s1[t.dataIndex]) + " km/h" : "") }} }} }},
    scales: {{ x: {{ ticks: {{ maxRotation: 45, autoSkip: true, maxTicksLimit: 12 }} }},
              // Eje 100% dinámico: va de la lectura más baja a la más alta que se ven, redondeado a 0.1.
              y: {{ min: Math.min(0.3, Math.floor(Math.min(...v1.filter(x => x !== null)) * 10) / 10),  // que las rayas siempre se vean
                    max: Math.ceil(Math.max(...v1.filter(x => x !== null)) * 10) / 10,
                    ticks: {{ stepSize: 0.1 }} }} }} }} }});
</script>
<script src="/avisos.js"></script></body></html>
"""
    os.makedirs(os.path.dirname(SALIDA) or ".", exist_ok=True)
    temporal = SALIDA + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        f.write(pagina)
    os.replace(temporal, SALIDA)  # cambia el archivo de un solo golpe, así nunca se ve a medias
    print(f"{generado} página generada con {len(filas)} lecturas")


if __name__ == "__main__":
    # Para probar en otra compu: python grafica.py datos.csv salida.html
    if len(sys.argv) == 3:
        REGISTRO, SALIDA = sys.argv[1], sys.argv[2]
    main()
