# Gastos Telegram Bot

Bot de Telegram en Python para registrar gastos personales desde texto, fotos de tickets y audios. Usa OpenAI para extraer datos, guarda la informacion en SQLite local y permite consultar, editar y exportar reportes mensuales en Excel.

## Funcionalidades

- Registro de gastos desde texto libre o formato estructurado.
- Analisis de imagenes de tickets con OpenAI.
- Transcripcion y procesamiento de audios con OpenAI.
- Persistencia local en SQLite.
- Edicion flexible de gastos desde Telegram con `/edit`.
- Normalizacion de categorias para evitar duplicados por acentos o signos.
- Resumen diario y mensual.
- Exportacion mensual a `.xlsx` con `/month`.
- Tests automatizados con `pytest`.

## Tecnologias

- Python 3.11+
- python-telegram-bot 21.6
- OpenAI API
- SQLite
- Pillow
- dateparser
- openpyxl
- python-dotenv
- pytest

## Requisitos

- Python 3.11 o superior.
- Un bot de Telegram creado con BotFather.
- Una API key de OpenAI.

## Instalacion

1. Clona el repositorio:

```powershell
git clone <url-del-repositorio>
cd gastos-telegram-bot
```

2. Crea y activa un entorno virtual:

```powershell
python -m venv .venv
.\.venv\Scripts\activate
```

3. Instala el proyecto:

```powershell
pip install -e .[dev]
```

4. Crea tu archivo de configuracion:

```powershell
copy .env.example .env
```

5. Completa `.env` con tus credenciales.

6. Ejecuta el bot:

```powershell
gastos-bot
```

En Windows tambien podes usar `iniciar-bot.bat` despues de crear `.venv` e instalar dependencias.

## Configuracion `.env`

El archivo `.env` no debe subirse a GitHub. Usa `.env.example` como plantilla.

Ejemplo:

```env
TELEGRAM_BOT_TOKEN=pon_aqui_el_token_de_botfather
OPENAI_API_KEY=pon_aqui_tu_api_key_de_openai
OPENAI_MODEL=gpt-4o-mini
OPENAI_TRANSCRIPTION_MODEL=gpt-4o-mini-transcribe
DATABASE_PATH=data/expenses.sqlite3
```

Variables principales:

- `TELEGRAM_BOT_TOKEN`: token del bot de Telegram. Se obtiene creando un bot con BotFather.
- `OPENAI_API_KEY`: API key de OpenAI.
- `OPENAI_MODEL`: modelo usado para texto e imagenes. Valor recomendado: `gpt-4o-mini`.
- `OPENAI_TRANSCRIPTION_MODEL`: modelo usado para audios. Valor recomendado: `gpt-4o-mini-transcribe`.
- `DATABASE_PATH`: ruta local de la base SQLite. Valor recomendado: `data/expenses.sqlite3`.

El extractor principal del proyecto es OpenAI. Variables de OCR local o modelos offline no son necesarias para esta version.

## Publicar en Vercel + Supabase

El bot puede correr sin una computadora encendida: Vercel recibe los mensajes de Telegram (webhook) y Supabase guarda los gastos y el estado de la conversacion. Si `SUPABASE_URL` esta vacio, el bot sigue usando SQLite local.

Diferencias con el modo local:

- Las fotos y audios no se guardan en disco. Se guarda el identificador del archivo en Telegram, y `/search` lo reenvia desde ahi.
- El Excel de `/month` se genera en el momento y se envia; no queda guardado.
- El plan gratis de Supabase pausa el proyecto tras varios dias sin uso. Se reactiva desde el panel de Supabase.

Pasos:

1. Crea un proyecto en Supabase y ejecuta `supabase/migrations/20261207155500_init_gastos_bot.sql` en el SQL Editor.
2. En Supabase, en Project Settings > API Keys, copia la **secret key** (`sb_secret_...`). No uses la publishable key: las tablas no tienen politicas publicas.
3. Importa el repositorio en Vercel y carga estas variables de entorno:

   - `TELEGRAM_BOT_TOKEN`
   - `OPENAI_API_KEY`
   - `SUPABASE_URL` (ejemplo: `https://xxxx.supabase.co`)
   - `SUPABASE_SECRET_KEY`
   - `TELEGRAM_WEBHOOK_SECRET` (texto largo al azar; solo letras, numeros, `_` y `-`)

4. Despliega. Abri `https://tu-proyecto.vercel.app/api/webhook` en el navegador: debe responder `gastos-bot ok`.
5. Con las mismas variables en tu `.env` local, conecta Telegram con Vercel:

```powershell
python -m gastos_bot.webhook_setup https://tu-proyecto.vercel.app
```

Mientras el webhook este activo, no ejecutes `gastos-bot` en modo local con el mismo token: Telegram no permite ambos a la vez.

## Como conseguir las credenciales

### Telegram

1. Abri Telegram y busca `@BotFather`.
2. Ejecuta `/newbot`.
3. Elegi un nombre y usuario para el bot.
4. Copia el token generado.
5. Pegalo en `.env` como `TELEGRAM_BOT_TOKEN`.

### OpenAI

1. Entra a la plataforma de OpenAI.
2. Crea una API key.
3. Copiala en `.env` como `OPENAI_API_KEY`.

Nunca publiques estos valores en GitHub.

## Formato sugerido

El bot acepta texto libre, pero tambien podes usar este formato:

```text
Responsable: Matias
Fecha: 30/04/2026
Importe: 6300
Categoria: Supermercado
Nota:
```

Tambien acepta mensajes mas simples, por ejemplo:

```text
supermercado 6300 hoy
```

Si falta algun dato, el bot lo pide antes de guardar.

## Comandos

- `/start`: inicia el bot y muestra el formato sugerido.
- `/help`: muestra ayuda.
- `/status`: muestra estado del servicio.
- `/health`: alias de `/status`.
- `/search #id`: devuelve el medio guardado del gasto.
- `/show #id`: muestra los datos del gasto.
- `/last`: muestra el ultimo gasto.
- `/edit #id`: selecciona un gasto para edicion.
- `/done`: sale del modo edicion.
- `/delete #id`: elimina un gasto.
- `/deleteall`: elimina todos los gastos guardados, con confirmacion obligatoria.
- `/today`: resumen de gastos de hoy.
- `/month`: resumen del mes actual y generacion de Excel.
- `/month MM-AAAA`: resumen del mes indicado y generacion de Excel. Ejemplo: `/month 04-2026`.
- `/month last`: resumen del ultimo mes y generacion de Excel.
- `/list`: lista los ultimos gastos.
- `/stats`: muestra conteo y total.

## Edicion de gastos

Para editar un gasto:

```text
/edit #3
```

Luego podes enviar campos sueltos:

```text
Responsable: Matias
```

```text
Importe: 6300
```

O una instruccion libre:

```text
cambia el importe a 6300
```

Para salir del modo edicion:

```text
cancelar
```

o

```text
/done
```

## Exportacion mensual

El comando `/month` muestra el resumen mensual en Telegram y, si hay gastos cargados, genera un archivo Excel.

Ejemplos:

```text
/month
/month last
/month 04-2026
```

El archivo se guarda localmente en:

```text
data/exports/gastos_aaaa_mm.xlsx
```

El Excel incluye detalle de gastos, total general, cantidad de registros y totales por categoria.

## Privacidad y datos locales

Este proyecto guarda datos localmente. No subas al repositorio:

- `.env`
- `data/`
- base SQLite
- fotos de tickets
- audios
- exports `.xlsx`
- logs personales

El repositorio incluye `.gitignore` para evitar subir esos archivos por accidente.

## Tests

Para ejecutar tests:

```powershell
python -m pytest
```

## Licencia

Este proyecto esta publicado bajo licencia MIT. Ver `LICENSE`.
