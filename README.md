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

Las unidades de `deploy/systemd/` conservan los horarios de las 06:23 y 08:00 en `Atlantic/Canary`. El servicio toma el mismo bloqueo en ambos horarios, parte de un clon temporal del último `main` y publica los dos JSON de JAE en un único commit mediante un push normal. Un avance concurrente de `main` rechaza el push. El siguiente arranque parte del nuevo `main`.

El servicio usa una deploy key SSH con escritura limitada a este repositorio. La clave privada reside en el VPS y systemd la entrega con `LoadCredential=`. El cliente verifica la clave pública de servidor de GitHub con `deploy/ssh/github_known_hosts`.

GitHub Actions sigue siendo el único escritor programado mientras se verifica la descarga y la publicación desde el VPS. La activación, recuperación, registros y custodia de la credencial se describen en el [manual operativo de vps-admin](https://github.com/amarconavarro/vps-admin/blob/main/docs/LICITACIONES-TC.md).

La PCSP está devolviendo «Request Rejected» a las descargas automáticas. Usa archivos válidos locales para verificar cambios mientras está pendiente la respuesta de la plataforma.

- [Perfil oficial de contratante](https://contrataciondelestado.es/wps/poc?uri=deeplink:perfilContratante&idBp=gwHbdMZ49t4%3D)
- [Datos abiertos de la PCSP](https://contrataciondelestado.es/wps/portal/plataforma/datos_abiertos)
