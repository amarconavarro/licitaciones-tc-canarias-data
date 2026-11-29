# Trabajo desde VPS-OVH

Aplica la [política de control de versiones de vps-admin](https://github.com/amarconavarro/vps-admin/blob/main/AGENTS.md#control-de-versiones) a este repositorio.

- Para cambios de código, scripts, configuración versionada o documentación, ejecuta las verificaciones correspondientes y realiza automáticamente el commit y el push a GitHub. Usa mensajes de commit descriptivos. Para cambios del scraper, ejecuta `python -m unittest discover -s tests -v`.
- Incorpora a `main` los cambios ordinarios implementados y probados si los permisos y reglas del repositorio lo permiten. La autorización permanente de VPS-OVH cubre esos commits, push y merges.
- Mantén los archivos versionados del VPS sincronizados con la revisión publicada mediante el procedimiento de despliegue que corresponda al scraper. Mantén las credenciales, claves privadas, tokens y contraseñas fuera de Git.
- Usa la deploy key exclusiva del repositorio para publicar desde systemd. Usa la integración nativa de GitHub o, cuando haga falta, el procedimiento de autenticación de `vps-admin` desde Codex Cloud.
- No uses force push ni sobrescribas cambios concurrentes de GitHub Actions o de otras personas. Integra los avances remotos y verifica de nuevo antes de publicar.
- Solicita autorización antes de cambios destructivos, irreversibles o incompatibles con servicios existentes, incluido el flujo de datos que consume el Site.
- Antes de dar la tarea por terminada, comprueba que los commits están presentes en GitHub e informa de los repositorios modificados, los commits publicados y las pruebas realizadas.
