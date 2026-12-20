# Organizador de Gmail Autonomo en USB (v15 Multiusuario)

Aplicacion portable para Windows x64 que clasifica correos de Gmail usando un servidor local `llama-server.exe` (`ggml-org/llama.cpp`) y modelos `.gguf` guardados en el propio pendrive, sin depender de LM Studio ni de Python instalado en el equipo destino.

## Caracteristicas principales

- **Multiusuario real:** lee primero las etiquetas propias (`type == "user"`) que ya existen en la cuenta de Gmail conectada y las prioriza en el prompt.
- **Dialogo para carpetas nuevas:** si el modelo propone una etiqueta inexistente, permite crearla, redirigir los mensajes a una carpeta existente (guardando el alias en `datos_portable/organizador_config.json`) o conservarlos en `INBOX`.
- **Privacidad y sesion efimera:** los correos se analizan en local (`127.0.0.1` con puerto dinamico si el `1234` esta ocupado). Cada ejecucion pide autorizacion OAuth en memoria RAM y sobrescribe con ceros `credentials.json`, `historial_limpieza.log` y `ultimo_lote_undo.json`.
- **Modo simulacion (`Dry Run`) y `Deshacer ultima`:** permite ensayar antes de aplicar cambios y revertir la ultima pasada mientras la ventana permanezca abierta.
- **Autocontenido en USB de 24 GB (`exFAT` o `NTFS`):** incluye `motor/llama-server.exe`, `vcruntime140.dll`, `vcruntime140_1.dll`, `msvcp140.dll` y los modelos `Qwen2.5-14B-Instruct-Q4_K_M.gguf` y `Qwen2.5-7B-Instruct-Q4_K_M.gguf`.

## Archivos del repositorio

- `organizador_gmail_autonomo-v15-usb.pyw`: aplicacion principal con interfaz Tkinter.
- `crear_lanzador_exe-v4.bat`: compilador unico en `%TEMP%` que genera `lanzador_usb_autonomo.exe` y prepara el USB.
- `manual_maestro_organizador_gmail_usb_v15-v3.pdf`: documentacion unificada (guia sencilla, manual tecnico, anexos 01-04 y ficha imprimible).
- `guia_sencilla_organizador_gmail_usb_v15.pdf`: guia rapida paso a paso para usuarios sin experiencia tecnica.
- `requirements.txt`: dependencias de Python para ejecutar o compilar desde el codigo fuente.
- `.gitignore`: excluye credenciales OAuth, configuracion personal, modelos `.gguf`, binarios y temporales.
