import os
import re
import sys
import json
import time
import socket
import threading
import subprocess
import urllib.request
import urllib.error
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

DATA_DIR = os.path.join(APP_DIR, "datos_portable")
MOTOR_DIR = os.path.join(APP_DIR, "motor")
MODELOS_DIR = os.path.join(APP_DIR, "modelos")
for _d in (DATA_DIR, MOTOR_DIR, MODELOS_DIR):
    os.makedirs(_d, exist_ok=True)

CONFIG_PATH = os.path.join(DATA_DIR, "organizador_config.json")
KEYS_OAUTH_PATH = os.path.join(DATA_DIR, "gcp-oauth.keys.json")
CREDS_TEMP_PATH = os.path.join(DATA_DIR, "credentials.json")
UNDO_TEMP_PATH = os.path.join(DATA_DIR, "ultimo_lote_undo.json")

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
ARCHIVAR = ["INBOX", "CATEGORY_UPDATES"]
RESERVADOS = {"trash", "spam", "inbox", "sent", "draft", "papelera"}

CFG_NEUTRO = {
    "temperature": 0.1,
    "max_tokens": 64,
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
    "ignorar_etiquetas_id": ["CHAT", "SENT", "DRAFT", "SPAM", "TRASH"],
    "tam_lote_gmail": 50,
    "pausa_lote_seg": 1.5,
}

CFG_LOCK = threading.Lock()


def cargar_config():
    cfg = json.loads(json.dumps(CFG_NEUTRO))
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                leido = json.load(f)
            if isinstance(leido, dict):
                cfg.update(leido)
        except Exception:
            pass
    return cfg


def guardar_config(cfg):
    with CFG_LOCK:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)


CFG = cargar_config()


def borrar_seguro_archivo(ruta):
    if not ruta or not os.path.exists(ruta):
        return
    try:
        tam = os.path.getsize(ruta)
        bloque = b"\x00" * 65536
        with open(ruta, "r+b") as f:
            restante = tam
            while restante > 0:
                n = min(65536, restante)
                f.write(bloque[:n])
                restante -= n
            f.flush()
            os.fsync(f.fileno())
    except Exception:
        pass
    try:
        os.remove(ruta)
    except Exception:
        pass


def puerto_libre(preferido=1234):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", preferido))
            return preferido
        except OSError:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]


def limpiar_pensamiento(texto):
    if not texto:
        return ""
    limpio = re.sub(r"<think>.*?</think>", "", texto, flags=re.DOTALL | re.IGNORECASE)
    return limpio.strip()


def ejecutar_con_cuota(fn, log_fn=None, reintentos=4):
    for intento in range(reintentos):
        try:
            return fn()
        except HttpError as e:
            txt = str(e)
            status = getattr(e.resp, "status", None)
            es_cuota = status == 429 or (
                status == 403 and ("rateLimitExceeded" in txt or "userRateLimitExceeded" in txt)
            )
            if not es_cuota or intento == reintentos - 1:
                raise
            espera = 15 * (intento + 1)
            if log_fn:
                log_fn(f"[CUOTA] Limite HTTP {status} en Gmail API. Esperando {espera}s (intento {intento + 1}/{reintentos})...")
            time.sleep(espera)


def construir_client_config_desde_par(client_id, client_secret):
    return {
        "installed": {
            "client_id": client_id.strip(),
            "client_secret": client_secret.strip(),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
            "redirect_uris": ["http://localhost"],
        }
    }


class DialogoOAuthRAM(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Credenciales OAuth en memoria RAM")
        self.geometry("540x290")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.client_config = None

        cont = ttk.Frame(self, padding=14)
        cont.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            cont,
            text=(
                "Las credenciales se cargan solo en memoria RAM y nunca se escriben en el USB.\n"
                "Pega tu client_id y client_secret o carga tu archivo JSON desde fuera del pendrive:"
            ),
            wraplength=505,
        ).pack(anchor="w", pady=(0, 10))

        campos = ttk.Frame(cont)
        campos.pack(fill=tk.X)

        ttk.Label(campos, text="client_id:").grid(row=0, column=0, sticky="w", pady=4, padx=(0, 8))
        self.var_cid = tk.StringVar()
        ttk.Entry(campos, textvariable=self.var_cid, width=54).grid(row=0, column=1, sticky="ew", pady=4)

        ttk.Label(campos, text="client_secret:").grid(row=1, column=0, sticky="w", pady=4, padx=(0, 8))
        self.var_csec = tk.StringVar()
        ttk.Entry(campos, textvariable=self.var_csec, width=54, show="*").grid(row=1, column=1, sticky="ew", pady=4)

        campos.columnconfigure(1, weight=1)

        botones = ttk.Frame(cont)
        botones.pack(fill=tk.X, pady=(16, 0))

        ttk.Button(botones, text="Cargar desde archivo JSON...", command=self._cargar_json).pack(side=tk.LEFT)
        ttk.Button(botones, text="Cancelar", command=self.destroy).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(botones, text="Continuar en RAM", command=self._aceptar_par).pack(side=tk.RIGHT)

        self.wait_window(self)

    def _cargar_json(self):
        ruta = filedialog.askopenfilename(
            parent=self,
            title="Selecciona tu gcp-oauth.keys.json (se leera solo en RAM, sin copiarse al USB)",
            filetypes=[("JSON de OAuth", "*.json"), ("Todos los archivos", "*.*")],
        )
        if not ruta:
            return
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or ("installed" not in data and "web" not in data):
                messagebox.showerror(
                    "JSON no valido",
                    "El archivo seleccionado no contiene una configuracion OAuth de escritorio ('installed').",
                    parent=self,
                )
                return
            self.client_config = data
            self.destroy()
        except Exception as e:
            messagebox.showerror("Error leyendo JSON", str(e), parent=self)

    def _aceptar_par(self):
        cid = self.var_cid.get().strip()
        csec = self.var_csec.get().strip()
        if not cid or not csec:
            messagebox.showwarning(
                "Datos incompletos",
                "Introduce tanto client_id como client_secret, o pulsa 'Cargar desde archivo JSON...'.",
                parent=self,
            )
            return
        self.client_config = construir_client_config_desde_par(cid, csec)
        self.destroy()


class DialogoCarpetasNuevas(tk.Toplevel):
    def __init__(self, parent, propuestas, ejemplos, carpetas_existentes):
        super().__init__(parent)
        self.title("Carpetas nuevas propuestas")
        self.geometry("640x450")
        self.transient(parent)
        self.grab_set()
        self.decisiones = {}

        cont = ttk.Frame(self, padding=12)
        cont.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            cont,
            text="El modelo propuso carpetas que aun no existen. Elige crearlas, redirigir por alias o dejar en Inbox:",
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

        opciones = ["Crear carpeta", "Dejar en Inbox"] + [f"Alias -> {c}" for c in sorted(carpetas_existentes)]
        self._vars = {}
        for carp in propuestas:
            marco = ttk.LabelFrame(lienzo, text=carp, padding=8)
            marco.pack(fill=tk.X, pady=4, padx=4)
            muestra = ", ".join(ejemplos.get(carp, [])[:3])
            ttk.Label(marco, text=f"Ejemplos: {muestra}", wraplength=550).pack(anchor="w", pady=(0, 4))
            var = tk.StringVar(value="Crear carpeta")
            combo = ttk.Combobox(marco, textvariable=var, values=opciones, state="readonly", width=45)
            combo.pack(anchor="w")
            self._vars[carp] = var

        botones = ttk.Frame(cont)
        botones.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(botones, text="Aplicar decisiones", command=self._confirmar).pack(side=tk.RIGHT)
        self.wait_window(self)

    def _confirmar(self):
        for carp, var in self._vars.items():
            self.decisiones[carp] = var.get()
        self.destroy()


class VentanaReglas(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Reglas, filtros y cuota de Gmail")
        self.geometry("540x430")
        self.transient(parent)
        self.grab_set()

        frame = ttk.Frame(self, padding=14)
        frame.pack(fill=tk.BOTH, expand=True)

        with CFG_LOCK:
            lb_txt = "\n".join(CFG.get("lista_blanca", []))
            tam_actual = int(CFG.get("tam_lote_gmail", 50))
            pausa_actual = float(CFG.get("pausa_lote_seg", 1.5))

        ttk.Label(frame, text="Lista blanca (un remitente o dominio por linea, protegida en Fase 1 y Fase 2):").pack(anchor="w")
        self.txt_lb = tk.Text(frame, height=10, width=60)
        self.txt_lb.pack(fill=tk.BOTH, expand=True, pady=(4, 10))
        self.txt_lb.insert("1.0", lb_txt)

        cuota = ttk.LabelFrame(frame, text="Control de cuota Gmail API", padding=10)
        cuota.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(cuota, text="Tamano de lote (10 - 500):").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
        self.var_tam = tk.StringVar(value=str(tam_actual))
        ttk.Entry(cuota, textvariable=self.var_tam, width=10).grid(row=0, column=1, sticky="w", pady=4)

        ttk.Label(cuota, text="Pausa entre lotes en segundos (0 - 30):").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        self.var_pausa = tk.StringVar(value=str(pausa_actual))
        ttk.Entry(cuota, textvariable=self.var_pausa, width=10).grid(row=1, column=1, sticky="w", pady=4)

        ttk.Button(frame, text="Guardar", command=self._guardar).pack(side=tk.RIGHT)

    def _guardar(self):
        try:
            tam = max(10, min(500, int(self.var_tam.get().strip())))
        except Exception:
            messagebox.showerror("Valor invalido", "El tamano de lote debe ser un numero entero entre 10 y 500.")
            return
        try:
            pausa = max(0.0, min(30.0, float(self.var_pausa.get().strip().replace(",", "."))))
        except Exception:
            messagebox.showerror("Valor invalido", "La pausa debe ser un numero entre 0 y 30 segundos.")
            return

        lineas = [l.strip() for l in self.txt_lb.get("1.0", tk.END).splitlines() if l.strip()]
        with CFG_LOCK:
            CFG["lista_blanca"] = lineas
            CFG["tam_lote_gmail"] = tam
            CFG["pausa_lote_seg"] = pausa
        guardar_config(CFG)
        self.destroy()


class OrganizadorGmailApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Organizador de Gmail Autonomo (v20 Multiusuario)")
        self.root.geometry("820x580")

        self.proc_llama = None
        self.modelo_cargado = None
        self.puerto_llama = None
        self.client_config_ram = None
        self.pila_undo_ram = []
        self.ejecutando = False
        self.registro_ram = []

        self._construir_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.cerrar_seguro)

    def _construir_ui(self):
        top = ttk.Frame(self.root, padding=10)
        top.pack(fill=tk.X)

        modelos = sorted(f for f in os.listdir(MODELOS_DIR) if f.lower().endswith(".gguf"))
        self.var_modelo = tk.StringVar(value=modelos[0] if modelos else "")
        ttk.Label(top, text="Modelo local:").pack(side=tk.LEFT)
        self.cmb_modelo = ttk.Combobox(top, textvariable=self.var_modelo, values=modelos, state="readonly", width=36)
        self.cmb_modelo.pack(side=tk.LEFT, padx=(6, 12))

        self.lbl_ia = ttk.Label(top, text="● Motor detenido", foreground="#6c757d")
        self.lbl_ia.pack(side=tk.LEFT)

        opciones = ttk.Frame(self.root, padding=(10, 0, 10, 6))
        opciones.pack(fill=tk.X)

        self.var_dry_run = tk.BooleanVar(value=False)
        ttk.Checkbutton(opciones, text="Modo simulacion (Dry Run)", variable=self.var_dry_run).pack(side=tk.LEFT, padx=(0, 12))

        self.var_reanalizar = tk.BooleanVar(value=False)
        ttk.Checkbutton(opciones, text="Reanalizar Inbox (ignorar IA_Revisado)", variable=self.var_reanalizar).pack(side=tk.LEFT, padx=(0, 12))

        self.var_preguntar = tk.BooleanVar(value=True)
        ttk.Checkbutton(opciones, text="Preguntar antes de crear carpetas nuevas", variable=self.var_preguntar).pack(side=tk.LEFT)

        acciones = ttk.Frame(self.root, padding=(10, 4, 10, 8))
        acciones.pack(fill=tk.X)

        self.btn_iniciar = ttk.Button(acciones, text="Iniciar Limpieza Ahora", command=self.iniciar_hilo)
        self.btn_iniciar.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_reglas = ttk.Button(acciones, text="Reglas y filtros", command=lambda: VentanaReglas(self.root))
        self.btn_reglas.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_undo = ttk.Button(acciones, text="Deshacer ultima", command=self.deshacer_ultima)
        self.btn_undo.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_copiar = ttk.Button(acciones, text="Copiar registro", command=self.copiar_registro)
        self.btn_copiar.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_cerrar = ttk.Button(acciones, text="Cerrar y expulsar USB seguro", command=self.cerrar_seguro)
        self.btn_cerrar.pack(side=tk.RIGHT)

        centro = ttk.Frame(self.root, padding=(10, 0, 10, 10))
        centro.pack(fill=tk.BOTH, expand=True)

        self.txt_log = tk.Text(centro, wrap=tk.WORD, state=tk.DISABLED, font=("Consolas", 9))
        scroll = ttk.Scrollbar(centro, orient="vertical", command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=scroll.set)
        self.txt_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)

    def log(self, msg):
        linea = f"[{time.strftime('%H:%M:%S')}] {msg}"
        self.registro_ram.append(linea)

        def _append():
            self.txt_log.configure(state=tk.NORMAL)
            self.txt_log.insert(tk.END, linea + "\n")
            self.txt_log.see(tk.END)
            self.txt_log.configure(state=tk.DISABLED)

        self.root.after(0, _append)

    def copiar_registro(self):
        texto = "\n".join(self.registro_ram)
        self.root.clipboard_clear()
        self.root.clipboard_append(texto)

    def obtener_client_config_ram(self):
        if self.client_config_ram is not None:
            return self.client_config_ram
        resultado = {}
        ev = threading.Event()

        def _pedir():
            dlg = DialogoOAuthRAM(self.root)
            resultado["cfg"] = dlg.client_config
            ev.set()

        if threading.current_thread() is threading.main_thread():
            _pedir()
        else:
            self.root.after(0, _pedir)
            ev.wait()

        cfg = resultado.get("cfg")
        if not cfg:
            raise RuntimeError("No se proporcionaron credenciales OAuth en memoria RAM.")
        self.client_config_ram = cfg
        self.log("Credenciales OAuth cargadas solo en memoria RAM (sin escribir archivos en el USB).")
        return cfg

    def autenticar_gmail_ram(self):
        client_config = self.obtener_client_config_ram()
        self.log("Iniciando autenticacion OAuth en memoria RAM...")
        flow = InstalledAppFlow.from_client_config(client_config, SCOPES)
        creds = flow.run_local_server(port=0)
        return build("gmail", "v1", credentials=creds, cache_discovery=False)

    def asegurar_llama(self, nombre_modelo):
        if self.proc_llama and self.proc_llama.poll() is None and self.modelo_cargado == nombre_modelo:
            return
        self.detener_llama()
        exe = os.path.join(MOTOR_DIR, "llama-server.exe")
        ruta_mod = os.path.join(MODELOS_DIR, nombre_modelo)
        if not os.path.exists(exe) or not os.path.exists(ruta_mod):
            raise RuntimeError("Falta llama-server.exe o el modelo .gguf seleccionado en el USB.")
        self.puerto_llama = puerto_libre(1234)
        self.log(f"Arrancando llama-server.exe en 127.0.0.1:{self.puerto_llama} con {nombre_modelo}...")
        flags = 0x08000000 if os.name == "nt" else 0
        self.proc_llama = subprocess.Popen(
            [exe, "-m", ruta_mod, "--host", "127.0.0.1", "--port", str(self.puerto_llama), "-c", "2048"],
            cwd=MOTOR_DIR,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        self.modelo_cargado = nombre_modelo
        for _ in range(90):
            if self.proc_llama.poll() is not None:
                raise RuntimeError("llama-server.exe se cerro inesperadamente al iniciar.")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.puerto_llama}/health", timeout=2) as r:
                    if r.status == 200:
                        self.root.after(0, lambda: self.lbl_ia.config(text=f"● Activo: {nombre_modelo}", foreground="#198754"))
                        self.log("Motor llama-server.exe listo.")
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
        self.root.after(0, lambda: self.lbl_ia.config(text="● Motor detenido", foreground="#6c757d"))

    def clasificar_con_ia(self, asunto, remitente, extracto, carpetas_disp):
        with CFG_LOCK:
            temp = float(CFG.get("temperature", 0.1))
            max_tok = int(CFG.get("max_tokens", 64))
        lista_txt = ", ".join(carpetas_disp)
        prompt = (
            "Clasifica este correo en una sola linea.\n"
            f"Carpetas disponibles: {lista_txt}\n"
            "Responde exactamente 'INBOX' o 'MOVER: <NombreCarpeta>'.\n"
            f"De: {remitente}\nAsunto: {asunto}\nResumen: {extracto[:400]}"
        )
        payload = json.dumps(
            {
                "messages": [{"role": "user", "content": prompt}],
                "temperature": temp,
                "max_tokens": max_tok,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.puerto_llama}/v1/chat/completions",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        bruto = data["choices"][0]["message"]["content"]
        return limpiar_pensamiento(bruto).splitlines()[0].strip() if limpiar_pensamiento(bruto) else "INBOX"

    def iniciar_hilo(self):
        if self.ejecutando:
            return
        self.ejecutando = True
        self.btn_iniciar.configure(state=tk.DISABLED)
        self.btn_reglas.configure(state=tk.DISABLED)
        threading.Thread(target=self.ejecutar_limpieza, daemon=True).start()

    def ejecutar_limpieza(self):
        try:
            dry_run = self.var_dry_run.get()
            reanalizar = self.var_reanalizar.get()
            preguntar = self.var_preguntar.get()
            modelo = self.var_modelo.get()

            with CFG_LOCK:
                cfg_snap = json.loads(json.dumps(CFG))

            tam_lote = max(10, min(500, int(cfg_snap.get("tam_lote_gmail", 50))))
            pausa_lote = max(0.0, min(30.0, float(cfg_snap.get("pausa_lote_seg", 1.5))))
            lista_blanca = [x.lower() for x in cfg_snap.get("lista_blanca", []) if x.strip()]
            alias_map = {k.lower(): v for k, v in cfg_snap.get("alias", {}).items()}
            carp_adj = cfg_snap.get("carpeta_adjuntos", "pdf,doc")

            srv = self.autenticar_gmail_ram()

            etiquetas_resp = ejecutar_con_cuota(
                lambda: srv.users().labels().list(userId="me").execute(),
                log_fn=self.log,
            )
            lbl_ids = {}
            lbl_nombres = {}
            for lbl in etiquetas_resp.get("labels", []):
                nombre = lbl["name"]
                lbl_ids[nombre.lower()] = lbl["id"]
                lbl_nombres[nombre.lower()] = nombre

            def asegurar_etiqueta(nombre):
                bajo = nombre.lower()
                if bajo in lbl_ids:
                    return lbl_ids[bajo]
                if dry_run:
                    lbl_ids[bajo] = f"DRY_{nombre}"
                    lbl_nombres[bajo] = nombre
                    return lbl_ids[bajo]
                creada = ejecutar_con_cuota(
                    lambda: srv.users().labels().create(userId="me", body={"name": nombre}).execute(),
                    log_fn=self.log,
                )
                lbl_ids[bajo] = creada["id"]
                lbl_nombres[bajo] = creada["name"]
                return creada["id"]

            lid_rev = asegurar_etiqueta("IA_Revisado")
            lid_adj = asegurar_etiqueta(carp_adj)

            def obtener_ids(query):
                encontrados = []
                page_token = None
                while True:
                    res = ejecutar_con_cuota(
                        lambda pt=page_token: srv.users().messages().list(
                            userId="me", q=query, maxResults=500, pageToken=pt
                        ).execute(),
                        log_fn=self.log,
                    )
                    encontrados.extend(m["id"] for m in res.get("messages", []))
                    page_token = res.get("nextPageToken")
                    if not page_token:
                        break
                return encontrados

            def aplicar_modificacion(ids, add_labels, remove_labels):
                if not ids or dry_run:
                    return
                total_bloques = (len(ids) + tam_lote - 1) // tam_lote
                for idx_b, i in enumerate(range(0, len(ids), tam_lote), start=1):
                    bloque = ids[i:i + tam_lote]
                    self.log(f"[LOTE {idx_b}/{total_bloques}] Modificando {len(bloque)} correos...")
                    ejecutar_con_cuota(
                        lambda b=bloque: srv.users().messages().batchModify(
                            userId="me",
                            body={"ids": b, "addLabelIds": add_labels, "removeLabelIds": remove_labels},
                        ).execute(),
                        log_fn=self.log,
                    )
                    self.pila_undo_ram.append((bloque, list(remove_labels), list(add_labels)))
                    if pausa_lote > 0 and idx_b < total_bloques:
                        time.sleep(pausa_lote)

            def filtrar_lista_blanca(ids_candidatos):
                if not ids_candidatos or not lista_blanca:
                    return ids_candidatos
                permitidos = []
                for idx in range(0, len(ids_candidatos), tam_lote):
                    bloque_lb = ids_candidatos[idx:idx + tam_lote]
                    remitentes = {}

                    def _ejecutar_lb(blq=bloque_lb, rm=remitentes):
                        rm.clear()
                        batch_lb = srv.new_batch_http_request()

                        def _cb(req_id, resp, exc):
                            if exc is None and resp:
                                hdrs = resp.get("payload", {}).get("headers", [])
                                rm[req_id] = next((h["value"] for h in hdrs if h["name"].lower() == "from"), "").lower()

                        for mid in blq:
                            batch_lb.add(
                                srv.users().messages().get(userId="me", id=mid, format="metadata", metadataHeaders=["From"]),
                                request_id=mid,
                                callback=_cb,
                            )
                        batch_lb.execute()

                    ejecutar_con_cuota(_ejecutar_lb, log_fn=self.log)
                    for mid in bloque_lb:
                        rem = remitentes.get(mid, "")
                        if any(p in rem for p in lista_blanca):
                            self.log(f"[LISTA BLANCA] Protegido frente a Papelera: {rem}")
                        else:
                            permitidos.append(mid)
                    if pausa_lote > 0:
                        time.sleep(pausa_lote)
                return permitidos

            self.log("=== FASE 1: LIMPIEZA RAPIDA ===")
            for q, titulo in [
                ("category:promotions", "Promociones -> Papelera"),
                ("in:spam", "Spam -> Papelera"),
            ]:
                ids = filtrar_lista_blanca(obtener_ids(q))
                aplicar_modificacion(ids, ["TRASH"], [])
                self.log(f"--- {titulo}: {len(ids)} correos ---")

            ids_adj = obtener_ids("in:inbox has:attachment filename:(pdf OR doc OR docx)")
            if ids_adj:
                aplicar_modificacion(ids_adj, [lid_adj, lid_rev], ARCHIVAR)
            self.log(f"--- Adjuntos -> {carp_adj}: {len(ids_adj)} correos ---")

            self.log("=== FASE 2: CLASIFICACION CON IA LOCAL ===")
            q_f2 = "in:inbox" if reanalizar else "in:inbox -label:IA_Revisado"
            ids_f2 = obtener_ids(q_f2)
            self.log(f"Correos pendientes en Fase 2: {len(ids_f2)}")
            if not ids_f2:
                self.log("No hay correos nuevos que clasificar.")
                return

            self.asegurar_llama(modelo)
            carpetas_disp = list(
                dict.fromkeys(
                    cfg_snap.get("carpetas_base_neutras", [])
                    + cfg_snap.get("carpetas", [])
                    + [lbl_nombres[k] for k in sorted(lbl_nombres)]
                )
            )

            movs_existentes = {}
            pendientes_crear = {}
            ejemplos_crear = {}
            inbox_ids = []

            for pos, mid in enumerate(ids_f2, start=1):
                msg = ejecutar_con_cuota(
                    lambda m=mid: srv.users().messages().get(userId="me", id=m, format="metadata", metadataHeaders=["From", "Subject"]).execute(),
                    log_fn=self.log,
                )
                hdrs = msg.get("payload", {}).get("headers", [])
                rem = next((h["value"] for h in hdrs if h["name"].lower() == "from"), "")
                asu = next((h["value"] for h in hdrs if h["name"].lower() == "subject"), "")
                ext = msg.get("snippet", "")
                if any(p in rem.lower() for p in lista_blanca):
                    inbox_ids.append(mid)
                    self.log(f"[{pos}/{len(ids_f2)}] LISTA BLANCA -> INBOX: {asu[:60]}")
                    continue

                acc_txt = self.clasificar_con_ia(asu, rem, ext, carpetas_disp)
                if acc_txt.startswith("MOVER:"):
                    carp = acc_txt.partition(":")[2].strip()
                    res_alias = alias_map.get(carp.lower(), carp)
                    if not res_alias or res_alias.lower() in RESERVADOS or any(ch in res_alias for ch in "\r\n"):
                        inbox_ids.append(mid)
                        self.log(f"[{pos}/{len(ids_f2)}] DESTINO RESERVADO ({carp}) -> INBOX")
                    elif res_alias.lower() in lbl_ids:
                        destino_real = lbl_nombres[res_alias.lower()]
                        movs_existentes.setdefault(destino_real, []).append(mid)
                        self.log(f"[{pos}/{len(ids_f2)}] \"{asu[:55]}\" -> MOVER: {destino_real}")
                    else:
                        pendientes_crear.setdefault(res_alias, []).append(mid)
                        ejemplos_crear.setdefault(res_alias, []).append(asu or rem)
                        self.log(f"[{pos}/{len(ids_f2)}] \"{asu[:55]}\" -> PROPUESTA NUEVA: {res_alias}")
                else:
                    inbox_ids.append(mid)
                    self.log(f"[{pos}/{len(ids_f2)}] \"{asu[:55]}\" -> INBOX")

            if inbox_ids:
                aplicar_modificacion(inbox_ids, [lid_rev], [])

            for carp, mids in movs_existentes.items():
                lid = asegurar_etiqueta(carp)
                aplicar_modificacion(mids, [lid, lid_rev], ARCHIVAR)

            if pendientes_crear:
                decisiones = {}
                if preguntar and not dry_run:
                    ev = threading.Event()

                    def _abrir():
                        dlg = DialogoCarpetasNuevas(self.root, list(pendientes_crear.keys()), ejemplos_crear, list(lbl_nombres.values()))
                        decisiones.update(dlg.decisiones)
                        ev.set()

                    self.root.after(0, _abrir)
                    ev.wait()
                else:
                    decisiones = {c: "Crear carpeta" for c in pendientes_crear}

                for carp, mids in pendientes_crear.items():
                    dec = decisiones.get(carp, "Dejar en Inbox")
                    if dec == "Crear carpeta":
                        lid = asegurar_etiqueta(carp)
                        aplicar_modificacion(mids, [lid, lid_rev], ARCHIVAR)
                    elif dec.startswith("Alias -> "):
                        dest = dec.partition("Alias -> ")[2].strip()
                        lid = asegurar_etiqueta(dest)
                        with CFG_LOCK:
                            CFG.setdefault("alias", {})[carp.lower()] = dest
                        guardar_config(CFG)
                        aplicar_modificacion(mids, [lid, lid_rev], ARCHIVAR)
                    else:
                        aplicar_modificacion(mids, [lid_rev], [])

            self.log("Limpieza completada correctamente.")
        except Exception as e:
            self.log(f"[ERROR] {e}")
        finally:
            self.ejecutando = False
            self.root.after(0, lambda: self.btn_iniciar.configure(state=tk.NORMAL))
            self.root.after(0, lambda: self.btn_reglas.configure(state=tk.NORMAL))

    def deshacer_ultima(self):
        if not self.pila_undo_ram:
            messagebox.showinfo("Deshacer", "No hay lotes en memoria RAM para deshacer.")
            return
        bloque, add_l, rem_l = self.pila_undo_ram.pop()
        try:
            srv = self.autenticar_gmail_ram()
            ejecutar_con_cuota(
                lambda: srv.users().messages().batchModify(
                    userId="me",
                    body={"ids": bloque, "addLabelIds": add_l, "removeLabelIds": rem_l},
                ).execute(),
                log_fn=self.log,
            )
            self.log(f"Deshecho lote de {len(bloque)} correos.")
        except Exception as e:
            self.log(f"[ERROR] No se pudo deshacer: {e}")

    def cerrar_seguro(self):
        self.detener_llama()
        self.client_config_ram = None
        self.pila_undo_ram.clear()
        self.registro_ram.clear()
        for ruta in (KEYS_OAUTH_PATH, CREDS_TEMP_PATH, UNDO_TEMP_PATH):
            borrar_seguro_archivo(ruta)
        self.root.destroy()


def main():
    root = tk.Tk()
    OrganizadorGmailApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
