# Organizador de Gmail Autónomo USB (v18)

Aplicación portable en Python para limpiar y clasificar cuentas de Gmail desde un pendrive usando un modelo de lenguaje local (`llama-server.exe` + `.gguf`), sin guardar tokens OAuth ni registros de sesión en disco.

## Archivos principales

- `organizador_gmail_autonomo-v18-usb.pyw`: aplicación principal (GUI Tkinter, OAuth en RAM, control de cuota Gmail API, registro en vivo con marca horaria y clasificación local en dos fases).
- `crear_lanzador_exe-v7.bat`: genera `lanzador_usb_autonomo.exe` con PyInstaller, crea las carpetas portables y descarga motor y modelos en segundo plano con porcentaje real (`0–100%`) y reanudación HTTP `Range`.
- `guia_sencilla_organizador_gmail_usb_v18.pdf`: guía rápida de puesta en marcha y uso diario.
- `manual_maestro_organizador_gmail_usb_v18.pdf`: documentación técnica de arquitectura, configuración, cuota y seguridad.
- `requirements.txt`: dependencias de Python para ejecutar el script `.pyw`.

## Novedades en v18

- **Registro en vivo in situ:** traza en tiempo real con hora `[HH:MM:SS]`, arranque del motor/OAuth, progreso por lotes `[LOTE X/Y]`, correos protegidos por `lista_blanca`, decisión correo por correo en Fase 2 y botón **Copiar registro** (sin persistencia en disco).
- **Control de cuota Gmail API:** reintento automático con espera progresiva (`15s`, `30s`, `45s`) ante `HttpError 403` (`rateLimitExceeded` / `userRateLimitExceeded`) y `429`.
- **Ajustes en Reglas y filtros:** `tam_lote_gmail` (`10–500`, por defecto `50`) y `pausa_lote_seg` (`0–30`, por defecto `1.5`), guardados en `datos_portable\organizador_config.json`.
- **Fase 1 limpia y protegida:** sin filtro de adultos; protege `lista_blanca` antes de mover Promociones o Spam a Papelera y etiqueta adjuntos (`pdf`, `doc`, `docx`) con `IA_Revisado`.
- **Interfaz y cierre seguros:** scroll vertical en el diálogo de carpetas nuevas, filtrado de destinos reservados en `MOVER:`, bloqueo de edición concurrente de reglas y cierre del árbol de procesos (`taskkill /F /T /PID` en Windows).

## Puesta en marcha en un USB

1. Copia los archivos del repositorio en una subcarpeta sin tildes del pendrive (por ejemplo `E:\OrganizadorGmailUSB\`).
2. Ejecuta `crear_lanzador_exe-v7.bat` en un equipo Windows con Python e internet. Se crearán `datos_portable\`, `motor\` y `modelos\` y se descargarán `llama-server.exe` junto con `Qwen2.5-14B-Instruct-Q4_K_M.gguf` y `Qwen2.5-7B-Instruct-Q4_K_M.gguf`.
3. Crea tus propias credenciales OAuth de cliente de escritorio en Google Cloud Console y guarda el JSON en `datos_portable\gcp-oauth.keys.json`.
4. Para la primera prueba, activa **Modo simulación (Dry Run)** antes de aplicar cambios reales. Al terminar, pulsa **Cerrar y expulsar USB seguro** y utiliza *Quitar hardware de forma segura* en Windows.

## Privacidad y `.gitignore`

El repositorio excluye `datos_portable/`, archivos JSON de credenciales OAuth, `motor/`, `modelos/`, modelos `.gguf`, binarios `.exe` y scripts locales `subir_a_github_*.bat`. Cada usuario aporta su propio `gcp-oauth.keys.json` únicamente dentro de su pendrive.
