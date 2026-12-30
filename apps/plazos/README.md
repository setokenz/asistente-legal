## Plazos

**Spanish court and administrative deadlines, computed with the rule behind every step.** Plazos is an [MCP](https://modelcontextprotocol.io) server: connect it to an AI assistant such as Claude and ask "20 working days from a notification received on 18 December, civil court in Llíria". It answers with the due date, the days it skipped and why, and the legal provision for each rule.

The interface is in Spanish.

### What it does

- **Working days per jurisdiction.** Civil, criminal, labour and administrative-court deadlines (August and 24 December to 6 January excluded, with each jurisdiction's exceptions) and administrative procedure (Ley 39/2015), where they count.
- **Deadlines in days, months or years.** Date-to-date months, roll-over when the last day is a non-working day, and the grace day (until 15:00 on the next working day) where the law provides one.
- **The right holidays.** Court deadlines use the holidays of the town where the court sits: all 431 judicial districts and their 8,132 municipalities are built in. Administrative deadlines also count the holidays of the town where the party lives.
- **Shows its work.** Every answer lists the provisions applied, with links to the consolidated text in the BOE, and the official bulletin behind each holiday.
- **Never guesses.** If a year's calendar is not published yet it refuses to compute; if a town's local holidays are still missing it says so.

### Tools

| Tool | What it answers |
| --- | --- |
| `calcular_plazo` | When does this deadline end? |
| `es_dia_habil` | Is this date a working day here, and if not, why? |
| `festivos` | Which holidays does this town have this year? |
| `buscar_partido_judicial` | Which judicial district does this town belong to, and where does its court sit? |
| `estado_datos` | Which rules and calendars does the server know? |

### Install and connect

The hosted server needs no installation: add `https://plazos.asistentelegal.si/mcp` as a custom connector in your assistant ([instructions, in Spanish](https://asistentelegal.si/plazos/)).

To run your own copy, it requires Python 3.11 or later.

```bash
pip install ./apps/plazos
```

Then add it to your assistant. In Claude Code:

```bash
claude mcp add plazos -- plazos-mcp
```

To serve it over HTTP instead, for a remote connector:

```bash
plazos-mcp --http --host 0.0.0.0 --port 8765
```

### Data and yearly updates

- **Holidays** come from [festivos.io](https://festivos.io) (CC BY 4.0), which compiles national, regional and local holidays from the official bulletins. Plazos downloads each town's calendar the first time it is needed, keeps a copy in `~/.plazos/festivos` (override with `PLAZOS_DATOS`) and refreshes it weekly, so new years and corrections arrive without a new release.
- **Local holidays festivos.io does not have yet** are loaded from the official bulletin into `src/plazos/datos/fiestas_locales.csv`, each row with its bulletin reference, and take precedence. It currently holds 2027 for the Comunitat Valenciana (542 municipalities, DOGV no. 10508), Catalonia (853, DOGC no. 9816), Castilla-La Mancha (899, DOCM no. 241), Madrid (171, BOCM no. 299) and Navarra (219, BON no. 243). `herramientas/importar_fiestas.py` rebuilds those rows from each year's resolution; a municipality it cannot match with certainty is left out and flagged at query time.
- **Judicial districts** come from the Ministry of Justice's *Nomenclátor de Partidos Judiciales* (30 December 2025), in `src/plazos/datos/partidos_judiciales.csv`.
- **Rules** live in `src/plazos/reglas.py`, one entry per provision, checked against the consolidated BOE text on 18 December 2026. A legal reform is a change to that file.

### Limits

Results are a working aid, not legal advice: check every deadline against the notified decision and the official calendar. Not covered yet: deadlines in hours, a catalogue of procedural steps with their statutory deadlines, limitation periods, and the calendars of individual electronic registries. Criminal deadlines use the general rules and flag, rather than resolve, the effect of art. 184.1 LOPJ during the investigation stage.

### Tests

```bash
cd apps/plazos
pip install -e ".[dev]"
pytest
```
