# Vídeo a Guía

Aplicación de escritorio para revisar un vídeo y producir una guía editable con pasos, capturas y marcas de tiempo. El análisis y los proyectos se ejecutan localmente.

## Usar desde el código

Se necesita Python 3.12 con Tk, FFmpeg y FFprobe. FFplay reproduce vídeo y audio en una ventana sincronizada con el punto seleccionado. Tesseract con `spa` y `eng` permite leer texto en pantalla. LibreOffice convierte el Word a PDF. En Linux, los ejecutables se pueden encontrar en el PATH. En Windows, se pueden colocar en `engines/` según la tabla de abajo.

```sh
python -m pip install -r requirements.txt
python app.py
```

1. Arrastra un MP4, MKV, MOV o WebM, o usa **Nuevo vídeo**. Selecciona dónde guardar el proyecto.
2. Elige idioma, detalle, tipo de vídeo y motores disponibles. El intervalo acepta segundos o marcas `HH:MM:SS.mmm`. Para analizar un área de la imagen con OCR, introduce cuatro porcentajes en orden izquierda, arriba, derecha y abajo.
3. Pulsa **Analizar / retomar**. Conserva los ajustes para reutilizar los bloques ya completados. La pausa se aplica en el siguiente punto de control y la cancelación interrumpe también el proceso externo activo.
4. Abre un paso, consulta su evidencia y usa **Ir** o **Reproducir tramo** para comprobar la marca. **Editar** permite corregir el texto y elegir capturas. Usa **Añadir captura** para incluir el fotograma de la posición actual. Puedes unir o dividir pasos. Si vuelves a analizar un intervalo, la app muestra el borrador anterior y el nuevo antes de aplicar el cambio.
5. Completa título, objetivo, requisitos y comprobación final con **Documento**. Exporta Word, PDF o ambos. La conversión a PDF usa el mismo Word que genera la app. Si la conversión falla, se conserva el Word.

Conserva el vídeo en su ruta original. La carpeta `.vgproj` contiene SQLite y las imágenes de evidencia. Para archivar el proyecto, conserva la carpeta completa junto con el vídeo original. Cada conjunto distinto de parámetros puede dejar evidencia adicional en disco.


En **Audio**, elige **Detectar**, **Con narración**, **Sin audio** o **Música / sin narración**.
Los dos últimos omiten Whisper. Con **Visión** en **auto**, se prioriza la narración o los
subtítulos cuando aportan texto. En grabaciones de pantalla, el análisis combina OCR, cambios locales de interfaz y seguimiento
del puntero o de la zona resaltada cuando son visibles. Visión contrasta capturas anterior y
posterior con la narración de ese tramo. La exportación usa las capturas asociadas al paso
y omite los puntos internos por revisar. La barra indica el porcentaje del flujo y el tiempo transcurrido. Si el motor visual
falla, el análisis termina con la evidencia recogida y marca los pasos afectados para revisión.
**Modo noche** cambia los colores de la interfaz durante la sesión.

## Compilar una distribución portátil

En Windows 11 x64, prepara los siguientes recursos en una carpeta `engines/`. Incluye los DLL que requiera cada ejecutable y configura los binarios para que funcionen sin instalaciones de usuario final.

| Ruta en `engines/` | Componente |
| --- | --- |
| `ffmpeg/{ffmpeg,ffprobe,ffplay}.exe` | [FFmpeg](https://ffmpeg.org/download.html), compilación Windows fija |
| `whisper/whisper-cli.exe`, `whisper/large-v3-turbo.bin` | [whisper.cpp](https://github.com/ggml-org/whisper.cpp) y modelo multilingüe GGML. Opcionales `large-v3.bin` y `vad.bin` compatible con la versión elegida |
| `ocr/tesseract.exe`, `ocr/tessdata/{spa,eng}.traineddata` | [Tesseract](https://github.com/tesseract-ocr/tesseract) y [tessdata](https://github.com/tesseract-ocr/tessdata) |
| `vision/llama-mtmd-cli.exe`, `vision/4b/{model,mmproj}.gguf` o sus equivalentes en `8b/` | [llama.cpp](https://github.com/ggml-org/llama.cpp) y Qwen3-VL Instruct de [4B](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct) u [8B](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct). Usa GGUF y proyector del mismo modelo |
| `office/App/libreoffice/` o `office/program/` | [LibreOffice Portable](https://portableapps.com/apps/office/libreoffice_portable). Conserva la estructura de sus dependencias |
| `licenses/components.json` | Registro de los componentes redistribuidos y sus avisos |

El registro de componentes necesita las claves `ffmpeg`, `whisper`, `ocr`, `vision`, `office` y `fonts`. Para cada clave, registra `version`, `source`, `license` y el nombre relativo del archivo `notice` en la carpeta `licenses/`. Incluye los avisos, fuentes y materiales exigidos por las licencias concretas de los binarios, pesos y tipografías de la distribución. El código de esta aplicación usa MIT.

```powershell
.\scripts\build-portable.ps1 -EngineDirectory C:\ruta\engines -Profile 4b
```

El comando genera `dist/VideoAGuia-Windows-x64-4b.zip` con `VideoAGuia.exe` y un inventario SHA-256. Para usarlo, extrae el ZIP a una carpeta escribible y abre el ejecutable. La compilación requiere descargar dependencias de Python. La aplicación empacada resuelve los motores desde la carpeta que acompaña al ejecutable y no descarga pesos al arrancar.

## Estado y validación

El barrido toma muestras por tiempo, conserva las marcas de FFmpeg, busca cambios de imagen y añade capturas alrededor de cambios. Las pistas de subtítulos de texto aportan una fuente adicional. La ruta sin modelos conserva evidencias de pantalla o audio y deja el paso pendiente para revisión. Whisper devuelve segmentos candidatos de voz y el detector de volumen distingue silencio. El audio sin voz detectada puede contener música o ruido. El modelo visual propone acciones utilizando capturas y texto. El borrador conserva los datos originales y requiere revisión humana. Los motores de voz y visión se ejecutan por etapas. La opción **GPU si disponible** solicita aceleración y reintenta en CPU si falla el proceso. Requiere binarios compatibles con el equipo.

El prototipo utiliza Tesseract como lector OCR. Quedan por validar el contraste con PaddleOCR, la clasificación específica de música, la alineación fina de narración con cambios de interfaz, los perfiles 4B y 8B, los vídeos de cámara y la aceleración GPU. Este repositorio contiene el código y la receta de empaquetado. Los paquetes de terceros y los modelos deben prepararse antes de compilar el ZIP portátil.

```sh
python -m unittest discover -s tests -v
python -m pip install psutil
python -m scripts.benchmark tutorial.mp4 --voice large-v3-turbo --vision 4b --minutes 10
```

La prueba de integración genera un vídeo sintético con frecuencia variable y verifica guardado, cancelación, reanudación, reanálisis y exportación. Con LibreOffice disponible también comprueba el PDF. El script de rendimiento mide tiempo y estima los picos de RAM y espacio del proyecto por muestreo. Las métricas del piloto requieren vídeos anotados por personas. Para el piloto, compara los mismos clips con y sin audio, mide el tiempo activo de revisión y valida por separado el ZIP en Windows 11 con una cuenta estándar, red desactivada y una ruta con tildes y espacios.

### Descarga para Windows x64

El flujo [ZIP portátil para Windows](https://github.com/imedel/VIDEOGUIDE/actions/workflows/portable-windows.yml) compila y comprueba el perfil CPU 4B. Abre la ejecución que terminó correctamente y descarga **VideoAGuia-Windows-x64-4B** desde **Artifacts**. GitHub pide iniciar sesión y conserva cada descarga durante 90 días. Extrae todo el ZIP a una carpeta escribible y abre `VideoAGuia.exe`. Incluye FFmpeg, Tesseract en español e inglés, Whisper large-v3-turbo Q5_0, Qwen3-VL 4B Q4_K_M con proyector Q8_0 y LibreOffice para Word y PDF.
