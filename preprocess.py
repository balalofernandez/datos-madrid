#!/usr/bin/env python3
"""Preprocess Madrid mobility CSVs → self-contained index.html with embedded JSON."""

import csv
import json
import re
from collections import defaultdict
from pathlib import Path

BASE = Path(__file__).parent
DATA = BASE / "data"

# ── Utilities ──────────────────────────────────────────────────────────────────


def parse_coord(s):
    """Parse coordinate from 3 formats: comma-decimal, period-thousands, normal."""
    s = s.strip().strip('"')
    if not s:
        return None
    commas = s.count(",")
    dots = s.count(".")
    try:
        if commas >= 1 and dots == 0:
            # Comma decimal: "40,42200905" → 40.42200905
            return float(s.replace(",", "."))
        if dots >= 2:
            # Period thousands: "40.422.009" → 40.422009
            parts = s.split(".")
            return float(parts[0] + "." + "".join(parts[1:]))
        # Normal decimal: "40.4319"
        return float(s)
    except ValueError:
        return None


def parse_ym(s):
    """Extract 'YYYY-MM' from various date formats."""
    s = s.strip().strip('"')
    if not s:
        return None
    # ISO: 2022-11-30 or 2022-11-30 00:00:00.000
    m = re.match(r"(\d{4})-(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    # DD/MM/YYYY [H:MM...]
    m = re.match(r"\d{2}/(\d{2})/(\d{4})", s)
    if m:
        return f"{m.group(2)}-{m.group(1)}"
    # DD/MM/YY
    m = re.match(r"\d{2}/(\d{2})/(\d{2})(?:\s|;|$)", s)
    if m:
        yy = int(m.group(2))
        year = 2000 + yy if yy < 50 else 1900 + yy
        return f"{year}-{m.group(1)}"
    return None


def safe_int(s):
    """Parse int from string, return 0 on failure."""
    if not s:
        return 0
    try:
        return int(float(s.strip().strip('"').replace(",", ".")))
    except (ValueError, TypeError):
        return 0


def detect_encoding(path):
    raw = path.read_bytes()
    try:
        raw.decode("utf-8-sig")
        return "utf-8-sig"
    except UnicodeDecodeError:
        return "latin-1"


def iter_rows(path):
    """Iterate CSV rows as dicts with lowercase keys, semicolon-delimited."""
    enc = detect_encoding(path)
    with open(path, encoding=enc, newline="") as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            out = {}
            for k, v in row.items():
                if k is None:
                    continue
                nk = k.strip().strip('"').lower()
                nv = v.strip().strip('"') if v else ""
                out[nk] = nv
            yield out


def valid_madrid(lat, lng):
    return lat is not None and lng is not None and 40.2 < lat < 40.7 and -4.0 < lng < -3.4


# ── Parsers ────────────────────────────────────────────────────────────────────


def parse_peatones_bicicletas(category):
    """Parse peatones or bicicletas data. Returns {sensor_id: {lat, lng, address, district, monthly}}."""
    count_key = category  # 'peatones' or 'bicicletas'
    base_dir = DATA / category
    sensors = {}

    if not base_dir.exists():
        print(f"  Warning: {base_dir} not found")
        return sensors

    for year_dir in sorted(base_dir.iterdir()):
        if not year_dir.is_dir():
            continue
        for csv_path in year_dir.glob("*.csv"):
            n = 0
            for row in iter_rows(csv_path):
                sid = row.get("identificador", "").strip()
                if not sid:
                    continue
                count = safe_int(row.get(count_key, ""))
                if count <= 0:
                    continue
                ym = parse_ym(row.get("fecha", ""))
                if not ym:
                    continue

                if sid not in sensors:
                    lat = parse_coord(row.get("latitud", "") or row.get("latitude", ""))
                    lng = parse_coord(row.get("longitud", "") or row.get("longitude", ""))
                    if not valid_madrid(lat, lng):
                        continue
                    addr = row.get("direccion", "")
                    if not addr:
                        vial = row.get("nombre_vial", "")
                        num = row.get("número", row.get("numero", ""))
                        cp = row.get("código_postal", row.get("codigo_postal", ""))
                        parts = [p for p in [vial, num] if p]
                        if cp:
                            parts.append(f"{cp} Madrid")
                        addr = " ".join(parts)
                    district = row.get("distrito", "")
                    sensors[sid] = {
                        "lat": round(lat, 6),
                        "lng": round(lng, 6),
                        "address": addr or sid,
                        "district": district,
                        "monthly": defaultdict(int),
                    }
                sensors[sid]["monthly"][ym] += count
                n += 1
            print(f"    {csv_path.parent.name}/{csv_path.name}: {n:,} rows")

    for s in sensors.values():
        s["monthly"] = dict(sorted(s["monthly"].items()))
    return sensors


def load_station_locations():
    """Load permanent traffic station locations from reference file."""
    loc_file = (
        DATA
        / "trafico"
        / "aforos-trafico-permanentes"
        / "other"
        / "300233-110-aforo-trafico-permanentes-csv.csv"
    )
    stations = {}
    if not loc_file.exists():
        print(f"  Warning: location file not found: {loc_file}")
        return stations

    with open(loc_file, encoding="latin-1", newline="") as f:
        reader = csv.reader(f, delimiter=";")
        next(reader, None)  # skip header
        for row in reader:
            if len(row) < 4:
                continue
            try:
                num = int(row[0].strip())
            except ValueError:
                continue
            name = row[1].strip()
            lat = parse_coord(row[2])
            lng = parse_coord(row[3])
            if valid_madrid(lat, lng):
                stations[num] = {"name": name, "lat": round(lat, 6), "lng": round(lng, 6)}

    print(f"  Loaded {len(stations)} station locations")
    return stations


def parse_trafico_perm():
    """Parse permanent traffic counter data."""
    stations = load_station_locations()
    base_dir = DATA / "trafico" / "aforos-trafico-permanentes"

    agg = defaultdict(lambda: defaultdict(int))  # station_num → {ym → count}

    if not base_dir.exists():
        print(f"  Warning: {base_dir} not found")
        return {}

    for year_dir in sorted(base_dir.iterdir()):
        if not year_dir.is_dir() or year_dir.name == "other":
            continue
        for csv_path in year_dir.glob("*.csv"):
            n = 0
            for row in iter_rows(csv_path):
                code = row.get("fest", "").strip()
                if not code.upper().startswith("ES"):
                    continue
                try:
                    snum = int(code[2:])
                except ValueError:
                    continue
                ym = parse_ym(row.get("fdia", ""))
                if not ym:
                    continue
                total = sum(safe_int(row.get(f"hor{i}", "")) for i in range(1, 13))
                if total > 0:
                    agg[snum][ym] += total
                    n += 1
            if n:
                print(f"    {year_dir.name}/{csv_path.name}: {n:,} rows")

    sensors = {}
    for num, monthly in agg.items():
        if num not in stations:
            continue
        loc = stations[num]
        sid = f"ES{num:02d}"
        sensors[sid] = {
            "lat": loc["lat"],
            "lng": loc["lng"],
            "address": loc["name"],
            "district": "",
            "monthly": dict(sorted(monthly.items())),
        }
    return sensors


def parse_trafico_noperm():
    """Parse non-permanent traffic counter time-series data."""
    base_dir = DATA / "trafico" / "aforos-no-permanentes"

    if not base_dir.exists():
        print(f"  Warning: {base_dir} not found")
        return {}

    # Load metadata for address lookup
    meta = {}  # codigo → name
    for year_dir in sorted(base_dir.iterdir()):
        if not year_dir.is_dir():
            continue
        for csv_path in year_dir.glob("*.csv"):
            enc = detect_encoding(csv_path)
            with open(csv_path, encoding=enc) as f:
                hdr = f.readline().lower()
            if "total" in hdr:
                continue  # time-series, skip
            for row in iter_rows(csv_path):
                codigo = row.get("codigo", "").strip()
                name = (row.get("nombre cruce", "") or row.get("nombre_cruce", "")).strip()
                tramo = row.get("tramo", "").strip()
                if codigo and name:
                    label = name
                    if tramo:
                        label += f" ({tramo})"
                    meta[codigo] = label

    print(f"  Loaded {len(meta)} metadata entries for no-permanentes")

    # Parse time-series files
    tmp = defaultdict(lambda: {"lat": None, "lng": None, "monthly": defaultdict(int), "dates": set()})

    for year_dir in sorted(base_dir.iterdir()):
        if not year_dir.is_dir():
            continue
        for csv_path in year_dir.glob("*.csv"):
            enc = detect_encoding(csv_path)
            with open(csv_path, encoding=enc) as f:
                hdr = f.readline().lower()
            if "total" not in hdr:
                continue  # metadata, skip

            n = 0
            for row in iter_rows(csv_path):
                codigo = row.get("codigo", "").strip()
                if not codigo:
                    continue
                total = safe_int(row.get("total", ""))
                if total <= 0:
                    continue
                fecha = row.get("fecha", "")
                ym = parse_ym(fecha)
                if not ym:
                    continue

                sd = tmp[codigo]
                if sd["lat"] is None:
                    lat = parse_coord(row.get("latitud", ""))
                    lng = parse_coord(row.get("longitud", ""))
                    if not valid_madrid(lat, lng):
                        continue
                    sd["lat"] = round(lat, 6)
                    sd["lng"] = round(lng, 6)

                sd["monthly"][ym] += total
                date_part = fecha.split(" ")[0].split("T")[0]
                sd["dates"].add(date_part)
                n += 1
            print(f"    {year_dir.name}/{csv_path.name}: {n:,} rows")

    # Filter: ≥30 unique dates (excludes very short-term sensors)
    sensors = {}
    skipped = 0
    for codigo, sd in tmp.items():
        if len(sd["dates"]) < 30 or sd["lat"] is None:
            skipped += 1
            continue
        name = meta.get(codigo, f"Sensor {codigo}")
        sensors[f"NP_{codigo}"] = {
            "lat": sd["lat"],
            "lng": sd["lng"],
            "address": name,
            "district": "",
            "monthly": dict(sorted(sd["monthly"].items())),
        }
    print(f"  No-permanentes: {len(sensors)} sensors kept, {skipped} filtered out")
    return sensors


# ── HTML Generation ────────────────────────────────────────────────────────────

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="#1a1a2e">
<link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'><circle cx='32' cy='32' r='30' fill='%23457b9d'/><g fill='%23fff'><circle cx='32' cy='18' r='6'/><path d='M24 28h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-4v10a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2V44h-4a2 2 0 0 1-2-2V30a2 2 0 0 1 2-2z'/></g></svg>" type="image/svg+xml">
<link rel="apple-touch-icon" href="favicon.svg">
<link rel="manifest" href="manifest.json">
<title>Cu&aacute;nta gente pasa por cada calle de Madrid — Mapa de aforo peatonal, bicicletas y tr&aacute;fico</title>
<meta name="description" content="Descubre cu&aacute;nta gente pasa por las calles y zonas de Madrid. Mapa interactivo con datos reales de aforo: peatones, bicicletas y veh&iacute;culos por calle, mes y a&ntilde;o (2018–2025). Datos abiertos del Ayuntamiento.">
<meta name="keywords" content="cu&aacute;nta gente pasa por Gran V&iacute;a Madrid, aforo peatonal Madrid, calles m&aacute;s transitadas Madrid, tr&aacute;nsito de personas Madrid, conteo peatones Madrid, zonas m&aacute;s concurridas Madrid, bicicletas por calle Madrid, tr&aacute;fico calles Madrid, mapa peatones Madrid, aforo calles Madrid">
<meta name="author" content="datos-madrid">
<meta name="robots" content="index, follow">
<link rel="canonical" href="https://balalofernandez.github.io/cuanta-gente-pasa-por-madrid/">
<meta property="og:title" content="&iquest;Cu&aacute;nta gente pasa por cada calle de Madrid?">
<meta property="og:description" content="Mapa interactivo con datos reales de aforo: cu&aacute;ntos peatones, bicicletas y veh&iacute;culos pasan por cada calle de Madrid, mes a mes (2018–2025).">
<meta property="og:type" content="website">
<meta property="og:locale" content="es_ES">
<meta property="og:url" content="https://balalofernandez.github.io/cuanta-gente-pasa-por-madrid/">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="Cu&aacute;nta gente pasa por cada calle de Madrid">
<meta name="twitter:description" content="Mapa con datos reales de aforo peatonal, bicicletas y tr&aacute;fico en las calles de Madrid (2018–2025).">
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "WebApplication",
  "name": "\u00bfCu\u00e1nta gente pasa por cada calle de Madrid?",
  "description": "Mapa interactivo con datos reales de aforo peatonal, bicicletas y tr\u00e1fico en las calles de Madrid. Consulta cu\u00e1ntas personas, bicis y veh\u00edculos pasan por cada zona, mes a mes (2018\u20132025).",
  "url": "https://balalofernandez.github.io/cuanta-gente-pasa-por-madrid/",
  "applicationCategory": "DataVisualization",
  "operatingSystem": "Web",
  "inLanguage": "es",
  "isAccessibleForFree": true,
  "creator": {
    "@type": "Organization",
    "name": "Ayuntamiento de Madrid",
    "url": "https://datos.madrid.es"
  },
  "about": {
    "@type": "Dataset",
    "name": "Aforos de peatones, bicicletas y tr\u00e1fico en calles de Madrid",
    "description": "Datos mensuales de cu\u00e1nta gente, bicicletas y veh\u00edculos pasan por las principales calles y zonas de Madrid.",
    "temporalCoverage": "2018/2025",
    "spatialCoverage": {
      "@type": "Place",
      "name": "Madrid, Espa\u00f1a"
    },
    "license": "https://datos.madrid.es/portal/site/egob/menuitem.3efdb29b813ad8241e830cc2a8a409a0/?vgnextoid=108804d4aab90410VgnVCM100000171f5a0aRCRD"
  }
}
</script>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css" />
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css" />
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; overflow: hidden; height: 100vh; display: flex; flex-direction: column; }

  #header {
    height: 52px; background: #1a1a2e; color: #fff;
    display: flex; align-items: center; justify-content: space-between;
    padding: 0 20px; flex-shrink: 0; z-index: 800;
  }
  #header h1 { font-size: 1.1rem; font-weight: 600; }
  #header .stats { font-size: 0.82rem; color: #a8dadc; }
  #header .stats span { font-weight: 600; }
  #header .stats .n-sensors { color: #e63946; }
  #header .stats .n-count { color: #f4a261; }

  #controls {
    height: 44px; background: #f8f8f8; border-bottom: 1px solid #e0e0e0;
    display: flex; align-items: center; justify-content: space-between;
    padding: 0 16px; flex-shrink: 0; z-index: 800; gap: 12px;
  }
  .cat-toggles { display: flex; gap: 14px; }
  .cat-toggle { display: flex; align-items: center; gap: 5px; cursor: pointer; font-size: 0.85rem; user-select: none; }
  .cat-toggle input { display: none; }
  .cat-dot {
    width: 14px; height: 14px; border-radius: 50%; border: 2px solid;
    transition: background 0.15s;
  }
  .cat-toggle input:checked + .cat-dot { background: var(--cat-color); }
  .cat-toggle input:not(:checked) + .cat-dot { background: transparent; }

  .year-pills { display: flex; gap: 4px; flex-wrap: wrap; }
  .year-pill {
    padding: 4px 10px; border-radius: 12px; border: 1px solid #ccc;
    background: #fff; font-size: 0.78rem; cursor: pointer; transition: all 0.15s;
  }
  .year-pill:hover { border-color: #888; }
  .year-pill.active { background: #1a1a2e; color: #fff; border-color: #1a1a2e; }

  #main { display: flex; flex: 1; position: relative; overflow: hidden; }
  #map { flex: 1; z-index: 1; }

  #panel {
    width: 420px; background: #fff; border-left: 1px solid #e0e0e0;
    overflow-y: auto; transform: translateX(100%);
    transition: transform 0.3s ease; position: absolute;
    right: 0; top: 0; bottom: 0; z-index: 700;
    box-shadow: -2px 0 12px rgba(0,0,0,0.1);
  }
  #panel.open { transform: translateX(0); }

  .panel-header {
    color: #fff; padding: 16px 20px;
    display: flex; align-items: center; justify-content: space-between;
    position: sticky; top: 0; z-index: 1;
  }
  .panel-header h2 { font-size: 1rem; font-weight: 600; }
  .close-btn {
    background: none; border: none; color: rgba(255,255,255,0.8); font-size: 1.4rem;
    cursor: pointer; padding: 4px 8px; border-radius: 4px;
    transition: background 0.15s;
  }
  .close-btn:hover { background: rgba(255,255,255,0.15); }

  .panel-body { padding: 20px; }
  .info-row { margin-bottom: 12px; }
  .info-row label { font-size: 0.75rem; color: #888; text-transform: uppercase; letter-spacing: 0.5px; display: block; margin-bottom: 2px; }
  .info-row .value { font-size: 0.95rem; color: #333; }
  .info-row .value.small { font-size: 0.82rem; color: #666; }

  .section-title {
    font-size: 0.8rem; text-transform: uppercase;
    letter-spacing: 0.5px; margin: 24px 0 12px; padding-bottom: 6px;
    border-bottom: 2px solid; font-weight: 600;
  }

  .month-table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
  .month-table th { text-align: left; color: #888; font-weight: 500; padding: 5px 8px; font-size: 0.76rem; text-transform: uppercase; }
  .month-table td { padding: 5px 8px; border-top: 1px solid #f0f0f0; }
  .month-table td.num { text-align: right; font-variant-numeric: tabular-nums; font-weight: 500; }
  .month-table tr.total-row td { border-top: 2px solid #333; font-weight: 700; }

  .chart-container { margin-top: 16px; position: relative; height: 220px; }

  /* Cluster colors per category */
  .mc-peatones { background: rgba(69,123,157,0.35); }
  .mc-peatones div { background: rgba(69,123,157,0.75); color: #fff; font-size: 12px; font-weight: 600;
    width: 32px; height: 32px; margin-left: 4px; margin-top: 4px; text-align: center; border-radius: 50%; line-height: 32px; }
  .mc-bicicletas { background: rgba(42,157,143,0.35); }
  .mc-bicicletas div { background: rgba(42,157,143,0.75); color: #fff; font-size: 12px; font-weight: 600;
    width: 32px; height: 32px; margin-left: 4px; margin-top: 4px; text-align: center; border-radius: 50%; line-height: 32px; }
  .mc-trafico { background: rgba(231,111,81,0.35); }
  .mc-trafico div { background: rgba(231,111,81,0.75); color: #fff; font-size: 12px; font-weight: 600;
    width: 32px; height: 32px; margin-left: 4px; margin-top: 4px; text-align: center; border-radius: 50%; line-height: 32px; }

  @media (max-width: 800px) { #panel { width: 100%; } }
</style>
</head>
<body>

<header id="header">
  <h1>&iquest;Cu&aacute;nta gente pasa por las calles de Madrid?</h1>
  <div class="stats" id="stats" aria-live="polite"></div>
</header>

<nav id="controls" aria-label="Filtros de datos">
  <div class="cat-toggles">
    <label class="cat-toggle" style="--cat-color:#457b9d">
      <input type="checkbox" checked data-cat="peatones" aria-label="Mostrar peatones"><span class="cat-dot" style="border-color:#457b9d"></span> Peatones
    </label>
    <label class="cat-toggle" style="--cat-color:#2a9d8f">
      <input type="checkbox" checked data-cat="bicicletas" aria-label="Mostrar bicicletas"><span class="cat-dot" style="border-color:#2a9d8f"></span> Bicicletas
    </label>
    <label class="cat-toggle" style="--cat-color:#e76f51">
      <input type="checkbox" data-cat="trafico" aria-label="Mostrar veh&iacute;culos"><span class="cat-dot" style="border-color:#e76f51"></span> Veh&iacute;culos
    </label>
  </div>
  <div class="year-pills" id="year-pills" role="group" aria-label="Selecci&oacute;n de a&ntilde;o"></div>
</nav>

<main id="main">
  <div id="map" role="application" aria-label="Mapa de aforo peatonal y tr&aacute;fico en calles de Madrid"></div>
  <aside id="panel" aria-label="Datos de aforo del punto seleccionado">
    <div class="panel-header" id="panel-header">
      <h2 id="panel-title">Sensor</h2>
      <button class="close-btn" id="close-panel" aria-label="Cerrar panel">&times;</button>
    </div>
    <div class="panel-body">
      <div class="info-row"><label>Punto de medici&oacute;n</label><div class="value" id="info-id"></div></div>
      <div class="info-row"><label>Calle / ubicaci&oacute;n</label><div class="value" id="info-address"></div></div>
      <div class="info-row"><label>Distrito</label><div class="value" id="info-district"></div></div>
      <div class="info-row"><label>A&ntilde;os con datos</label><div class="value small" id="info-years"></div></div>
      <div class="section-title" id="section-counts">&iquest;Cu&aacute;nta gente pasa al mes?</div>
      <table class="month-table" aria-label="Aforo mensual en este punto">
        <thead><tr><th>Mes</th><th style="text-align:right">Total</th></tr></thead>
        <tbody id="month-tbody"></tbody>
      </table>
      <div class="section-title" id="section-chart">Evoluci&oacute;n en el tiempo</div>
      <div class="chart-container"><canvas id="month-chart" aria-label="Gr&aacute;fico de evoluci&oacute;n del aforo en el tiempo"></canvas></div>
    </div>
  </aside>
  <noscript>
    <p style="padding:2rem;text-align:center;font-size:1.1rem;">
      Este mapa interactivo requiere JavaScript para funcionar.
      Activa JavaScript en tu navegador para consultar cu&aacute;nta gente pasa por las calles de Madrid.
    </p>
  </noscript>
</main>

<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4"></script>
<script>
(function() {
  'use strict';

  // ── Embedded data ──
  const DATA = __DATA_JSON__;

  // ── Constants ──
  const CATS = {
    peatones:   { color: '#457b9d', panelBg: '#1a3a5c', label: 'Peatones' },
    bicicletas: { color: '#2a9d8f', panelBg: '#1a4a3c', label: 'Bicicletas' },
    trafico:    { color: '#e76f51', panelBg: '#5c2a1a', label: 'Vehículos' }
  };
  const MES = ['Ene','Feb','Mar','Abr','May','Jun','Jul','Ago','Sep','Oct','Nov','Dic'];
  const MES_FULL = ['Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre'];
  const fmt = n => n != null ? n.toLocaleString('es-ES') : '—';

  // ── State ──
  let selectedYear = 'todos';
  let selectedMarker = null;
  let selectedSensorId = null;
  let selectedCat = null;
  let chart = null;

  // ── Compute available years ──
  const allYears = new Set();
  for (const cat of Object.keys(CATS)) {
    if (!DATA[cat]) continue;
    for (const s of Object.values(DATA[cat])) {
      for (const ym of Object.keys(s.monthly)) allYears.add(ym.slice(0, 4));
    }
  }
  const years = Array.from(allYears).sort();

  // ── Year pills ──
  const pillBox = document.getElementById('year-pills');
  const todosBtn = document.createElement('button');
  todosBtn.className = 'year-pill active';
  todosBtn.dataset.year = 'todos';
  todosBtn.textContent = 'Todos';
  pillBox.appendChild(todosBtn);
  for (const y of years) {
    const b = document.createElement('button');
    b.className = 'year-pill';
    b.dataset.year = y;
    b.textContent = y;
    pillBox.appendChild(b);
  }

  pillBox.addEventListener('click', e => {
    const btn = e.target.closest('.year-pill');
    if (!btn) return;
    pillBox.querySelector('.active').classList.remove('active');
    btn.classList.add('active');
    selectedYear = btn.dataset.year;
    updateStats();
    if (selectedSensorId) refreshPanel();
  });

  // ── Map ──
  const map = L.map('map', { zoomControl: true }).setView([40.42, -3.70], 13);
  L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png', {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OSM</a> &copy; <a href="https://carto.com/">CARTO</a>',
    maxZoom: 19
  }).addTo(map);

  // ── Cluster groups ──
  const clusters = {};
  const markerMap = {};

  function makeClusterGroup(cat) {
    return L.markerClusterGroup({
      maxClusterRadius: 45,
      spiderfyOnMaxZoom: true,
      showCoverageOnHover: false,
      iconCreateFunction: function(cluster) {
        const n = cluster.getChildCount();
        const sz = n < 10 ? 36 : n < 30 ? 42 : 48;
        const inner = sz - 8;
        return L.divIcon({
          html: '<div>' + n + '</div>',
          className: 'mc-' + cat,
          iconSize: L.point(sz, sz)
        });
      }
    });
  }

  for (const cat of Object.keys(CATS)) {
    clusters[cat] = makeClusterGroup(cat);
    if (!DATA[cat]) continue;

    const catColor = CATS[cat].color;
    for (const [id, s] of Object.entries(DATA[cat])) {
      const marker = L.circleMarker([s.lat, s.lng], {
        radius: 8, fillColor: catColor, color: '#fff', weight: 2, opacity: 1, fillOpacity: 0.85
      });
      const shortId = id.replace('PERM_', '').replace(/_PM0\d/, '');
      marker.bindTooltip('<strong>' + shortId + '</strong><br>' + (s.address || '').substring(0, 60),
        { direction: 'top', offset: [0, -8] });
      marker.on('click', () => selectSensor(cat, id, marker));
      markerMap[cat + ':' + id] = marker;
      clusters[cat].addLayer(marker);
    }
  }

  // Default: peatones + bicicletas ON, trafico OFF
  map.addLayer(clusters.peatones);
  map.addLayer(clusters.bicicletas);

  // ── Category toggles ──
  document.querySelectorAll('.cat-toggle input').forEach(cb => {
    cb.addEventListener('change', () => {
      const cat = cb.dataset.cat;
      if (cb.checked) map.addLayer(clusters[cat]);
      else map.removeLayer(clusters[cat]);
      updateStats();
    });
  });

  // ── Sensor selection ──
  function selectSensor(cat, id, marker) {
    // Deselect previous
    if (selectedMarker) {
      const prevColor = CATS[selectedCat].color;
      selectedMarker.setStyle({ fillColor: prevColor, color: '#fff', radius: 8 });
    }
    // Select new
    selectedCat = cat;
    selectedSensorId = id;
    selectedMarker = marker;
    marker.setStyle({ fillColor: '#e63946', color: '#c1121f', radius: 11, fillOpacity: 0.95 });
    openPanel();
  }

  // ── Panel ──
  function openPanel() {
    const cat = selectedCat;
    const id = selectedSensorId;
    const s = DATA[cat][id];
    const panel = document.getElementById('panel');
    const catInfo = CATS[cat];

    document.getElementById('panel-header').style.background = catInfo.panelBg;
    document.getElementById('panel-title').textContent = catInfo.label + ': ' + id.replace('PERM_', '');
    document.getElementById('info-id').textContent = id;
    document.getElementById('info-address').textContent = s.address || '—';
    document.getElementById('info-district').textContent = s.district || '—';

    const sYears = [...new Set(Object.keys(s.monthly).map(ym => ym.slice(0, 4)))].sort();
    document.getElementById('info-years').textContent = sYears.join(', ');

    const secColor = catInfo.color;
    document.getElementById('section-counts').style.borderBottomColor = secColor;
    document.getElementById('section-counts').style.color = catInfo.panelBg;
    document.getElementById('section-chart').style.borderBottomColor = secColor;
    document.getElementById('section-chart').style.color = catInfo.panelBg;

    refreshPanel();
    panel.classList.add('open');
    setTimeout(() => map.invalidateSize(), 350);
  }

  function refreshPanel() {
    const s = DATA[selectedCat][selectedSensorId];
    const monthly = filterMonthly(s.monthly);
    renderTable(monthly);
    renderChart(monthly);
  }

  function filterMonthly(monthly) {
    if (selectedYear === 'todos') return monthly;
    const filtered = {};
    for (const [ym, v] of Object.entries(monthly)) {
      if (ym.startsWith(selectedYear)) filtered[ym] = v;
    }
    return filtered;
  }

  function renderTable(monthly) {
    const tbody = document.getElementById('month-tbody');
    tbody.innerHTML = '';
    const keys = Object.keys(monthly).sort();
    let total = 0;
    for (const ym of keys) {
      const v = monthly[ym];
      total += v;
      const [y, m] = ym.split('-');
      const label = MES_FULL[parseInt(m, 10) - 1] + ' ' + y;
      const tr = document.createElement('tr');
      tr.innerHTML = '<td>' + label + '</td><td class="num">' + fmt(v) + '</td>';
      tbody.appendChild(tr);
    }
    const tr = document.createElement('tr');
    tr.className = 'total-row';
    tr.innerHTML = '<td>Total</td><td class="num">' + fmt(total) + '</td>';
    tbody.appendChild(tr);
  }

  function renderChart(monthly) {
    const canvas = document.getElementById('month-chart');
    if (chart) chart.destroy();

    const catColor = CATS[selectedCat].color;
    const keys = Object.keys(monthly).sort();

    if (selectedYear !== 'todos') {
      // Bar chart: 12 month slots
      const data = new Array(12).fill(null);
      for (const ym of keys) {
        const mi = parseInt(ym.split('-')[1], 10) - 1;
        data[mi] = monthly[ym];
      }
      chart = new Chart(canvas, {
        type: 'bar',
        data: {
          labels: MES,
          datasets: [{ data, backgroundColor: catColor + 'cc', borderColor: catColor, borderWidth: 1, borderRadius: 3 }]
        },
        options: chartOpts(false)
      });
    } else {
      // Line chart: continuous timeline
      const labels = keys.map(ym => {
        const [y, m] = ym.split('-');
        return MES[parseInt(m, 10) - 1] + ' ' + y.slice(2);
      });
      const data = keys.map(k => monthly[k]);
      chart = new Chart(canvas, {
        type: 'line',
        data: {
          labels,
          datasets: [{
            data,
            borderColor: catColor,
            backgroundColor: catColor + '22',
            fill: true, tension: 0.3,
            pointBackgroundColor: catColor,
            pointRadius: keys.length > 36 ? 1 : 4,
            pointHoverRadius: 5,
            borderWidth: 2
          }]
        },
        options: chartOpts(true)
      });
    }
  }

  function chartOpts(isLine) {
    return {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: ctx => fmt(ctx.parsed.y) } }
      },
      scales: {
        y: {
          beginAtZero: true,
          ticks: { callback: v => v >= 1e6 ? (v/1e6).toFixed(1)+'M' : v >= 1e3 ? (v/1e3).toFixed(0)+'K' : v },
          grid: { color: 'rgba(0,0,0,0.06)' }
        },
        x: {
          grid: { display: false },
          ticks: isLine ? { maxTicksLimit: 12, maxRotation: 45 } : {}
        }
      }
    };
  }

  document.getElementById('close-panel').addEventListener('click', () => {
    document.getElementById('panel').classList.remove('open');
    if (selectedMarker) {
      selectedMarker.setStyle({ fillColor: CATS[selectedCat].color, color: '#fff', radius: 8, fillOpacity: 0.85 });
      selectedMarker = null;
      selectedSensorId = null;
      selectedCat = null;
    }
    setTimeout(() => map.invalidateSize(), 350);
  });

  // ── Stats ──
  function updateStats() {
    let sensors = 0, total = 0;
    const activeCats = [];
    document.querySelectorAll('.cat-toggle input').forEach(cb => {
      if (cb.checked) activeCats.push(cb.dataset.cat);
    });

    for (const cat of activeCats) {
      if (!DATA[cat]) continue;
      for (const s of Object.values(DATA[cat])) {
        let hasCounts = false;
        for (const [ym, v] of Object.entries(s.monthly)) {
          if (selectedYear !== 'todos' && !ym.startsWith(selectedYear)) continue;
          total += v;
          hasCounts = true;
        }
        if (hasCounts) sensors++;
      }
    }

    const label = activeCats.length === 1 ? CATS[activeCats[0]].label.toLowerCase() : 'personas, bicis y veh\u00edculos';
    document.getElementById('stats').innerHTML =
      '<span class="n-sensors">' + fmt(sensors) + '</span> puntos de aforo &middot; ' +
      '<span class="n-count">' + fmt(total) + '</span> ' + label + ' registrados' +
      (selectedYear !== 'todos' ? ' en ' + selectedYear : '');
  }

  updateStats();
})();
</script>
<!-- Datos de aforo: Portal de datos abiertos del Ayuntamiento de Madrid — https://datos.madrid.es -->
</body>
</html>"""


def generate_html(peatones, bicicletas, trafico):
    """Generate self-contained HTML with embedded JSON data."""
    data = {"peatones": peatones, "bicicletas": bicicletas, "trafico": trafico}
    json_str = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return HTML_TEMPLATE.replace("__DATA_JSON__", json_str)


def main():
    print("=== Parsing peatones ===")
    peatones = parse_peatones_bicicletas("peatones")
    print(f"  → {len(peatones)} sensors\n")

    print("=== Parsing bicicletas ===")
    bicicletas = parse_peatones_bicicletas("bicicletas")
    print(f"  → {len(bicicletas)} sensors\n")

    print("=== Parsing tráfico permanentes ===")
    trafico_perm = parse_trafico_perm()
    print(f"  → {len(trafico_perm)} stations\n")

    print("=== Parsing tráfico no-permanentes ===")
    trafico_noperm = parse_trafico_noperm()
    print(f"  → {len(trafico_noperm)} sensors\n")

    trafico = {**trafico_perm, **trafico_noperm}
    print(f"=== Total tráfico: {len(trafico)} sensors ===\n")

    total = len(peatones) + len(bicicletas) + len(trafico)
    print(f"Total sensors across all categories: {total}")

    html = generate_html(peatones, bicicletas, trafico)
    out = BASE / "index.html"
    out.write_text(html, encoding="utf-8")
    print(f"\nGenerated {out} ({len(html):,} bytes)")


if __name__ == "__main__":
    main()
