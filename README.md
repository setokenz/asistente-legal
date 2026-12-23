# Asistente Legal

Apps made by lawyers for everyday legal work. An initiative of [Táctica Legal](https://tacticalegal.pro), a Spanish law firm. Website: [asistentelegal.si](https://asistentelegal.si).

## Apps

| App | What it does | Platform |
| --- | --- | --- |
| [FastSign](apps/fastsign/) | The fastest way to e-sign a Word document: a Word add-in that turns the document into a PDF in one click, fonts and layout preserved, and signs it with your digital certificate. Three clicks. | Windows |
| [Transcriptor](apps/transcriptor/) | Turns the video of a court hearing (MP4, MKV) into a Word transcript split by speaker, with timestamps. Uses Deepgram or a fully local open-source engine. In development; [download](https://github.com/setokenz/asistente-legal/releases/download/transcriptor-v0.3.0/Transcriptor.zip). | Windows, macOS, Linux |
| [Plazos](apps/plazos/) | An MCP server that computes Spanish court and administrative deadlines, with the legal rule behind every step and the right local holidays for each court. | Any (Python) |

## Repository layout

- `apps/`: one folder per app, each with its own README, source code and tests.
- `src/web/`: the asistentelegal.si website.

## License

[AGPL-3.0](LICENSE).
