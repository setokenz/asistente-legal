# Transcriptor de vistas

Convierte el vídeo de una vista (MP4, MKV y casi cualquier otro formato) en un Word con lo que se dice, quién lo dice y en qué minuto.

- Identifica a cada hablante y permite ponerle nombre después (Magistrada, Letrado actor, Testigo…).
- Resalta en amarillo las palabras en las que el sistema duda. Ojo: también se equivoca sin dudar, así que todo pasaje que vayas a citar hay que cotejarlo con la grabación.
- Además del Word genera texto plano, subtítulos (.srt) y un .json con todos los datos.

> [!WARNING]
> Es una transcripción automática: sirve para trabajar y localizar pasajes, no sustituye a la grabación ni tiene valor de acta.

## Dos motores

| | `deepgram` | `local` |
|---|---|---|
| Dónde se procesa | En los servidores de Deepgram | En tu ordenador; nada sale de él |
| Qué necesita | Una clave de Deepgram (de pago por minuto) | Tarjeta gráfica NVIDIA recomendada y unos 6 GB de modelos |
| Tecnología | Nova-3 | [WhisperX](https://github.com/m-bain/whisperX): Whisper large-v3 y pyannote, de código abierto |

> [!IMPORTANT]
> Con el motor `deepgram` la grabación se envía a un tercero. Una vista contiene datos personales de las partes y de los testigos: valora antes si puedes hacerlo y con qué garantías. Con el motor `local` ese problema no existe.

## Uso en Windows

1. Instala [Python](https://www.python.org/downloads/) marcando la casilla «Add python.exe to PATH».
2. En esta carpeta, copia `.env.ejemplo` con el nombre `.env` y escribe tu clave de Deepgram.
3. Arrastra el vídeo sobre **Transcribir.cmd**. Los documentos aparecen junto al vídeo.

## Uso desde la terminal

```bash
pip install ./src/transcriptor
```

```bash
transcriptor vista.mkv
```

Al terminar muestra la primera frase de cada hablante para reconocerlos. Para ponerles nombre no hace falta transcribir otra vez; se le pasa el .json:

```bash
transcriptor vista.transcripcion.json --nombres "1=Magistrada,2=Letrado actor,3=Testigo"
```

### Corregir quién habla

La atribución de hablantes falla, sobre todo con voces lejanas y en los cambios de turno. Se corrige sobre el .json, sin volver a transcribir ni pagar, y las correcciones quedan guardadas:

```bash
transcriptor vista.transcripcion.json --corregir "00:54-00:59=4" --corregir "01:07-01:12=4"
```

- `--corregir "INICIO-FIN=HABLANTE"`: todo lo dicho en ese tramo es de ese hablante. Se puede repetir. Las horas valen como `01:02:03`, `02:03` o `02:03,5`. Si el tramo quita palabras a más de una persona, el programa avisa: suele ser señal de que abarca la intervención de otra.
- `--unir "5=2"`: el sistema ha partido a una persona en dos; todo lo del Hablante 5 pasa al 2.

Opciones útiles:

- `--terminos "Construcciones Levante,Llorens,Ferrer"`: nombres de partes, testigos, empresas y palabras técnicas del caso. Mejora mucho cómo se escriben los nombres propios.
- `--realzar`: nivela el volumen y quita zumbido. Úsalo solo si en la primera pasada faltan palabras de alguien que habla bajo: en las pruebas hizo que el sistema confundiera a dos hablantes.
- `--motor local`: usa el motor de código abierto.
- `--hablantes 5`: número de personas que hablan, si se sabe (solo motor local).

### Motor local

```bash
pip install "./src/transcriptor[local]"
```

La identificación de hablantes usa el modelo `pyannote/speaker-diarization-community-1`: hay que aceptar sus condiciones en Hugging Face con una cuenta gratuita, crear un token de lectura y escribirlo en `.env` como `HF_TOKEN`.

## Pruebas

```bash
python -m unittest discover tests/transcriptor
```

Licencia [AGPL-3.0](../../LICENSE).
