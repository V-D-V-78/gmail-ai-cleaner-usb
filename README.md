# Organizador Gmail USB Autónomo (v16 / Lanzador v7)

Aplicación portable para Windows que clasifica y limpia correos de Gmail usando un modelo de lenguaje local (`llama.cpp` + Qwen2.5 en formato GGUF) sin guardar sesiones OAuth en el equipo anfitrión.

## Archivos principales

- `organizador_gmail_autonomo-v16-usb.pyw`: aplicación principal con limpieza en dos fases e interfaz Tkinter.
- `crear_lanzador_exe-v7.bat`: compila `lanzador_usb_autonomo.exe` en `%TEMP%` y prepara el entorno del USB en segundo plano.
- `requirements.txt`: dependencias de Python si ejecutas el script directamente sin compilar.
- `guia_sencilla_organizador_gmail_usb_v16-v2.pdf`: guía rápida de instalación y uso diario.
- `manual_maestro_organizador_gmail_usb_v16-v2.pdf`: documentación técnica de arquitectura, configuración y mantenimiento.

## Puesta en marcha en un USB

1. Copia los archivos anteriores dentro de una subcarpeta sin tildes ni caracteres especiales en tu pendrive (por ejemplo, `E:\OrganizadorGmailUSB\`).
2. Ejecuta `crear_lanzador_exe-v7.bat` en un equipo Windows con Python e internet. El lanzador:
   - Compila `lanzador_usb_autonomo.exe` y limpia los archivos temporales de compilación.
   - Crea automáticamente `datos_portable\`, `motor\` y `modelos\`.
   - Descarga `llama-server.exe` (`bin-win-cpu-x64.zip` desde `ggml-org/llama.cpp`) junto con las DLL de Visual C++ (`vcruntime140.dll`, `vcruntime140_1.dll` y `msvcp140.dll`).
   - Descarga `Qwen2.5-14B-Instruct-Q4_K_M.gguf` y `Qwen2.5-7B-Instruct-Q4_K_M.gguf` en un hilo secundario con barra de progreso (`0–100%`) y reanudación automática de archivos `.part` mediante HTTP `Range`.
3. Coloca tu propio archivo de credenciales OAuth de cliente de escritorio en `datos_portable\gcp-oauth.keys.json`. El repositorio no incluye claves personales ni tokens.

## Funcionamiento en dos fases (v16)

- **Fase 1 (limpieza rápida protegida):** envía a la Papelera los correos de `category:promotions` e `in:spam` (sin filtro de adultos en `v16`), protegiendo siempre los remitentes definidos en `lista_blanca`.
- **Fase 2 (clasificación con IA local):** ejecuta `llama-server.exe` en `127.0.0.1` con puerto dinámico, filtra destinos reservados en `MOVER:` (`trash`, `spam`, `inbox`, `sent`, `draft`, `papelera`), añade la etiqueta `IA_Revisado` al archivar y muestra las carpetas nuevas propuestas en un diálogo con desplazamiento vertical.

### Carpetas por defecto (`carpetas_base_neutras`)

`Trabajo`, `Bancos`, `Compras`, `Facturas`, `Viajes`, `Redes Sociales`, `Servicios`, `Boletines` y `pdf,doc` (con alias `pdf`, `doc` y `docx`).

## Privacidad y cierre seguro

- El token de sesión OAuth permanece en memoria RAM durante la ejecución.
- Al cerrar desde la aplicación se detiene `llama-server.exe` (con respaldo `taskkill /F /T /PID` en Windows), se vacía la pila en RAM y se ejecuta la limpieza lógica de archivos temporales sensibles.
- Usa siempre **Quitar hardware de forma segura** en Windows antes de extraer el pendrive.
- `.gitignore` excluye `datos_portable/`, `motor/`, `modelos/`, `*.gguf`, `*.exe`, archivos OAuth (`*gcp-oauth*.json`) y `subir_a_github_*.bat`.
