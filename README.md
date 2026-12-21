# Organizador de Gmail Autónomo USB (v20 / Lanzador v8)

Aplicación portátil en Python para limpiar y clasificar cuentas de Gmail desde un pendrive usando un modelo de lenguaje local (`llama-server.exe` + `.gguf`), cargando las credenciales OAuth (`client_id` / `client_secret` o archivo JSON externo) y el token de sesión únicamente en memoria RAM, sin escribir claves ni registros en el USB.

## Archivos principales

- `organizador_gmail_autonomo-v20-usb.pyw`: aplicación principal (GUI Tkinter, `DialogoOAuthRAM` y `InstalledAppFlow.from_client_config` en RAM, control de cuota Gmail API, registro en vivo con marca horaria y clasificación en dos fases).
- `crear_lanzador_exe-v8.bat`: genera `lanzador_usb_autonomo.exe` con PyInstaller sin copiar archivos OAuth desde el PC anfitrión, crea las carpetas portátiles y descarga motor y modelos en segundo plano con porcentaje real (`0–100%`) y reanudación HTTP `Range`.
- `guia_sencilla_organizador_gmail_usb_v20.pdf`: guía rápida de puesta en marcha y uso diario.
- `manual_maestro_organizador_gmail_usb_v20.pdf`: documentación técnica de arquitectura, OAuth 100% en RAM, configuración, cuota y seguridad.
- `requirements.txt`: dependencias de Python para ejecutar el script `.pyw`.

## Novedades en v20 + Lanzador v8

- **Credenciales OAuth 100% en memoria RAM (`v20`):** `DialogoOAuthRAM` permite pegar `client_id` y `client_secret` o leer un archivo JSON externo sin copiarlo a `datos_portable\`, autenticando mediante `InstalledAppFlow.from_client_config`.
- **Sin copia automática de OAuth al iniciar (`crear_lanzador_exe-v8.bat`):** eliminada `asegurar_oauth_json()`, de modo que el lanzador no mueve ni copia `gcp-oauth.keys.json` desde la raíz del USB ni desde `~/.gmail-mcp/gcp-oauth.keys.json`.
- **Limpieza al cerrar:** `cerrar_seguro()` detiene `llama-server.exe` y sus subprocesos, limpia `client_config_ram`, `pila_undo_ram` y `registro_ram`, y aplica borrado lógico en bloques de 64 KB (`flush` y `os.fsync`) como salvaguarda sobre cualquier resto previo (`gcp-oauth.keys.json`, `credentials.json` y `ultimo_lote_undo.json`).
- **Registro en vivo in situ:** traza en tiempo real con hora `[HH:MM:SS]`, arranque del motor y de OAuth, progreso por lotes (`[LOTE X/Y]`), correos protegidos por `lista_blanca`, decisión correo por correo en Fase 2 (`INBOX`, `MOVER: ...` o `PROPUESTA NUEVA: ...`) y botón **Copiar registro** únicamente en RAM.
- **Control automático de cuota Gmail API:** reintento progresivo (`15s`, `30s`, `45s`) ante `HttpError 403` (`rateLimitExceeded` / `userRateLimitExceeded`) y `429`.
- **Parámetros ajustables en Reglas y filtros:** `tam_lote_gmail` (`10–500`, por defecto `50`) y `pausa_lote_seg` (`0–30`, por defecto `1.5`), guardados en `datos_portable\organizador_config.json`.
- **Fase 1 protegida y sin filtro de adultos:** protege `lista_blanca` antes de mover Promociones o Spam a Papelera y etiqueta los adjuntos (`pdf`, `doc`, `docx`) archivados en `pdf,doc` con `IA_Revisado`.
- **Carpetas por defecto:** `Trabajo`, `Bancos`, `Compras`, `Facturas`, `Viajes`, `Redes Sociales`, `Servicios`, `Boletines` y `pdf,doc`.

## Primer arranque en USB

1. Copia los archivos en una subcarpeta sin tildes del pendrive (por ejemplo `E:\OrganizadorGmailUSB\`).
2. Ejecuta `crear_lanzador_exe-v8.bat` una vez en un equipo Windows con Python e internet para compilar `lanzador_usb_autonomo.exe` y descargar `llama-server.exe` junto con `Qwen2.5-14B-Instruct-Q4_K_M.gguf` y `Qwen2.5-7B-Instruct-Q4_K_M.gguf`.
3. Al iniciar una limpieza, introduce tu `client_id` y `client_secret` o selecciona tu archivo JSON de cliente OAuth de escritorio guardado fuera del pendrive; se mantendrá únicamente en memoria RAM durante la sesión.

## Privacidad y `.gitignore`

El repositorio excluye `datos_portable/`, `modelos/`, `motor/`, `*.gguf`, `*.exe`, `*gcp-oauth*.json` y `subir_a_github_*.bat` para evitar subir credenciales, binarios o modelos pesados.
