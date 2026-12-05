# Diagnóstico de PC para Windows

Herramienta de diagnóstico de hardware y rendimiento para equipos con Windows. Recopila información del sistema, identifica componentes, revisa la configuración que afecta a los juegos, realiza pruebas breves y genera un informe HTML junto con datos en JSON.

**Funciona de forma automática:** no hace preguntas. Al abrirlo mide, genera el informe y lo abre en el navegador (tarda cerca de 1 minuto).

> **Versión del proyecto:** v5  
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
- **Sensores:** lecturas en reposo y durante una prueba automática de carga del CPU de 20 segundos, cuando LibreHardwareMonitor puede acceder al hardware. Si el CPU llega a 100 °C durante la prueba, esta se detiene sola por seguridad.
- **Optimización para juegos:** Modo Juego, programación de GPU acelerada por hardware (HAGS), grabación en segundo plano de Xbox Game Bar, optimizaciones para juegos en ventana, Integridad de memoria, Resizable BAR (solo NVIDIA), frecuencia de la pantalla frente a la máxima disponible, antigüedad del driver de la GPU, tipo de conexión de red y aplicaciones con preferencia de GPU (ahorro de energía o alto rendimiento).
- **Hallazgos:** observaciones y alertas orientativas a partir de los datos recopilados, con un puntaje general. Las notas informativas (por ejemplo, Integridad de memoria o Resizable BAR) no restan puntaje.

## Estructura de archivos

```text
DiagnosticoPC/
├── diagnostico_inicial_v5.py   # Código principal
├── crear_exe_v5.bat            # Instalación de dependencias y compilación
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
py diagnostico_inicial_v5.py
```

### Para generar el ejecutable

- Windows.
- Python instalado y disponible desde la terminal (`python`/`pip`).
- Conexión a Internet durante la preparación, para instalar PyInstaller y descargar LibreHardwareMonitor si hace falta.

El archivo `crear_exe_v5.bat` instala `psutil` y `pyinstaller`, descarga LibreHardwareMonitor v0.9.6 si no encuentra sus DLL y comprueba el SHA-256 del ZIP antes de extraerlo. Después compila el programa como ejecutable de un solo archivo y solicita elevación de administrador al iniciarse.

**Pasos:**

1. Coloca `diagnostico_inicial_v5.py` y `crear_exe_v5.bat` en la misma carpeta.
2. Ejecuta `crear_exe_v5.bat`.
3. Espera a que termine la instalación y compilación.
4. El ejecutable se generará en:

   ```text
   %USERPROFILE%\Desktop\DiagnosticoPC\DiagnosticoPC.exe
   ```

5. Ejecuta `DiagnosticoPC.exe`. Windows solicitará permisos de administrador por la configuración de compilación. No hace falta responder nada: el programa trabaja solo.

Si ocurre un error inesperado, la ventana se mantiene abierta y el detalle se guarda en `Reportes_DiagnosticoPC\error_diagnostico.txt`.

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

El programa no envía datos a Internet. No recopila números de serie de la placa madre. El informe puede incluir nombres del equipo, modelos de hardware, números de parte, rutas de programas con preferencia de GPU y otros datos del sistema. Revisa el HTML y el JSON antes de compartirlos públicamente. No publiques números de serie ni información que permita identificar tu equipo si no es necesario.

## Solución de problemas

| Problema | Qué revisar |
|---|---|
| No se muestran temperaturas | Ejecutar como administrador, comprobar que `lhm` contenga las DLL y revisar si el hardware expone sensores compatibles. |
| No aparece la temperatura del CPU | Comprobar PawnIO y los permisos requeridos. El resto del informe puede generarse igualmente. |
| La placa madre aparece como desconocida | Revisar la información de BIOS/SMBIOS del fabricante; algunos equipos no publican el modelo real mediante WMI. |
| No aparece la RAM máxima o las ranuras | Consultar el manual o la ficha técnica oficial de la placa madre o del fabricante del equipo. |
| Una configuración de juegos aparece como "No disponible" | Depende de la versión de Windows, la GPU y su driver. Se muestra una nota con el motivo. |
| Resizable BAR figura como "No evaluado" | Solo se detecta en tarjetas NVIDIA con `nvidia-smi`. En AMD/Intel se verifica en la BIOS o en el software del fabricante. |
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

## Qué hace el programa y qué no

La versión actual **solo lee** información y configuración: no cambia ajustes de Windows ni del hardware. Las recomendaciones indican dónde se modifica cada opción para que decidas tú. Efectos como los de HAGS, Modo Juego o Resizable BAR varían según el equipo y el juego; conviene probar y comparar.
