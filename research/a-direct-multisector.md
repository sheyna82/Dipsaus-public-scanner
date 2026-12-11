# A-direct multi-sector shadowscanner

De marktdataworkflow bouwt op zondag om 05.13 UTC het universum. Op werkdagen om 06.13 UTC ververst dezelfde workflow de shortlist en dagcache. Beide taken zijn handmatig beschikbaar. De eerste dagelijkse refresh bouwt het universum als er nog geen gevalideerde versie is. Snapshots staan onder `state/a-direct-market-data/`. Bij een bronfout blijven eerdere geldige snapshots beschikbaar.

De indexlijsten voor S&P 500, Nasdaq-100, AEX en DAX komen uit openbare constituententabellen. De STOXX Europe 600-dekking gebruikt de aandelenholdings van de indexvolgende iShares-ETF als proxy. De Nasdaq Trader-lijsten helpen Amerikaanse beursidentiteiten te bepalen. Ontbrekende sectoren worden waar mogelijk aangevuld uit Yahoo Finance. Onopgeloste classificaties blijven zichtbaar als `UNKNOWN` en vallen buiten de shortlist.

De shadowworkflow plant op werkdagen EU-runs om 08.07–14.07 UTC (09.07–15.07 CET) en VS-runs om 14.37–21.37 UTC (15.37–22.37 CET). Voor vertraagde startmeldingen gelden de ruimere vensters 08.00–10.59 UTC (EU) en 14.00–16.59 UTC (VS).

Een externe scheduler kan `test-prospective-state.yml` starten via `workflow_dispatch` met alleen `{"ref":"main"}`. Een dispatch gebruikt de actuele UTC-tijd voor dezelfde startvensters en reserveringen als de ingeplande runs. Buiten een nog niet gemeld startvenster verstuurt ntfy alleen meldingen voor nieuwe acties.

## Selectie en uitvoering

- Minimaal 210 dagbars, mediane EUR-dagomzet van € 5 miljoen over 20 sessies en ATR(14) tussen 0,8% en 6% van de slotkoers. De selectie vraagt een slot boven SMA200 en een stijgende SMA50. Relatieve sterkte over 20 en 60 sessies en afnemend pullbackvolume bepalen de rang.
- Per regio en sector worden maximaal twee kandidaten gekozen. Bevestigde cijfers in het blok van vijf handelssessies leiden tot uitsluiting. Onbekende cijferdata krijgen een waarschuwing in de melding.
- SPY, QQQ, IMEU.AS en VIX bepalen het regime. Het orderbudget daalt van € 3.500 naar € 2.625 of € 1.750 en de minimale netto R/R stijgt van 2,00 naar 2,15 of 2,35 bij respectievelijk CAUTION en RISK_OFF.
- Een cache ouder dan 26 uur blokkeert nieuwe instappen. De runner blijft open posities en wachtende signalen ophalen. De sectorlimiet geldt per boek voor nieuwe instappen. Bestaande legacy-posities worden niet gedwongen gesloten.
- De break-evenmelding gebruikt een voltooide 30-minutenbar van maximaal 45 minuten oud. Bij +1R geeft de melding de oorspronkelijke instapprijs vóór kosten als referentie voor de brokerstop. De gesimuleerde strategie behoudt haar oorspronkelijke uitstapregels.

De uurjob heeft een limiet van één minuut en de scannerstap een harde limiet van 55 seconden. De uurjob hergebruikt de dagcache en stopt met nieuwe Yahoo-aanvragen na een HTTP 429. GitHub-wachttijd en externe feedlatentie kunnen publicatie vertragen of verhinderen. Bij een onderbroken scannerstap blijft de eerder gepubliceerde revisie beschikbaar.
