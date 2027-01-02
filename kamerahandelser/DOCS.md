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
| `log_days` | Antal dagar som AI-data sparas, i loggen och i appen. 0 sparar allt. |
| `snapshot_days` | Antal dagar som stillbilder sparas. 0 sparar allt. |
| `recordings_days` | Antal dagar som videor sparas. 0 sparar allt. |
| `notify` | Mottagare av notiser, t.ex. `notify.mobile_app_min_telefon`. En rad per mottagare. Tom lista stänger av. |
| `cameras` | `id` = `camera_base` i loggen, `name` = namn i appen, `match` = extra ord som känner igen kameran i filens sökväg |
| `video_regex` | Eget mönster om filnamnen tolkas fel |

## Notiser
Lägg till en rad per telefon i `notify`, starta om appen och tryck på **Skicka testnotis** under
**Status**. Namnen finns i Home Assistant under Utvecklarverktyg > Åtgärder, sök på
`notify.mobile_app`.

- Notis skickas för äkta händelser, och för person och fordon när AI-analysen misslyckades.
- Efter en notis väntar appen innan nästa för samma kamera och kategori: person 3 minuter,
  fordon 5, djur 30, vegetation, ljus och tom scen 60, övrigt 10. Misslyckad analys har ingen väntetid.
- Händelser äldre än 10 minuter ger ingen notis.
- Bilden följer med om `snapshots_path` ligger under `/media` eller `/config/www`.
- Skickar automationen också notiser får du dubbla. Ta då bort telefonen ur `notify_targets` i
  automationen. Behåll scriptet, eftersom det sköter AI-analysen och loggen.

Länken har formen `/app/<appens slug>/<stillbildens namn utan _1.jpg>` och kan även användas i
egna automationer.

## Djurstatistik
Knappen **Djur** visar besök per art och timme, och per dag. Tryck på en stapel för att läsa av den.

- Händelser med samma art och kamera räknas som ett besök när det är högst 15 minuter mellan dem.
  Besöket räknas på timmen då det började.
- Bilder med flera arter ger ett besök per art. Antalet djur i bilden räknas inte.
- Falsklarm, misslyckade AI-analyser och videor utan AI-data räknas inte.
- "Oftast" visas från fem besök, när minst hälften börjar inom samma tre timmar.
- Statistiken når så långt bakåt som `log_days`.

## Kostnad för AI-analys
**Status** visar antal analyser, medelkostnad per analys och total kostnad i USD. Klippvyn visar
kostnaden för den enskilda analysen.

- Värdet hämtas från `cost_usd_est` i AI-loggen. Det är scriptets uppskattning, inte fakturan. Byter
  du modell behöver du ändra `price_in` och `price_out` i scriptet. Äldre rader behåller sin kostnad.
- Falsklarm och misslyckade analyser räknas med när raden har en kostnad. Rader utan kostnad räknas inte.
- Perioderna är hela dagar, med dagens datum inräknat. "Allt" når så långt bakåt som `log_days`.

## Låg och hög kvalitet
Spela in samma händelse i två filer i samma mapp, med samma namn utom slutet `_lag` och `_hog`:

- `2026-12-30/djur/front_door_20261230_223131_lag.mp4`
- `2026-12-30/djur/front_door_20261230_223131_hog.mp4`

Appen visar dem som ett klipp med knapparna **Låg** och **Hög**. Låg används från början, och
valet sparas i webbläsaren. Finns bara den ena spelas den.

## Om något saknas
Knappen **Status** visar vilka mappar som hittas, hur många händelser som kopplats till
video, hur de senaste filerna tolkas och hur många MB videorna och stillbilderna tar. Storleken
gäller `recordings_path` och `snapshots_path`, inte appens egna miniatyrer.

- **AI-loggen hittas inte:** rätta `ai_log`.
- **Kamera: okänd:** lägg till ett ord ur sökvägen i `match` för rätt kamera.
- **Fel starttid:** använd `video_regex`. Grupperna `camera`, `type`, `date` och `time` är valfria.
  Exempel för `2026-12-30/djur/ute-223131.mp4`:
  `(?P<date>\d{4}-\d\d-\d\d)/(?P<type>\w+)/(?P<camera>\w+)-(?P<time>\d{6})`
- **Bilden i notisen ger 404:** har du en egen mapp under `media_dirs` i `configuration.yaml`
  försvinner den förvalda `local`, som bildens adress går via. Lägg till den bredvid din egen rad
  och starta om Home Assistant:

  ```yaml
  homeassistant:
    media_dirs:
      # dina egna rader står kvar här
      local: /media
  ```
- **Videon spelas inte:** H.265 stöds inte i alla webbläsare. Ladda ner filen, eller välj H.264 i kameran.

## Åtkomst
Appen nås bara genom Home Assistant och visas för alla inloggade HA-användare. Sätt
`panel_admin: true` i `config.yaml` om bara administratörer ska se den i menyn.

Appen har skrivrätt till HA:s konfigurationsmapp och `/media` för att kunna städa. Den ändrar
bara AI-loggen, stillbilderna och gamla inspelningar, och lämnar bara ut stillbilder och videor ur de inställda
mapparna. Tillgången till Home Assistants API används bara för att skicka notiser.

## Städning
Körs vid start och sedan en gång per dygn. Resultatet syns under **Status**.

- **AI-loggen** byts ut i ett enda steg, och rader som skrivs under tiden förs över. Avbryts
  städningen ligger reservkopian `.<loggfil>.bak` kvar och återställs vid nästa körning.
- **Stillbilder** tas bort efter datumet i filnamnet. Bara filer som följer automationens
  namnmönster berörs.
- Är allt äldre än gränsen tas inget bort, eftersom det tyder på att klockan går fel.
- **Videor** tas bort en hel datummapp i taget, med allt innehåll. Bara mappar direkt under
  `recordings_path` som heter `åååå-mm-dd` berörs. Med 7 dagar sparas dagens mapp och de sju
  föregående.

## Rekommendation: skydda stillbilderna
Filer i `/config/www` kan hämtas utan inloggning via `/local/`. Så här flyttar du nya bilder
till en mapp som kräver inloggning:

1. Skapa `/media/kamera`. Lägg till `/media` under `homeassistant: allowlist_external_dirs:`
   om HA nekar skrivning.
2. Ändra i automationen: `snapshot_dir: /media/kamera` och
   `snapshot_url: /media/local/kamera/{{ file_base }}_{{ file_stem }}_1.jpg`.
3. Flytta de gamla bilderna till samma mapp och sätt `snapshots_path` till `/media/kamera`.
4. Utlös en händelse och kontrollera att bilden syns i notisen på alla telefoner.
