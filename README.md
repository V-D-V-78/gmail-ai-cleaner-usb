# Organizador de Gmail Autónomo USB (v19)

Aplicación portátil en Python para limpiar y clasificar cuentas de Gmail desde un pendrive usando un modelo de lenguaje local (`llama-server.exe` + `.gguf`), sin guardar tokens OAuth, registros de sesión ni el archivo `gcp-oauth.keys.json` al cerrar.

## Archivos principales

- `organizador_gmail_autonomo-v19-usb.pyw`: aplicación principal (GUI Tkinter, OAuth en RAM, borrado lógico de `datos_portable\gcp-oauth.keys.json` al salir, control de cuota Gmail API, registro en vivo con marca horaria y clasificación en dos fases).
- `crear_lanzador_exe-v7.bat`: genera `lanzador_usb_autonomo.exe` con PyInstaller, crea las carpetas portátiles y descarga motor y modelos en segundo plano con porcentaje real (`0–100%`) y reanudación HTTP `Range`.
- `guia_sencilla_organizador_gmail_usb_v19.pdf`: guía rápida de puesta en marcha y uso diario.
- `manual_maestro_organizador_gmail_usb_v19.pdf`: documentación técnica de arquitectura, ciclo OAuth efímero, configuración, cuota y seguridad.
- `requirements.txt`: dependencias de Python para ejecutar el script `.pyw`.

## Novedades en v19

- **Eliminación segura de `gcp-oauth.keys.json` al cerrar:** `cerrar_seguro()` sobrescribe con ceros en bloques de 64 KB (`flush` y `os.fsync`) y borra `datos_portable\gcp-oauth.keys.json` junto con `credentials.json` y `ultimo_lote_undo.json`, además de vaciar `pila_undo_ram` y `registro_ram`.
- **Registro en vivo in situ:** traza en tiempo real con hora `[HH:MM:SS]`, arranque del motor y de OAuth, progreso por lotes (`[LOTE X/Y]`), correos protegidos por `lista_blanca`, decisión correo por correo en Fase 2 (`INBOX`, `MOVER: ...` o `PROPUESTA NUEVA: ...`) y botón **Copiar registro** únicamente en RAM.
- **Control automático de cuota Gmail API:** reintento progresivo (`15s`, `30s`, `45s`) ante `HttpError 403` (`rateLimitExceeded` / `userRateLimitExceeded`) y `429`.
- **Parámetros ajustables en Reglas y filtros:** `tam_lote_gmail` (`10–500`, por defecto `50`) y `pausa_lote_seg` (`0–30`, por defecto `1.5`), guardados en `datos_portable\organizador_config.json`.
- **Fase 1 protegida y sin filtro de adultos:** protege `lista_blanca` antes de mover Promociones o Spam a Papelera y etiqueta los adjuntos (`pdf`, `doc`, `docx`) archivados en `pdf,doc` con `IA_Revisado`.
- **Carpetas por defecto:** `Trabajo`, `Bancos`, `Compras`, `Facturas`, `Viajes`, `Redes Sociales`, `Servicios`, `Boletines` y `pdf,doc`.

## Primer arranque en USB

1. Copia los archivos en una subcarpeta sin tildes del pendrive (por ejemplo `E:\OrganizadorGmailUSB\`).
2. Ejecuta `crear_lanzador_exe-v7.bat` una vez en un equipo Windows con Python e internet para compilar `lanzador_usb_autonomo.exe` y descargar `llama-server.exe` junto con `Qwen2.5-14B-Instruct-Q4_K_M.gguf` y `Qwen2.5-7B-Instruct-Q4_K_M.gguf`.
3. Al iniciar una limpieza, selecciona tu propio archivo `gcp-oauth.keys.json` (cliente OAuth de escritorio); se eliminará al pulsar **Cerrar y expulsar USB seguro**. Ten en cuenta que `lanzador_usb_autonomo.exe` (v7) vuelve a copiarlo al arrancar si existe en la raíz del USB o en `~/.gmail-mcp/gcp-oauth.keys.json` del equipo anfitrión.

## Privacidad y `.gitignore`

El repositorio excluye `datos_portable/`, `modelos/`, `motor/`, `*.gguf`, `*.exe`, `*gcp-oauth*.json` y `subir_a_github_*.bat` para evitar subir credenciales, binarios o modelos pesados.
