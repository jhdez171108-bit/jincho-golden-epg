# JINCHO Sport EPG (JINCHO GOLDEN EPG)

Sistema independiente de guía electrónica de programación (EPG) para los canales del M3U de
JINCHO Sport. Recopila programación de fuentes gratuitas, la identifica contra los canales del
M3U, la guarda en SQLite, genera XMLTV y publica una API JSON ligera para la app Roku.

## Arranque rápido

```powershell
py -m pip install -r requirements.txt
py -m backend.cli refresh          # M3U -> proveedores -> identificación -> SQLite -> output/
py -m backend.cli serve --port 8090  # API + panel web (http://localhost:8090)
py -m backend.cli scheduler        # refresco automático (cada 6 h, configurable)
```

Pruebas: `py -m pytest -q tests`

## Estructura

| Ruta | Contenido |
| --- | --- |
| `backend/app.py` | Aplicación FastAPI (API + panel web). |
| `backend/cli.py` | Comandos: `refresh`, `serve`, `scheduler`. |
| `api/routes.py` | Endpoints REST para Roku y administración. |
| `parsers/m3u.py` | Lector de M3U/M3U8 (tvg-id, tvg-name, tvg-logo, group-title, URL; agrupa servidores). |
| `parsers/xmltv.py` | Lector/escritor XMLTV (horarios en UTC; salida con zona de Managua). |
| `parsers/matching.py` | Identificación de canales: tvg-id exacto → nombre normalizado → similitud (con revisión de ambigüedad y preferencia por país). |
| `providers/iptv_epg.py` | Proveedor iptv-epg.org (XMLTV por país, `.xml.gz`). |
| `providers/manager.py` | Motor multifuente: prioridades, respaldo, unión y eliminación de duplicados. |
| `database/db.py` | SQLite: canales, mapeo, programas, estado de proveedores, historial de refrescos. |
| `scheduler/refresh.py` | Pipeline completo y exportación de archivos. |
| `config/sources.json` | M3U, proveedores, países, caché y frecuencias. |
| `output/` | `epg.xml`, `epg.xml.gz`, `channels.xml`, `channel_mapping.json`, `providers_status.json`. |
| `frontend/index.html` | Panel web (negro/dorado): métricas, canales, ahora/siguiente, guía de hoy. |
| `tests/test_pipeline.py` | 7 pruebas: M3U, XMLTV, zonas horarias, matching, respaldo, SQLite, extremo a extremo y API. |

## Proveedores verificados

| Proveedor | URL | Estado |
| --- | --- | --- |
| iptv-epg.org | `https://iptv-epg.org/files/epg-{cc}.xml.gz` (cc = ni, mx, es, ar, co, cr, gt, hn, sv, pa, do, cl, pe, ve, br, us) | Activo, gratuito, sin clave. El XMLTV de EE. UU. (~64 MB gz) se lee en streaming (iterparse) y se filtra por ventana de fechas. |

Para añadir otro proveedor: crear una clase con método `fetch()` que devuelva `ProviderResult`
(ver `providers/base.py`) y agregarla en `build_providers()` de `scheduler/refresh.py`.

## API (para Roku)

| Método | Ruta | Descripción |
| --- | --- | --- |
| GET | `/api/roku/channels` | Canales del M3U (id, nombre, grupo, logo, url, servidores, `epg` sí/no). |
| GET | `/api/roku/now` | Programa actual y siguiente por canal. |
| GET | `/api/roku/channels/{id}/now` | Ahora, siguiente y próximos 8 de un canal. |
| GET | `/api/roku/guide?day=YYYY-MM-DD&channel_id=` | Guía del día (zona America/Managua). |
| GET | /api/roku/sports?day=YYYY-MM-DD | Programas deportivos del día. |
| GET | /api/roku/match?home=..&away=..&hours=8 | Canales cuya programación actual/próxima menciona a ambos equipos (para ponerlos primero en VER CANALES). |
| GET | `/api/admin/stats` | Métricas e historial de refrescos. |
| GET | `/api/admin/mapping` | Mapeo canal M3U → canal XMLTV. |
| POST | `/api/admin/refresh` | Fuerza un refresco completo. |
| GET | `/api/health` | Estado. |

Horarios: se guardan en UTC (`*_utc`) y se devuelven en hora local (`start_local`, `start_hm`) de
America/Managua.

## Datos y resultados de la última ejecución

- M3U: `JinchoSport-ROKU/data/source/lista-jincho-esport.m3u` (152 canales).
- EPG: 1 772 canales XMLTV, 1 236 programas útiles en la ventana (-1 día / +8 días).
- Canales identificados: 66 de 152 (con `us` activado y variantes de nombre "MX - ESPN" -> "ESPN"). Antes: 14 de 152 (los feeds latinoamericanos de ESPN/Fox/TUDN/DAZN no están en
  los XMLTV por país de iptv-epg.org; sí están Fox Sports SV, TNT Sports CL, TyC Sports AR,
  Telefórmula MX, Teledeporte ES, Eurosport ES, DIRECTV Sports CL y otros).

## Limitaciones actuales y siguientes pasos

- Cobertura parcial: añadir más proveedores (iptv-org grabber por sitio, guías de ESPN/DAZN/TUDN)
  y activar `us` en `config/sources.json` (requiere más RAM: el XMLTV de EE. UU. es grande).
- `channel_mapping.json` puede editarse a mano; `refresh` lo regenera (pendiente: fusionar
  overrides manuales antes de regenerar).
- El calendario deportivo propio (LaLiga, Premier, etc.) sigue viniendo de OpenUncensored Sports API;
  `/api/roku/sports` filtra los programas deportivos del EPG.

## Publicacion estatica (sin depender de una PC)

El workflow `.github/workflows/publish.yml` corre cada 6 h (y a mano con *workflow_dispatch*):
instala dependencias, ejecuta pruebas, corre `python -m backend.cli refresh` y publica en GitHub Pages:

- `https://jhdez171108-bit.github.io/jincho-golden-epg/api/roku/programmes.json` (JSON ligero para Roku: ventana -1 h / +10 h)
- `.../channel_mapping.json`, `.../providers_status.json`, `.../epg.xml.gz`, `.../channels.xml`
- `.../index.html` (panel basico)

La app Roku lee `pkg:/data/epg.json` → `"base": "https://jhdez171108-bit.github.io/jincho-golden-epg"`.
`taskEpg` (ApiTask.brs) descarga `api/roku/programmes.json` y empareja los nombres de los equipos
en el propio Roku (tokens normalizados); `onTaskEpg` (MainScene.brs) pone primero esos canales en
VER CANALES y muestra `EN TV AHORA: <canal>` si el programa esta al aire.

El servidor local (`py -m backend.cli serve`) y el `scheduler` quedan solo como herramientas de
desarrollo/panel; ya no son necesarios para el Roku.