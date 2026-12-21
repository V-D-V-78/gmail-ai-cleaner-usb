@echo off
setlocal EnableExtensions
title Generador de Lanzador USB Autonomo (v16 Multiusuario - Lanzador v7)

set "BASE_DIR=%~dp0"
if "%BASE_DIR:~-1%"=="\" set "BASE_DIR=%BASE_DIR:~0,-1%"
set "TEMP_PY=%TEMP%\lanzador_usb_autonomo_v16_l7.py"
set "WORK_DIR=%TEMP%\pyi_lanzador_v16_l7_build"

where python >nul 2>&1
if errorlevel 1 goto NO_PYTHON

python -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo [*] Instalando PyInstaller...
    python -m pip install --quiet pyinstaller
    if errorlevel 1 goto ERR_PYINSTALLER
)

python -c "import pathlib, sys; p = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'); m = '###' + 'PYTHON_PAYLOAD###\n'; pathlib.Path(sys.argv[2]).write_text(p.split(m, 1)[1], encoding='utf-8')" "%~f0" "%TEMP_PY%"
if errorlevel 1 goto ERR_EXTRACT

echo [*] Compilando lanzador_usb_autonomo.exe en %%TEMP%%...
python -m PyInstaller --onefile --noconsole --name "lanzador_usb_autonomo" --distpath "%BASE_DIR%" --workpath "%WORK_DIR%" --specpath "%TEMP%" "%TEMP_PY%"
if errorlevel 1 goto ERR_BUILD

del /f /q "%TEMP_PY%" >nul 2>&1
del /f /q "%TEMP%\lanzador_usb_autonomo.spec" >nul 2>&1
rmdir /s /q "%WORK_DIR%" >nul 2>&1

echo [OK] lanzador_usb_autonomo.exe creado correctamente. Iniciando...
start "" "%BASE_DIR%\lanzador_usb_autonomo.exe"
exit /b 0

:NO_PYTHON
echo [!] No se encontro Python en PATH. Ejecuta este .bat una vez en tu PC con Python.
pause
exit /b 1

:ERR_PYINSTALLER
echo [!] No se pudo instalar PyInstaller.
pause
exit /b 1

:ERR_EXTRACT
echo [!] Error extrayendo el codigo del lanzador.
pause
exit /b 1

:ERR_BUILD
echo [!] Error compilando lanzador_usb_autonomo.exe.
pause
exit /b 1

###PYTHON_PAYLOAD###
import os
import re
import sys
import json
import time
import shutil
import zipfile
import threading
import subprocess
import importlib.util
import urllib.error
import urllib.request
import tkinter as tk
from tkinter import ttk, messagebox

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

DATA_DIR = os.path.join(APP_DIR, "datos_portable")
MOTOR_DIR = os.path.join(APP_DIR, "motor")
MODELOS_DIR = os.path.join(APP_DIR, "modelos")
for d in (DATA_DIR, MOTOR_DIR, MODELOS_DIR):
    os.makedirs(d, exist_ok=True)

MODELOS_OBJETIVO = [
    (
        "Qwen2.5-14B-Instruct-Q4_K_M.gguf",
        [
            "https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF/resolve/main/Qwen2.5-14B-Instruct-Q4_K_M.gguf",
        ],
    ),
    (
        "Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        [
            "https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        ],
    ),
]

DLLS_VCRUNTIME = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll")
HEADERS = {"User-Agent": "OrganizadorGmailUSB/16"}


class CanceladoPorUsuario(Exception):
    pass


def buscar_script_principal():
    candidatos = []
    for nombre in os.listdir(APP_DIR):
        bajo = nombre.lower()
        if bajo.startswith("organizador_gmail_autonomo-v") and bajo.endswith(".pyw"):
            m = re.search(r"-v(\d+)", bajo)
            ver = int(m.group(1)) if m else 0
            candidatos.append((ver, nombre))
    if not candidatos:
        return None
    candidatos.sort(key=lambda x: (-x[0], x[1]))
    return os.path.join(APP_DIR, candidatos[0][1])


def asegurar_oauth_json():
    destino = os.path.join(DATA_DIR, "gcp-oauth.keys.json")
    if os.path.exists(destino):
        return
    en_raiz = os.path.join(APP_DIR, "gcp-oauth.keys.json")
    if os.path.exists(en_raiz):
        shutil.move(en_raiz, destino)
        return
    en_perfil = os.path.expanduser("~/.gmail-mcp/gcp-oauth.keys.json")
    if os.path.exists(en_perfil):
        shutil.copy2(en_perfil, destino)


def copiar_dlls_vcruntime():
    sys32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    for dll in DLLS_VCRUNTIME:
        dest = os.path.join(MOTOR_DIR, dll)
        if os.path.exists(dest):
            continue
        origen = os.path.join(sys32, dll)
        if os.path.exists(origen):
            try:
                shutil.copy2(origen, dest)
            except Exception:
                pass


def descargar_archivo(url, destino, on_progress, cancel_event):
    tmp = destino + ".part"
    existente = os.path.getsize(tmp) if os.path.exists(tmp) else 0
    headers = dict(HEADERS)
    modo = "wb"
    if existente > 0:
        headers["Range"] = f"bytes={existente}-"
        modo = "ab"

    req = urllib.request.Request(url, headers=headers)
    try:
        try:
            resp = urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 416 and existente > 0:
                if os.path.exists(tmp):
                    os.remove(tmp)
                existente = 0
                modo = "wb"
                req_full = urllib.request.Request(url, headers=dict(HEADERS))
                resp = urllib.request.urlopen(req_full, timeout=60)
            else:
                raise

        with resp:
            status = getattr(resp, "status", 200)
            if existente > 0 and status != 206:
                existente = 0
                modo = "wb"

            cr = resp.headers.get("Content-Range") or ""
            total = 0
            m_cr = re.search(r"/(\d+)$", cr)
            if m_cr:
                total = int(m_cr.group(1))
            else:
                cl = int(resp.headers.get("Content-Length") or 0)
                total = (existente + cl) if cl > 0 else 0

            leido = existente
            nombre = os.path.basename(destino)
            ultimo_ui = 0.0

            with open(tmp, modo) as out:
                while True:
                    if cancel_event.is_set():
                        raise CanceladoPorUsuario()
                    bloque = resp.read(1024 * 1024)
                    if not bloque:
                        break
                    out.write(bloque)
                    leido += len(bloque)
                    ahora = time.monotonic()
                    if (ahora - ultimo_ui) >= 0.12 or (total > 0 and leido >= total):
                        ultimo_ui = ahora
                        if total > 0:
                            pct = min(100.0, (leido * 100.0) / total)
                            mb_a = leido / (1024 * 1024)
                            mb_t = total / (1024 * 1024)
                            on_progress(
                                f"Descargando {nombre}: {mb_a:.0f} / {mb_t:.0f} MB ({pct:.1f}%)",
                                pct,
                            )
                        else:
                            mb_a = leido / (1024 * 1024)
                            on_progress(f"Descargando {nombre}: {mb_a:.0f} MB", None)

        if cancel_event.is_set():
            raise CanceladoPorUsuario()
        os.replace(tmp, destino)
    except CanceladoPorUsuario:
        raise
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} ({e.reason}) en la URL:\n{url}") from e
    except Exception as e:
        raise RuntimeError(f"Error descargando:\n{url}\n\nDetalle: {e}") from e


def _get_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _buscar_zip_win_cpu(release_obj):
    if not isinstance(release_obj, dict):
        return None
    for asset in release_obj.get("assets", []):
        if re.search(r"bin-win-cpu-x64\.zip$", asset.get("name", ""), re.IGNORECASE):
            return asset.get("browser_download_url")
    return None


def asegurar_motor_llama(on_progress, cancel_event):
    exe_dest = os.path.join(MOTOR_DIR, "llama-server.exe")
    if os.path.exists(exe_dest):
        copiar_dlls_vcruntime()
        return

    on_progress("Buscando motor llama-server.exe (ggml-org/llama.cpp)...", None)

    zip_url = None
    latest = None
    try:
        latest = _get_json("https://api.github.com/repos/ggml-org/llama.cpp/releases/latest")
        zip_url = _buscar_zip_win_cpu(latest)
    except urllib.error.HTTPError:
        latest = None

    if not zip_url and latest:
        body = latest.get("body") or ""
        tags = re.findall(r"/releases/tag/([A-Za-z0-9._-]+)", body)
        for tag in tags:
            if cancel_event.is_set():
                raise CanceladoPorUsuario()
            try:
                rel = _get_json(f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{tag}")
                zip_url = _buscar_zip_win_cpu(rel)
                if zip_url:
                    break
            except urllib.error.HTTPError:
                continue

    if not zip_url:
        try:
            releases = _get_json("https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=20")
            for rel in releases:
                zip_url = _buscar_zip_win_cpu(rel)
                if zip_url:
                    break
        except urllib.error.HTTPError as e:
            raise RuntimeError(
                f"HTTP {e.code} consultando releases de ggml-org/llama.cpp"
            ) from e

    if not zip_url:
        raise RuntimeError(
            "No se encontro ningun paquete bin-win-cpu-x64.zip en las ultimas 20 releases de llama.cpp."
        )

    zip_path = os.path.join(MOTOR_DIR, "llama_cpu.zip")
    descargar_archivo(zip_url, zip_path, on_progress, cancel_event)
    on_progress("Extrayendo motor llama-server.exe...", None)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(MOTOR_DIR)
    os.remove(zip_path)
    if not os.path.exists(exe_dest):
        for raiz, _, archivos in os.walk(MOTOR_DIR):
            for arch in archivos:
                if arch.lower().endswith((".exe", ".dll")):
                    origen = os.path.join(raiz, arch)
                    dest = os.path.join(MOTOR_DIR, arch)
                    if os.path.abspath(origen) != os.path.abspath(dest):
                        shutil.move(origen, dest)
    copiar_dlls_vcruntime()


def asegurar_modelos_gguf(on_progress, cancel_event):
    for nombre, urls in MODELOS_OBJETIVO:
        if cancel_event.is_set():
            raise CanceladoPorUsuario()
        destino = os.path.join(MODELOS_DIR, nombre)
        if os.path.exists(destino):
            continue
        ultimo_error = None
        for url in urls:
            try:
                descargar_archivo(url, destino, on_progress, cancel_event)
                ultimo_error = None
                break
            except CanceladoPorUsuario:
                raise
            except Exception as e:
                ultimo_error = e
        if ultimo_error is not None:
            raise ultimo_error


def compilar_principal_si_falta(script_pyw, on_progress, cancel_event):
    if not script_pyw or cancel_event.is_set():
        return None
    base_sin_ext = os.path.splitext(os.path.basename(script_pyw))[0]
    exe_principal = os.path.join(APP_DIR, base_sin_ext + ".exe")
    if os.path.exists(exe_principal):
        return exe_principal
    if shutil.which("python") and importlib.util.find_spec("PyInstaller") is not None:
        on_progress(f"Compilando {base_sin_ext}.exe...", None)
        work = os.path.join(os.environ.get("TEMP", APP_DIR), "pyi_principal_v16")
        spec = os.environ.get("TEMP", APP_DIR)
        cmd = [
            "python", "-m", "PyInstaller", "--onefile", "--noconsole",
            "--distpath", APP_DIR,
            "--workpath", work,
            "--specpath", spec,
            script_pyw,
        ]
        subprocess.run(cmd, check=False, creationflags=0x08000000 if os.name == "nt" else 0)
        shutil.rmtree(work, ignore_errors=True)
        spec_file = os.path.join(spec, base_sin_ext + ".spec")
        if os.path.exists(spec_file):
            os.remove(spec_file)
    return exe_principal if os.path.exists(exe_principal) else None


def main():
    root = tk.Tk()
    root.title("Preparando USB Autonomo (v16)")
    root.geometry("540x140")
    root.resizable(False, False)

    frame = ttk.Frame(root, padding=16)
    frame.pack(fill=tk.BOTH, expand=True)

    lbl = ttk.Label(frame, text="Comprobando archivos del USB...", font=("Segoe UI", 9))
    lbl.pack(anchor="w", pady=(4, 6))

    bar = ttk.Progressbar(frame, mode="indeterminate", maximum=100)
    bar.pack(fill=tk.X)
    bar.start(12)

    estado_ui = {"modo": "indeterminate"}
    cancel_event = threading.Event()

    def _aplicar_progreso(texto, pct):
        if cancel_event.is_set():
            return
        lbl.config(text=texto)
        if pct is None:
            if estado_ui["modo"] != "indeterminate":
                bar.config(mode="indeterminate")
                bar.start(12)
                estado_ui["modo"] = "indeterminate"
        else:
            if estado_ui["modo"] != "determinate":
                bar.stop()
                bar.config(mode="determinate", maximum=100)
                estado_ui["modo"] = "determinate"
            bar["value"] = pct

    def on_progress(texto, pct=None):
        root.after(0, _aplicar_progreso, texto, pct)

    def al_cerrar():
        cancel_event.set()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", al_cerrar)

    def _finalizar_ok(script_pyw, exe_principal):
        if cancel_event.is_set():
            return
        root.destroy()
        flags = 0x08000000 if os.name == "nt" else 0
        if exe_principal and os.path.exists(exe_principal):
            subprocess.Popen([exe_principal], cwd=APP_DIR)
        elif script_pyw and os.path.exists(script_pyw):
            pyw_exe = shutil.which("pythonw") or "pythonw"
            subprocess.Popen([pyw_exe, script_pyw], cwd=APP_DIR, creationflags=flags)
        else:
            messagebox.showerror(
                "Archivo no encontrado",
                "No se encontro organizador_gmail_autonomo-v16-usb.pyw ni su .exe en la carpeta del USB.",
            )

    def _finalizar_error(msg):
        if cancel_event.is_set():
            return
        root.destroy()
        messagebox.showerror("Error en lanzador USB", msg)

    def trabajador():
        try:
            asegurar_oauth_json()
            script_pyw = buscar_script_principal()
            asegurar_motor_llama(on_progress, cancel_event)
            asegurar_modelos_gguf(on_progress, cancel_event)
            exe_principal = compilar_principal_si_falta(script_pyw, on_progress, cancel_event)
            root.after(0, _finalizar_ok, script_pyw, exe_principal)
        except CanceladoPorUsuario:
            return
        except Exception as e:
            root.after(0, _finalizar_error, str(e))

    threading.Thread(target=trabajador, daemon=True).start()
    root.mainloop()


if __name__ == "__main__":
    main()
