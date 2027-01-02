## 1.8.0
- **Status** visar hur mycket plats videorna och stillbilderna tar i MB.

## 1.7.0
- **Status** visar vad AI-analyserna kostar i USD: per analys och totalt för i dag, 7 dagar, 30 dagar
  och hela loggen. Klippvyn visar kostnaden för den enskilda analysen.
- Loggen läses om en gång efter uppdateringen, så att äldre händelser får sin kostnad.

## 1.6.0
- Ny sida **Djur** visar vilka djur som kommer, hur ofta och vilka tider på dygnet.

## 1.5.0
- Notiser direkt från appen. Ett tryck öppnar rätt händelse. Lägg till mottagare under
  **Notiser till** i konfigurationen och prova med **Status > Skicka testnotis**.
- Appen har fått tillgång till Home Assistants API för att kunna skicka notiserna.
- Öppnas en händelse innan videon är klar visas videon så fort den finns.

## 1.4.0
- Stillbilder går att zooma med nyp och dra runt. Tryck på bilden för helskärm.

## 1.3.1
- Videon ligger som första ruta bredvid stillbilderna, och vald ruta är markerad.

## 1.3.0
- Klipp som finns både låg- och högupplösta visas som en händelse, med val av kvalitet i spelaren.
- Klippvyn visar upplösning, format, storlek och datatakt.

## 1.2.1
- Rättat: vissa klipp mellan kl. 20 och 21 fick starttiden ur filens ändringstid i stället för namnet.

## 1.2.0
- Appen tar bort AI-data och stillbilder som är äldre än 42 dagar. Ändras med `log_days` och
  `snapshot_days`; 0 stänger av. Kräver att appen får skriva i `/config` och `/media`.
- Appen tar bort videor som är äldre än 7 dagar. Ändras med `recordings_days`; 0 stänger av.
- Säkerheten i procent visas inte längre.

## 1.1.1
- Rättat: sidan kunde visas trasig efter en uppdatering, med stora svarta rutor, eftersom
  webbläsaren använde en gammal stilmall.

## 1.1.0
- Korten visar vilket djur som identifierats, t.ex. "🐾 Rådjur (85%)".
- Datumfälten visar alltid åååå-mm-dd, oavsett datorns språk.
- Listrutorna har samma höjd som övriga fält i Safari.

## 1.0.0
- Första versionen: tidslinje, sökning, filter, uppspelning och koppling till AI-loggen.
