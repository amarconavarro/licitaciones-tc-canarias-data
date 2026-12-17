# Licitaciones TC Canarias

El Site estático consulta [`data/jae.json` en `main`](https://raw.githubusercontent.com/amarconavarro/licitaciones-tc-canarias-data/main/data/jae.json) en cada carga y dispone de una copia de respaldo incluida en su despliegue. Los datos publicados llegan al Site sin desplegarlo de nuevo. El Site lee `data`, `generatedAt` y el campo `marca` por fila para resaltar cambios recientes. Conserva las vistas «Toda la JAE» y «Filtro TC».

## Fuentes y criterios

- `scripts/actualizar_jae.py` lee los ATOM incrementales de contratos ordinarios y menores. Solo incorpora expedientes de la Jefatura de Asuntos Económicos del Mando de Canarias y mantiene los criterios de año vigentes para nuevas entradas. Conserva las filas ya publicadas de años anteriores.
- `data/jae-sync.json` guarda los cursores, la huella de la primera página, los intentos programados y `lastSuccess` por fuente. Si fallan ambos horarios en una fecha anterior, se intenta recuperar con el ZIP mensual tras el siguiente fallo ATOM, como máximo una vez por fuente y día.
- `scripts/update_data.py` y `data/licitaciones-tc.json` corresponden al flujo anterior por perfil. Conservan el histórico y XML enriquecido de la vista original de Obras desde 2025 con TC como token completo o importe estrictamente superior a 40.000 €. El Site desplegado lee la salida JAE y aplica su filtro TC en el navegador.

Cada fuente mantiene su cursor. Una fuente fallida conserva su punto de lectura y la otra puede incorporar datos si termina con éxito. Si ambas fallan, se conserva el JSON publicado y se registran los intentos. Se validan la raíz ATOM, las fechas, los identificadores y los importes, y se rechazan las páginas HTML aunque la petición devuelva HTTP 200. Los ZIP deben contener miembros ATOM con entradas. Las bajas oficiales se aplican al índice activo dentro de la ventana de ingesta. Git conserva las versiones publicadas anteriores.

## Ejecución y pruebas

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

El actualizador JAE requiere Python 3 con la base de datos de zonas horarias, Git, OpenSSH, Bash, curl y `flock` para la ejecución como servicio. `lxml` se usa en el extractor anterior y sus pruebas. Las pruebas de `test_vps_pipeline.py` pasan una base publicada por un repositorio local de prueba y reproducen ATOM y ZIP preparados. La prueba funciona sin credenciales y sin peticiones a la PCSP.

```bash
STATE_DIRECTORY=/ruta/estado-escribible scripts/actualizar-vps.sh 0623 --replay /ruta/entrada /ruta/prueba.git
```

Usa un repositorio bare de prueba con `main` y los dos ficheros JSON de arranque. La entrada de reproducción admite `0-1.atom`, `1-1.atom`, páginas numeradas posteriores y `0-AAAAMM.zip` o `1-AAAAMM.zip`. El modo de reproducción publica únicamente en el repositorio local indicado.

## Operación en OVH

Las unidades de `deploy/systemd/` conservan las 06:23 y 08:00 en `Atlantic/Canary`. Ambos turnos usan el mismo bloqueo y clonan `main` una sola vez, al crear el estado persistente. Cada ejecución intenta incorporar avances de GitHub, procesa a partir del último par local de JSON y publica el resultado tanto en el directorio web del VPS como en `main`. El gemelo carga `/data/jae.json` por el mismo origen.

Si GitHub no responde, se conserva la publicación local y el commit queda pendiente para el siguiente turno. Un avance remoto de código se integra sin perder los commits de datos. Un cambio concurrente de los datos durante una caída deja ambos historiales intactos para revisión. El push nunca fuerza la rama. El código de salida 75 indica sincronización pendiente. El código 2 indica fallo de al menos una fuente cuando GitHub sí está sincronizado.

El servicio usa una deploy key SSH con escritura limitada a este repositorio. La clave privada reside en el VPS y systemd la entrega con `LoadCredential=`. El cliente verifica la clave de servidor con `deploy/ssh/github_known_hosts`. La activación y la reversión se describen en el [manual operativo de vps-admin](https://github.com/amarconavarro/vps-admin/blob/main/docs/LICITACIONES-TC.md).

- [Perfil oficial de contratante](https://contrataciondelestado.es/wps/poc?uri=deeplink:perfilContratante&idBp=gwHbdMZ49t4%3D)
- [Datos abiertos de la PCSP](https://contrataciondelestado.es/wps/portal/plataforma/datos_abiertos)

## Reanudación en el VPS

El servicio guarda progreso provisional en `$STATE_DIRECTORY/progreso/{0,1}` (ordinarias y menores). Cada intento lee la cabecera en vivo. Solo reutiliza páginas fechadas de la cadena `next` y ZIP validados. Un fichero `.part` nunca es una fuente válida. El ZIP se pide por GET, sin depender de HEAD ni del soporte de rangos. Se valida el directorio, cada CRC y cada XML antes del renombre. Se empieza por el mes abierto y se piden meses anteriores cuando los enlaces lo requieren. Tras cruzar el cursor se confirma el solape con la página precedente. El servicio descarta la caché de una fuente completada después de confirmar el par de JSON en Git local.

Se registran URL, tiempo, tamaño y extremos de página. El límite por GET ATOM es 420 s. En el VPS los presupuestos son 1.800 s por recorrido y 2.700 s para la alternativa ZIP, en paralelo entre fuentes. Con hasta 1.800 s de espera de bloqueo quedan 300 s de los 6.600 s de systemd para Git y publicación. La contingencia manual sin directorio persistente mantiene los límites de 600 y 2.100 s.

El gemelo sirve también `data/jae-sync.json`. Ambas webs presentan `lastSuccess` y `cursor` por fuente, con las fechas en `Atlantic/Canary` y los turnos fallidos desde el último éxito. Una consulta sin novedades puede cambiar la sincronización sin modificar `jae.json`.
