## Transcriptor

**From the video of a court hearing to a Word document with who said what, and when.** Drop in an MP4 or MKV and get a transcript split by speaker, with a timestamp for every turn. Status: in development.

- **Speakers.** Each voice gets a number (Hablante 1, 2, 3…). Name them afterwards (Magistrada, Letrado actor, Testigo…) without transcribing again.
- **Fix who said what.** Speaker attribution is automatic and does make mistakes, mostly with distant voices and at turn changes. Reassign any stretch of time to the right person, again without transcribing again.
- **Fix what was said.** Click a sentence, hear just that stretch, and type what was actually said. You can add an answer the engine missed or remove a sentence nobody said. What the engine wrote is never lost: it stays visible on hover and in the .json, and can be restored at any time. A sentence you have checked loses its yellow highlight, and the Word states how many passages were corrected by hand.
- **AI review (optional).** Claude reads the transcript the way a lawyer would: it uses the turns the presiding judge gives out loud and who asks and who answers to name each voice and flag misattributed sentences. Each proposal comes with its reason. Ask for it afterwards, or turn it on before transcribing so everything runs in one go; you then choose whether it only proposes changes or applies them. Applied changes stay listed until you check them, and the Word says so. Only the text is sent (never the audio), to Anthropic, and only if you turn it on.
- **Ask the transcript (optional).** «Preguntar» opens a side panel where Claude answers questions about what was said. There are ready-made buttons, for the whole hearing or for one person (summary, what they say about a subject, what each line of questioning was after and what it got, contradictions, what each one admits, objections and rulings), and a box for any other question. Claims about what was said come with the literal sentence and its timestamp: the app takes both from the transcript, not from the AI, so a quote cannot be made up. The reading of it can still be wrong. Answers are saved with the recording and can be exported to Word. Each question sends the full text (never the audio) to Anthropic.
- **Listen while you read.** A player bar stays at the bottom; the word being spoken is highlighted in the text, which scrolls along. Space plays or pauses, the arrow keys jump 5 seconds, and the speed can be lowered for hard passages.
- **Search and filter by person.** Accent-insensitive search with a hit counter, and chips to show only what one or more speakers said. «Descargar Word» then exports just those interventions. The AI review names the speakers automatically (names you typed yourself are kept).
- **Case vocabulary.** Pass the names of parties, witnesses and companies and they come out spelled right.
- **Doubtful words.** Words the engine is unsure of are highlighted in yellow. It also gets words wrong *without* doubting them, so check any passage against the recording before quoting it.
- **Outputs.** Word, plain text, subtitles (.srt) and a .json with all the data.
- **A file for AI agents.** `*.ia.json` has one turn per line with its timestamp and speaker, explains how to read it, and flags doubtful words and anything no person has checked, and lists every passage corrected by hand with what the engine had written. It is updated with every correction.
- **Updates itself.** When a new version is published the home screen says so and lists what is new. One click downloads it, installs it in the same folder and reopens the app; keys, settings and transcripts are not touched.
- **Save it where you want.** The default is `Documents\Transcripciones`; you can pick another folder, such as the one for the case.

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
>
> The optional AI review and questions send the transcript's text to Anthropic, whose own API has no EU-only processing ([data residency](https://platform.claude.com/docs/en/manage-claude/data-residency)).

<a href="https://github.com/setokenz/asistente-legal/releases/download/transcriptor-v0.6.0/Transcriptor.zip"><strong>Download Transcriptor 0.6.0</strong></a> (only this app, about 115 KB)

### Use on Windows

1. Install [Python](https://www.python.org/downloads/), ticking «Add python.exe to PATH».
2. Unzip the download and double-click **Abrir Transcriptor.cmd**. The first time it installs what it needs. The app opens in your browser; keep the black window open while you use it.
3. Click «Claves» and paste your Deepgram key, plus an Anthropic API key if you want the AI review or to ask questions. They are stored only on your computer.
4. Optionally, type the names of the parties, witnesses and companies of the case.
5. Optionally, choose the AI review («Revisión con IA al terminar») and the folder («Elegir carpeta…»). Both are remembered.
6. Drag the videos onto the dotted box. You can drop several at once (for example, the parts of one hearing).
7. When a transcript is ready, click «Abrir»:
   - Name each speaker. ▶ plays the first time each one speaks.
   - If a paragraph belongs to someone else, change it in its drop-down.
   - If someone else starts talking in the middle of a paragraph, click the word where they start.
   - If a sentence is wrong, click it and choose «Corregir el texto…». That stretch plays; type what was said and press Enter (Esc cancels, Ctrl+Space plays it again).
   - ▶ next to each paragraph plays the recording from that point.
   - «Revisión con IA» asks Claude for proposals; listen to each with ▶ and untick the ones you disagree with, or discard them all. A sentence you have already corrected yourself is never changed.
   - «Preguntar» answers questions about the recording; click a quote to see it in the text, or ▶ to hear it.
   - «Deshacer» undoes the last change.
8. Click «Descargar Word», or «JSON para IA» for the file for AI agents.

Everything is saved in `Documents\Transcripciones` or the folder you choose, one folder per recording, with its sound (for listening while correcting) and its documents. The copy of the video is deleted as soon as its sound is extracted. If the app is closed halfway, the job shows up again in the list, ready to retry. «Eliminar» deletes a recording's sound, transcript and documents from the computer; your original video is never touched.

The app runs on your own computer and only listens to it: it is not reachable from other computers.

«Poner un acceso directo en el escritorio», at the bottom of the home screen, saves looking for the folder.

### Updates

From 0.6.0 on, the app asks GitHub at most once a day which versions are published. It sends nothing about you, your computer or your recordings, and it installs nothing unless you click «Actualizar». «Buscar una versión nueva», at the bottom of the home screen, checks right away.

- The download must match the SHA-256 GitHub publishes for it, and the new version must start on your computer, before any file is changed.
- Only the program's own files are replaced. If the new version then fails to open, the previous one is put back.
- It will not update while a video is being uploaded or transcribed, or while Claude is working.
- Only the copy unzipped from the download updates itself. A git clone or a `pip` install just links to the download page.
- To turn the daily check off, put `{"avisar": false}` in `actualizaciones.json`, in `%APPDATA%\Transcriptor` (Windows) or `~/.config/transcriptor`.

### Use from the command line

Everything above can also be done with commands.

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

### Publishing a version

1. Raise the version in `transcriptor/__init__.py`, `pyproject.toml` and the download links, and add its section to [NOVEDADES.md](NOVEDADES.md). Lines starting with a dash are what users see as «what is new».
2. Open a pull request. [GitHub Actions](../../.github/workflows/transcriptor.yml) runs the tests on Windows and Linux.
3. Merge it into `main`. If the tests pass and that version is not out yet, it is published as the pre-release `transcriptor-vX.Y.Z` with `Transcriptor.zip`, and installed copies offer it within a day.

A version already published is never changed: without a new number, nothing is published. To build the package by hand:

```bash
python apps/transcriptor/empaquetar.py
```

### License

[AGPL-3.0](../../LICENSE).
