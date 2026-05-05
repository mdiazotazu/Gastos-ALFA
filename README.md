# Gastos Telegram Bot

Bot de Telegram en Python para registrar gastos desde texto, fotos y audios, guardarlos en SQLite local y consultarlos o editarlos despues.

## Estado actual

- Canal activo: Telegram.
- Base de datos: SQLite local.
- Extraccion principal: OpenAI para texto e imagenes.
- Transcripcion de audio: OpenAI.
- Fallback local: no hay fallback local activo en el codigo actual.
- WhatsApp: fuera de alcance por ahora.

## Campos guardados

- `responsable`: texto libre.
- `fecha`: fecha del gasto.
- `importe`: numero positivo.
- `categoria`: texto libre.
- `moneda`: actualmente solo `ARS`.
- `nota`: se guarda vacia por defecto en extracciones automaticas.
- `raw_text`, `source_type`, `media_path` y `extracted_text`: datos tecnicos para trazabilidad.

## Requisitos

- Python 3.11+
- Un bot de Telegram y su token.
- Una API key de OpenAI para analizar texto, fotos y audios.

## Configuracion rapida

1. Copia `.env.example` a `.env`.
2. Completa `TELEGRAM_BOT_TOKEN` y `OPENAI_API_KEY`.
3. Instala el proyecto: `pip install -e .`.
4. Ejecuta: `gastos-bot`.

Tambien podes abrir `iniciar-bot.bat` con doble clic para levantar el bot en Windows.

## Variables de entorno

- `TELEGRAM_BOT_TOKEN`: token del bot de Telegram.
- `OPENAI_API_KEY`: API key de OpenAI.
- `OPENAI_MODEL`: modelo para texto e imagenes. Valor sugerido: `gpt-4o-mini`.
- `OPENAI_TRANSCRIPTION_MODEL`: modelo para audio. Valor sugerido: `gpt-4o-mini-transcribe`.
- `DATABASE_PATH`: ruta de SQLite. Valor por defecto: `data/expenses.sqlite3`.

## Flujo de uso

### Texto

El bot acepta texto libre y formato estructurado. Si faltan datos, pide solo lo necesario antes de guardar.

Ejemplo estructurado:

```text
responsable Juan, fecha 24/04/2026, importe 7800, categoria hogar, moneda ARS
```

Tambien permite editar el gasto activo o el ultimo gasto con mensajes como:

```text
fecha 24/04/2026
importe 7800
categoria hogar
moneda ARS
nota compra limpieza
```

### Fotos

El bot guarda la imagen en `data/media/photos/` y la analiza con OpenAI. Si faltan datos o la confianza no alcanza, queda un gasto pendiente y pide confirmacion o correcciones.

### Audios

El bot guarda el audio en `data/media/voices/`, lo transcribe con OpenAI y procesa la transcripcion como texto.

## Confirmacion

Cuando hay un gasto pendiente, se puede responder:

- `confirmar`: guarda el gasto pendiente.
- `cancelar`: descarta el gasto pendiente.
- Correcciones campo-valor, por ejemplo `importe 9500` o `fecha 25/04/2026`.

## Comandos

- `/start`: inicia el bot.
- `/help`: muestra ayuda.
- `/status`: muestra estado del servicio.
- `/health`: alias de `/status`.
- `/search #id`: devuelve el medio guardado del gasto.
- `/show #id`: muestra los datos del gasto.
- `/last`: muestra el ultimo gasto.
- `/edit #id`: selecciona un gasto para edicion.
- `/delete #id`: elimina un gasto.
- `/deleteall`: elimina todos los gastos guardados, con confirmacion obligatoria.
- `/today`: resumen de gastos de hoy.
- `/month`: Resumen del mes actual y generacion de Excel.
- `/month MM-AAAA`: Resumen del mes indicado y generacion de Excel. Ej: `/month 04-2026`.
- `/month last`: Resumen del ultimo mes y generacion de Excel.
- `/list`: lista los ultimos gastos.
- `/stats`: muestra conteo y total.

## Exportacion mensual

El comando `/month` mantiene el resumen en Telegram y, si hay gastos en el mes solicitado, adjunta un archivo Excel.

Ejemplos:

```text
/month
/month last
/month 04-2026
```

El archivo queda guardado en:

```text
data/exports/gastos_aaaa_mm.xlsx
```

El Excel incluye detalle de gastos, total general, cantidad de registros y totales por categoria.

## Tests

Los tests minimos cubren persistencia, parseo de entradas estructuradas, confirmacion de gastos pendientes, edicion manual y formato de resumen.

Para ejecutarlos:

```powershell
pip install -e .[dev]
python -m pytest
```

## Fallback local

Decision actual: no implementar fallback local todavia. El proyecto queda cerrado primero con OpenAI como extractor principal. Si mas adelante se necesita operacion sin internet o menor dependencia externa, se puede agregar OCR/transcripcion local como mejora separada.
