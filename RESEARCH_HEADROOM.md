# A-headroom: niet-actieve prospectieve selectieproef

**Enkel onderzoek. Geen schedule, workflow, notificaties, orders, virtuele boekmutaties of wijzigingen aan main.** A blijft controle; Summer Recovery (B) blijft afzonderlijk. Dit is een vergelijking van *shortlists*, geen complete A/B-prestatieproef of handelsadvies.

## Waarom

Op 31 december 2026 waren er 19 financiële afwijzingen uit 22 Amerikaanse feeds in revisie 283. De onafhankelijke narekening van diezelfde 22 namen had een mediane targetafstand van 0,325% en een mediane stopafstand van 3,892%. In de originele code wordt eerst op historische relatieve kracht en volumecontractie gerangschikt en maximaal twee per sector geselecteerd. Pas daarna kijkt de intradayscanner naar financiële ruimte. De gepubliceerde cache bewaart 70 dagbars voor de 22 geselecteerde Amerikaanse namen, niet voor alle 503 Amerikaanse listings.

In een volledige refresh zijn de bredere histories tijdelijk wél beschikbaar. De expliciete observer ontvangt ze vóór ze worden weggegooid. Er is geen observer bij de normale refresh of catch-up; catch-up is bewust niet toegestaan als volledige proef.

## Methode (vooraf vastgelegd)

1. Hergebruik het oorspronkelijke A-kwaliteitsuniversum (210 dagbars, bestaande trend, mediane liquiditeit, ATR- en sectorfilters). Voeg voor onderzoek vroege herstelkandidaten toe met dezelfde liquiditeit/ATR/sectorvereisten, hogere laatste 5-daagse low, stijgend slot boven het 5-daags gemiddelde, plus positieve relatieve kracht in **twee niet-overlappende, op datum gematchte 5-sessievensters**. Geen bewezen accumulatie of intradayvolumebevestiging. Ontbrekende/slecht gematchte dagdata uitsluiten met reden.
2. Gebruik A's echte recovery_map, eerste frictie, structural_shadow_v2, adverse_gap en financial_assessment: bestaande stop, weerstanden, kosten, hele aandelen, eerste €150 / R/R ≥2 én huidige regime-boekbudget en R/R-drempel. Geen versoepeling. A heeft niet hetzelfde financiële kader als de aparte handmatige €6.000/€75-toets; deze proef wijzigt geen van beide. Geen broker- of eventvalidatie voor daadwerkelijke uitvoering.
3. Hypothetische volgende sessie: opening op vorig slot, test het vorige slot en 0,25/0,50/0,75/1 ATR eronder, **geen beweerde toekomstige prijs of entry**. De synthetische candle dient alleen voor de structurele prijsproef; volume is nul en geen bewijs. Herbereken steun en eerste frictie; stop nooit doelbewust vernauwen. Geen huidige/futuristische FX-bar. Structurele modeltarget kan afwijken van eerste frictie; beide gelogd, geen omzeiling van handmatige eerste-weerstandsregel. Er is geen aanpassing aan het intradaymodel.
4. Labels voor uitsluitend de onderzoeksselectie: POTENTIAL (huidig referentiescenario haalt beide A-financiële gates én adverse-gap), PRICE_SCENARIO (een lager rasterpunt haalt die), NEAR_THRESHOLD (huidige berekening ≥80% van alle vier winst/RR-drempels, maar passeert niet), WATCH (overige). Dit zijn *geen* DIPSAUS PRE-ALERT, PRE-ENTRY of trade-ready statussen. Geen gegarandeerd toekomstige prijs. De 80% en rasterstappen zijn vaste onderzoeksaannames, niet geoptimaliseerd op de uitkomst.
5. Rangschik op scenario-kwaliteit, afstand in ATR, financiële nabijheid en historische RS als tie-breaker. Max. 2 per sector/regio en max. 4 eventqueries per sector, zoals A; bekende earnings-blackouts uitgesloten. Geen verplicht vullen als niets voldoende nabij is. Onbekend event is expliciet onbekend. Alle gemeten namen, scenario's, redenen, eerste frictie/target, stop, kosten, winst, risico, R/R en drempelafstanden blijven zichtbaar in JSON. Roep voor actuele trade-ready nooit deze dagproef als voldoende bewijs aan.

## Handmatig uitvoeren — geen productieactivatie

Met de normale repository-dependencies uit requirements.lock:
 
```sh
python -m unittest -v test_research_headroom_shortlist.py
python research_headroom_shortlist.py --cached state/a-direct-market-data/daily.latest.json > /tmp/a-headroom-cached.json
python research_headroom_shortlist.py --full > /tmp/a-headroom-full.json
```

- `--cached` leest alleen aanwezige shortlistbars, scope CACHED_SHORTLIST_ONLY. Niet dezelfde test als een full-universe proef. Geen downloads of writes naar state.
- `--full` is een expliciete huidige dagrefresh voor research, gebruikt bestaande gevalideerde weekly universe read-only en downloadt publieke dagdata eenmaal, maakt een tijdelijke kopie, voert oorspronkelijke selectie en nieuwe selectie op dezelfde histories uit, print JSON; tijdelijke data worden verwijderd. Geen state_dir voor echte/virtuele boeken. Alleen uitvoeren als de normale bronnen bereikbaar zijn. Geen workflow geconfigureerd of gestart.
- Het outputveld research_shortlist is het toekomstige vergelijkingsuniversum voor een afzonderlijke intradaytoets. De branch start of simuleert nog geen intraday orders/boeken. Voor een eerlijk vervolg: voor dezelfde gekozen handelsdagen en datavensters beide shortlists prospectief toetsen met dezelfde bestaande A-intradayregels en individuele gateberekeningen; vergelijk ook risico en uitkomsten, niet enkel signaalaantallen. De geplande 4–8 januari A/B-praktijktest wordt niet gewijzigd.

## Testbewijs 31-12-2026

- Standaard lokale unittest-run 11 geslaagd + 1 volledige-modeltest overgeslagen wegens ontbrekend exchange_calendars. De overgeslagen test aanvullend geslaagd met exact uit de vastgezette broncode geïsoleerde pure pricing/structure/adverse-gap functies (geen vervangende formules). Niet gelijk aan een integratietest met geïnstalleerde Yahoo/calendar dependencies.
- Testfixtures: ruim financieel haalbaar modelvoorbeeld, onafhankelijke regimegate, conditionele prijsproef, steun niet kunstmatig versmallen, adverse-gap nog actief, ontbrekende FX, toekomstige candles, twee gematchte RS-vensters, sector/eventcap, selectie beter uitvoerbaar dan hoog-RS fixture, incomplete cache/geen mutaties, observer standaard uit en identieke snapshots, catch-up verboden.
- Basiscommit 92a0746748430e3ea8b65f4718e8ba33f7ccd5dc. Onafhankelijke read-only replay van alle 22 bestaande US-shortlistnamen, vaste vorige sessie 30 december en synthetische sessiedatum 31 december, originele pure A-functies. 22 WATCH, 0 research shortlist, ook met rasterproeven. 481 andere US-metadatarecords hebben geen gepersistente histories; ze kunnen niet historisch eerlijk worden gerangschikt. De replay is geen oorspronkelijke 30m-run en geen bewijs van verbeterd rendement.
- Volledig actuele full-universe download en live intradayintegratie niet uitgevoerd in deze lokale omgeving. Prospectieve vergelijking is nodig voordat de methode als beter of winstgevend kan worden aangemerkt.
