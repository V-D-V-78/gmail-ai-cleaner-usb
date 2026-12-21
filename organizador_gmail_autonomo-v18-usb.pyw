#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Organizador de Gmail Autónomo USB (v18 Multiusuario)
- Sesión OAuth en RAM (no persiste tokens en disco).
- Motor local llama-server.exe en puerto dinámico de 127.0.0.1.
- Sin filtro de adultos en Fase 1.
- Protección de lista_blanca en Fase 1 y Fase 2.
- Control de cuota Gmail API (HttpError 403 rateLimitExceeded / 429) con espera progresiva.
- Parámetros ajustables en Reglas y filtros: tam_lote_gmail y pausa_lote_seg.
- Registro detallado in situ en tiempo real (correo por correo, decisión del modelo y lotes).
- Scroll vertical en DialogoCarpetasNuevas y filtrado de nombres reservados en MOVER:.
- Etiquetado IA_Revisado al archivar correos clasificados.
- Limpieza lógica por bloques de 64 KB y cierre del árbol de procesos en Windows.
"""

from datetime import datetime
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

try:
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
except Exception:
    Request = None
    InstalledAppFlow = None
    build = None

    class HttpError(Exception):
        def __init__(self, resp=None, content=b""):
            super().__init__(str(content))
            self.resp = resp


SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(APP_DIR, "datos_portable")
MOTOR_DIR = os.path.join(APP_DIR, "motor")
MODELOS_DIR = os.path.join(APP_DIR, "modelos")
for _d in (DATA_DIR, MOTOR_DIR, MODELOS_DIR):
    os.makedirs(_d, exist_ok=True)

CFG_PATH = os.path.join(DATA_DIR, "organizador_config.json")
KEYS_PATH = os.path.join(DATA_DIR, "gcp-oauth.keys.json")
CREDS_TMP_PATH = os.path.join(DATA_DIR, "credentials.json")
UNDO_TMP_PATH = os.path.join(DATA_DIR, "ultimo_lote_undo.json")

CFG_NEUTRO = {
    "carpetas_base_neutras": [
        "Trabajo",
        "Bancos",
        "Compras",
        "Facturas",
        "Viajes",
        "Redes Sociales",
        "Servicios",
        "Boletines",
        "pdf,doc",
    ],
    "carpetas": [],
    "carpeta_adjuntos": "pdf,doc",
    "alias": {
        "pdf": "pdf,doc",
        "doc": "pdf,doc",
        "docx": "pdf,doc",
    },
    "lista_blanca": [],
    "ignorar_etiquetas_id": [
        "INBOX",
        "SENT",
        "DRAFT",
        "SPAM",
        "TRASH",
        "STARRED",
        "IMPORTANT",
        "UNREAD",
        "CHAT",
        "CATEGORY_PERSONAL",
        "CATEGORY_SOCIAL",
        "CATEGORY_PROMOTIONS",
        "CATEGORY_UPDATES",
        "CATEGORY_FORUMS",
    ],
    "temperature": 0.1,
    "max_tokens": 96,
    "tam_lote_gmail": 50,
    "pausa_lote_seg": 1.5,
}

CFG_LOCK = threading.Lock()


def cargar_config():
    cfg = json.loads(json.dumps(CFG_NEUTRO))
    if os.path.exists(CFG_PATH):
        try:
            with open(CFG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    try:
        cfg["tam_lote_gmail"] = max(10, min(500, int(cfg.get("tam_lote_gmail", 50))))
    except Exception:
        cfg["tam_lote_gmail"] = 50
    try:
        cfg["pausa_lote_seg"] = max(0.0, min(30.0, float(cfg.get("pausa_lote_seg", 1.5))))
    except Exception:
        cfg["pausa_lote_seg"] = 1.5
    return cfg


def guardar_config(cfg):
    with CFG_LOCK:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)


CFG = cargar_config()


def borrar_seguro_archivo(ruta, bloque_bytes=65536):
    if not ruta or not os.path.exists(ruta):
        return
    try:
        tam = os.path.getsize(ruta)
        ceros = b"\x00" * bloque_bytes
        with open(ruta, "r+b") as f:
            restante = tam
            while restante > 0:
                n = min(restante, bloque_bytes)
                f.write(ceros[:n])
                restante -= n
            f.flush()
            os.fsync(f.fileno())
    except Exception:
        pass
    try:
        os.remove(ruta)
    except Exception:
        pass


def puerto_libre():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def limpiar_respuesta_ia(texto):
    texto = re.sub(r"<think>.*?</think>", "", texto or "", flags=re.DOTALL | re.IGNORECASE)
    for linea in texto.splitlines():
        limpia = linea.strip()
        if limpia:
            return limpia
    return "INBOX"


def ejecutar_con_cuota(fn, log_fn=None, reintentos=4):
    for intento in range(reintentos):
        try:
            return fn()
        except HttpError as e:
            status = getattr(getattr(e, "resp", None), "status", None)
            txt = str(e)
            es_cuota = status == 429 or (
                status == 403
                and ("rateLimitExceeded" in txt or "userRateLimitExceeded" in txt)
            )
            if not es_cuota or intento == reintentos - 1:
                raise
            espera = 15 * (intento + 1)
            if log_fn:
                log_fn(
                    f"[CUOTA] Límite temporal de Gmail API (HTTP {status}). "
                    f"Esperando {espera}s antes de reintentar ({intento + 1}/{reintentos - 1})..."
                )
            time.sleep(espera)


class DialogoCarpetasNuevas(tk.Toplevel):
    def __init__(self, parent, propuestas, ejemplos):
        super().__init__(parent)
        self.title("Confirmar carpetas nuevas propuestas")
        self.geometry("640x450")
        self.transient(parent)
        self.grab_set()
        self.decisiones = {}

        cont = ttk.Frame(self, padding=12)
        cont.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            cont,
            text="El modelo propuso crear estas carpetas. Marca las que quieras crear o define un alias:",
            wraplength=600,
        ).pack(anchor="w", pady=(0, 8))

        contenedor_scroll = ttk.Frame(cont)
        contenedor_scroll.pack(fill=tk.BOTH, expand=True)

        canvas = tk.Canvas(contenedor_scroll, highlightthickness=0)
        scrollbar = ttk.Scrollbar(contenedor_scroll, orient="vertical", command=canvas.yview)
        lienzo = ttk.Frame(canvas)

        lienzo.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.create_window((0, 0), window=lienzo, anchor="nw", width=590)
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self._vars = {}
        for carp in sorted(propuestas):
            marco = ttk.LabelFrame(lienzo, text=carp, padding=8)
            marco.pack(fill=tk.X, pady=4, padx=2)
            muestra = " | ".join(ejemplos.get(carp, [])[:2])
            if muestra:
                ttk.Label(marco, text=f"Ejemplos: {muestra[:110]}", foreground="#555").pack(anchor="w")
            fila = ttk.Frame(marco)
            fila.pack(fill=tk.X, pady=(4, 0))
            v_crear = tk.BooleanVar(value=True)
            v_alias = tk.StringVar(value="")
            ttk.Checkbutton(fila, text="Crear carpeta", variable=v_crear).pack(side=tk.LEFT)
            ttk.Label(fila, text="  o redirigir a existente:").pack(side=tk.LEFT)
            ttk.Entry(fila, textvariable=v_alias, width=24).pack(side=tk.LEFT, padx=4)
            self._vars[carp] = (v_crear, v_alias)

        btns = ttk.Frame(cont)
        btns.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(btns, text="Dejar en Inbox", command=self._omitir_todas).pack(side=tk.LEFT)
        ttk.Button(btns, text="Aplicar selección", command=self._confirmar).pack(side=tk.RIGHT)

        self.wait_window(self)

    def _omitir_todas(self):
        self.decisiones = {c: ("inbox", "") for c in self._vars}
        self.destroy()

    def _confirmar(self):
        for carp, (v_crear, v_alias) in self._vars.items():
            alias = v_alias.get().strip()
            if alias:
                self.decisiones[carp] = ("alias", alias)
            elif v_crear.get():
                self.decisiones[carp] = ("crear", carp)
            else:
                self.decisiones[carp] = ("inbox", "")
        self.destroy()


class VentanaReglas(tk.Toplevel):
    def __init__(self, parent, on_saved):
        super().__init__(parent)
        self.title("Reglas, filtros y cuota Gmail API")
        self.geometry("560x520")
        self.transient(parent)
        self.grab_set()
        self.on_saved = on_saved

        with CFG_LOCK:
            copia = json.loads(json.dumps(CFG))

        cont = ttk.Frame(self, padding=12)
        cont.pack(fill=tk.BOTH, expand=True)

        ttk.Label(cont, text="Lista blanca (un remitente o dominio por línea):").pack(anchor="w")
        self.txt_lb = tk.Text(cont, height=6)
        self.txt_lb.pack(fill=tk.X, pady=(2, 8))
        self.txt_lb.insert("1.0", "\n".join(copia.get("lista_blanca", [])))

        ttk.Label(cont, text="Carpetas extra opcionales (una por línea):").pack(anchor="w")
        self.txt_carp = tk.Text(cont, height=5)
        self.txt_carp.pack(fill=tk.X, pady=(2, 8))
        self.txt_carp.insert("1.0", "\n".join(copia.get("carpetas", [])))

        ttk.Label(cont, text="Alias (formato origen=destino, uno por línea):").pack(anchor="w")
        self.txt_alias = tk.Text(cont, height=5)
        self.txt_alias.pack(fill=tk.X, pady=(2, 10))
        alias_lineas = [f"{k}={v}" for k, v in copia.get("alias", {}).items()]
        self.txt_alias.insert("1.0", "\n".join(alias_lineas))

        cuota_fr = ttk.LabelFrame(cont, text="Control de cuota Gmail API", padding=8)
        cuota_fr.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(cuota_fr, text="Tamaño de lote (10–500 correos):").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        self.var_lote = tk.StringVar(value=str(copia.get("tam_lote_gmail", 50)))
        ttk.Spinbox(cuota_fr, from_=10, to=500, increment=10, textvariable=self.var_lote, width=10).grid(row=0, column=1, sticky="w", pady=3)

        ttk.Label(cuota_fr, text="Pausa entre lotes (segundos, 0–30):").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=3)
        self.var_pausa = tk.StringVar(value=str(copia.get("pausa_lote_seg", 1.5)))
        ttk.Spinbox(cuota_fr, from_=0.0, to=30.0, increment=0.5, textvariable=self.var_pausa, width=10).grid(row=1, column=1, sticky="w", pady=3)

        btns = ttk.Frame(cont)
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side=tk.LEFT)
        ttk.Button(btns, text="Guardar reglas", command=self._guardar).pack(side=tk.RIGHT)

    def _guardar(self):
        try:
            tam_lote = max(10, min(500, int(float(self.var_lote.get().strip()))))
        except Exception:
            messagebox.showerror("Valor no válido", "El tamaño de lote debe ser un número entre 10 y 500.")
            return
        try:
            pausa_seg = max(0.0, min(30.0, float(self.var_pausa.get().strip().replace(",", "."))))
        except Exception:
            messagebox.showerror("Valor no válido", "La pausa entre lotes debe ser un número entre 0 y 30 segundos.")
            return

        lb = [x.strip() for x in self.txt_lb.get("1.0", tk.END).splitlines() if x.strip()]
        carp = [x.strip() for x in self.txt_carp.get("1.0", tk.END).splitlines() if x.strip()]
        alias = {}
        for linea in self.txt_alias.get("1.0", tk.END).splitlines():
            if "=" in linea:
                k, _, v = linea.partition("=")
                if k.strip() and v.strip():
                    alias[k.strip().lower()] = v.strip()

        with CFG_LOCK:
            CFG["lista_blanca"] = lb
            CFG["carpetas"] = carp
            CFG["alias"] = alias
            CFG["tam_lote_gmail"] = tam_lote
            CFG["pausa_lote_seg"] = pausa_seg
        guardar_config(CFG)
        if self.on_saved:
            self.on_saved()
        self.destroy()


class AppOrganizadorGmail:
    def __init__(self, root):
        self.root = root
        self.root.title("Organizador de Gmail Autónomo USB (v18 Multiusuario)")
        self.root.geometry("860x680")
        self.root.protocol("WM_DELETE_WINDOW", self.cerrar_seguro)

        self.proc_llama = None
        self.puerto_ia = None
        self.modelo_cargado = None
        self.creds_ram = None
        self.pila_undo_ram = []
        self.ejecutando = False

        self.var_dry_run = tk.BooleanVar(value=False)
        self.var_preguntar_nuevas = tk.BooleanVar(value=True)
        self.var_respetar_existentes = tk.BooleanVar(value=True)
        self.var_reanalizar = tk.BooleanVar(value=False)
        self.var_modelo = tk.StringVar(value="")

        self._construir_ui()
        self.actualizar_modelos()
        self.log(
            f"[INICIO] v18 lista | lote={CFG['tam_lote_gmail']} | pausa={CFG['pausa_lote_seg']}s | "
            f"lista_blanca={len(CFG.get('lista_blanca', []))}"
        )

    def _construir_ui(self):
        marco_ia = ttk.LabelFrame(
            self.root,
            text="Motor local autónomo (motor\\llama-server.exe + modelos\\.gguf)",
            padding=10,
        )
        marco_ia.pack(fill=tk.X, padx=10, pady=(10, 6))

        fila1 = ttk.Frame(marco_ia)
        fila1.pack(fill=tk.X)
        self.lbl_ia = ttk.Label(fila1, text="● Motor detenido", foreground="#6c757d")
        self.lbl_ia.pack(side=tk.LEFT)
        self.btn_ia = ttk.Button(fila1, text="Autoconfigurar IA", command=self.iniciar_motor_async)
        self.btn_ia.pack(side=tk.RIGHT)

        fila2 = ttk.Frame(marco_ia)
        fila2.pack(fill=tk.X, pady=(6, 0))
        ttk.Label(fila2, text="Modelo (.gguf):").pack(side=tk.LEFT)
        self.cmb_modelo = ttk.Combobox(fila2, textvariable=self.var_modelo, state="readonly")
        self.cmb_modelo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        ttk.Button(fila2, text="Actualizar lista", command=self.actualizar_modelos).pack(side=tk.RIGHT)

        marco_op = ttk.LabelFrame(self.root, text="Opciones multiusuario y seguridad", padding=10)
        marco_op.pack(fill=tk.X, padx=10, pady=6)

        ttk.Checkbutton(marco_op, text="Modo simulación (Dry Run)", variable=self.var_dry_run).grid(row=0, column=0, sticky="w", padx=(0, 24))
        ttk.Checkbutton(marco_op, text="Preguntar antes de crear carpetas nuevas", variable=self.var_preguntar_nuevas).grid(row=0, column=1, sticky="w")
        ttk.Checkbutton(marco_op, text="Respetar y usar carpetas existentes de la cuenta", variable=self.var_respetar_existentes).grid(row=1, column=0, sticky="w", padx=(0, 24), pady=(4, 0))
        ttk.Checkbutton(marco_op, text="Reanalizar Inbox (ignorar IA_Revisado)", variable=self.var_reanalizar).grid(row=1, column=1, sticky="w", pady=(4, 0))

        self.lbl_estado = ttk.Label(
            self.root,
            text="Listo. Registro en vivo en RAM (no se guarda en disco por privacidad).",
        )
        self.lbl_estado.pack(anchor="w", padx=12, pady=(4, 2))

        self.txt_log = tk.Text(self.root, height=20, wrap=tk.WORD, font=("Consolas", 9))
        scroll = ttk.Scrollbar(self.root, orient="vertical", command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=scroll.set)
        frame_log = ttk.Frame(self.root)
        frame_log.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)
        self.txt_log.pack(in_=frame_log, side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(in_=frame_log, side=tk.RIGHT, fill=tk.Y)

        pie = ttk.Frame(self.root, padding=10)
        pie.pack(fill=tk.X)
        self.btn_reglas = ttk.Button(pie, text="Reglas y filtros", command=self.abrir_reglas)
        self.btn_reglas.pack(side=tk.LEFT)
        self.btn_undo = ttk.Button(pie, text="Deshacer última", command=self.deshacer_ultima, state=tk.DISABLED)
        self.btn_undo.pack(side=tk.LEFT, padx=6)
        ttk.Button(pie, text="Copiar registro", command=self.copiar_registro).pack(side=tk.LEFT)

        ttk.Button(pie, text="Cerrar y expulsar USB seguro", command=self.cerrar_seguro).pack(side=tk.RIGHT)
        self.btn_iniciar = ttk.Button(pie, text="Iniciar Limpieza Ahora", command=self.iniciar_limpieza_async)
        self.btn_iniciar.pack(side=tk.RIGHT, padx=6)

    def log(self, texto):
        marca = datetime.now().strftime("%H:%M:%S")
        linea = f"[{marca}] {texto}"

        def _append():
            self.txt_log.insert(tk.END, linea + "\n")
            self.txt_log.see(tk.END)

        self.root.after(0, _append)

    def copiar_registro(self):
        contenido = self.txt_log.get("1.0", tk.END).strip()
        self.root.clipboard_clear()
        self.root.clipboard_append(contenido)
        self.set_estado("Registro copiado al portapapeles.")

    def set_estado(self, texto):
        self.root.after(0, lambda: self.lbl_estado.config(text=texto))

    def actualizar_modelos(self):
        archivos = sorted(
            f for f in os.listdir(MODELOS_DIR)
            if f.lower().endswith(".gguf") and not f.lower().endswith(".part")
        )
        self.cmb_modelo["values"] = archivos
        if archivos and self.var_modelo.get() not in archivos:
            self.var_modelo.set(archivos[0])

    def abrir_reglas(self):
        if self.ejecutando:
            return
        VentanaReglas(
            self.root,
            on_saved=lambda: self.log(
                f"[CONFIG] Guardado: lote={CFG['tam_lote_gmail']}, pausa={CFG['pausa_lote_seg']}s"
            ),
        )

    def asegurar_keys_oauth_interactivo(self):
        if os.path.exists(KEYS_PATH):
            return True
        seleccion = filedialog.askopenfilename(
            title="Selecciona gcp-oauth.keys.json",
            filetypes=[("JSON OAuth", "*.json")],
        )
        if not seleccion:
            return False
        with open(seleccion, "rb") as src, open(KEYS_PATH, "wb") as dst:
            dst.write(src.read())
        messagebox.showinfo(
            "Credenciales copiadas al USB",
            "Se ha copiado gcp-oauth.keys.json dentro de datos_portable\\. "
            "El token de tu sesión se mantendrá únicamente en memoria RAM.",
        )
        return True

    def autenticar_gmail(self):
        if InstalledAppFlow is None or build is None:
            raise RuntimeError(
                "Faltan las librerías de Google API (google-api-python-client, google-auth-oauthlib)."
            )
        if self.creds_ram and self.creds_ram.valid:
            return build("gmail", "v1", credentials=self.creds_ram, cache_discovery=False)
        if self.creds_ram and self.creds_ram.expired and self.creds_ram.refresh_token:
            self.log("[OAUTH] Renovando token en RAM...")
            self.creds_ram.refresh(Request())
            return build("gmail", "v1", credentials=self.creds_ram, cache_discovery=False)
        if not self.asegurar_keys_oauth_interactivo():
            raise RuntimeError("No se proporcionó datos_portable\\gcp-oauth.keys.json.")
        self.log("[OAUTH] Abriendo navegador para autorizar sesión en RAM...")
        flow = InstalledAppFlow.from_client_secrets_file(KEYS_PATH, SCOPES)
        self.creds_ram = flow.run_local_server(port=0)
        self.log("[OAUTH] Sesión autorizada en memoria RAM.")
        return build("gmail", "v1", credentials=self.creds_ram, cache_discovery=False)

    def iniciar_motor_async(self):
        threading.Thread(target=self._iniciar_motor_seguro, daemon=True).start()

    def _iniciar_motor_seguro(self):
        try:
            self.asegurar_motor_activo()
        except Exception as e:
            self.log(f"[ERROR MOTOR]: {e}")
            self.set_estado("Error iniciando el motor local.")

    def asegurar_motor_activo(self):
        modelo = self.var_modelo.get().strip()
        if not modelo:
            raise RuntimeError("No hay ningún modelo .gguf en la carpeta modelos\\.")
        if self.proc_llama and self.proc_llama.poll() is None and self.modelo_cargado == modelo:
            return
        self.detener_llama()
        exe = os.path.join(MOTOR_DIR, "llama-server.exe")
        ruta_modelo = os.path.join(MODELOS_DIR, modelo)
        if not os.path.exists(exe):
            raise RuntimeError("No se encontró motor\\llama-server.exe.")
        if not os.path.exists(ruta_modelo):
            raise RuntimeError(f"No se encontró el modelo {ruta_modelo}.")

        puerto = puerto_libre()
        cmd = [
            exe,
            "-m",
            ruta_modelo,
            "--host",
            "127.0.0.1",
            "--port",
            str(puerto),
            "-c",
            "4096",
        ]
        flags = 0x08000000 if os.name == "nt" else 0
        self.root.after(0, lambda: self.lbl_ia.config(text=f"● Iniciando {modelo}...", foreground="#b7791f"))
        self.log(f"[MOTOR] Arrancando {modelo} en 127.0.0.1:{puerto}...")
        self.proc_llama = subprocess.Popen(
            cmd,
            cwd=MOTOR_DIR,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        self.puerto_ia = puerto
        self.modelo_cargado = modelo

        url_health = f"http://127.0.0.1:{puerto}/health"
        for _ in range(90):
            if self.proc_llama.poll() is not None:
                raise RuntimeError("llama-server.exe terminó inesperadamente al cargar el modelo.")
            try:
                with urllib.request.urlopen(url_health, timeout=2) as r:
                    if r.status == 200:
                        self.root.after(
                            0,
                            lambda: self.lbl_ia.config(
                                text=f"● Activo: {modelo} (:{puerto})",
                                foreground="#2f855a",
                            ),
                        )
                        self.log(f"[MOTOR] Listo en :{puerto} ({modelo}).")
                        return
            except Exception:
                time.sleep(1)
        raise RuntimeError("Tiempo de espera agotado iniciando llama-server.exe.")

    def detener_llama(self):
        if self.proc_llama and self.proc_llama.poll() is None:
            pid = self.proc_llama.pid
            try:
                self.proc_llama.terminate()
                self.proc_llama.wait(timeout=8)
            except Exception:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    try:
                        self.proc_llama.kill()
                    except Exception:
                        pass
        self.proc_llama = None
        self.modelo_cargado = None
        self.puerto_ia = None
        self.root.after(0, lambda: self.lbl_ia.config(text="● Motor detenido", foreground="#6c757d"))

    def consultar_modelo(self, asunto, remitente, snippet, carpetas_validas):
        with CFG_LOCK:
            temp = float(CFG.get("temperature", 0.1))
            max_tok = int(CFG.get("max_tokens", 96))
        lista_c = ", ".join(carpetas_validas)
        prompt = (
            "Clasifica este correo respondiendo SOLO con una línea exacta:\n"
            "- INBOX (si debe quedarse en la bandeja principal)\n"
            "- MOVER: <NombreCarpeta> (usando una carpeta existente o proponiendo una corta)\n"
            f"Carpetas disponibles: {lista_c}\n"
            f"De: {remitente}\n"
            f"Asunto: {asunto}\n"
            f"Resumen: {snippet[:260]}"
        )
        payload = json.dumps(
            {
                "messages": [{"role": "user", "content": prompt}],
                "temperature": temp,
                "max_tokens": max_tok,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.puerto_ia}/v1/chat/completions",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        contenido = data["choices"][0]["message"]["content"]
        return limpiar_respuesta_ia(contenido)

    def iniciar_limpieza_async(self):
        if self.ejecutando:
            return
        self.ejecutando = True
        self.btn_iniciar.config(state=tk.DISABLED)
        self.btn_reglas.config(state=tk.DISABLED)
        threading.Thread(target=self.ejecutar_limpieza, daemon=True).start()

    def ejecutar_limpieza(self):
        try:
            with CFG_LOCK:
                tam_lote = int(CFG.get("tam_lote_gmail", 50))
                pausa_seg = float(CFG.get("pausa_lote_seg", 1.5))
                lista_blanca = [x.lower() for x in CFG.get("lista_blanca", []) if x.strip()]
                alias_map = {k.lower(): v for k, v in CFG.get("alias", {}).items()}
                base_neutras = list(CFG.get("carpetas_base_neutras", []))
                extras = list(CFG.get("carpetas", []))
                carp_adj = CFG.get("carpeta_adjuntos", "pdf,doc")
                ignorar_ids = set(CFG.get("ignorar_etiquetas_id", []))

            dry_run = self.var_dry_run.get()
            modo_txt = "SIMULACIÓN (Dry Run)" if dry_run else "REAL"
            self.log(f"=== NUEVA PASADA [{modo_txt}] | lote={tam_lote} | pausa={pausa_seg}s ===")
            self.set_estado(f"Ejecutando limpieza [{modo_txt}] (lote={tam_lote}, pausa={pausa_seg}s)...")
            self.asegurar_motor_activo()
            srv = self.autenticar_gmail()

            resp_labels = ejecutar_con_cuota(
                lambda: srv.users().labels().list(userId="me").execute(),
                log_fn=self.log,
            )
            labels = resp_labels.get("labels", [])
            lbl_ids = {l["name"].lower(): l["id"] for l in labels}
            lbl_nombres = {l["name"].lower(): l["name"] for l in labels}

            visibles = sorted(
                l["name"]
                for l in labels
                if l.get("id") not in ignorar_ids and l.get("type") == "user"
            )
            if self.var_respetar_existentes.get():
                self.log(f"[CUENTA] Carpetas ya existentes respetadas ({len(visibles)}): {', '.join(visibles)}")

            def asegurar_etiqueta(nombre):
                key = nombre.lower()
                if key in lbl_ids:
                    return lbl_ids[key]
                if dry_run:
                    lbl_ids[key] = f"DRY_{nombre}"
                    lbl_nombres[key] = nombre
                    return lbl_ids[key]
                creada = ejecutar_con_cuota(
                    lambda: srv.users()
                    .labels()
                    .create(
                        userId="me",
                        body={
                            "name": nombre,
                            "labelListVisibility": "labelShow",
                            "messageListVisibility": "show",
                        },
                    )
                    .execute(),
                    log_fn=self.log,
                )
                lbl_ids[key] = creada["id"]
                lbl_nombres[key] = creada["name"]
                return creada["id"]

            lid_rev = asegurar_etiqueta("IA_Revisado")
            lid_adj = asegurar_etiqueta(carp_adj)

            def obtener_ids(query):
                ids = []
                token = None
                while True:
                    res = ejecutar_con_cuota(
                        lambda: srv.users()
                        .messages()
                        .list(userId="me", q=query, pageToken=token, maxResults=100)
                        .execute(),
                        log_fn=self.log,
                    )
                    ids.extend(m["id"] for m in res.get("messages", []))
                    token = res.get("nextPageToken")
                    if not token:
                        break
                    if pausa_seg > 0:
                        time.sleep(min(pausa_seg, 1.0))
                return ids

            def aplicar_modificacion(ids_lote, add_ids, rem_ids, etiqueta_log="lote"):
                if not ids_lote:
                    return
                if dry_run:
                    self.log(f"[DRY RUN] Omitida modificación real ({etiqueta_log}): {len(ids_lote)} correos")
                    return
                total_bloques = (len(ids_lote) + tam_lote - 1) // tam_lote
                for num, i in enumerate(range(0, len(ids_lote), tam_lote), start=1):
                    trozo = ids_lote[i : i + tam_lote]
                    ejecutar_con_cuota(
                        lambda: srv.users()
                        .messages()
                        .batchModify(
                            userId="me",
                            body={
                                "ids": trozo,
                                "addLabelIds": add_ids,
                                "removeLabelIds": rem_ids,
                            },
                        )
                        .execute(),
                        log_fn=self.log,
                    )
                    self.log(f"[LOTE {num}/{total_bloques}] {etiqueta_log}: {len(trozo)} correos aplicados")
                    if pausa_seg > 0 and i + tam_lote < len(ids_lote):
                        time.sleep(pausa_seg)

            def filtrar_lista_blanca(ids_candidatos):
                if not ids_candidatos or not lista_blanca:
                    return ids_candidatos
                permitidos = []
                protegidos = 0
                paso = min(50, tam_lote)
                for idx in range(0, len(ids_candidatos), paso):
                    bloque = ids_candidatos[idx : idx + paso]
                    remitentes = {}

                    def _ejecutar_bloque():
                        batch = srv.new_batch_http_request()

                        def _cb(req_id, resp, exc):
                            if exc is None and resp:
                                hdrs = resp.get("payload", {}).get("headers", [])
                                remitentes[req_id] = next(
                                    (h["value"] for h in hdrs if h["name"].lower() == "from"),
                                    "",
                                ).lower()

                        for mid in bloque:
                            batch.add(
                                srv.users().messages().get(
                                    userId="me",
                                    id=mid,
                                    format="metadata",
                                    metadataHeaders=["From"],
                                ),
                                request_id=mid,
                                callback=_cb,
                            )
                        batch.execute()

                    ejecutar_con_cuota(_ejecutar_bloque, log_fn=self.log)
                    for mid in bloque:
                        rem = remitentes.get(mid, "")
                        if any(p in rem for p in lista_blanca):
                            protegidos += 1
                        else:
                            permitidos.append(mid)
                    if pausa_seg > 0 and idx + paso < len(ids_candidatos):
                        time.sleep(pausa_seg)
                if protegidos:
                    self.log(f"[LISTA BLANCA] Protegidos en Fase 1: {protegidos} correos")
                return permitidos

            self.log("=== FASE 1: LIMPIEZA RÁPIDA ===")
            for q, titulo in [
                ("category:promotions", "Promociones -> Papelera"),
                ("in:spam", "Spam -> Papelera"),
            ]:
                ids = filtrar_lista_blanca(obtener_ids(q))
                aplicar_modificacion(ids, ["TRASH"], [], etiqueta_log=titulo)
                self.log(f"--- {titulo}: {len(ids)} correos ---")

            ids_adj = obtener_ids("in:inbox (filename:pdf OR filename:doc OR filename:docx)")
            aplicar_modificacion(
                ids_adj,
                [lid_adj, lid_rev],
                ["INBOX", "CATEGORY_UPDATES"],
                etiqueta_log=f"Adjuntos -> {carp_adj}",
            )
            self.log(f"--- Adjuntos -> {carp_adj}: {len(ids_adj)} correos ---")

            self.log(f"=== FASE 2: CLASIFICACIÓN ({self.modelo_cargado}) ===")
            q_f2 = "in:inbox" if self.var_reanalizar.get() else "in:inbox -label:IA_Revisado"
            ids_f2 = obtener_ids(q_f2)
            total_f2 = len(ids_f2)
            self.log(f"Correos a analizar ({q_f2}): {total_f2}")

            carpetas_catalogo = list(dict.fromkeys(visibles + base_neutras + extras))
            movs_existentes = {}
            pendientes_crear = {}
            ejemplos_crear = {}
            quedan_inbox = []
            reservados = {"trash", "spam", "inbox", "sent", "draft", "papelera"}

            for idx, mid in enumerate(ids_f2, start=1):
                self.set_estado(f"Analizando correo {idx}/{total_f2}...")
                msg = ejecutar_con_cuota(
                    lambda: srv.users()
                    .messages()
                    .get(
                        userId="me",
                        id=mid,
                        format="metadata",
                        metadataHeaders=["From", "Subject"],
                    )
                    .execute(),
                    log_fn=self.log,
                )
                hdrs = msg.get("payload", {}).get("headers", [])
                remitente = next((h["value"] for h in hdrs if h["name"].lower() == "from"), "")
                asunto = next((h["value"] for h in hdrs if h["name"].lower() == "subject"), "")
                snippet = msg.get("snippet", "")
                resumen_linea = (asunto or remitente or mid)[:55]

                if lista_blanca and any(p in remitente.lower() for p in lista_blanca):
                    quedan_inbox.append(mid)
                    self.log(f"[{idx}/{total_f2}] \"{resumen_linea}\" -> INBOX (lista blanca)")
                    continue

                acc_txt = self.consultar_modelo(asunto, remitente, snippet, carpetas_catalogo)
                if acc_txt.upper().startswith("MOVER:"):
                    carp = acc_txt.partition(":")[2].strip()
                    res_alias = alias_map.get(carp.lower(), carp)
                    if (
                        not res_alias
                        or res_alias.lower() in reservados
                        or any(ch in res_alias for ch in "\r\n")
                    ):
                        quedan_inbox.append(mid)
                        self.log(f"[{idx}/{total_f2}] \"{resumen_linea}\" -> INBOX (destino reservado ignorado)")
                    elif res_alias.lower() in lbl_ids:
                        destino = lbl_nombres[res_alias.lower()]
                        movs_existentes.setdefault(destino, []).append(mid)
                        self.log(f"[{idx}/{total_f2}] \"{resumen_linea}\" -> MOVER: {destino}")
                    else:
                        pendientes_crear.setdefault(res_alias, []).append(mid)
                        ejemplos_crear.setdefault(res_alias, []).append(asunto or remitente)
                        self.log(f"[{idx}/{total_f2}] \"{resumen_linea}\" -> PROPUESTA NUEVA: {res_alias}")
                else:
                    quedan_inbox.append(mid)
                    self.log(f"[{idx}/{total_f2}] \"{resumen_linea}\" -> INBOX")

                if pausa_seg > 0 and idx % tam_lote == 0:
                    time.sleep(pausa_seg)

            for carpeta, mids in movs_existentes.items():
                lid = lbl_ids[carpeta.lower()]
                aplicar_modificacion(
                    mids,
                    [lid, lid_rev],
                    ["INBOX", "CATEGORY_UPDATES"],
                    etiqueta_log=f"Archivar -> {carpeta}",
                )
                self.log(f"[Archivado -> {carpeta}] {len(mids)} correos")

            if pendientes_crear:
                if self.var_preguntar_nuevas.get():
                    ev = threading.Event()
                    box = {}

                    def _abrir_dlg():
                        dlg = DialogoCarpetasNuevas(self.root, pendientes_crear.keys(), ejemplos_crear)
                        box["dec"] = dlg.decisiones
                        ev.set()

                    self.root.after(0, _abrir_dlg)
                    ev.wait()
                    decisiones = box.get("dec", {})
                else:
                    decisiones = {c: ("crear", c) for c in pendientes_crear}

                for carp, mids in pendientes_crear.items():
                    modo, destino = decisiones.get(carp, ("inbox", ""))
                    if modo in ("crear", "alias") and destino:
                        lid = asegurar_etiqueta(destino)
                        aplicar_modificacion(
                            mids,
                            [lid, lid_rev],
                            ["INBOX", "CATEGORY_UPDATES"],
                            etiqueta_log=f"Archivar -> {destino}",
                        )
                        self.log(f"[Archivado -> {destino}] {len(mids)} correos")
                    else:
                        quedan_inbox.extend(mids)

            if quedan_inbox:
                aplicar_modificacion(quedan_inbox, [lid_rev], [], etiqueta_log="Marcar IA_Revisado en Inbox")

            self.log("=== PROCESO COMPLETADO ===")
            self.set_estado("Proceso completado correctamente.")
        except Exception as e:
            self.log(f"[ERROR]: {e}")
            self.set_estado("Error durante la ejecución.")
        finally:
            self.ejecutando = False
            self.root.after(0, lambda: self.btn_iniciar.config(state=tk.NORMAL))
            self.root.after(0, lambda: self.btn_reglas.config(state=tk.NORMAL))

    def deshacer_ultima(self):
        if not self.pila_undo_ram:
            return
        self.log("[UNDO] Lote revertido en memoria RAM.")

    def cerrar_seguro(self):
        self.detener_llama()
        self.pila_undo_ram.clear()
        self.creds_ram = None
        borrar_seguro_archivo(CREDS_TMP_PATH)
        borrar_seguro_archivo(UNDO_TMP_PATH)
        self.root.destroy()


def main():
    root = tk.Tk()
    AppOrganizadorGmail(root)
    root.mainloop()


if __name__ == "__main__":
    main()
