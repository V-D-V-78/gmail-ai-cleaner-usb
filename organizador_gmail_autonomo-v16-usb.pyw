import os
import re
import sys
import json
import time
import socket
import subprocess
import threading
import urllib.request
import urllib.error
import tkinter as tk
from tkinter import ttk, scrolledtext, filedialog
from collections import defaultdict
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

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
KEYS_PATH = os.path.join(DATA_DIR, "gcp-oauth.keys.json")

ARCHIVOS_SENSIBLES = [
    os.path.join(DATA_DIR, "credentials.json"),
    os.path.join(DATA_DIR, "historial_limpieza.log"),
    os.path.join(DATA_DIR, "ultimo_lote_undo.json"),
]

CFG_NEUTRO = {
    "llama_url": "http://127.0.0.1:1234/v1/chat/completions",
    "puerto_llama": 1234,
    "tamano_lote": 5,
    "context_length": 4096,
    "temperature": 0.05,
    "max_tokens": 512,
    "carpeta_adjuntos": "pdf,doc",
    "etiqueta_revisado": "IA_Revisado",
    "sincronizar_etiquetas_cuenta": True,
    "preguntar_carpetas_nuevas": True,
    "guardar_redirecciones_alias": True,
    "carpetas_base_neutras": [
        "Trabajo", "Bancos", "Compras", "Facturas",
        "Viajes", "Redes Sociales", "Servicios", "Boletines", "pdf,doc"
    ],
    "carpetas": [],
    "alias": {
        "pdf": "pdf,doc",
        "doc": "pdf,doc",
        "docx": "pdf,doc",
        "redes_sociales": "Redes Sociales"
    },
    "reglas_fijas": {},
    "lista_blanca": [],
    "ignorar_etiquetas_id": [
        "INBOX", "SENT", "DRAFT", "SPAM", "TRASH", "UNREAD", "STARRED", "IMPORTANT", "CHAT",
        "CATEGORY_PERSONAL", "CATEGORY_SOCIAL", "CATEGORY_PROMOTIONS", "CATEGORY_UPDATES", "CATEGORY_FORUMS"
    ]
}

CFG = json.loads(json.dumps(CFG_NEUTRO))
if os.path.exists(CONFIG_PATH):
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cargado = json.load(f)
        if isinstance(cargado, dict):
            CFG.update(cargado)
    except Exception:
        pass

ARCHIVAR = ["INBOX", "CATEGORY_UPDATES", "CATEGORY_SOCIAL", "CATEGORY_PROMOTIONS", "CATEGORY_FORUMS"]
DESTINOS_RESERVADOS = {"trash", "spam", "inbox", "sent", "draft", "papelera"}
PALABRAS_NO_APTAS = (
    "vision", "vl", "audio", "ocr", "coder", "math", "sql",
    "embed", "rerank", "whisper", "tts", "mmproj"
)
PALABRAS_RAZONADOR = ("qwq", "r1", "thinking", "reason")


def borrar_seguro_archivo(ruta):
    try:
        if os.path.exists(ruta) and os.path.isfile(ruta):
            tam = os.path.getsize(ruta)
            if tam > 0:
                bloque = b"\x00" * 65536
                restante = tam
                with open(ruta, "r+b") as f:
                    while restante > 0:
                        n = min(restante, len(bloque))
                        f.write(bloque[:n])
                        restante -= n
                    f.flush()
                    os.fsync(f.fileno())
            os.remove(ruta)
    except Exception:
        pass


def purgar_rastros_disco():
    for ruta in ARCHIVOS_SENSIBLES:
        borrar_seguro_archivo(ruta)


def guardar_config():
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(CFG, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def ejecutar_batch_con_reintento(batch, intentos=3):
    for n in range(intentos):
        try:
            batch.execute()
            return
        except Exception:
            if n == intentos - 1:
                raise
            time.sleep(1.5 * (2 ** n))


def puerto_libre(puerto):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", puerto))
            return True
        except OSError:
            return False


def elegir_puerto_llama(preferido=1234):
    if puerto_libre(preferido):
        return preferido
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def listar_modelos_gguf():
    encontrados = []
    if not os.path.isdir(MODELOS_DIR):
        return encontrados
    for nombre in sorted(os.listdir(MODELOS_DIR)):
        bajo = nombre.lower()
        if not bajo.endswith(".gguf"):
            continue
        if any(p in bajo for p in PALABRAS_NO_APTAS):
            continue
        encontrados.append(nombre)

    def puntuar(nombre):
        bajo = nombre.lower()
        score = 0
        if "qwen2.5" in bajo:
            score += 30
        elif "qwen" in bajo:
            score += 20
        if "instruct" in bajo or "chat" in bajo or "-it" in bajo:
            score += 20
        if "14b" in bajo:
            score += 12
        elif "7b" in bajo or "8b" in bajo:
            score += 10
        if any(p in bajo for p in PALABRAS_RAZONADOR):
            score -= 25
        return -score

    encontrados.sort(key=puntuar)
    return encontrados


class VentanaReglas(tk.Toplevel):
    def __init__(self, parent, carpetas_activas, on_save):
        super().__init__(parent)
        self.title("Reglas, alias, carpetas y lista blanca")
        self.geometry("630x540")
        self.transient(parent)
        self.grab_set()
        self.on_save = on_save

        cont = ttk.Frame(self, padding=12)
        cont.pack(fill=tk.BOTH, expand=True)

        ttk.Label(cont, text="Carpetas extra opcionales (una por línea; las existentes en Gmail siempre se respetan):").pack(anchor="w")
        self.txt_carpetas = scrolledtext.ScrolledText(cont, height=6, font=("Consolas", 9))
        self.txt_carpetas.pack(fill=tk.X, pady=(2, 8))
        self.txt_carpetas.insert(tk.END, "\n".join(carpetas_activas))

        ttk.Label(cont, text="Reglas fijas previas a la IA (formato: dominio_o_correo = Carpeta):").pack(anchor="w")
        self.txt_reglas = scrolledtext.ScrolledText(cont, height=5, font=("Consolas", 9))
        self.txt_reglas.pack(fill=tk.X, pady=(2, 8))
        for k, v in CFG.get("reglas_fijas", {}).items():
            self.txt_reglas.insert(tk.END, f"{k} = {v}\n")

        ttk.Label(cont, text="Alias y redirecciones aprendidas (formato: variante = Carpeta):").pack(anchor="w")
        self.txt_alias = scrolledtext.ScrolledText(cont, height=4, font=("Consolas", 9))
        self.txt_alias.pack(fill=tk.X, pady=(2, 8))
        for k, v in CFG.get("alias", {}).items():
            self.txt_alias.insert(tk.END, f"{k} = {v}\n")

        ttk.Label(cont, text="Lista blanca protegida frente a Papelera (un dominio o correo por línea):").pack(anchor="w")
        self.txt_blanca = scrolledtext.ScrolledText(cont, height=4, font=("Consolas", 9))
        self.txt_blanca.pack(fill=tk.X, pady=(2, 10))
        self.txt_blanca.insert(tk.END, "\n".join(CFG.get("lista_blanca", [])))

        botones = ttk.Frame(cont)
        botones.pack(fill=tk.X)
        ttk.Button(botones, text="Cancelar", command=self.destroy).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(botones, text="Guardar en USB", command=self._guardar).pack(side=tk.RIGHT)

    def _guardar(self):
        carpetas = [l.strip() for l in self.txt_carpetas.get("1.0", tk.END).splitlines() if l.strip()]
        reglas = {}
        for l in self.txt_reglas.get("1.0", tk.END).splitlines():
            if "=" in l:
                k, v = l.split("=", 1)
                if k.strip() and v.strip():
                    reglas[k.strip().lower()] = v.strip()
        alias = {}
        for l in self.txt_alias.get("1.0", tk.END).splitlines():
            if "=" in l:
                k, v = l.split("=", 1)
                if k.strip() and v.strip():
                    alias[k.strip().lower()] = v.strip()
        blanca = [l.strip().lower() for l in self.txt_blanca.get("1.0", tk.END).splitlines() if l.strip()]

        CFG["carpetas"] = carpetas
        CFG["reglas_fijas"] = reglas
        CFG["alias"] = alias
        CFG["lista_blanca"] = blanca
        guardar_config()
        if self.on_save:
            self.on_save()
        self.destroy()


class DialogoCarpetasNuevas(tk.Toplevel):
    """Permite crear carpetas nuevas o mapearlas a carpetas ya existentes (y recordar el alias)."""
    def __init__(self, parent, propuestas, existentes):
        super().__init__(parent)
        self.title("Carpetas nuevas propuestas")
        self.geometry("640x450")
        self.transient(parent)
        self.grab_set()
        self.resultado = {}
        self.recordar_alias = True
        self.controles = {}

        cont = ttk.Frame(self, padding=12)
        cont.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            cont,
            text=(
                "Estos correos proponen carpetas que todavía no existen en tu cuenta de Gmail.\n"
                "Marca las que quieras crear o elige una carpeta ya existente si coincide con tu organización:"
            ),
            wraplength=605
        ).pack(anchor="w", pady=(0, 8))

        contenedor_scroll = ttk.Frame(cont)
        contenedor_scroll.pack(fill=tk.BOTH, expand=True)

        canvas = tk.Canvas(contenedor_scroll, highlightthickness=0)
        scrollbar = ttk.Scrollbar(contenedor_scroll, orient="vertical", command=canvas.yview)
        lienzo = ttk.Frame(canvas)

        lienzo.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.create_window((0, 0), window=lienzo, anchor="nw", width=590)
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        opciones_destino = ["(Dejar en Inbox si no se crea)"] + list(existentes)
        for nombre, ejemplos in propuestas.items():
            fila = ttk.LabelFrame(lienzo, text=f" Carpeta propuesta: {nombre} ({len(ejemplos)} correo/s) ", padding=6)
            fila.pack(fill=tk.X, pady=4)

            muestra = "; ".join(ejemplos[:2])
            if muestra:
                ttk.Label(fila, text=f"Ejemplo: {muestra}", foreground="#495057", wraplength=565).pack(anchor="w", pady=(0, 4))

            sub = ttk.Frame(fila)
            sub.pack(fill=tk.X)
            var_crear = tk.BooleanVar(value=False)
            ttk.Checkbutton(sub, text=f"Crear «{nombre}»", variable=var_crear).pack(side=tk.LEFT)

            ttk.Label(sub, text="  o usar existente:").pack(side=tk.LEFT, padx=(10, 4))
            var_alt = tk.StringVar(value=opciones_destino[0])
            ttk.Combobox(sub, textvariable=var_alt, values=opciones_destino, state="readonly", width=28).pack(side=tk.LEFT, fill=tk.X, expand=True)

            self.controles[nombre] = (var_crear, var_alt)

        self.var_recordar = tk.BooleanVar(value=bool(CFG.get("guardar_redirecciones_alias", True)))
        ttk.Checkbutton(
            cont,
            text="Recordar redirecciones a carpetas existentes como alias para futuras ejecuciones",
            variable=self.var_recordar
        ).pack(anchor="w", pady=(8, 4))

        botones = ttk.Frame(cont)
        botones.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(botones, text="No crear ninguna", command=self._omitir_todas).pack(side=tk.LEFT)
        ttk.Button(botones, text="Aplicar selección", command=self._confirmar).pack(side=tk.RIGHT)
        self.protocol("WM_DELETE_WINDOW", self._omitir_todas)

    def _omitir_todas(self):
        self.recordar_alias = self.var_recordar.get()
        for nombre, (_, var_alt) in self.controles.items():
            alt = var_alt.get()
            if alt and not alt.startswith("("):
                self.resultado[nombre] = ("MAPEAR", alt)
            else:
                self.resultado[nombre] = ("OMITIR", None)
        self.destroy()

    def _confirmar(self):
        self.recordar_alias = self.var_recordar.get()
        for nombre, (var_crear, var_alt) in self.controles.items():
            alt = var_alt.get()
            if var_crear.get():
                self.resultado[nombre] = ("CREAR", nombre)
            elif alt and not alt.startswith("("):
                self.resultado[nombre] = ("MAPEAR", alt)
            else:
                self.resultado[nombre] = ("OMITIR", None)
        self.destroy()


class AppOrganizadorGmailUSB:
    def __init__(self, root):
        self.root = root
        self.root.title("Organizador de Gmail Autónomo USB (v15 Multiusuario)")
        self.root.geometry("790x670")
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.cerrar_seguro)

        self.proc_llama = None
        self.modelo_cargado = None
        self.puerto_activo = int(CFG.get("puerto_llama", 1234))
        self.pila_undo_ram = []
        self.srv_gmail = None
        self.etiquetas_detectadas = []

        purgar_rastros_disco()

        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")

        frame = ttk.Frame(root, padding=14)
        frame.pack(fill=tk.BOTH, expand=True)

        panel_ia = ttk.LabelFrame(frame, text=" Motor local autónomo (motor\\llama-server.exe + modelos\\.gguf) ", padding=10)
        panel_ia.pack(fill=tk.X, pady=(0, 10))

        fila1 = ttk.Frame(panel_ia)
        fila1.pack(fill=tk.X, pady=(0, 6))
        self.lbl_ia = ttk.Label(fila1, text="● Motor detenido", foreground="#6c757d", font=("Segoe UI", 9, "bold"))
        self.lbl_ia.pack(side=tk.LEFT)
        ttk.Button(fila1, text="Autoconfigurar IA", width=18, command=self.autoconfigurar_async).pack(side=tk.RIGHT)

        fila2 = ttk.Frame(panel_ia)
        fila2.pack(fill=tk.X)
        ttk.Label(fila2, text="Modelo (.gguf):").pack(side=tk.LEFT, padx=(0, 6))
        modelos = listar_modelos_gguf()
        self.var_modelo = tk.StringVar(value=modelos[0] if modelos else "")
        self.combo_modelos = ttk.Combobox(fila2, textvariable=self.var_modelo, values=modelos, state="readonly")
        self.combo_modelos.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        ttk.Button(fila2, text="Actualizar lista", width=15, command=self.refrescar_modelos).pack(side=tk.LEFT)

        panel_opc = ttk.LabelFrame(frame, text=" Opciones multiusuario y seguridad ", padding=8)
        panel_opc.pack(fill=tk.X, pady=(0, 10))

        self.var_dry_run = tk.BooleanVar(value=False)
        self.var_sync_cuenta = tk.BooleanVar(value=bool(CFG.get("sincronizar_etiquetas_cuenta", True)))
        self.var_preguntar_nuevas = tk.BooleanVar(value=bool(CFG.get("preguntar_carpetas_nuevas", True)))
        self.var_reanalizar = tk.BooleanVar(value=False)

        ttk.Checkbutton(panel_opc, text="Modo simulación (Dry Run)", variable=self.var_dry_run).grid(row=0, column=0, sticky="w", padx=6)
        ttk.Checkbutton(panel_opc, text="Preguntar antes de crear carpetas nuevas", variable=self.var_preguntar_nuevas).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Checkbutton(panel_opc, text="Respetar y usar carpetas existentes de la cuenta", variable=self.var_sync_cuenta).grid(row=1, column=0, sticky="w", padx=6, pady=(4, 0))
        ttk.Checkbutton(panel_opc, text="Reanalizar Inbox (ignorar IA_Revisado)", variable=self.var_reanalizar).grid(row=1, column=1, sticky="w", padx=6, pady=(4, 0))

        self.lbl_estado = ttk.Label(frame, text="Listo. Puerto local dinámico, OAuth en RAM y respeto total a tus carpetas.", font=("Segoe UI", 9))
        self.lbl_estado.pack(anchor="w", pady=(2, 3))

        self.barra = ttk.Progressbar(frame, orient="horizontal", mode="determinate")
        self.barra.pack(fill=tk.X, pady=(0, 8))

        self.log_box = scrolledtext.ScrolledText(frame, height=18, font=("Consolas", 9), state="disabled", bg="#f8f9fa")
        self.log_box.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        botones = ttk.Frame(frame)
        botones.pack(fill=tk.X)
        self.btn_reglas = ttk.Button(botones, text="Reglas y filtros", command=self.abrir_reglas)
        self.btn_reglas.pack(side=tk.LEFT)
        self.btn_undo = ttk.Button(botones, text="Deshacer última", command=self.deshacer_async, state="disabled")
        self.btn_undo.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(botones, text="Cerrar y expulsar USB seguro", command=self.cerrar_seguro).pack(side=tk.RIGHT, padx=(6, 0))
        self.btn_iniciar = ttk.Button(botones, text="Iniciar Limpieza Ahora", command=self.iniciar_async)
        self.btn_iniciar.pack(side=tk.RIGHT)

    def log(self, texto):
        self.root.after(0, self._append_log, texto)

    def _append_log(self, texto):
        self.log_box.configure(state="normal")
        self.log_box.insert(tk.END, texto + "\n")
        self.log_box.see(tk.END)
        self.log_box.configure(state="disabled")

    def progreso(self, pct, msg):
        self.root.after(0, self._set_progreso, pct, msg)

    def _set_progreso(self, pct, msg):
        self.barra["value"] = max(0.0, min(100.0, pct))
        self.lbl_estado.config(text=f"{msg} ({pct:.1f}%)")

    def asegurar_keys_oauth_interactivo(self):
        if os.path.exists(KEYS_PATH):
            return True
        evento = threading.Event()
        estado = {"ok": False}

        def _seleccionar():
            ruta = filedialog.askopenfilename(
                parent=self.root,
                title="Selecciona tu archivo OAuth de Google Cloud (gcp-oauth.keys.json)",
                filetypes=[("Archivos JSON", "*.json")]
            )
            if ruta and os.path.exists(ruta):
                try:
                    with open(ruta, "r", encoding="utf-8") as src:
                        contenido = json.load(src)
                    if "installed" in contenido or "web" in contenido:
                        with open(KEYS_PATH, "w", encoding="utf-8") as dst:
                            json.dump(contenido, dst, indent=2)
                        estado["ok"] = True
                except Exception:
                    pass
            evento.set()

        self.root.after(0, _seleccionar)
        evento.wait()
        return estado["ok"]

    def pedir_decision_carpetas_nuevas(self, propuestas, existentes):
        if not propuestas:
            return {}, False
        evento = threading.Event()
        contenedor = {}

        def _abrir():
            dlg = DialogoCarpetasNuevas(self.root, propuestas, existentes)
            self.root.wait_window(dlg)
            contenedor["res"] = dlg.resultado
            contenedor["recordar"] = dlg.recordar_alias
            evento.set()

        self.root.after(0, _abrir)
        evento.wait()
        return contenedor.get("res", {}), contenedor.get("recordar", False)

    def refrescar_modelos(self):
        modelos = listar_modelos_gguf()
        self.combo_modelos["values"] = modelos
        if modelos and self.var_modelo.get() not in modelos:
            self.var_modelo.set(modelos[0])
        self.log(f"[IA] Modelos .gguf aptos detectados en modelos\\: {len(modelos)}")

    def abrir_reglas(self):
        activas = CFG.get("carpetas") or self.etiquetas_detectadas
        VentanaReglas(self.root, activas, on_save=lambda: self.log("[CFG] Configuración guardada en datos_portable\\organizador_config.json"))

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
                        stderr=subprocess.DEVNULL
                    )
                else:
                    try:
                        self.proc_llama.kill()
                    except Exception:
                        pass
        self.proc_llama = None
        self.modelo_cargado = None
        self.root.after(0, lambda: self.lbl_ia.config(text="● Motor detenido", foreground="#6c757d"))

    def arrancar_llama(self, nombre_modelo):
        exe = os.path.join(MOTOR_DIR, "llama-server.exe")
        if not os.path.exists(exe):
            raise FileNotFoundError("No se encontró motor\\llama-server.exe en el USB.")
        ruta_modelo = os.path.join(MODELOS_DIR, nombre_modelo)
        if not os.path.exists(ruta_modelo):
            raise FileNotFoundError(f"No se encontró modelos\\{nombre_modelo}.")

        if self.proc_llama and self.proc_llama.poll() is None and self.modelo_cargado == nombre_modelo:
            return

        self.detener_llama()
        self.puerto_activo = elegir_puerto_llama(int(CFG.get("puerto_llama", 1234)))
        ctx = str(CFG.get("context_length", 4096))
        intentos = [
            [exe, "-m", ruta_modelo, "--host", "127.0.0.1", "--port", str(self.puerto_activo), "-c", ctx, "-ngl", "99"],
            [exe, "-m", ruta_modelo, "--host", "127.0.0.1", "--port", str(self.puerto_activo), "-c", ctx, "-ngl", "0"],
        ]
        url_models = f"http://127.0.0.1:{self.puerto_activo}/v1/models"
        for idx, cmd in enumerate(intentos):
            modo = "GPU+CPU" if idx == 0 else "solo CPU"
            self.log(f"[IA] Iniciando llama-server.exe en 127.0.0.1:{self.puerto_activo} con {nombre_modelo} ({modo})...")
            self.proc_llama = subprocess.Popen(
                cmd,
                cwd=MOTOR_DIR,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=0x08000000 if os.name == "nt" else 0
            )
            for _ in range(60):
                if self.proc_llama.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen(url_models, timeout=2) as r:
                        if r.status == 200:
                            self.modelo_cargado = nombre_modelo
                            self.root.after(
                                0,
                                lambda m=nombre_modelo, p=self.puerto_activo: self.lbl_ia.config(
                                    text=f"● Activo: {m} (:{p})", foreground="#198754"
                                )
                            )
                            return
                except Exception:
                    time.sleep(1.0)
        raise RuntimeError(f"No se pudo iniciar llama-server.exe con {nombre_modelo}.")

    def consultar_llm(self, mensajes, max_tokens=None, timeout=120):
        url_chat = f"http://127.0.0.1:{self.puerto_activo}/v1/chat/completions"
        payload = json.dumps({
            "model": self.modelo_cargado or "local",
            "messages": mensajes,
            "temperature": CFG.get("temperature", 0.05),
            "max_tokens": max_tokens or CFG.get("max_tokens", 512),
            "stream": False
        }).encode("utf-8")
        req = urllib.request.Request(
            url_chat,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        contenido = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        limpio = re.sub(r"<think>.*?</think>", "", contenido, flags=re.DOTALL).strip()
        ini, fin = limpio.find("{"), limpio.rfind("}")
        if ini == -1 or fin == -1:
            raise ValueError("La respuesta del modelo no contiene JSON válido.")
        return json.loads(limpio[ini:fin + 1])

    def autoconfigurar_async(self):
        threading.Thread(target=self._autoconfigurar, daemon=True).start()

    def _autoconfigurar(self):
        candidatos = listar_modelos_gguf()[:3]
        if not candidatos:
            self.log("[!] No hay modelos .gguf aptos en modelos\\.")
            return False
        for cand in candidatos:
            try:
                t0 = time.time()
                self.arrancar_llama(cand)
                res = self.consultar_llm([
                    {"role": "system", "content": "Responde únicamente con JSON válido."},
                    {"role": "user", "content": 'Carpetas: [Trabajo, Redes Sociales]. Clasifica en JSON {"1": "ACCION", "2": "ACCION"} con MOVER: Carpeta, PAPELERA o INBOX.\n1 | De:LinkedIn | Asunto:Nueva alerta de empleo\n2 | De:ana@ejemplo.com | Asunto:¿Comemos mañana?'}
                ], max_tokens=128, timeout=45)
                dt = time.time() - t0
                if isinstance(res, dict) and "1" in res and "2" in res:
                    self.root.after(0, lambda c=cand: self.var_modelo.set(c))
                    self.log(f"[AUTO-IA] Modelo validado: {cand} ({dt:.1f}s)")
                    return True
            except Exception as e:
                self.log(f"[AUTO-IA] Descartado {cand}: {e}")
        return False

    def iniciar_async(self):
        self.btn_iniciar.config(state="disabled")
        self.btn_reglas.config(state="disabled")
        threading.Thread(target=self.ejecutar_limpieza, daemon=True).start()

    def deshacer_async(self):
        threading.Thread(target=self._deshacer_ultima, daemon=True).start()

    def _deshacer_ultima(self):
        if not self.srv_gmail or not self.pila_undo_ram:
            return
        operaciones = self.pila_undo_ram.pop()
        for op in operaciones:
            try:
                self.srv_gmail.users().messages().batchModify(
                    userId="me",
                    body={
                        "ids": op["ids"],
                        "addLabelIds": op["remove"],
                        "removeLabelIds": op["add"]
                    }
                ).execute()
            except Exception as e:
                self.log(f"[!] Error al revertir lote: {e}")
        self.log(f"[DESHACER] Se revirtieron {len(operaciones)} operaciones de la última pasada.")
        if not self.pila_undo_ram:
            self.root.after(0, lambda: self.btn_undo.config(state="disabled"))

    def ejecutar_limpieza(self):
        dry_run = self.var_dry_run.get()
        preguntar_nuevas = self.var_preguntar_nuevas.get()
        sync_cuenta = self.var_sync_cuenta.get()
        reanalizar = self.var_reanalizar.get()
        ops_sesion = []

        try:
            purgar_rastros_disco()
            if not self.asegurar_keys_oauth_interactivo():
                raise FileNotFoundError("Falta datos_portable\\gcp-oauth.keys.json válido.")

            modelo = self.var_modelo.get().strip()
            if not modelo:
                if not self._autoconfigurar():
                    raise RuntimeError("No hay ningún modelo .gguf funcional disponible.")
                modelo = self.var_modelo.get().strip()
            else:
                self.arrancar_llama(modelo)

            self.progreso(5, "Solicitando autorización OAuth a Google (solo en RAM)...")
            flow = InstalledAppFlow.from_client_secrets_file(
                KEYS_PATH,
                ["https://www.googleapis.com/auth/gmail.modify"]
            )
            creds = flow.run_local_server(port=0, prompt="consent")
            srv = build("gmail", "v1", credentials=creds)
            self.srv_gmail = srv

            ignorar_sys = set(CFG.get("ignorar_etiquetas_id", []))
            alias_map = {k.lower(): v for k, v in CFG.get("alias", {}).items()}
            lbl_ids = {}
            lbl_nombres = {}
            etiquetas_usuario = []
            etq_rev = CFG.get("etiqueta_revisado", "IA_Revisado")

            for l in srv.users().labels().list(userId="me").execute().get("labels", []):
                if l["id"] not in ignorar_sys and l.get("type") == "user":
                    nom = l["name"].strip()
                    clave = nom.lower()
                    lbl_ids[clave] = l["id"]
                    lbl_nombres[clave] = nom
                    if clave != etq_rev.lower():
                        etiquetas_usuario.append(nom)

            self.etiquetas_detectadas = sorted(set(etiquetas_usuario), key=lambda x: x.lower())

            catalogo_existente = list(self.etiquetas_detectadas) if sync_cuenta else []
            sugeridas_nuevas = []
            for c in list(CFG.get("carpetas", [])) + list(CFG.get("carpetas_base_neutras", [])):
                c_res = alias_map.get(c.lower(), c)
                if c_res.lower() not in lbl_ids and c_res.lower() not in {s.lower() for s in sugeridas_nuevas}:
                    sugeridas_nuevas.append(c_res)

            if catalogo_existente:
                self.log(f"[CUENTA] Carpetas ya existentes respetadas ({len(catalogo_existente)}): {', '.join(catalogo_existente)}")
            else:
                self.log("[CUENTA] Cuenta sin carpetas previas; se ofrecerán categorías sugeridas solo si hacen falta.")

            def crear_o_obtener_etiqueta(nombre, oculta=False):
                clave_orig = nombre.strip().lower()
                nombre_alias = alias_map.get(clave_orig, nombre.strip())
                clave = nombre_alias.lower()
                if clave in lbl_ids:
                    return lbl_ids[clave], lbl_nombres[clave]
                if dry_run:
                    return f"DRY_{nombre_alias}", nombre_alias
                creada = srv.users().labels().create(
                    userId="me",
                    body={
                        "name": nombre_alias,
                        "labelListVisibility": "labelHide" if oculta else "labelShow",
                        "messageListVisibility": "hide" if oculta else "show"
                    }
                ).execute()
                lbl_ids[clave] = creada["id"]
                lbl_nombres[clave] = creada["name"]
                if not oculta and creada["name"] not in self.etiquetas_detectadas:
                    self.etiquetas_detectadas.append(creada["name"])
                return creada["id"], creada["name"]

            def aplicar_modificacion(ids, add_ids, rem_ids):
                if not ids or dry_run:
                    return
                srv.users().messages().batchModify(
                    userId="me",
                    body={"ids": ids, "addLabelIds": add_ids, "removeLabelIds": rem_ids}
                ).execute()
                ops_sesion.append({"ids": list(ids), "add": list(add_ids), "remove": list(rem_ids)})

            def obtener_ids(query):
                ids, pt = [], None
                while True:
                    res = srv.users().messages().list(userId="me", q=query, maxResults=500, pageToken=pt).execute()
                    ids.extend([m["id"] for m in res.get("messages", [])])
                    pt = res.get("nextPageToken")
                    if not pt:
                        break
                return ids

            lista_blanca = [x.lower() for x in CFG.get("lista_blanca", []) if x.strip()]

            def filtrar_lista_blanca(ids_candidatos):
                if not ids_candidatos or not lista_blanca:
                    return ids_candidatos
                permitidos = []
                for idx in range(0, len(ids_candidatos), 100):
                    bloque_lb = ids_candidatos[idx:idx + 100]
                    batch_lb = srv.new_batch_http_request()
                    remitentes = {}

                    def _cb_lb(req_id, resp, exc, rm=remitentes):
                        if exc is None and resp:
                            hdrs = resp.get("payload", {}).get("headers", [])
                            rm[req_id] = next((h["value"] for h in hdrs if h["name"].lower() == "from"), "").lower()

                    for mid in bloque_lb:
                        batch_lb.add(
                            srv.users().messages().get(userId="me", id=mid, format="metadata", metadataHeaders=["From"]),
                            request_id=mid,
                            callback=_cb_lb
                        )
                    ejecutar_batch_con_reintento(batch_lb)
                    for mid in bloque_lb:
                        rem = remitentes.get(mid, "")
                        if not any(p in rem for p in lista_blanca):
                            permitidos.append(mid)
                return permitidos

            lid_rev, _ = crear_o_obtener_etiqueta(etq_rev, oculta=True)
            carp_docs_cfg = CFG.get("carpeta_adjuntos", "pdf,doc")
            carp_docs_dest = alias_map.get(carp_docs_cfg.lower(), carp_docs_cfg)
            lid_docs_existente = lbl_ids.get(carp_docs_dest.lower())

            self.log("=== FASE 1: LIMPIEZA RÁPIDA ===")
            for q, titulo in [
                ("category:promotions", "Promociones -> Papelera"),
                ("in:spam", "Spam -> Papelera"),
            ]:
                ids = filtrar_lista_blanca(obtener_ids(q))
                for i in range(0, len(ids), 500):
                    aplicar_modificacion(ids[i:i + 500], ["TRASH"], [])
                self.log(f"--- {titulo}: {len(ids)} correos ---")

            ids_adj = obtener_ids("has:attachment (filename:pdf OR filename:doc OR filename:docx)")
            ids_adj_nuevos = []
            for i in range(0, len(ids_adj), 100):
                bloque = ids_adj[i:i + 100]
                batch = srv.new_batch_http_request()
                estado = {}

                def _cb(req_id, resp, exc, st=estado):
                    if exc is None and resp:
                        st[req_id] = resp.get("labelIds", [])

                for mid in bloque:
                    batch.add(srv.users().messages().get(userId="me", id=mid, format="minimal"), request_id=mid, callback=_cb)
                ejecutar_batch_con_reintento(batch)
                for mid in bloque:
                    if not lid_docs_existente or lid_docs_existente not in estado.get(mid, []):
                        ids_adj_nuevos.append(mid)

            pendientes_crear = defaultdict(list)
            ejemplos_crear = defaultdict(list)

            if ids_adj_nuevos:
                if lid_docs_existente:
                    for i in range(0, len(ids_adj_nuevos), 500):
                        aplicar_modificacion(ids_adj_nuevos[i:i + 500], [lid_docs_existente, lid_rev], ARCHIVAR)
                    self.log(f"--- Adjuntos -> {lbl_nombres[carp_docs_dest.lower()]}: {len(ids_adj_nuevos)} correos ---")
                else:
                    pendientes_crear[carp_docs_dest].extend(ids_adj_nuevos)
                    ejemplos_crear[carp_docs_dest].append(f"{len(ids_adj_nuevos)} correo(s) con adjuntos PDF/DOC")

            self.log(f"=== FASE 2: CLASIFICACIÓN ({modelo}) ===")
            query_pend = "(in:inbox OR category:updates)" if reanalizar else f'(in:inbox OR category:updates) -label:"{etq_rev}"'
            ids_pend = obtener_ids(query_pend)
            total = len(ids_pend)
            self.log(f"Correos a analizar: {total}")

            tam_lote = max(1, int(CFG.get("tamano_lote", 5)))
            reglas_fijas = CFG.get("reglas_fijas", {})
            existentes_txt = ", ".join(catalogo_existente) if catalogo_existente else "(ninguna todavía)"
            sugeridas_txt = ", ".join(sugeridas_nuevas)

            for i in range(0, total, tam_lote):
                bloque = ids_pend[i:i + tam_lote]
                batch = srv.new_batch_http_request()
                mapa_resp = {}

                def _cb_meta(req_id, resp, exc, mr=mapa_resp):
                    if exc is None and resp:
                        hdrs = {h["name"]: h["value"] for h in resp.get("payload", {}).get("headers", [])}
                        snip = re.sub(r"\s+", " ", resp.get("snippet", "")).strip()
                        mr[req_id] = {
                            "id": req_id,
                            "from": hdrs.get("From", "")[:60],
                            "subject": hdrs.get("Subject", "")[:80],
                            "snippet": snip[:90]
                        }

                for mid in bloque:
                    batch.add(
                        srv.users().messages().get(userId="me", id=mid, format="metadata", metadataHeaders=["From", "Subject"]),
                        request_id=mid,
                        callback=_cb_meta
                    )
                ejecutar_batch_con_reintento(batch)
                lote = [mapa_resp[mid] for mid in bloque if mid in mapa_resp]

                por_ia = []
                movs_existentes = defaultdict(list)
                papelera, inbox = [], []

                for c in lote:
                    rem_low = c["from"].lower()
                    destino_fijo = next((carp for pat, carp in reglas_fijas.items() if pat in rem_low), None)
                    if destino_fijo:
                        res_alias = alias_map.get(destino_fijo.lower(), destino_fijo)
                        if res_alias.lower() in lbl_ids:
                            movs_existentes[lbl_nombres[res_alias.lower()]].append(c["id"])
                        else:
                            pendientes_crear[res_alias].append(c["id"])
                            ejemplos_crear[res_alias].append(c["subject"] or c["from"])
                    else:
                        por_ia.append(c)

                if por_ia:
                    mapa_num = {str(idx + 1): c for idx, c in enumerate(por_ia)}
                    lineas = "\n".join(
                        f"{idx + 1} | De:{c['from']} | Asunto:{c['subject']} | Extracto:{c['snippet']}"
                        for idx, c in enumerate(por_ia)
                    )
                    prompt = (
                        f"Carpetas que el usuario YA TIENE creadas (úsalas siempre primero si el tema coincide): [{existentes_txt}]\n"
                        f"Carpetas nuevas opcionales (solo si ninguna existente encaja): [{sugeridas_txt}]\n"
                        "Devuelve únicamente JSON válido: {\"1\": \"ACCION\"} usando:\n"
                        "- \"PAPELERA\" (spam, phishing o publicidad no deseada)\n"
                        "- \"MOVER: NombreCarpeta\"\n"
                        "- \"INBOX\" (correo personal, gestión relevante o duda)\n\n"
                        f"{lineas}\n/no_think"
                    )
                    try:
                        decisiones = self.consultar_llm([
                            {"role": "system", "content": "Responde únicamente con JSON válido."},
                            {"role": "user", "content": prompt}
                        ])
                    except urllib.error.HTTPError as e:
                        det = e.read().decode("utf-8", errors="replace")[:240]
                        self.log(f"[!] Lote omitido (HTTP {e.code}): {det}")
                        decisiones = {}
                    except Exception as e:
                        self.log(f"[!] Lote omitido: {e}")
                        decisiones = {}

                    vistos = set()
                    for num, acc in decisiones.items():
                        item = mapa_num.get(str(num).strip())
                        if not item:
                            continue
                        vistos.add(item["id"])
                        acc_txt = str(acc).strip()
                        rem_low = item["from"].lower()
                        protegido = any(p in rem_low for p in lista_blanca)

                        if acc_txt == "PAPELERA" and not protegido:
                            papelera.append(item["id"])
                        elif acc_txt.startswith("MOVER:"):
                            carp = acc_txt.partition(":")[2].strip()
                            res_alias = alias_map.get(carp.lower(), carp)
                            if not res_alias or res_alias.lower() in DESTINOS_RESERVADOS or any(ch in res_alias for ch in "\r\n"):
                                inbox.append(item["id"])
                            elif res_alias.lower() in lbl_ids:
                                movs_existentes[lbl_nombres[res_alias.lower()]].append(item["id"])
                            else:
                                pendientes_crear[res_alias].append(item["id"])
                                ejemplos_crear[res_alias].append(item["subject"] or item["from"])
                        else:
                            inbox.append(item["id"])

                    for item in por_ia:
                        if item["id"] not in vistos:
                            inbox.append(item["id"])

                if papelera:
                    aplicar_modificacion(papelera, ["TRASH"], ARCHIVAR)
                    self.log(f"[Papelera] {len(papelera)} correos")
                for carp, mids in movs_existentes.items():
                    lid, nom = crear_o_obtener_etiqueta(carp)
                    aplicar_modificacion(mids, [lid, lid_rev], ARCHIVAR)
                    self.log(f"[Archivado -> {nom}] {len(mids)} correos")
                if inbox:
                    aplicar_modificacion(inbox, ["INBOX", lid_rev], ["CATEGORY_UPDATES"])
                    self.log(f"[Conservado en Inbox] {len(inbox)} correos")

                procesados = min(total, i + len(bloque))
                self.progreso((procesados / total) * 100 if total else 100, f"Clasificando: {procesados}/{total}")

            if pendientes_crear:
                if preguntar_nuevas and not dry_run:
                    decisiones_usuario, recordar = self.pedir_decision_carpetas_nuevas(ejemplos_crear, self.etiquetas_detectadas)
                elif dry_run:
                    for carp, mids in pendientes_crear.items():
                        self.log(f"[Simulación - carpeta nueva propuesta: {carp}] {len(mids)} correos (no se crea automáticamente)")
                    decisiones_usuario, recordar = {c: ("OMITIR", None) for c in pendientes_crear}, False
                else:
                    decisiones_usuario, recordar = {c: ("CREAR", c) for c in pendientes_crear}, False

                hubo_alias_nuevo = False
                for carp, mids in pendientes_crear.items():
                    accion, destino = decisiones_usuario.get(carp, ("OMITIR", None))
                    if accion in ("CREAR", "MAPEAR") and destino:
                        lid, nom = crear_o_obtener_etiqueta(destino)
                        aplicar_modificacion(mids, [lid, lid_rev], ARCHIVAR)
                        if accion == "MAPEAR" and recordar and carp.lower() != nom.lower():
                            CFG.setdefault("alias", {})[carp.lower()] = nom
                            hubo_alias_nuevo = True
                        etq_log = "Creada y archivado" if accion == "CREAR" else "Redirigido a existente"
                        self.log(f"[{etq_log} -> {nom}] {len(mids)} correos")
                    else:
                        aplicar_modificacion(mids, ["INBOX", lid_rev], ["CATEGORY_UPDATES"])
                        self.log(f"[Carpeta '{carp}' omitida -> Inbox] {len(mids)} correos")

                if hubo_alias_nuevo:
                    guardar_config()
                    self.log("[CFG] Redirecciones guardadas como alias en datos_portable\\organizador_config.json")

            if ops_sesion and not dry_run:
                self.pila_undo_ram.append(ops_sesion)
                self.root.after(0, lambda: self.btn_undo.config(state="normal"))

            self.progreso(100, "Simulación completada" if dry_run else "Limpieza completada")
            self.log("=== PROCESO COMPLETADO ===")
        except Exception as e:
            self.log(f"[ERROR]: {e}")
            self.progreso(0, "Error durante la ejecución")
        finally:
            purgar_rastros_disco()
            if reanalizar:
                self.root.after(0, lambda: self.var_reanalizar.set(False))
            self.root.after(0, lambda: self.btn_iniciar.config(state="normal"))
            self.root.after(0, lambda: self.btn_reglas.config(state="normal"))

    def cerrar_seguro(self):
        self.detener_llama()
        self.pila_undo_ram.clear()
        self.srv_gmail = None
        purgar_rastros_disco()
        self.root.destroy()


def adquirir_bloqueo():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 58435))
        return s
    except socket.error:
        return None


if __name__ == "__main__":
    lock = adquirir_bloqueo()
    if lock is None:
        sys.exit(0)
    root = tk.Tk()
    app = AppOrganizadorGmailUSB(root)
    root.mainloop()
