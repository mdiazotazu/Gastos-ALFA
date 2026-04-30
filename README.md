# Gastos Telegram Bot

Bot de Telegram en Python para registrar gastos desde texto, fotos y audios.

## Funciona con
- Telegram Bot API
- SQLite local
- OpenAI para texto, imágenes y voz
- Transcripción automática para audios con OpenAI
- OpenAI como extractor principal de fotos

## Campos guardados
- responsable (texto libre)
- fecha
- importe
- categoria (texto libre)
- moneda
- nota

## Requisitos
- Python 3.11+
- Un bot de Telegram y su token
- Una API key de OpenAI si querés usar extracción con IA

## Configuración rápida
1. Copia `.env.example` a `.env`
2. Completa `TELEGRAM_BOT_TOKEN` y `OPENAI_API_KEY`
3. Instala el proyecto: `pip install -e .`
4. Ejecuta: `gastos-bot`

## Arranque rápido
También puedes abrir `iniciar-bot.bat` con doble clic para levantar el bot sin escribir comandos.

## Audio
Los audios se transcriben con OpenAI.

Si querés usar otro modelo de OpenAI para audio, configurá:

`OPENAI_TRANSCRIPTION_MODEL=gpt-4o-mini-transcribe`

## OpenAI
El extractor principal de fotos usa OpenAI. Si la confianza es baja, el bot no guarda el gasto y te pide confirmación.

El bot también acepta datos parciales en texto, audio o foto y te pregunta solo lo que falte para guardar.

`categoria` acepta cualquier texto escrito por el usuario.

No hay fallback local para texto, imagen ni voz.

## Comandos
- `/start` inicia el bot
- `/help` muestra ayuda
- `/search #id` devuelve la imagen del gasto
- `/show #id` muestra los datos del gasto
- `/last` muestra el último gasto
- `/edit #id` edita un gasto guardado
- `/delete #id` elimina un gasto guardado
- `/today` resumen de gastos de hoy
- `/month` resumen del mes
- `/list` lista los últimos gastos
- `/stats` muestra un resumen rápido
