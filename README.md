# Cuánta gente pasa por las calles de Madrid

Mapa interactivo que visualiza datos de movilidad urbana de Madrid: peatones, bicicletas y tráfico rodado. Los datos provienen del [portal de datos abiertos del Ayuntamiento de Madrid](https://datos.madrid.es).

**[Ver el mapa](https://balalofernandez.github.io/cuanta-gente-pasa-por-madrid/)**

## Funcionalidades

- Mapa interactivo con clustering de marcadores (Leaflet)
- Filtros por categoría (peatones, bicicletas, vehículos) y por año (2018–2025)
- Panel lateral con detalle por sensor: tabla mensual y gráficas temporales
- Diseño responsive para móvil y escritorio

## Datos

Tres conjuntos de datos del Ayuntamiento de Madrid:

| Dataset | Años | Fuente |
|---------|------|--------|
| Aforos peatones | 2019–2024 | [datos.madrid.es/300321](https://datos.madrid.es/portal/site/egob/menuitem.c05c1f754a33a9fbe4b2e4b284f1a5a0/?vgnextoid=a191e4e463464710VgnVCM1000001d4a900aRCRD) |
| Aforos bicicletas | 2019–2024 | [datos.madrid.es/300321](https://datos.madrid.es/portal/site/egob/menuitem.c05c1f754a33a9fbe4b2e4b284f1a5a0/?vgnextoid=a191e4e463464710VgnVCM1000001d4a900aRCRD) |
| Aforos tráfico | 2018–2025 | [datos.madrid.es/300233](https://datos.madrid.es/portal/site/egob/menuitem.c05c1f754a33a9fbe4b2e4b284f1a5a0/?vgnextoid=ee941ce6ba6d3410VgnVCM1000000b205a0aRCRD) y [300209](https://datos.madrid.es/portal/site/egob/menuitem.c05c1f754a33a9fbe4b2e4b284f1a5a0/?vgnextoid=b3c41f3cf6a6c410VgnVCM2000000c205a0aRCRD) |

## Arquitectura

```
download_data.py   → Descarga CSVs desde datos.madrid.es
preprocess.py      → Parsea CSVs, agrega datos y genera index.html
index.html         → Aplicación web autocontenida (datos embebidos en JSON)
```

El resultado es un único fichero HTML sin dependencias locales (las librerías se cargan por CDN).

## Stack técnico

**Procesamiento:** Python 3.12, CSV, XML (RDF)
**Frontend:** Leaflet 1.9, Chart.js 4, MarkerCluster, vanilla JS
**Despliegue:** GitHub Actions → GitHub Pages

## Desarrollo

```bash
# Instalar dependencias (requiere uv)
uv sync

# Descargar datos desde datos.madrid.es
uv run python download_data.py

# Generar index.html
uv run python preprocess.py

# Servir localmente
python -m http.server
```

## Despliegue

Cada push a `main` ejecuta el workflow de GitHub Actions que regenera `index.html` y lo publica en GitHub Pages.

## Licencia

Datos: [Portal de datos abiertos del Ayuntamiento de Madrid](https://datos.madrid.es)
