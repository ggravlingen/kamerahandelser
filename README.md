# kamerahandelser

App för Home Assistant OS som visar kamerainspelningar tillsammans med stillbilder och
AI-beskrivningar, med tidslinje, filter och sökning.

## Installera
1. Öppna Inställningar > Appar > appbutiken i Home Assistant.
2. Välj **Förråd** (Repositories) i menyn uppe till höger och lägg till
   `https://github.com/ggravlingen/kamerahandelser`
3. Installera **Kamerahändelser** och gå igenom inställningarna.

Inställningar och felsökning: se [DOCS.md](kamerahandelser/DOCS.md).

## Utveckling
Kräver Python 3.13 och ffmpeg.

```sh
cd kamerahandelser
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Höj `version` i `kamerahandelser/config.yaml` vid varje ändring, annars erbjuder Home
Assistant ingen uppdatering.
