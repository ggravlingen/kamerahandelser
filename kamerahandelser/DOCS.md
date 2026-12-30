# Kamerahändelser

## Installera
1. Öppna Inställningar > Appar > appbutiken.
2. Välj **Förråd** (Repositories) i menyn uppe till höger och lägg till
   `https://github.com/ggravlingen/kamerahandelser`
3. Installera **Kamerahändelser**. Första bygget kan ta några minuter.
4. Kontrollera inställningarna, starta appen och slå på **Visa i sidofältet**.

## Inställningar
| Inställning | Betydelse |
|---|---|
| `recordings_path` | Mappen med en undermapp per datum |
| `ai_log` | Filen som `shell_command.llm_debug_log` skriver till. **Kontrollera den här.** Sökvägen står i `configuration.yaml`. Den måste ligga under `/config` eller `/media`. |
| `snapshots_path` | Mappen med stillbilderna |
| `match_margin` | Tillåten tidsskillnad mellan video och händelse, i sekunder |
| `cameras` | `id` = `camera_base` i loggen, `name` = namn i appen, `match` = extra ord som känner igen kameran i filens sökväg |
| `video_regex` | Eget mönster om filnamnen tolkas fel |

## Om något saknas
Knappen **Status** visar vilka mappar som hittas, hur många händelser som kopplats till
video och hur de senaste filerna tolkas.

- **AI-loggen hittas inte:** rätta `ai_log`.
- **Kamera: okänd:** lägg till ett ord ur sökvägen i `match` för rätt kamera.
- **Fel starttid:** använd `video_regex`. Grupperna `camera`, `type`, `date` och `time` är valfria.
  Exempel för `2026-12-30/djur/ute-223131.mp4`:
  `(?P<date>\d{4}-\d\d-\d\d)/(?P<type>\w+)/(?P<camera>\w+)-(?P<time>\d{6})`
- **Videon spelas inte:** H.265 stöds inte i alla webbläsare. Ladda ner filen, eller välj H.264 i kameran.

## Åtkomst
Appen nås bara genom Home Assistant och visas för alla inloggade HA-användare. Sätt
`panel_admin: true` i `config.yaml` om bara administratörer ska se den i menyn.

Appen har läsrätt till HA:s konfigurationsmapp för att nå loggen och bilderna. Den lämnar
bara ut stillbilder och videor ur de inställda mapparna.

## Rekommendation: skydda stillbilderna
Filer i `/config/www` kan hämtas utan inloggning via `/local/`. Så här flyttar du nya bilder
till en mapp som kräver inloggning:

1. Skapa `/media/kamera`. Lägg till `/media` under `homeassistant: allowlist_external_dirs:`
   om HA nekar skrivning.
2. Ändra i automationen: `snapshot_dir: /media/kamera` och
   `snapshot_url: /media/local/kamera/{{ file_base }}_{{ file_stem }}_1.jpg`.
3. Flytta de gamla bilderna till samma mapp och sätt `snapshots_path` till `/media/kamera`.
4. Utlös en händelse och kontrollera att bilden syns i notisen på alla telefoner.
