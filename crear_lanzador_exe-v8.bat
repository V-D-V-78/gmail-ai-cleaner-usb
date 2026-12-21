@echo off
setlocal EnableExtensions
title Generador de Lanzador USB Autonomo (v19 / Lanzador v8)

set "BASE_DIR=%~dp0"
if "%BASE_DIR:~-1%"=="\" set "BASE_DIR=%BASE_DIR:~0,-1%"
set "TEMP_PY=%TEMP%\lanzador_usb_autonomo_v8.py"
set "WORK_DIR=%TEMP%\pyi_lanzador_v8_build"

where python >nul 2>&1
if errorlevel 1 goto NO_PYTHON

python -m PyInstaller --version >nul 2>&1
if errorlevel 1 goto INSTALL_PYI
goto EXTRACT_PY

:NO_PYTHON
echo [!] No se encontro Python en PATH. Ejecuta este .bat una vez en tu PC con Python.
pause
exit /b 1

:INSTALL_PYI
echo [*] Instalando PyInstaller...
python -m pip install --quiet pyinstaller
if errorlevel 1 goto ERR_PYI
goto EXTRACT_PY

:ERR_PYI
echo [!] No se pudo instalar PyInstaller.
pause
exit /b 1

:EXTRACT_PY
python -c "import pathlib, sys; p = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'); m = '###' + 'PYTHON_PAYLOAD###\n'; pathlib.Path(sys.argv[2]).write_text(p.split(m, 1)[1], encoding='utf-8')" "%~f0" "%TEMP_PY%"
if errorlevel 1 goto ERR_EXTRACT
goto COMPILE_EXE

:ERR_EXTRACT
echo [!] Error extrayendo el codigo del lanzador.
pause
exit /b 1

:COMPILE_EXE
echo [*] Compilando lanzador_usb_autonomo.exe en %%TEMP%%...
python -m PyInstaller --onefile --noconsole --name "lanzador_usb_autonomo" --distpath "%BASE_DIR%" --workpath "%WORK_DIR%" --specpath "%TEMP%" "%TEMP_PY%"
if errorlevel 1 goto ERR_COMPILE

del /f /q "%TEMP_PY%" >nul 2>&1
del /f /q "%TEMP%\lanzador_usb_autonomo.spec" >nul 2>&1
rmdir /s /q "%WORK_DIR%" >nul 2>&1

echo [OK] lanzador_usb_autonomo.exe creado correctamente. Iniciando...
start "" "%BASE_DIR%\lanzador_usb_autonomo.exe"
exit /b 0

:ERR_COMPILE
echo [!] Error compilando lanzador_usb_autonomo.exe.
pause
exit /b 1

###PYTHON_PAYLOAD###
import os
import re
import sys
import json
import shutil
import zipfile
import threading
import subprocess
import urllib.request
import urllib.error
import importlib.util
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
        "https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF/resolve/main/Qwen2.5-14B-Instruct-Q4_K_M.gguf",
    ),
    (
        "Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        "https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/Qwen2.5-7B-Instruct-Q4_K_M.gguf",
    ),
]

DLLS_VCRUNTIME = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll")
UA = {"User-Agent": "OrganizadorGmailUSB/19"}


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


def descargar_archivo(url, destino, on_estado, on_progreso):
    tmp = destino + ".part"
    existente = os.path.getsize(tmp) if os.path.exists(tmp) else 0
    headers = dict(UA)
    modo = "wb"
    if existente > 0:
        headers["Range"] = f"bytes={existente}-"
        modo = "ab"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            status = getattr(resp, "status", 200)
            if existente > 0 and status != 206:
                existente = 0
                modo = "wb"
            content_len = int(resp.headers.get("Content-Length") or 0)
            total = (existente + content_len) if content_len > 0 else 0
            leido = existente
            with open(tmp, modo) as out:
                while True:
                    bloque = resp.read(1024 * 1024)
                    if not bloque:
                        break
                    out.write(bloque)
                    leido += len(bloque)
                    if total > 0:
                        pct = min(100.0, (leido * 100.0) / total)
                        mb_a = leido / (1024 * 1024)
                        mb_t = total / (1024 * 1024)
                        on_estado(f"Descargando {os.path.basename(destino)}: {mb_a:.0f} / {mb_t:.0f} MB ({pct:.0f}%)")
                        on_progreso(pct)
        os.replace(tmp, destino)
    except urllib.error.HTTPError as e:
        if e.code == 416 and existente > 0:
            os.replace(tmp, destino)
            return
        raise RuntimeError(f"HTTP {e.code} en la URL:\n{url}") from e


def _buscar_zip_win_cpu(release_obj):
    for asset in release_obj.get("assets", []):
        if re.search(r"bin-win-cpu-x64\.zip$", asset.get("name", ""), re.IGNORECASE):
            return asset.get("browser_download_url")
    return None


def asegurar_motor_llama(on_estado, on_progreso):
    exe_dest = os.path.join(MOTOR_DIR, "llama-server.exe")
    if os.path.exists(exe_dest):
        copiar_dlls_vcruntime()
        return
    on_estado("Buscando motor llama-server.exe (ggml-org/llama.cpp)...")
    on_progreso(None)

    def _get_json(url):
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))

    zip_url = None
    latest = _get_json("https://api.github.com/repos/ggml-org/llama.cpp/releases/latest")
    zip_url = _buscar_zip_win_cpu(latest)

    if not zip_url:
        m_tag = re.search(r"/releases/tag/([A-Za-z0-9._-]+)", latest.get("body") or "")
        if m_tag:
            try:
                nightly = _get_json(f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{m_tag.group(1)}")
                zip_url = _buscar_zip_win_cpu(nightly)
            except urllib.error.HTTPError:
                pass

    if not zip_url:
        for rel in _get_json("https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=20"):
            zip_url = _buscar_zip_win_cpu(rel)
            if zip_url:
                break

    if not zip_url:
        raise RuntimeError("No se encontro bin-win-cpu-x64.zip en las releases recientes de llama.cpp.")

    zip_path = os.path.join(MOTOR_DIR, "llama_cpu.zip")
    descargar_archivo(zip_url, zip_path, on_estado, on_progreso)
    on_estado("Extrayendo motor llama-server.exe...")
    on_progreso(None)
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


def asegurar_modelos_gguf(on_estado, on_progreso):
    for nombre, url in MODELOS_OBJETIVO:
        destino = os.path.join(MODELOS_DIR, nombre)
        if not os.path.exists(destino):
            descargar_archivo(url, destino, on_estado, on_progreso)


def compilar_principal_si_falta(script_pyw, on_estado, on_progreso):
    if not script_pyw:
        return None
    base_sin_ext = os.path.splitext(os.path.basename(script_pyw))[0]
    exe_principal = os.path.join(APP_DIR, base_sin_ext + ".exe")
    if os.path.exists(exe_principal):
        return exe_principal
    if shutil.which("python") and importlib.util.find_spec("PyInstaller") is not None:
        on_estado(f"Compilando {base_sin_ext}.exe...")
        on_progreso(None)
        work = os.path.join(os.environ.get("TEMP", APP_DIR), "pyi_principal_v19")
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
    root.title("Preparando USB Autonomo (v19 / Lanzador v8)")
    root.geometry("500x125")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill=tk.BOTH, expand=True)
    lbl = ttk.Label(frame, text="Comprobando archivos del USB...", font=("Segoe UI", 9))
    lbl.pack(anchor="w", pady=(6, 6))
    bar = ttk.Progressbar(frame, mode="indeterminate", maximum=100)
    bar.pack(fill=tk.X)
    bar.start(12)

    def on_estado(texto):
        root.after(0, lambda t=texto: lbl.config(text=t))

    def on_progreso(pct):
        def _upd():
            if pct is None:
                if str(bar.cget("mode")) != "indeterminate":
                    bar.configure(mode="indeterminate")
                    bar.start(12)
            else:
                if str(bar.cget("mode")) != "determinate":
                    bar.stop()
                    bar.configure(mode="determinate", maximum=100)
                bar["value"] = pct
        root.after(0, _upd)

    def worker():
        try:
            script_pyw = buscar_script_principal()
            asegurar_motor_llama(on_estado, on_progreso)
            asegurar_modelos_gguf(on_estado, on_progreso)
            exe_principal = compilar_principal_si_falta(script_pyw, on_estado, on_progreso)

            def _lanzar():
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
                        "No se encontro organizador_gmail_autonomo-v19-usb.pyw ni su .exe en la carpeta del USB.",
                    )

            root.after(0, _lanzar)
        except Exception as e:
            msg = str(e)

            def _err():
                root.destroy()
                messagebox.showerror("Error en lanzador USB", msg)

            root.after(0, _err)

    threading.Thread(target=worker, daemon=True).start()
    root.mainloop()


if __name__ == "__main__":
    main()
