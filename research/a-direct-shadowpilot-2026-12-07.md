# A-direct-shadowpilot op 7 en 8 december 2026

**Eindstatus: GESLAAGD.** Afgesloten op 8 december na revisie 6.

Handmatige pilot op `research/cooperative-reader-20261205`, commit `2bc75e5`. Zes revisies in een aparte StateStore onder `/tmp/dipsaus_pilot`, met publieke Yahoo Finance-feeds. Elke run verwerkte 24 aandelenfeeds. `TRADE_READY` en `BROKER_VERIFIED` stonden op `False`.

| Run / revisie | Bevinding |
|---|---|
| 1 / 1 | Twee gedeelde signalen op de bar van 21.00 uur CET. NVDA (`NVDA:1796673600`) kwalificeerde als generator. MSFT (`MSFT:1796673600`) passeerde de financiële toets zonder generatorkwalificatie. |
| 2 / 2 en 3 / 3 | Herstarts vóór de volgende gesloten bar. Het logboek bleef op twee events en alle boeken behielden € 21.000,00 kas. |
| 4 / 4 | Na de bar van 21.30 uur CET boekte de runner tien gesimuleerde instappen en één nieuw NVDA-signaal (`NVDA:1796675400`). Het logboek telde 13 events. |
| 5 / 5 | 8 december, 09.37 uur CET. Alle zes boeken wezen het wachtende signaal `NVDA:1796675400` af met `DUPLICATE` wegens een bestaande NVDA-positie. Het logboek groeide naar 19 events. |
| 6 / 6 | 8 december, 16.04 uur CET. Na de Amerikaanse opening verwerkte de runner 24 feeds zonder fouten. Eén gedeeld signaal op de bar van 16.00 uur CET, `NVDA:1796742000`, bij $130,77, netto R/R 3,4934 en `generator=False`. Het logboek groeide naar 20 events. |

| Boeken | Open posities per boek na revisie 6 | Kas per boek |
|---|---|---:|
| GEN-1, GEN-2 | 29 NVDA à $129,28. Het generatorfilter sloeg MSFT over zonder `REJECT`-event. | € 17.518,67 |
| RAW-1, RAW-2, MIX-1, MIX-2 | 29 NVDA à $129,28 en 8 MSFT à $453,00. | € 14.153,46 |

## Afsluiting

De pilot bevestigde dat de zes boeken kas en posities over de sessiegrens behouden, dat een herstart op dezelfde bar geen dubbele events toevoegt en dat een nieuw signaal voor een al open positie correct wordt afgewezen. De instappen bleven gesimuleerd. Revisie 6 voegde geen instappen of uitstappen toe, en de pilot bevatte geen `EXIT`-event waarmee de uitstapboekhouding op publieke feeds kon worden gecontroleerd. Het nieuwe NVDA-signaal wachtte bij afsluiting op een volgende volledige bar.
