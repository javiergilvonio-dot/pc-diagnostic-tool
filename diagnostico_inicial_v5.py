"""
Diagnóstico de PC (Windows) - SOLO LECTURA, no modifica nada en tu equipo.

Requisitos: Python 3.9+  y  pip install psutil
Uso:        python diagnostico_inicial.py      (mejor como Administrador)
Salida:     reporte HTML (se abre solo) + JSON en Escritorio\\Reportes_DiagnosticoPC

Temperaturas y frecuencias: usa LibreHardwareMonitor (carpeta 'lhm' junto al script).
Para la temperatura del CPU hace falta, además, ejecutar como administrador y tener
instalado el driver PawnIO. Si algo falta, el programa lo avisa y sigue con el resto.
"""
import ctypes
import hashlib
import html
import json
import ntpath
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone

import psutil

GB = 1024 ** 3
LHM_DLL = "LibreHardwareMonitorLib.dll"
VERSION = "v5 (04-dic-2026)"
SEG_REPOSO = 6      # segundos de medición en reposo
SEG_CARGA = 20      # segundos de la prueba de esfuerzo del CPU


# ---------- utilidades ----------
def ps(comando):
    """Ejecuta PowerShell y devuelve una lista de dicts (o [] si falla)."""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"{comando} | ConvertTo-Json -Depth 3 -Compress"],
            capture_output=True, text=True, timeout=90)
        salida = r.stdout.strip()
        if not salida:
            return []
        datos = json.loads(salida)
        return datos if isinstance(datos, list) else [datos]
    except Exception:
        return []


def tam_carpeta(ruta):
    total = 0
    for raiz, _, archivos in os.walk(ruta, onerror=lambda e: None):
        for a in archivos:
            try:
                total += os.path.getsize(os.path.join(raiz, a))
            except OSError:
                pass
    return total


def es_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def pawnio_instalado():
    try:
        import winreg
    except ImportError:
        return False
    rutas = [r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO",
             r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO"]
    for ruta in rutas:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ruta):
                return True
        except OSError:
            pass
    return False


def _fecha_ps(valor):
    """Convierte fechas de PowerShell ('/Date(1556668800000)/', ISO o WMI) a AAAA-MM-DD."""
    if not valor:
        return None
    s = str(valor)
    m = re.search(r"/Date\((-?\d+)", s)
    if m:
        try:
            return datetime.fromtimestamp(int(m.group(1)) / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s) or re.match(r"(\d{4})(\d{2})(\d{2})", s)
    return "-".join(m.groups()) if m else s


def seguro(fn, defecto, *args):
    """Ejecuta una lectura opcional: si falla, devuelve un valor por defecto en vez de romper todo."""
    try:
        return fn(*args)
    except Exception:
        return defecto


def _reg_valor(raiz, ruta, nombre):
    """Lee un valor del registro; devuelve None si no existe."""
    try:
        import winreg
        with winreg.OpenKey(raiz, ruta) as clave:
            return winreg.QueryValueEx(clave, nombre)[0]
    except (OSError, ImportError):
        return None


# ---------- recolección básica ----------
def info_sistema():
    arranque = datetime.fromtimestamp(psutil.boot_time())
    return {
        "so": f"{platform.system()} {platform.release()} ({platform.version()})",
        "equipo": platform.node(),
        "encendido_desde": arranque.strftime("%Y-%m-%d %H:%M"),
        "horas_encendido": round((time.time() - psutil.boot_time()) / 3600, 1),
    }


def info_cpu():
    datos = ps("Get-CimInstance Win32_Processor | "
               "Select Name,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed,SocketDesignation")
    return datos[0] if datos else {}


def info_placa_base():
    """Identificación de placa, equipo OEM y BIOS mediante SMBIOS/WMI."""
    placas = ps("Get-CimInstance Win32_BaseBoard | "
                "Select Manufacturer,Product,Version")
    equipos = ps("Get-CimInstance Win32_ComputerSystem | Select Manufacturer,Model")
    bios = ps("Get-CimInstance Win32_BIOS | Select SMBIOSBIOSVersion,Version,ReleaseDate")
    return {
        "placas": placas,
        "equipo": equipos[0] if equipos else {},
        "bios": ({**bios[0], "ReleaseDate": _fecha_ps(bios[0].get("ReleaseDate"))} if bios else {}),
    }


def info_ram():
    modulos = ps("Get-CimInstance Win32_PhysicalMemory | "
                 "Select Manufacturer,PartNumber,Capacity,Speed,ConfiguredClockSpeed,"
                 "SMBIOSMemoryType,FormFactor,DeviceLocator,BankLabel")
    arreglos = ps("Get-CimInstance Win32_PhysicalMemoryArray | "
                  "Select MaxCapacity,MaxCapacityEx,MemoryDevices,Use,Location")
    tipos = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4",
             30: "LPDDR4", 34: "DDR5", 35: "LPDDR5"}
    maximos, ranuras = [], 0
    memoria_sistema = [a for a in arreglos if a.get("Use") in (3, None)] or arreglos
    for a in memoria_sistema:
        ex, basico = a.get("MaxCapacityEx"), a.get("MaxCapacity")
        try:
            # Ambos valores vienen en kilobytes (documentación de Microsoft)
            kb = int(ex) if ex not in (None, 0, "0") else int(basico)
            capacidad = kb / (1024 * 1024)
            if capacidad > 0:
                maximos.append(capacidad)
        except (TypeError, ValueError):
            pass
        try:
            ranuras += int(a.get("MemoryDevices") or 0)
        except (TypeError, ValueError):
            pass

    detalle = []
    for m in modulos:
        try:
            capacidad = round(int(m.get("Capacity", 0)) / GB, 1)
        except (TypeError, ValueError):
            capacidad = 0
        try:
            codigo_tipo = int(m.get("SMBIOSMemoryType") or 0)
        except (TypeError, ValueError):
            codigo_tipo = 0
        detalle.append({
            "fabricante": str(m.get("Manufacturer") or "").strip(),
            "parte": str(m.get("PartNumber") or "").strip(),
            "capacidad_gb": capacidad,
            "velocidad_soportada_mhz": m.get("Speed"),
            "velocidad_actual_mhz": m.get("ConfiguredClockSpeed"),
            "tipo": tipos.get(codigo_tipo, f"Desconocido (SMBIOS {codigo_tipo})" if codigo_tipo else "No identificado"),
            "formato": m.get("FormFactor"),
            "ranura": m.get("DeviceLocator") or m.get("BankLabel"),
        })
    ocupadas = len([m for m in detalle if m["capacidad_gb"] > 0])
    return {
        "total_gb": round(psutil.virtual_memory().total / GB, 1),
        "capacidad_maxima_gb_firmware": round(sum(maximos), 1) if maximos else None,
        "ranuras_totales": ranuras or None,
        "ranuras_ocupadas": ocupadas,
        "ranuras_libres_estimadas": max(0, ranuras - ocupadas) if ranuras else None,
        "arreglos": arreglos,
        "modulos": detalle,
    }


def info_gpu():
    return ps("Get-CimInstance Win32_VideoController | "
              "Select Name,DriverVersion,DriverDate,CurrentRefreshRate")


def info_discos():
    fisicos = ps("Get-PhysicalDisk | Select FriendlyName,MediaType,BusType,Size,HealthStatus")
    particiones = []
    for p in psutil.disk_partitions():
        try:
            u = psutil.disk_usage(p.mountpoint)
            particiones.append({
                "unidad": p.mountpoint,
                "total_gb": round(u.total / GB, 1),
                "libre_gb": round(u.free / GB, 1),
                "libre_pct": round(100 - u.percent, 1),
            })
        except OSError:
            pass
    return {"fisicos": [{
        "nombre": d.get("FriendlyName"),
        "tipo": d.get("MediaType"),
        "bus": d.get("BusType"),
        "tam_gb": round(int(d.get("Size", 0)) / GB),
        "salud": d.get("HealthStatus"),
    } for d in fisicos], "particiones": particiones}


def info_salud_discos():
    """Temperatura, desgaste y horas de uso que reporta el propio disco (SMART)."""
    datos = ps("Get-PhysicalDisk | ForEach-Object { $c = $_ | Get-StorageReliabilityCounter; "
               "[pscustomobject]@{Nombre=$_.FriendlyName; Temp=$c.Temperature; "
               "Desgaste=$c.Wear; Horas=$c.PowerOnHours} }")

    def num(x):
        try:
            v = float(x)
            return v if v > 0 else None
        except (TypeError, ValueError):
            return None

    return [{"nombre": d.get("Nombre"), "temp": num(d.get("Temp")),
             "desgaste": (float(d["Desgaste"]) if d.get("Desgaste") is not None else None),
             "horas": num(d.get("Horas"))} for d in datos]


def info_memoria_virtual():
    pf = ps("Get-CimInstance Win32_PageFileUsage | Select Name,AllocatedBaseSize,CurrentUsage")
    return [{"archivo": p.get("Name"),
             "tam_mb": p.get("AllocatedBaseSize"),
             "uso_mb": p.get("CurrentUsage")} for p in pf]


def _valores_registro(raiz, ruta):
    """Devuelve {nombre: valor} de una clave del registro (o {} si no existe)."""
    import winreg
    salida = {}
    try:
        with winreg.OpenKey(raiz, ruta) as clave:
            i = 0
            while True:
                try:
                    nombre, valor, _ = winreg.EnumValue(clave, i)
                    salida[nombre] = valor
                    i += 1
                except OSError:
                    break
    except OSError:
        pass
    return salida


def info_inicio():
    """Programas de inicio con su estado real (Activo/Desactivado), igual que el
    Administrador de tareas: Windows guarda el estado en la clave StartupApproved."""
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion"
    aprob = base + r"\Explorer\StartupApproved"
    HKCU, HKLM = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE
    fuentes = [
        (HKCU, base + r"\Run", HKCU, aprob + r"\Run", "Usuario"),
        (HKLM, base + r"\Run", HKLM, aprob + r"\Run", "Equipo"),
        (HKLM, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run",
         HKLM, aprob + r"\Run32", "Equipo (32 bits)"),
    ]
    resultado = []
    for raiz, ruta, raiz_a, ruta_a, origen in fuentes:
        aprobados = _valores_registro(raiz_a, ruta_a)
        for nombre, comando in _valores_registro(raiz, ruta).items():
            marca = aprobados.get(nombre)
            desactivado = bool(isinstance(marca, bytes) and marca and marca[0] & 1)
            resultado.append({"nombre": nombre, "comando": str(comando),
                              "origen": origen, "habilitado": not desactivado})

    carpetas = [
        (os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup"),
         HKCU, "Carpeta Inicio (usuario)"),
        (os.path.join(os.environ.get("ProgramData", ""), r"Microsoft\Windows\Start Menu\Programs\StartUp"),
         HKLM, "Carpeta Inicio (equipo)"),
    ]
    for carpeta, raiz_a, origen in carpetas:
        if not os.path.isdir(carpeta):
            continue
        aprobados = _valores_registro(raiz_a, aprob + r"\StartupFolder")
        for archivo in os.listdir(carpeta):
            if archivo.lower() == "desktop.ini":
                continue
            marca = aprobados.get(archivo)
            desactivado = bool(isinstance(marca, bytes) and marca and marca[0] & 1)
            resultado.append({"nombre": os.path.splitext(archivo)[0],
                              "comando": os.path.join(carpeta, archivo),
                              "origen": origen, "habilitado": not desactivado})
    return resultado


def info_temporales():
    rutas = {
        "Temp del usuario": os.environ.get("TEMP", ""),
        "Temp de Windows": r"C:\Windows\Temp",
        "Descargas de Windows Update": r"C:\Windows\SoftwareDistribution\Download",
    }
    res = {}
    for nombre, ruta in rutas.items():
        if ruta and os.path.isdir(ruta):
            res[nombre] = round(tam_carpeta(ruta) / GB, 2)
    return res


def plan_energia():
    try:
        r = subprocess.run(["powercfg", "/getactivescheme"],
                           capture_output=True, text=True, timeout=15)
        return r.stdout.strip()
    except Exception:
        return "No se pudo leer"


# ---------- sensores (temperaturas, frecuencias, potencia) ----------
PS_SENSORES = r'''
param([string]$Carpeta,[string]$Salida,[string]$Listo,[string]$Parar,[int]$Max=120)
$ErrorActionPreference='Stop'
try{
  foreach($n in 'HidSharp.dll','LibreHardwareMonitorLib.dll'){
    $p=Join-Path $Carpeta $n
    if(Test-Path -LiteralPath $p){[void][Reflection.Assembly]::LoadFrom($p)}
  }
  $pc=New-Object LibreHardwareMonitor.Hardware.Computer
  $pc.IsCpuEnabled=$true
  $pc.IsGpuEnabled=$true
  $pc.Open()
}catch{
  $m=($_.Exception.Message -replace '\r?\n',' ')
  "ERROR`t$m" | Out-File -LiteralPath $Salida -Encoding utf8
  New-Item -ItemType File -Path $Listo -Force | Out-Null
  exit 1
}
$ErrorActionPreference='SilentlyContinue'
function Leer($h,$d){
  $h.Update()
  foreach($s in $h.Sensors){
    if($s.Value -ne $null){
      $d["$($h.HardwareType)|$($h.Name)|$($s.SensorType)|$($s.Name)"]=[math]::Round([double]$s.Value,1)
    }
  }
  foreach($sh in $h.SubHardware){ Leer $sh $d }
}
New-Item -ItemType File -Path $Listo -Force | Out-Null
$t0=Get-Date
while(-not (Test-Path -LiteralPath $Parar) -and (((Get-Date)-$t0).TotalSeconds -lt $Max)){
  $d=@{}
  foreach($h in $pc.Hardware){ Leer $h $d }
  $d['t']=[math]::Round(([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds())/1000,2)
  ($d | ConvertTo-Json -Compress) | Add-Content -LiteralPath $Salida -Encoding utf8
  Start-Sleep -Milliseconds 800
}
$pc.Close()
'''


def buscar_lhm():
    """Carpeta que contiene LibreHardwareMonitorLib.dll (junto al script o dentro del .exe)."""
    bases = []
    if getattr(sys, "frozen", False):
        bases += [getattr(sys, "_MEIPASS", ""), os.path.dirname(sys.executable)]
    else:
        bases.append(os.path.dirname(os.path.abspath(__file__)))
    for b in bases + [os.path.join(x, "lhm") for x in bases]:
        if b and os.path.isfile(os.path.join(b, LHM_DLL)):
            return b
    return None


def buscar_nvidia_smi():
    for ruta in (shutil.which("nvidia-smi"),
                 r"C:\Windows\System32\nvidia-smi.exe",
                 r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"):
        if ruta and os.path.isfile(ruta):
            return ruta
    return None


def _leer_nvidia(exe):
    """Una lectura de nvidia-smi en el mismo formato de claves que LibreHardwareMonitor."""
    try:
        r = subprocess.run(
            [exe, "--query-gpu=name,temperature.gpu,utilization.gpu,clocks.current.graphics,"
                  "clocks.max.graphics,power.draw,memory.used,memory.total,fan.speed",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10)
        p = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
        if len(p) < 9:
            return None

        def num(x):
            try:
                return float(x)
            except ValueError:
                return None

        base = f"NVSMI|{p[0]}|"
        mapa = [("Temperature", "GPU Core"), ("Load", "GPU Core"), ("Clock", "GPU Core"),
                ("Clock", "GPU Core Max"), ("Power", "GPU Power"),
                ("SmallData", "GPU Memory Used"), ("SmallData", "GPU Memory Total"),
                ("Control", "GPU Fan")]
        d = {}
        for (tipo, nombre), v in zip(mapa, [num(x) for x in p[1:9]]):
            if v is not None:
                d[f"{base}{tipo}|{nombre}"] = v
        return d or None
    except Exception:
        return None


def _hilo_nvidia(exe, parar, muestras):
    while not parar.is_set():
        d = _leer_nvidia(exe)
        if d:
            d["t"] = round(time.time(), 2)
            muestras.append(d)
        parar.wait(1.0)


def _leer_muestras(ruta):
    muestras, error = [], None
    try:
        with open(ruta, encoding="utf-8-sig", errors="replace") as f:
            for linea in f:
                linea = linea.strip()
                if linea.startswith("ERROR"):
                    error = linea.split("\t", 1)[-1]
                elif linea.startswith("{"):
                    try:
                        muestras.append(json.loads(linea))
                    except ValueError:
                        pass
    except OSError:
        pass
    return muestras, error


def _agregar(muestras, t0, t1):
    """Resumen por sensor dentro de una ventana de tiempo: min, promedio, máximo y 'fin'
    (promedio de las últimas 5 lecturas, o sea el valor sostenido)."""
    claves = {}
    for m in muestras:
        if t0 <= m.get("t", 0) <= t1:
            for k, v in m.items():
                if k != "t" and isinstance(v, (int, float)):
                    claves.setdefault(k, []).append(v)
    out = {}
    for k, vals in claves.items():
        ult = vals[-5:]
        out[k] = {"min": min(vals), "prom": round(sum(vals) / len(vals), 1),
                  "max": max(vals), "fin": round(sum(ult) / len(ult), 1)}
    return out


TEMP_ABORTO = 100   # °C: si el CPU llega a esta temperatura, la prueba se detiene sola


def _vigilar_temperatura(ruta, abortar, fin, info):
    """Mientras dura la prueba de esfuerzo, lee la última muestra de sensores y la detiene
    si el CPU alcanza TEMP_ABORTO °C."""
    while not fin.is_set():
        try:
            with open(ruta, "rb") as f:
                f.seek(0, 2)
                tam = f.tell()
                f.seek(max(0, tam - 4096))
                cola = f.read().decode("utf-8", "replace")
            lineas = [x for x in cola.splitlines() if x.strip().startswith("{")]
            if lineas:
                d = json.loads(lineas[-1])
                temps = [v for k, v in d.items()
                         if k.startswith("Cpu|") and "|Temperature|" in k
                         and "distance" not in k.lower() and "tjmax" not in k.lower()
                         and isinstance(v, (int, float))]
                if temps and max(temps) >= TEMP_ABORTO:
                    info["abortada_a"] = max(temps)
                    abortar.set()
                    return
        except (OSError, ValueError):
            pass
        fin.wait(1.0)


def prueba_cpu(segundos, abortar=None):
    """Carga todos los hilos del CPU calculando SHA-256 (hashlib libera el GIL).
    Devuelve MB/s procesados: sirve para comparar tu PC contra sí misma más adelante.
    Si se activa 'abortar', se detiene antes."""
    hilos = os.cpu_count() or 4
    buf = os.urandom(1 << 20)
    inicio = time.time()
    fin = inicio + segundos
    cuenta = [0] * hilos

    def trabajo(i):
        n = 0
        while time.time() < fin and not (abortar and abortar.is_set()):
            hashlib.sha256(buf).digest()
            n += 1
        cuenta[i] = n

    ts = [threading.Thread(target=trabajo, args=(i,)) for i in range(hilos)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return round(sum(cuenta) / max(0.1, time.time() - inicio), 1)


def prueba_disco_escritura(mb=256):
    """Velocidad de escritura secuencial en la unidad del sistema (con fsync)."""
    ruta = os.path.join(tempfile.gettempdir(), "diagpc_test.bin")
    bloque = os.urandom(4 * 1024 * 1024)
    try:
        t0 = time.perf_counter()
        with open(ruta, "wb", buffering=0) as f:
            for _ in range(mb // 4):
                f.write(bloque)
            os.fsync(f.fileno())
        return round(mb / (time.perf_counter() - t0), 1)
    except OSError:
        return None
    finally:
        try:
            os.remove(ruta)
        except OSError:
            pass


def medir_sensores(prueba_carga):
    sens = {"admin": es_admin(), "pawnio": pawnio_instalado(), "lhm": False,
            "lhm_error": None, "nvidia_smi": False, "reposo": {}, "carga": {},
            "cpu_mbs": None, "carga_abortada_c": None}
    carpeta_dll = buscar_lhm()
    exe_nv = buscar_nvidia_smi()
    sens["nvidia_smi"] = bool(exe_nv)
    tmp = tempfile.mkdtemp(prefix="diagpc_")
    salida = os.path.join(tmp, "muestras.jsonl")
    listo = os.path.join(tmp, "listo.flag")
    parar_f = os.path.join(tmp, "parar.flag")
    proc = None

    try:
        if carpeta_dll:
            ps1 = os.path.join(tmp, "sensores.ps1")
            with open(ps1, "w", encoding="utf-8-sig") as f:
                f.write(PS_SENSORES)
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1,
                 "-Carpeta", carpeta_dll, "-Salida", salida, "-Listo", listo,
                 "-Parar", parar_f, "-Max", "120"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            t_espera = time.time()
            while not os.path.exists(listo) and proc.poll() is None and time.time() - t_espera < 45:
                time.sleep(0.3)
            _, err = _leer_muestras(salida)
            if err:
                sens["lhm_error"] = err
                proc = None

        muestras_nv = []
        parar_nv = threading.Event()
        hilo_nv = None
        if exe_nv:
            hilo_nv = threading.Thread(target=_hilo_nvidia, args=(exe_nv, parar_nv, muestras_nv),
                                       daemon=True)
            hilo_nv.start()

        print(f"  Midiendo en reposo ({SEG_REPOSO} s, no uses el PC)...")
        t_r0 = time.time()
        time.sleep(SEG_REPOSO)
        t_r1 = time.time()

        t_c0 = t_c1 = None
        if prueba_carga:
            print(f"  Prueba de esfuerzo del CPU ({SEG_CARGA} s)...")
            t_c0 = time.time()
            abortar, fin_vig, info_aborto = threading.Event(), threading.Event(), {}
            if proc is not None:
                threading.Thread(target=_vigilar_temperatura,
                                 args=(salida, abortar, fin_vig, info_aborto), daemon=True).start()
            sens["cpu_mbs"] = prueba_cpu(SEG_CARGA, abortar)
            fin_vig.set()
            sens["carga_abortada_c"] = info_aborto.get("abortada_a")
            t_c1 = time.time()

        parar_nv.set()
        if hilo_nv:
            hilo_nv.join(timeout=5)
        muestras = list(muestras_nv)
        if proc is not None:
            open(parar_f, "w").close()
            try:
                proc.wait(timeout=25)
            except subprocess.TimeoutExpired:
                proc.kill()
            m, _ = _leer_muestras(salida)
            muestras += m

        sens["reposo"] = _agregar(muestras, t_r0, t_r1)
        if prueba_carga:
            sens["carga"] = _agregar(muestras, t_c0 + 2, t_c1)   # descarta 2 s de subida
        sens["lhm"] = any(k.split("|", 1)[0] != "NVSMI" for k in sens["reposo"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return sens


# ---------- configuración para juegos ----------
class _DEVMODEW(ctypes.Structure):
    """Estructura DEVMODEW de Windows (220 bytes) para consultar los modos de pantalla."""
    _fields_ = [
        ("dmDeviceName", ctypes.c_uint16 * 32),
        ("dmSpecVersion", ctypes.c_uint16), ("dmDriverVersion", ctypes.c_uint16),
        ("dmSize", ctypes.c_uint16), ("dmDriverExtra", ctypes.c_uint16),
        ("dmFields", ctypes.c_uint32),
        ("dmPositionX", ctypes.c_int32), ("dmPositionY", ctypes.c_int32),
        ("dmDisplayOrientation", ctypes.c_uint32), ("dmDisplayFixedOutput", ctypes.c_uint32),
        ("dmColor", ctypes.c_int16), ("dmDuplex", ctypes.c_int16),
        ("dmYResolution", ctypes.c_int16), ("dmTTOption", ctypes.c_int16),
        ("dmCollate", ctypes.c_int16),
        ("dmFormName", ctypes.c_uint16 * 32),
        ("dmLogPixels", ctypes.c_uint16),
        ("dmBitsPerPel", ctypes.c_uint32), ("dmPelsWidth", ctypes.c_uint32),
        ("dmPelsHeight", ctypes.c_uint32), ("dmDisplayFlags", ctypes.c_uint32),
        ("dmDisplayFrequency", ctypes.c_uint32),
        ("dmICMMethod", ctypes.c_uint32), ("dmICMIntent", ctypes.c_uint32),
        ("dmMediaType", ctypes.c_uint32), ("dmDitherType", ctypes.c_uint32),
        ("dmReserved1", ctypes.c_uint32), ("dmReserved2", ctypes.c_uint32),
        ("dmPanningWidth", ctypes.c_uint32), ("dmPanningHeight", ctypes.c_uint32),
    ]


def info_monitor():
    """Resolución y Hz actuales de la pantalla principal, y los Hz máximos que el driver
    ofrece a esa misma resolución."""
    try:
        enum = ctypes.windll.user32.EnumDisplaySettingsW
        dm = _DEVMODEW()
        dm.dmSize = ctypes.sizeof(_DEVMODEW)
        if not enum(None, -1, ctypes.byref(dm)):          # -1 = modo actual
            return None
        ancho, alto, actual = dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency
        maximo = actual
        for i in range(4000):
            m = _DEVMODEW()
            m.dmSize = ctypes.sizeof(_DEVMODEW)
            if not enum(None, i, ctypes.byref(m)):
                break
            if m.dmPelsWidth == ancho and m.dmPelsHeight == alto and m.dmDisplayFrequency > 1:
                maximo = max(maximo, m.dmDisplayFrequency)
        return {"ancho": ancho, "alto": alto, "hz_actual": actual, "hz_max": maximo}
    except Exception:
        return None


def leer_rebar_nvidia(exe):
    """Tamaño de la ventana BAR1 (MiB) de una GPU NVIDIA: 256 = Resizable BAR apagado;
    valores grandes (≥ 1024) = activo."""
    try:
        r = subprocess.run([exe, "-q", "-d", "MEMORY"], capture_output=True, text=True, timeout=15)
        m = re.search(r"BAR1 Memory Usage\s*Total\s*:\s*(\d+)\s*MiB", r.stdout)
        return int(m.group(1)) if m else None
    except Exception:
        return None


def info_red():
    """Adaptadores de red activos y su tipo (Wi-Fi o Ethernet)."""
    datos = ps("Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | "
               "Select Name,PhysicalMediaType,LinkSpeed")
    res = []
    for d in datos:
        crudo = str(d.get("PhysicalMediaType") or "")
        if "802.11" in crudo or "wireless" in crudo.lower():
            tipo = "Wi-Fi"
        elif "802.3" in crudo:
            tipo = "Ethernet"
        else:
            tipo = crudo or "Otro"
        res.append({"nombre": d.get("Name"), "tipo": tipo, "velocidad": d.get("LinkSpeed")})
    return res


def info_juegos(gpus, exe_nvidia):
    """Configuración de Windows que influye en los juegos. Todo es de solo lectura."""
    try:
        import winreg
    except ImportError:
        return {}
    HKCU, HKLM = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE
    j = {}

    # Modo Juego (si no hay valor guardado, Windows lo trae activado)
    barra = r"Software\Microsoft\GameBar"
    auto = _reg_valor(HKCU, barra, "AutoGameModeEnabled")
    permitir = _reg_valor(HKCU, barra, "AllowAutoGameMode")
    j["modo_juego"] = {"activado": not (auto == 0 or permitir == 0),
                       "explicito": auto is not None or permitir is not None}

    # Programación de GPU acelerada por hardware (HAGS): 2 = activada, 1 = desactivada
    hw = _reg_valor(HKLM, r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode")
    try:
        build = int(platform.version().split(".")[2])
    except (IndexError, ValueError):
        build = 0
    estado = "activada" if hw == 2 else "desactivada" if hw == 1 else "no_disponible"
    j["hags"] = {"valor": hw, "estado": estado, "build": build}

    # Captura de Xbox Game Bar
    dvr = r"Software\Microsoft\Windows\CurrentVersion\GameDVR"
    j["captura"] = {
        "game_dvr": _reg_valor(HKCU, r"System\GameConfigStore", "GameDVR_Enabled"),
        "segundo_plano": _reg_valor(HKCU, dvr, "HistoricalCaptureEnabled"),
    }

    # Integridad de memoria (seguridad basada en virtualización)
    hvci = _reg_valor(HKLM, r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios"
                            r"\HypervisorEnforcedCodeIntegrity", "Enabled")
    j["integridad_memoria"] = (hvci == 1)

    # Preferencias de GPU por aplicación (Configuración > Pantalla > Gráficos)
    ruta_pref = r"Software\Microsoft\DirectX\UserGpuPreferences"
    valores = _valores_registro(HKCU, ruta_pref)
    prefs = []
    for nombre, valor in valores.items():
        if nombre == "DirectXUserGlobalSettings":
            continue
        m = re.search(r"GpuPreference=(\d)", str(valor))
        es_ruta = ("\\" in nombre) or ("/" in nombre)
        prefs.append({"ruta": nombre, "exe": ntpath.basename(nombre) if es_ruta else nombre,
                      "preferencia": int(m.group(1)) if m else 0,
                      "existe": os.path.isfile(nombre) if es_ruta else None})
    j["preferencias_gpu"] = prefs
    m = re.search(r"SwapEffectUpgradeEnable=(\d)", str(valores.get("DirectXUserGlobalSettings", "")))
    j["optimizacion_ventana"] = int(m.group(1)) if m else None

    # Drivers de GPU (fecha) – se ignoran los adaptadores virtuales/básicos
    drivers = []
    for g in gpus:
        nombre = str(g.get("Name") or "")
        if any(x in nombre.lower() for x in ("basic", "remote", "virtual", "parsec", "meta")):
            continue
        fecha = _fecha_ps(g.get("DriverDate"))
        dias = None
        if fecha:
            try:
                dias = (datetime.now() - datetime.strptime(fecha, "%Y-%m-%d")).days
            except ValueError:
                pass
        drivers.append({"nombre": nombre, "version": g.get("DriverVersion"),
                        "fecha": fecha, "dias": dias})
    j["drivers_gpu"] = drivers

    j["monitor"] = info_monitor()
    j["red"] = seguro(info_red, [])
    j["rebar_mb"] = leer_rebar_nvidia(exe_nvidia) if exe_nvidia else None
    return j


def hallazgos_juegos(r):
    """Problemas concretos de configuración que afectan la experiencia en juegos."""
    h = []
    j = r.get("juegos") or {}
    if not j:
        return h

    if not j["modo_juego"]["activado"]:
        h.append(("BAJO", "El Modo Juego de Windows está desactivado. Activarlo ayuda a mantener los FPS "
                          "más estables y evita que Windows Update instale drivers o pida reiniciar mientras juegas."))
    if j["hags"]["estado"] == "desactivada":
        h.append(("BAJO", "La programación de GPU acelerada por hardware (HAGS) está desactivada. Con GPU y "
                          "driver compatibles puede reducir la carga del CPU y la latencia; el efecto varía según "
                          "el juego, así que puedes probarla y revertirla. NVIDIA la recomienda para DLSS Frame "
                          "Generation en las RTX serie 40."))
    if j["captura"].get("segundo_plano") == 1:
        h.append(("MEDIO", "La grabación en segundo plano de Xbox Game Bar está activa: graba el juego de forma "
                           "continua y consume GPU, CPU y disco. Desactívala en Configuración > Juegos > Capturas "
                           "si no la usas."))
    mon = j.get("monitor")
    if mon and mon["hz_actual"] and mon["hz_actual"] + 5 <= mon["hz_max"]:
        h.append(("MEDIO", f"Tu pantalla está a {mon['hz_actual']} Hz, pero el driver ofrece hasta "
                           f"{mon['hz_max']} Hz a {mon['ancho']}×{mon['alto']}. Súbela en Configuración > Sistema > "
                           "Pantalla > Pantalla avanzada: los juegos se ven más fluidos."))
    prefs = j.get("preferencias_gpu", [])
    ahorro = [p["exe"] for p in prefs if p["preferencia"] == 1]
    if len(j.get("drivers_gpu", [])) >= 2 and ahorro:
        h.append(("MEDIO", "Estas aplicaciones están forzadas a la GPU de ahorro de energía: "
                           + ", ".join(ahorro[:5]) + ". Si son juegos, cámbialos a Alto rendimiento en "
                           "Configuración > Sistema > Pantalla > Gráficos."))
    if j.get("optimizacion_ventana") == 0:
        h.append(("BAJO", "Las optimizaciones para juegos en ventana están desactivadas. Mejoran la latencia en "
                          "juegos DirectX 10/11 en ventana o sin bordes."))

    ram = r["ram"]
    mods = [m for m in ram["modulos"] if m["capacidad_gb"] > 0]
    soldada = any(str(m.get("tipo", "")).startswith("LPDDR") for m in mods)
    if len(mods) == 1 and not soldada and (ram.get("ranuras_totales") or 0) >= 2:
        h.append(("MEDIO", "Tu RAM es un solo módulo (canal único) y la placa tiene más ranuras. Con dos módulos "
                           "iguales (doble canal) se gana ancho de banda, algo que se nota en juegos, sobre todo "
                           "con gráficos integrados."))

    drivers = j.get("drivers_gpu", [])
    for d in drivers:
        if len(drivers) > 1 and "intel" in d["nombre"].lower():
            continue      # con tarjeta dedicada, el driver del gráfico integrado importa menos
        if d["dias"] is not None and d["dias"] > 180:
            h.append(("BAJO", f"El driver de {d['nombre']} es del {d['fecha']} (hace unos {d['dias'] // 30} meses). "
                              "Los drivers nuevos suelen traer mejoras para juegos recientes."))
    return h


def notas_juegos(r):
    """Observaciones informativas: no restan puntaje."""
    j = r.get("juegos") or {}
    notas = []
    if not j:
        return notas
    if j["hags"]["estado"] == "no_disponible":
        notas.append("La programación de GPU acelerada por hardware (HAGS) no está disponible: depende de que la "
                     "GPU, su driver (WDDM 2.7 o superior) y Windows 10 2004 o posterior la soporten.")
    if j.get("integridad_memoria"):
        notas.append("La Integridad de memoria (seguridad basada en virtualización) está activada. Protege tu "
                     "equipo y, en algunos equipos y juegos, puede costar unos pocos FPS. No recomendamos "
                     "desactivarla solo por rendimiento.")
    rb = j.get("rebar_mb")
    if rb is not None:
        if rb >= 1024:
            notas.append(f"Resizable BAR parece activo (ventana BAR1 de {rb:,} MiB).")
        else:
            notas.append("Resizable BAR no parece activo (ventana BAR1 de 256 MiB). Si tu GPU es RTX 30/40 o "
                         "equivalente y tu placa lo soporta, puede activarse en la BIOS (Above 4G Decoding + "
                         "Resizable BAR); en GPUs antiguas esta opción no existe.")
    red = j.get("red") or []
    if red and all(x["tipo"] == "Wi-Fi" for x in red):
        notas.append("Tu conexión activa es Wi-Fi. Para juegos online, un cable Ethernet suele dar una latencia "
                     "más estable.")
    viejas = [p["exe"] for p in j.get("preferencias_gpu", []) if p["existe"] is False]
    if viejas:
        notas.append(f"Hay {len(viejas)} preferencias de GPU de programas que ya no existen en el disco "
                     f"(por ejemplo {viejas[0]}). Puedes quitarlas en Configuración > Sistema > Pantalla > Gráficos.")
    return notas


# ---------- interpretación de sensores ----------
def _sel(fase, prefijos, tipo, incluye=None, excluye=None, hw=None):
    res = []
    for clave, st in fase.items():
        partes = clave.split("|", 3)
        if len(partes) != 4:
            continue
        h_tipo, h_nombre, s_tipo, s_nombre = partes
        if s_tipo != tipo or not any(h_tipo.startswith(p) for p in prefijos):
            continue
        if hw and h_nombre != hw:
            continue
        n = s_nombre.lower()
        if incluye and not any(x in n for x in incluye):
            continue
        if excluye and any(x in n for x in excluye):
            continue
        res.append(st)
    return res


def _mx(lista, campo, minimo=0):
    v = [s[campo] for s in lista if s.get(campo) is not None and s[campo] > minimo]
    return max(v) if v else None


def _prom(lista, campo):
    v = [s[campo] for s in lista if s.get(campo) is not None and s[campo] > 0]
    return round(sum(v) / len(v), 1) if v else None


def construir_resumen(sens, salud_discos):
    rep, car = sens["reposo"], sens["carga"]
    ex_t = ["distance", "tjmax"]
    ex_c = ["bus", "effective"]
    cpu = {
        "temp_reposo": _mx(_sel(rep, ["Cpu"], "Temperature", excluye=ex_t), "prom"),
        "temp_carga": _mx(_sel(car, ["Cpu"], "Temperature", excluye=ex_t), "max"),
        "mhz_reposo": _mx(_sel(rep, ["Cpu"], "Clock", incluye=["core"], excluye=ex_c), "prom"),
        "mhz_pico_carga": _mx(_sel(car, ["Cpu"], "Clock", incluye=["core"], excluye=ex_c), "max"),
        "mhz_sostenido_carga": _prom(_sel(car, ["Cpu"], "Clock", incluye=["core"], excluye=ex_c), "fin"),
        "w_reposo": _mx(_sel(rep, ["Cpu"], "Power", incluye=["package"]), "prom"),
        "w_carga": _mx(_sel(car, ["Cpu"], "Power", incluye=["package"]), "fin"),
        "benchmark_mbs": sens["cpu_mbs"],
    }

    gpu = {}
    elegido = None
    for pref in ["GpuNvidia", "GpuAmd", "NVSMI", "GpuIntel"]:
        for clave in rep:
            partes = clave.split("|", 3)
            if len(partes) == 4 and partes[0].startswith(pref) and partes[2] == "Temperature":
                elegido = (partes[0], partes[1])
                break
        if elegido:
            break
    if elegido:
        tipo_hw, nombre = elegido
        pre = [tipo_hw]
        gpu = {
            "nombre": nombre,
            "fuente": "nvidia-smi" if tipo_hw == "NVSMI" else "LibreHardwareMonitor",
            "temp": _mx(_sel(rep, pre, "Temperature", hw=nombre), "prom"),
            "carga_pct": _mx(_sel(rep, pre, "Load", incluye=["gpu core"], hw=nombre), "prom", -1),
            "mhz": _mx(_sel(rep, pre, "Clock", incluye=["gpu core"], excluye=["max"], hw=nombre), "prom"),
            "mhz_max": _mx(_sel(rep, pre, "Clock", incluye=["gpu core max"], hw=nombre), "prom"),
            "watts": _mx(_sel(rep, pre, "Power", hw=nombre), "prom"),
            "vram_usada_mb": _mx(_sel(rep, pre, "SmallData", incluye=["memory used"], hw=nombre), "prom"),
            "vram_total_mb": _mx(_sel(rep, pre, "SmallData", incluye=["memory total"], hw=nombre), "prom"),
            "ventilador_pct": _mx(_sel(rep, pre, "Control", incluye=["fan"], hw=nombre), "prom"),
        }
    return {"cpu": cpu, "gpu": gpu, "discos": salud_discos}


def evaluar_temp(comp, valor, en_carga=False, gpu_carga=0):
    """Devuelve 'ok', 'warn' o 'bad' según el componente y el contexto."""
    if valor is None:
        return None
    if comp == "cpu":
        lim = (85, 95) if en_carga else (55, 65)
    elif comp == "gpu":
        lim = (80, 88) if (gpu_carga or 0) > 40 else (65, 75)
    else:
        lim = (60, 70)
    return "bad" if valor >= lim[1] else "warn" if valor >= lim[0] else "ok"


def _peor(niveles):
    for n in ("bad", "warn", "ok"):
        if n in niveles:
            return n
    return "ok"


def construir_avisos(sens, resumen, hizo_carga):
    """Mensajes que explican qué falta para ver más datos (no restan puntaje)."""
    av = []
    cpu = resumen["cpu"]
    if cpu["temp_reposo"] is None and cpu["temp_carga"] is None:
        motivos = []
        if not sens["lhm"]:
            if sens["lhm_error"]:
                motivos.append("no se pudo iniciar el lector de sensores")
            else:
                motivos.append("el lector de sensores (LibreHardwareMonitor) no está incluido")
        if not sens["admin"]:
            motivos.append("el programa no se ejecutó como administrador")
        if not sens["pawnio"]:
            motivos.append("el controlador PawnIO no está instalado")
        av.append(("No se pudo leer la temperatura del CPU. Posibles causas: "
                   + "; ".join(motivos or ["tu CPU no expone ese sensor"]) + ".",
                   None if sens["pawnio"] else "winget install namazso.PawnIO"))
    if not hizo_carga:
        av.append(("No se hizo la prueba de esfuerzo, así que no hay temperaturas bajo carga. "
                   "Es la medida que mejor revela problemas de refrigeración.", None))
    return av


# ---------- diagnóstico (reglas simples y explicadas) ----------
def diagnosticar(r):
    h = []

    ram = r["ram"]
    if ram["total_gb"] <= 8:
        h.append(("ALTO", f"Tienes {ram['total_gb']} GB de RAM. Para juegos actuales "
                          "16 GB es lo recomendable; con 8 GB habrá tirones."))
    for m in ram["modulos"]:
        sop, act = m["velocidad_soportada_mhz"], m["velocidad_actual_mhz"]
        if sop and act and act < sop:
            h.append(("ALTO", f"Tu RAM soporta {sop} MHz pero corre a {act} MHz. "
                              "Activar XMP/EXPO en la BIOS suele dar FPS extra."))
            break

    for d in r["discos"]["fisicos"]:
        if d["salud"] and d["salud"] != "Healthy":
            h.append(("ALTO", f"El disco {d['nombre']} reporta salud: {d['salud']}. "
                              "Haz respaldo ya."))
        if d["tipo"] == "HDD":
            h.append(("MEDIO", f"{d['nombre']} es un HDD. Un SSD mejoraría tiempos de "
                               "arranque y carga de juegos más que cualquier ajuste."))
    for p in r["discos"]["particiones"]:
        if p["libre_pct"] < 15:
            h.append(("MEDIO", f"La unidad {p['unidad']} tiene solo {p['libre_pct']}% libre "
                               "(menos de 15% afecta el rendimiento)."))

    total_tmp = sum(r["temporales"].values())
    if total_tmp > 1:
        h.append(("BAJO", f"Hay {total_tmp:.1f} GB de temporales que se pueden limpiar."))

    n_act = sum(1 for i in r["inicio"] if i["habilitado"])
    if n_act > 8:
        h.append(("MEDIO", f"{n_act} programas activos se inician con Windows. "
                           "Revisa cuáles no necesitas."))

    if "ahorro" in r["plan_energia"].lower() or "power saver" in r["plan_energia"].lower():
        h.append(("ALTO", "Plan de energía en ahorro: limita el rendimiento de CPU."))
    if r["sistema"]["horas_encendido"] > 24 * 7:
        h.append(("BAJO", "El equipo lleva más de 7 días sin reiniciarse."))

    # --- temperaturas ---
    nivel = {"warn": "MEDIO", "bad": "ALTO"}
    cpu, gpu = r["resumen"]["cpu"], r["resumen"]["gpu"]
    n = evaluar_temp("cpu", cpu["temp_reposo"])
    if n in nivel:
        h.append((nivel[n], f"El CPU está a {cpu['temp_reposo']:.0f} °C en reposo, más de lo normal. "
                            "Revisa el cooler, la pasta térmica y el flujo de aire de la caja."))
    n = evaluar_temp("cpu", cpu["temp_carga"], True)
    if n in nivel:
        h.append((nivel[n], f"Bajo carga el CPU llegó a {cpu['temp_carga']:.0f} °C. "
                            "Con juegos pesados puede subir más: conviene mejorar la refrigeración."))
    pico, sost = cpu["mhz_pico_carga"], cpu["mhz_sostenido_carga"]
    if cpu["temp_carga"] and cpu["temp_carga"] >= 90 and pico and sost and sost / pico < 0.85:
        h.append(("ALTO", "Posible reducción de velocidad por calor (throttling): bajo carga el CPU "
                          f"bajó de {pico:.0f} a {sost:.0f} MHz mientras estaba muy caliente."))
    if gpu.get("temp") is not None:
        n = evaluar_temp("gpu", gpu["temp"], False, gpu.get("carga_pct"))
        if n in nivel:
            h.append((nivel[n], f"La GPU está a {gpu['temp']:.0f} °C con poca actividad. "
                                "Revisa ventiladores y polvo."))
    for d in r["resumen"]["discos"]:
        n = evaluar_temp("disco", d["temp"])
        if n in nivel:
            h.append((nivel[n], f"El disco {d['nombre']} está a {d['temp']:.0f} °C. "
                                "Temperaturas altas acortan su vida útil y pueden bajar su velocidad."))
        if d["desgaste"] is not None and d["desgaste"] >= 70:
            h.append(("MEDIO" if d["desgaste"] < 90 else "ALTO",
                      f"El disco {d['nombre']} reporta {d['desgaste']:.0f}% de desgaste. "
                      "Planifica un reemplazo y respalda tus datos."))
    ab = r["sensores"].get("carga_abortada_c")
    if ab:
        h.append(("ALTO", f"La prueba de esfuerzo se detuvo por seguridad: el CPU llegó a {ab:.0f} °C en pocos "
                          "segundos. Revisa que el cooler esté bien montado y girando, y la pasta térmica, "
                          "antes de exigir el equipo con juegos."))
    h.extend(hallazgos_juegos(r))
    return h


# ---------- reporte HTML ----------
CSS = """
:root{--bg:#f4f6fa;--card:#fff;--txt:#1b2230;--sub:#667085;--line:#e4e8ef;
--ok:#12a150;--warn:#e8a200;--bad:#e5484d;--acc:#4f6bed;--okbg:#e6f6ec;--warnbg:#fff4d6;--badbg:#fdeaea;--lowbg:#eef1fb}
@media (prefers-color-scheme:dark){:root{--bg:#0f131a;--card:#181e28;--txt:#e8ecf3;--sub:#98a2b3;--line:#2a3140;
--okbg:#12301f;--warnbg:#3a2f0b;--badbg:#3b1618;--lowbg:#1c2338}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);font-family:"Segoe UI",system-ui,-apple-system,Arial,sans-serif;line-height:1.5}
.wrap{max-width:1000px;margin:0 auto;padding:28px 18px 50px}
header{display:flex;gap:24px;align-items:center;flex-wrap:wrap;background:var(--card);border:1px solid var(--line);border-radius:18px;padding:24px}
.ring{--p:0;--c:var(--ok);width:120px;height:120px;border-radius:50%;flex:none;
background:conic-gradient(var(--c) calc(var(--p)*1%),var(--line) 0);display:grid;place-items:center}
.ring div{width:92px;height:92px;border-radius:50%;background:var(--card);display:grid;place-items:center;text-align:center}
.ring b{font-size:30px;line-height:1}.ring small{display:block;color:var(--sub);font-size:11px}
h1{margin:0 0 4px;font-size:24px}.sub{color:var(--sub);font-size:14px}
.estado{display:inline-block;margin-top:8px;padding:3px 12px;border-radius:99px;font-weight:600;font-size:13px;color:#fff}
h2{font-size:17px;margin:30px 0 12px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px}
.card .t{color:var(--sub);font-size:12px;text-transform:uppercase;letter-spacing:.06em}
.card .v{font-size:17px;font-weight:600;margin:4px 0 2px;word-break:break-word}
.card .d{color:var(--sub);font-size:13px}
.big{font-size:34px;font-weight:700;line-height:1.1;margin:6px 0}
.big small{font-size:14px;font-weight:500;color:var(--sub)}
.meter{height:8px;border-radius:99px;background:var(--line);overflow:hidden;margin:8px 0}
.meter i{display:block;height:100%;border-radius:99px}
.hall{display:flex;gap:12px;align-items:flex-start;border-radius:12px;padding:12px 14px;margin-bottom:9px;border:1px solid var(--line)}
.hall.ALTO{background:var(--badbg)}.hall.MEDIO{background:var(--warnbg)}.hall.BAJO{background:var(--lowbg)}
.tag{flex:none;font-size:11px;font-weight:700;padding:3px 9px;border-radius:99px;color:#fff;margin-top:2px}
.ALTO .tag{background:var(--bad)}.MEDIO .tag{background:var(--warn)}.BAJO .tag{background:var(--acc)}
.nada{background:var(--okbg);border-radius:12px;padding:14px;color:var(--ok);font-weight:600}
.aviso{background:var(--lowbg);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin:10px 0;font-size:14px}
.aviso code{background:var(--card);padding:2px 8px;border-radius:6px;border:1px solid var(--line);font-size:13px}
.tabla{background:var(--card);border:1px solid var(--line);border-radius:14px;overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:10px 14px;border-bottom:1px solid var(--line);white-space:nowrap}
th{color:var(--sub);font-size:12px;text-transform:uppercase;letter-spacing:.05em}
tr:last-child td{border-bottom:0}
td.wrapc{white-space:normal;word-break:break-all;color:var(--sub);font-size:12px}
.bar{height:8px;border-radius:99px;background:var(--line);min-width:120px;overflow:hidden}
.bar i{display:block;height:100%;border-radius:99px}
.pill{padding:2px 10px;border-radius:99px;font-size:12px;font-weight:600}
.pill.ok{background:var(--okbg);color:var(--ok)}.pill.off{background:var(--lowbg);color:var(--sub)}.pill.bad{background:var(--badbg);color:var(--bad)}.pill.warn{background:var(--warnbg);color:var(--warn)}
td.txt{white-space:normal;color:var(--sub);font-size:13px;min-width:260px}
footer{margin-top:34px;color:var(--sub);font-size:12px;text-align:center}
@media print{body{background:#fff}.card,.tabla,header{break-inside:avoid}}
"""
COL = {"ok": "var(--ok)", "warn": "var(--warn)", "bad": "var(--bad)"}
ESTADO_T = {"ok": "Normal", "warn": "Elevada", "bad": "Alta"}


def _tabla(cabeceras, filas):
    th = "".join(f"<th>{html.escape(c)}</th>" for c in cabeceras)
    return f'<div class="tabla"><table><tr>{th}</tr>{"".join(filas)}</table></div>'


def _f(v, unidad="", dec=0):
    return "—" if v is None else f"{v:,.{dec}f}{unidad}"


def _tarjeta_temp(titulo, valor, nivel, lineas):
    col = COL[nivel]
    pct = max(0, min(100, (valor - 20) / 80 * 100))
    detalle = "".join(f'<div class="d">{html.escape(x)}</div>' for x in lineas)
    return (f'<div class="card"><div class="t">{html.escape(titulo)}</div>'
            f'<div class="big" style="color:{col}">{valor:.0f}<small> °C · {ESTADO_T[nivel]}</small></div>'
            f'<div class="meter"><i style="width:{pct:.0f}%;background:{col}"></i></div>{detalle}</div>')


def html_temperaturas(r):
    e = html.escape
    res = r["resumen"]
    cpu, gpu = res["cpu"], res["gpu"]
    tarjetas = []

    tr, tc = cpu["temp_reposo"], cpu["temp_carga"]
    if tr is not None or tc is not None:
        nivel = _peor([x for x in (evaluar_temp("cpu", tr), evaluar_temp("cpu", tc, True)) if x])
        lineas = []
        if tr is not None:
            lineas.append(f"En reposo: {tr:.0f} °C")
        if tc is not None:
            lineas.append(f"Bajo carga (pico): {tc:.0f} °C")
        else:
            lineas.append("Sin prueba bajo carga")
        tarjetas.append(_tarjeta_temp("Procesador (CPU)", tc if tc is not None else tr, nivel, lineas))

    if gpu.get("temp") is not None:
        nivel = evaluar_temp("gpu", gpu["temp"], False, gpu.get("carga_pct"))
        lineas = [gpu["nombre"]]
        if gpu.get("carga_pct") is not None:
            lineas.append(f"Actividad de la GPU durante la medición: {gpu['carga_pct']:.0f}%")
        tarjetas.append(_tarjeta_temp("Tarjeta gráfica (GPU)", gpu["temp"], nivel, lineas))

    for d in r["resumen"]["discos"]:
        if d["temp"] is not None:
            tarjetas.append(_tarjeta_temp("Disco", d["temp"], evaluar_temp("disco", d["temp"]),
                                          [str(d["nombre"])]))

    out = ""
    if tarjetas:
        out += f'<div class="grid">{"".join(tarjetas)}</div>'
        if r["sensores"]["carga"]:
            out += (f'<div class="sub" style="margin-top:10px">La temperatura bajo carga viene de una prueba '
                    f'corta de {SEG_CARGA} s solo sobre el CPU. Jugando, el CPU y la GPU pueden calentarse más.</div>')
        else:
            out += ('<div class="sub" style="margin-top:10px">La temperatura de la GPU y los discos se midió '
                    'sin esfuerzo especial: es una lectura de reposo.</div>')
    for texto, comando in r["avisos"]:
        extra = f' Instálalo con <code>{e(comando)}</code> en una terminal de administrador.' if comando else ""
        out += f'<div class="aviso">{e(texto)}{extra}</div>'
    return out or '<div class="card">Sin datos de temperatura disponibles.</div>'


def html_rendimiento(r):
    e = html.escape
    res = r["resumen"]
    cpu, gpu = res["cpu"], res["gpu"]
    filas = []

    def fila(comp, medida, a, b):
        filas.append(f"<tr><td>{e(comp)}</td><td>{e(medida)}</td><td>{a}</td><td>{b}</td></tr>")

    if cpu["mhz_reposo"] or cpu["mhz_sostenido_carga"]:
        sost, pico = cpu["mhz_sostenido_carga"], cpu["mhz_pico_carga"]
        carga = f"{_f(sost, ' MHz')} (pico {_f(pico)})" if sost else "—"
        fila("CPU", "Velocidad de los núcleos", _f(cpu["mhz_reposo"], " MHz"), carga)
    if cpu["w_reposo"] or cpu["w_carga"]:
        fila("CPU", "Consumo del procesador", _f(cpu["w_reposo"], " W", 1), _f(cpu["w_carga"], " W", 1))
    if cpu["benchmark_mbs"] is not None:
        fila("CPU", "Prueba de cálculo (SHA-256, todos los hilos)", "—", _f(cpu["benchmark_mbs"], " MB/s"))
    if gpu:
        if gpu.get("mhz"):
            tope = f" (máx. {_f(gpu['mhz_max'])})" if gpu.get("mhz_max") else ""
            fila("GPU", "Velocidad del núcleo", f"{_f(gpu['mhz'], ' MHz')}{tope}", "—")
        if gpu.get("watts"):
            fila("GPU", "Consumo", _f(gpu["watts"], " W", 1), "—")
        if gpu.get("vram_total_mb"):
            fila("GPU", "Memoria de video (total)", f"{_f(gpu['vram_total_mb'] / 1024, ' GB', 1)}", "—")
        if gpu.get("ventilador_pct") is not None:
            fila("GPU", "Ventilador", _f(gpu["ventilador_pct"], "%"), "—")
    rend = r["rendimiento"]
    if rend["disco_mbs"] is not None:
        fila(f"Disco {rend['unidad']}", "Escritura secuencial (256 MB)", "—", _f(rend["disco_mbs"], " MB/s"))
    for d in res["discos"]:
        if d["horas"]:
            fila(f"Disco {d['nombre']}", "Horas de uso", _f(d["horas"]), "—")
        if d["desgaste"] is not None:
            fila(f"Disco {d['nombre']}", "Desgaste", _f(d["desgaste"], "%"), "—")
    if not filas:
        return ""
    return _tabla(["Componente", "Medida", "Reposo / valor", "Bajo carga / resultado"], filas)


PREF_TXT = {0: "Windows decide", 1: "Ahorro de energía", 2: "Alto rendimiento"}


def _pill(texto, nivel):
    return f'<span class="pill {nivel}">{html.escape(texto)}</span>'


def html_juegos(r):
    e = html.escape
    j = r.get("juegos") or {}
    if not j:
        return ""
    filas = []

    def fila(nombre, pill, texto):
        filas.append(f'<tr><td>{e(nombre)}</td><td>{pill}</td><td class="txt">{e(texto)}</td></tr>')

    mj = j["modo_juego"]
    if mj["activado"]:
        suf = "" if mj["explicito"] else " (valor de Windows)"
        fila("Modo Juego", _pill("Activado" + suf, "ok"),
             "Da prioridad al juego y evita que Windows Update instale drivers o pida reiniciar mientras juegas.")
    else:
        fila("Modo Juego", _pill("Desactivado", "warn"),
             "Conviene activarlo en Configuración > Juegos > Modo Juego.")

    hg = j["hags"]["estado"]
    if hg == "activada":
        fila("Programación de GPU por hardware (HAGS)", _pill("Activada", "ok"),
             "La GPU gestiona su propia cola de trabajo: menos carga para el CPU y posible menor latencia.")
    elif hg == "desactivada":
        fila("Programación de GPU por hardware (HAGS)", _pill("Desactivada", "warn"),
             "Se activa en Configuración > Sistema > Pantalla > Gráficos. Prueba y compara en tus juegos.")
    else:
        fila("Programación de GPU por hardware (HAGS)", _pill("No disponible", "off"),
             "Tu GPU, driver o versión de Windows no la ofrecen.")

    sp = j["captura"].get("segundo_plano")
    if sp == 1:
        fila("Grabación en segundo plano (Xbox Game Bar)", _pill("Activa", "warn"),
             "Graba continuamente mientras juegas y consume recursos.")
    else:
        fila("Grabación en segundo plano (Xbox Game Bar)", _pill("Desactivada", "ok"),
             "No consume recursos mientras juegas.")

    ov = j.get("optimizacion_ventana")
    if ov == 1:
        fila("Optimizaciones para juegos en ventana", _pill("Activadas", "ok"),
             "Mejoran la latencia en juegos DirectX 10/11 en ventana o sin bordes.")
    elif ov == 0:
        fila("Optimizaciones para juegos en ventana", _pill("Desactivadas", "warn"),
             "Se activan en Configuración > Sistema > Pantalla > Gráficos.")
    else:
        fila("Optimizaciones para juegos en ventana", _pill("Valor de Windows", "off"),
             "No hay una elección guardada; Windows usa su valor predeterminado.")

    fila("Integridad de memoria (seguridad)",
         _pill("Activada" if j["integridad_memoria"] else "Desactivada", "off"),
         "Función de seguridad de Windows. Activada protege más; en algunos equipos cuesta pocos FPS.")

    rb = j.get("rebar_mb")
    if rb is None:
        fila("Resizable BAR", _pill("No evaluado", "off"), "Solo se detecta en tarjetas NVIDIA con nvidia-smi.")
    elif rb >= 1024:
        fila("Resizable BAR", _pill(f"Activo ({rb:,} MiB)", "ok"), "La CPU accede a toda la memoria de video de la GPU.")
    else:
        fila("Resizable BAR", _pill("No detectado", "off"),
             "Si tu GPU y placa lo soportan, se activa en la BIOS.")

    mon = j.get("monitor")
    if mon:
        bajo = mon["hz_actual"] + 5 <= mon["hz_max"]
        fila("Pantalla principal", _pill(f"{mon['hz_actual']} Hz", "warn" if bajo else "ok"),
             f"{mon['ancho']}×{mon['alto']}; el driver ofrece hasta {mon['hz_max']} Hz a esa resolución.")

    for d in j.get("drivers_gpu", []):
        viejo = d["dias"] is not None and d["dias"] > 180
        fila(f"Driver de {d['nombre']}", _pill(d["fecha"] or "Sin fecha", "warn" if viejo else "ok"),
             f"Versión {d['version']}." + (" Hace más de 6 meses: revisa si hay una nueva." if viejo else ""))

    for x in j.get("red") or []:
        fila(f"Conexión: {x['nombre']}", _pill(x["tipo"], "off"), f"Velocidad del enlace: {x['velocidad'] or 'no informada'}.")

    out = _tabla(["Configuración", "Estado", "Qué significa"], filas)

    prefs = j.get("preferencias_gpu", [])
    out += ('<div class="sub" style="margin:18px 0 8px">Aplicaciones con preferencia de GPU '
            '(Configuración &gt; Sistema &gt; Pantalla &gt; Gráficos)</div>')
    if prefs:
        doble = len(j.get("drivers_gpu", [])) >= 2
        filas_p = []
        for p in sorted(prefs, key=lambda x: x["exe"].lower()):
            existe = {True: _pill("Existe", "ok"), False: _pill("No encontrado", "off"),
                      None: _pill("App de la Tienda", "off")}[p["existe"]]
            nivel = "warn" if (p["preferencia"] == 1 and doble) else "ok" if p["preferencia"] == 2 else "off"
            filas_p.append(f"<tr><td>{e(p['exe'])}</td><td>{_pill(PREF_TXT.get(p['preferencia'], '?'), nivel)}</td>"
                           f"<td>{existe}</td></tr>")
        out += _tabla(["Aplicación", "Preferencia", "Archivo"], filas_p)
    else:
        out += '<div class="card">No hay aplicaciones con preferencia de GPU: Windows decide en todas.</div>'

    for n in r.get("notas_juegos", []):
        out += f'<div class="aviso">{e(n)}</div>'
    return out


def generar_html(r):
    e = html.escape
    orden = {"ALTO": 0, "MEDIO": 1, "BAJO": 2}
    hall = sorted(r["hallazgos"], key=lambda x: orden[x[0]])
    n = {k: sum(1 for h in hall if h[0] == k) for k in orden}
    puntaje = max(0, 100 - 15 * n["ALTO"] - 7 * n["MEDIO"] - 3 * n["BAJO"])
    if puntaje >= 80:
        estado, color = "Buen estado", "var(--ok)"
    elif puntaje >= 60:
        estado, color = "Mejorable", "var(--warn)"
    else:
        estado, color = "Necesita atención", "var(--bad)"

    cpu = r["cpu"]
    ram = r["ram"]
    mods = "".join(
        f"{m['capacidad_gb']} GB {e(m.get('tipo') or '')} a {m['velocidad_actual_mhz'] or '?'} MHz "
        f"(soporta {m['velocidad_soportada_mhz'] or '?'})"
        f"{' · ' + e(m['fabricante']) if m.get('fabricante') else ''}"
        f"{' · ' + e(m['parte']) if m.get('parte') else ''}<br>"
        for m in ram["modulos"]) or "Sin detalle"
    gpus = "".join(
        f'<div class="card"><div class="t">Tarjeta gráfica</div><div class="v">{e(str(g.get("Name")))}</div>'
        f'<div class="d">Driver {e(str(g.get("DriverVersion")))}{(" · " + str(g.get("CurrentRefreshRate")) + " Hz") if g.get("CurrentRefreshRate") else ""}</div></div>'
        for g in r["gpu"])

    tarjetas = f"""
<div class="grid">
<div class="card"><div class="t">Procesador</div><div class="v">{e(str(cpu.get("Name", "?")).strip())}</div>
<div class="d">{cpu.get("NumberOfCores")} núcleos · {cpu.get("NumberOfLogicalProcessors")} hilos</div></div>
<div class="card"><div class="t">Memoria RAM</div><div class="v">{ram["total_gb"]} GB</div>
<div class="d">{mods}</div></div>
{gpus}
<div class="card"><div class="t">Plan de energía</div><div class="v" style="font-size:14px">{e(r["plan_energia"].split(":")[-1].strip())}</div></div>
<div class="card"><div class="t">Tiempo encendido</div><div class="v">{r["sistema"]["horas_encendido"]} h</div>
<div class="d">Desde {e(r["sistema"]["encendido_desde"])}</div></div>
</div>"""

    # --- Plataforma y límites de ampliación declarados por el firmware ---
    pb = r.get("placa_base", {})
    placas = pb.get("placas", [])
    placa = placas[0] if placas else {}
    equipo = pb.get("equipo", {})
    bios = pb.get("bios", {})
    socket = cpu.get("SocketDesignation")
    max_ram = ram.get("capacidad_maxima_gb_firmware")
    slots = (f"{ram['ranuras_ocupadas']} ocupadas de {ram['ranuras_totales']} "
             f"({ram['ranuras_libres_estimadas']} libres estimadas)"
             if ram.get("ranuras_totales") else
             f"{ram['ranuras_ocupadas']} módulos detectados; total de ranuras no informado")
    ampliacion = f"""
<div class="grid">
<div class="card"><div class="t">Fabricante de placa madre</div><div class="v">{e(str(placa.get('Manufacturer') or 'No identificado'))}</div></div>
<div class="card"><div class="t">Modelo de placa madre</div><div class="v">{e(str(placa.get('Product') or 'No identificado'))}</div>
<div class="d">Versión: {e(str(placa.get('Version') or 'No informada'))}</div></div>
<div class="card"><div class="t">Equipo / modelo OEM</div><div class="v">{e(str(equipo.get('Manufacturer') or 'No identificado'))} · {e(str(equipo.get('Model') or 'No identificado'))}</div></div>
<div class="card"><div class="t">BIOS</div><div class="v">{e(str(bios.get('SMBIOSBIOSVersion') or bios.get('Version') or 'No identificada'))}</div>
<div class="d">Fecha: {e(str(bios.get('ReleaseDate') or 'No informada'))}</div></div>
<div class="card"><div class="t">Socket detectado del CPU</div><div class="v">{e(str(socket or 'No informado por Windows'))}</div></div>
<div class="card"><div class="t">RAM máxima declarada por firmware</div><div class="v">{_f(max_ram, ' GB', 1) if max_ram else 'No informada'}</div>
<div class="d">Dato SMBIOS; confirmar con la ficha oficial de la placa madre.</div></div>
<div class="card"><div class="t">Ranuras de memoria</div><div class="v">{e(slots)}</div></div>
<div class="card"><div class="t">Tipo de memoria detectado</div><div class="v">{e(', '.join(sorted(set(m.get('tipo', 'No identificado') for m in ram['modulos']))) or 'No identificado')}</div></div>
</div>
<div class="aviso">La compatibilidad máxima de CPU no se determina solo con el socket. Para recomendar procesadores concretos hay que contrastar el modelo y revisión de la placa, chipset y versión de BIOS con la lista oficial de CPU soportadas por el fabricante. La capacidad máxima de RAM mostrada es la que informa el firmware y también debe verificarse con la documentación oficial.</div>
"""

    if hall:
        lista = "".join(f'<div class="hall {k}"><span class="tag">{k}</span><div>{e(m)}</div></div>'
                        for k, m in hall)
    else:
        lista = '<div class="nada">Sin problemas evidentes. Tu equipo se ve bien.</div>'

    filas_d = []
    for d in r["discos"]["fisicos"]:
        ok = d["salud"] == "Healthy"
        filas_d.append(f"<tr><td>{e(str(d['nombre']))}</td><td>{e(str(d['tipo']))}</td>"
                       f"<td>{e(str(d['bus']))}</td><td>{d['tam_gb']} GB</td>"
                       f'<td><span class="pill {"ok" if ok else "bad"}">{e(str(d["salud"]))}</span></td></tr>')
    filas_p = []
    for p in r["discos"]["particiones"]:
        usado = round(100 - p["libre_pct"], 1)
        col = "var(--ok)" if p["libre_pct"] >= 25 else "var(--warn)" if p["libre_pct"] >= 15 else "var(--bad)"
        filas_p.append(f"<tr><td>{e(p['unidad'])}</td><td>{p['total_gb']} GB</td>"
                       f'<td><div class="bar"><i style="width:{usado}%;background:{col}"></i></div></td>'
                       f"<td>{p['libre_gb']} GB libres ({p['libre_pct']}%)</td></tr>")

    ordenados = sorted(r["inicio"], key=lambda i: (not i["habilitado"], i["nombre"].lower()))
    filas_i = [f"<tr><td>{e(str(i['nombre']))}</td>"
               f'<td><span class="pill {"ok" if i["habilitado"] else "off"}">'
               f'{"Activo" if i["habilitado"] else "Desactivado"}</span></td>'
               f'<td>{e(i["origen"])}</td>'
               f'<td class="wrapc">{e(str(i["comando"])[:90])}</td></tr>' for i in ordenados]
    activos = sum(1 for i in r["inicio"] if i["habilitado"])

    rutas_t = {"Temp del usuario": "%TEMP%  (Win + R y pega esa ruta)",
               "Temp de Windows": r"C:\Windows\Temp",
               "Descargas de Windows Update": r"C:\Windows\SoftwareDistribution\Download"}
    filas_t = [f"<tr><td>{e(k)}</td><td>{e(rutas_t.get(k, ''))}</td><td>{v} GB</td></tr>"
               for k, v in r["temporales"].items()]

    tabla_rend = html_rendimiento(r)
    sec_rend = f"<h2>Rendimiento de los componentes</h2>{tabla_rend}" if tabla_rend else ""
    sec_temp = html_temperaturas(r)
    sec_juegos = (f"<h2>Optimización para juegos</h2>{html_juegos(r)}" if r.get("juegos") else "")
    sec_tmp = (_tabla(["Tipo", "Carpeta", "Tamaño"], filas_t) if filas_t
               else '<div class="card">Sin datos</div>')
    sec_ini = (_tabla(["Programa", "Estado", "Origen", "Comando"], filas_i) if filas_i
               else '<div class="card">Ninguno detectado</div>')

    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Diagnóstico de PC - {e(r["sistema"]["equipo"])}</title><style>{CSS}</style></head>
<body><div class="wrap">
<header>
<div class="ring" style="--p:{puntaje};--c:{color}"><div><span><b>{puntaje}</b><small>de 100</small></span></div></div>
<div><h1>Diagnóstico de tu PC</h1>
<div class="sub">{e(r["sistema"]["equipo"])} · {e(r["sistema"]["so"].split(" (")[0])} · {e(r["fecha"].replace("T", " "))}</div>
<span class="estado" style="background:{color}">{estado}</span>
<div class="sub" style="margin-top:8px">{n["ALTO"]} alto · {n["MEDIO"]} medio · {n["BAJO"]} bajo</div></div>
</header>

<h2>Qué encontramos</h2>{lista}
<h2>Temperaturas</h2>{sec_temp}
{sec_rend}
{sec_juegos}
<h2>Tu equipo</h2>{tarjetas}
<h2>Placa madre y capacidad de ampliación</h2>{ampliacion}
<h2>Discos</h2>{_tabla(["Disco", "Tipo", "Bus", "Tamaño", "Salud"], filas_d)}
<div style="height:12px"></div>
{_tabla(["Unidad", "Total", "Ocupación", "Espacio"], filas_p)}
<h2>Archivos temporales</h2>{sec_tmp}
<h2>Programas de inicio: {activos} activos de {len(r["inicio"])}</h2>{sec_ini}
<footer>Reporte generado localmente en tu equipo. No se envió ningún dato a internet.<br>
Este diagnóstico es de solo lectura: no se modificó nada en tu PC.<br>Versión del programa: {VERSION}</footer>
</div></body></html>"""


# ---------- principal ----------
def carpeta_reportes():
    escritorio = os.path.join(os.path.expanduser("~"), "Desktop")
    base = escritorio if os.path.isdir(escritorio) else os.path.expanduser("~")
    ruta = os.path.join(base, "Reportes_DiagnosticoPC")
    os.makedirs(ruta, exist_ok=True)
    return ruta


def abrir(ruta):
    """Abre el reporte con el navegador predeterminado (vía el Explorador, para que
    se abra sin privilegios elevados aunque el programa corra como administrador)."""
    try:
        subprocess.Popen(["explorer.exe", ruta])
    except Exception:
        import webbrowser
        webbrowser.open("file:///" + ruta.replace("\\", "/"))


def main():
    if platform.system() != "Windows":
        print("Este script está pensado para Windows.")
        input("Presiona Enter para salir...")
        return

    print(f"=== Diagnóstico de PC (solo lectura) · versión {VERSION} ===")
    print("Funciona solo y tarda cerca de 1 minuto. Durante la medición no uses el PC.\n")
    if not es_admin():
        print("Aviso: no estás como administrador. La temperatura del CPU puede no estar disponible.\n")

    print("Recolectando información del equipo...")
    exe_nv = buscar_nvidia_smi()
    r = {
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "sistema": info_sistema(),
        "cpu": info_cpu(),
        "placa_base": seguro(info_placa_base, {"placas": [], "equipo": {}, "bios": {}}),
        "ram": info_ram(),
        "gpu": info_gpu(),
        "discos": info_discos(),
        "memoria_virtual": seguro(info_memoria_virtual, []),
        "inicio": seguro(info_inicio, []),
        "temporales": seguro(info_temporales, {}),
        "plan_energia": plan_energia(),
    }
    r["juegos"] = seguro(info_juegos, {}, r["gpu"], exe_nv)
    r["notas_juegos"] = notas_juegos(r)
    salud = seguro(info_salud_discos, [])

    print("Midiendo temperaturas y rendimiento:")
    sens = medir_sensores(True)
    r["sensores"] = sens
    r["resumen"] = construir_resumen(sens, salud)
    r["avisos"] = construir_avisos(sens, r["resumen"], True)

    print("  Probando velocidad de escritura del disco...")
    unidad = os.path.splitdrive(tempfile.gettempdir())[0] or "C:"
    r["rendimiento"] = {"disco_mbs": prueba_disco_escritura(256), "unidad": unidad}

    r["hallazgos"] = diagnosticar(r)

    carpeta = carpeta_reportes()
    sello = datetime.now().strftime("%Y%m%d_%H%M%S")
    ruta_html = os.path.join(carpeta, f"reporte_{sello}.html")
    ruta_json = os.path.join(carpeta, f"reporte_{sello}.json")
    with open(ruta_json, "w", encoding="utf-8") as f:
        json.dump(r, f, indent=2, ensure_ascii=False)
    with open(ruta_html, "w", encoding="utf-8") as f:
        f.write(generar_html(r))

    print(f"\nListo. Reporte guardado en:\n  {ruta_html}")
    print("Abriendo en tu navegador (esta ventana se cierra sola)...")
    abrir(ruta_html)
    time.sleep(4)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception:
        import traceback
        detalle = traceback.format_exc()
        print("\nOcurrió un error inesperado:\n" + detalle)
        try:
            ruta_error = os.path.join(carpeta_reportes(), "error_diagnostico.txt")
            with open(ruta_error, "w", encoding="utf-8") as f:
                f.write(f"Versión {VERSION}\n{detalle}")
            print(f"El detalle se guardó en: {ruta_error}")
        except Exception:
            pass
        input("\nPresiona Enter para salir...")
