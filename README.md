# Diagnóstico de PC para Windows

Herramienta de diagnóstico de hardware y rendimiento para equipos con Windows. Recopila información del sistema, identifica componentes, realiza pruebas breves y genera un informe HTML junto con datos en JSON.

> **Versión del proyecto:** v4  
> **Plataforma:** Windows  
> **Idioma del informe:** español

## Funcionalidades

- **Sistema operativo:** versión de Windows, nombre del equipo y tiempo desde el último arranque.
- **Procesador (CPU):** modelo, núcleos, hilos, socket informado por Windows, frecuencias y prueba breve de cálculo SHA-256.
- **Placa madre:** fabricante, modelo, versión, datos del equipo OEM y versión/fecha de BIOS, mediante información SMBIOS/WMI.
- **Memoria RAM:** capacidad instalada, módulos detectados, fabricante, número de parte, tipo, velocidad y ranuras. También muestra la capacidad máxima declarada por el firmware cuando está disponible.
- **Tarjeta gráfica (GPU):** nombre y datos del controlador; cuando hay sensores compatibles, recopila temperatura, uso, frecuencia, consumo y memoria. También intenta obtener lecturas NVIDIA mediante `nvidia-smi`.
- **Almacenamiento:** discos físicos, tipo de medio, bus, capacidad, estado informado por Windows, particiones y espacio libre.
- **Salud de discos:** temperatura, desgaste y horas de uso, si el dispositivo y el controlador exponen esos datos.
- **Windows:** programas de inicio y su estado, archivos temporales, memoria virtual y plan de energía.
- **Sensores:** lecturas en reposo y durante una prueba corta de carga del CPU, cuando LibreHardwareMonitor puede acceder al hardware.
- **Hallazgos:** observaciones y alertas orientativas a partir de los datos recopilados.

## Estructura de archivos

```text
DiagnosticoPC/
├── diagnostico_inicial_v4.py   # Código principal
├── crear_exe_v4.bat            # Instalación de dependencias y compilación
├── README.md                   # Esta documentación
└── lhm/                        # DLL de LibreHardwareMonitor (se prepara al compilar)
```

La carpeta `lhm` se crea y se completa desde el BAT si no encuentra `LibreHardwareMonitorLib.dll`.

## Requisitos

### Para ejecutar desde Python

- Windows 10 u 11.
- Python 3.9 o posterior.
- Acceso a PowerShell y a los comandos CIM/WMI de Windows.
- Paquete Python `psutil`.
- Se recomienda ejecutar como administrador para obtener más información de sensores.

Instala la dependencia:

```powershell
py -m pip install psutil
```

Ejecuta el diagnóstico desde la carpeta del proyecto:

```powershell
py diagnostico_inicial_v4.py
```

### Para generar el ejecutable

- Windows.
- Python instalado y disponible desde la terminal (`python`/`pip`).
- Conexión a Internet durante la preparación, para instalar PyInstaller y descargar LibreHardwareMonitor si hace falta.

El archivo `crear_exe_v4.bat` instala `psutil` y `pyinstaller`, descarga LibreHardwareMonitor v0.9.6 si no encuentra sus DLL y comprueba el SHA-256 del ZIP antes de extraerlo. Después compila el programa como ejecutable de un solo archivo y solicita elevación de administrador al iniciarse.

**Pasos:**

1. Coloca `diagnostico_inicial_v4.py` y `crear_exe_v4.bat` en la misma carpeta.
2. Ejecuta `crear_exe_v4.bat`.
3. Espera a que termine la instalación y compilación.
4. El ejecutable se generará en:

   ```text
   %USERPROFILE%\Desktop\DiagnosticoPC\DiagnosticoPC.exe
   ```

5. Ejecuta `DiagnosticoPC.exe`. Windows solicitará permisos de administrador por la configuración de compilación.

Si la compilación falla, revisa los mensajes de la ventana del BAT. Comprueba que Python y `pip` estén disponibles y que no haya una instancia anterior del ejecutable abierta.

## Informes generados

El programa abre automáticamente el informe HTML al finalizar y guarda también los datos recopilados en formato JSON. La carpeta de salida es:

```text
%USERPROFILE%\Desktop\Reportes_DiagnosticoPC
```

El HTML está pensado para consultar el estado general, los componentes, las temperaturas disponibles y los hallazgos. El JSON conserva los datos estructurados para análisis posterior o comparación entre diagnósticos.

## Cómo interpretar la información de ampliación

La sección **Placa madre y capacidad de ampliación** ayuda a identificar la plataforma y evaluar posibles actualizaciones:

- El modelo y la revisión exactos de la placa madre son fundamentales para buscar compatibilidad.
- El socket del procesador, por sí solo, **no garantiza** que una CPU sea compatible.
- La compatibilidad de CPU debe verificarse con la lista oficial del fabricante de la placa madre, considerando modelo/revisión, chipset y versión de BIOS.
- La capacidad máxima de RAM y el número de ranuras se obtienen de los datos que expone el firmware (SMBIOS). Pueden no estar informados o ser inexactos; deben contrastarse con el manual o la ficha oficial de la placa o del equipo.
- La velocidad efectiva de la memoria depende también del procesador, la placa, la configuración y los módulos instalados.

El programa **no garantiza compatibilidad ni selecciona automáticamente una actualización**. Sus datos sirven como punto de partida para una verificación con documentación oficial.

## Sensores y limitaciones

- LibreHardwareMonitor permite leer sensores compatibles, pero la disponibilidad depende de la placa, CPU, GPU, controladores y permisos.
- Para obtener determinadas temperaturas del CPU puede ser necesario instalar el controlador **PawnIO** y ejecutar el programa como administrador. Si falta el controlador o no se puede acceder a los sensores, el diagnóstico continúa con el resto de la información.
- `nvidia-smi` solo estará disponible si está instalado y accesible en el equipo; sus lecturas se aplican a GPU NVIDIA compatibles.
- Windows puede devolver campos vacíos, genéricos o incorrectos para ciertos componentes, especialmente en equipos OEM o BIOS antiguos.
- Las temperaturas y resultados de rendimiento son mediciones puntuales. No sustituyen una prueba prolongada ni un diagnóstico técnico del hardware.
- La prueba de CPU aplica carga durante un periodo breve. La prueba de escritura crea temporalmente un archivo de prueba en la carpeta temporal y luego intenta eliminarlo.
- El programa está diseñado para recopilar información y no para cambiar configuraciones del sistema. La compilación y la ejecución requieren permisos adecuados para algunas lecturas.

## Privacidad

El informe puede incluir nombres del equipo, modelos de hardware, números de parte, identificadores de discos y otros datos del sistema. Revisa el HTML y el JSON antes de compartirlos públicamente. No publiques números de serie ni información que permita identificar tu equipo si no es necesario.

## Solución de problemas

| Problema | Qué revisar |
|---|---|
| No se muestran temperaturas | Ejecutar como administrador, comprobar que `lhm` contenga las DLL y revisar si el hardware expone sensores compatibles. |
| No aparece la temperatura del CPU | Comprobar PawnIO y los permisos requeridos. El resto del informe puede generarse igualmente. |
| La placa madre aparece como desconocida | Revisar la información de BIOS/SMBIOS del fabricante; algunos equipos no publican el modelo real mediante WMI. |
| No aparece la RAM máxima o las ranuras | Consultar el manual o la ficha técnica oficial de la placa madre o del fabricante del equipo. |
| No se genera el EXE | Confirmar Python, `pip`, conexión a Internet, permisos de escritura y que el ejecutable anterior no esté abierto. |

## Tecnologías utilizadas

- Python
- `psutil`
- PowerShell y CIM/WMI de Windows
- LibreHardwareMonitor
- PyInstaller
- `nvidia-smi` (opcional, para lecturas de GPU NVIDIA)

## Aviso

Este proyecto ofrece información orientativa para diagnóstico y planificación de actualizaciones. Verifica siempre las especificaciones con el fabricante antes de comprar o instalar componentes. El autor de la herramienta no puede garantizar que todos los sensores, modelos o límites de hardware sean detectados correctamente en todos los equipos.
