## Transcriptor

**From the video of a court hearing to a Word document with who said what, and when.** Drop in an MP4 or MKV and get a transcript split by speaker, with a timestamp for every turn. Status: in development.

- **Speakers.** Each voice gets a number (Hablante 1, 2, 3…). Name them afterwards (Magistrada, Letrado actor, Testigo…) without transcribing again.
- **Fix who said what.** Speaker attribution is automatic and does make mistakes, mostly with distant voices and at turn changes. Reassign any stretch of time to the right person, again without transcribing again.
- **Case vocabulary.** Pass the names of parties, witnesses and companies and they come out spelled right.
- **Doubtful words.** Words the engine is unsure of are highlighted in yellow. It also gets words wrong *without* doubting them, so check any passage against the recording before quoting it.
- **Outputs.** Word, plain text, subtitles (.srt) and a .json with all the data.

> [!WARNING]
> An automatic transcript is a working tool to find and read passages. It does not replace the recording and is not an official record.

The app's interface is in Spanish.

### Two engines

| | `deepgram` | `local` |
| --- | --- | --- |
| Where audio is processed | Deepgram's EU servers (`api.eu.deepgram.com`) | Your computer; nothing leaves it |
| What it needs | A Deepgram API key (pay per minute) | An NVIDIA graphics card is recommended, plus about 6 GB of models |
| Technology | Nova-3 | [WhisperX](https://github.com/m-bain/whisperX): Whisper large-v3 and pyannote, open source |

By default every request is also opted out of Deepgram's Model Improvement Program (`mip_opt_out=true`), in which requests otherwise take part. Deepgram warns that opting out may raise the price per minute. `--permitir-mejora` turns the opt-out off and `--servidor us` uses the US servers.

> [!IMPORTANT]
> With the `deepgram` engine the recording is sent to a third party, a US company even when processing happens in the EU. A hearing contains personal data of the parties and witnesses: decide whether you may do that, and under what safeguards, before you do. The `local` engine avoids the issue.

### Use on Windows

1. Install [Python](https://www.python.org/downloads/), ticking «Add python.exe to PATH».
2. In this folder, copy `.env.ejemplo` to a file named `.env` and write your Deepgram key in it.
3. Drag the video onto **Transcribir.cmd**. You can drag several videos at once (for example, the parts of one hearing); each gets its own documents, next to the video.

### Use from the command line

```bash
pip install ./apps/transcriptor
```

```bash
transcriptor vista.mkv --terminos "Construcciones Levante,Llorens,Ferrer"
```

Several files can be given at once. When it finishes it shows each speaker's first sentence so you can tell them apart. Everything after that works on the .json, with no new transcription and no new cost:

```bash
transcriptor vista.transcripcion.json --nombres "1=Magistrada,2=Letrado actor,3=Testigo"
```

```bash
transcriptor vista.transcripcion.json --corregir "00:54-00:59=4" --corregir "01:07-01:12=4"
```

Options:

- `--nombres "1=Magistrada,2=Letrado actor"`: names for each speaker.
- `--corregir "START-END=SPEAKER"`: everything said in that stretch belongs to that speaker. Repeat it as needed. Times can be `01:02:03`, `02:03` or `02:03,5`. If a stretch takes words from more than one person, the app warns you: it usually means the stretch overlaps someone else's turn.
- `--unir "5=2"`: the engine split one person into two; everything from speaker 5 goes to speaker 2.
- `--terminos "…"`: names of parties, witnesses, companies and technical words in the case. It markedly improves how proper names are spelled.
- `--realzar`: levels the volume and removes hum. Use it only if the first pass misses words from someone speaking softly: in testing it made the engine merge two speakers.
- `--motor local`: use the open-source engine.
- `--hablantes 5`: how many people speak, if known (local engine only).

Corrections and names are saved in the .json, so they only need to be made once.

### Local engine

```bash
pip install "./apps/transcriptor[local]"
```

Speaker detection uses the `pyannote/speaker-diarization-community-1` model: accept its terms on Hugging Face with a free account, create a read token and put it in `.env` as `HF_TOKEN`.

### Tests

```bash
python -m unittest discover apps/transcriptor/tests
```

### License

[AGPL-3.0](../../LICENSE).
