# A-direct-shadowpilot op 7 december 2026

Handmatige pilot op `research/cooperative-reader-20261205`, commit `2bc75e5`. Vier revisies in een aparte StateStore onder `/tmp/dipsaus_pilot`, met publieke Yahoo Finance-feeds. Elke run verwerkte 24 aandelenfeeds. `TRADE_READY` en `BROKER_VERIFIED` stonden op `False`.

| Run / revisie | Bevinding |
|---|---|
| 1 / 1 | Twee gedeelde signalen op de bar van 21.00 uur CET. NVDA (`NVDA:1796673600`) kwalificeerde als generator. MSFT (`MSFT:1796673600`) passeerde de financiële toets zonder generatorkwalificatie. |
| 2 / 2 en 3 / 3 | Herstarts vóór de volgende gesloten bar. Het logboek bleef op twee events en alle boeken behielden € 21.000,00 kas. |
| 4 / 4 | Na de bar van 21.30 uur CET boekte de runner tien gesimuleerde instappen en één nieuw NVDA-signaal (`NVDA:1796675400`). Het logboek telde 13 events. |

| Boeken | Open posities per boek na revisie 4 | Kas per boek |
|---|---|---:|
| GEN-1, GEN-2 | 29 NVDA à $129,28. Het generatorfilter sloeg MSFT over zonder `REJECT`-event. | € 17.518,67 |
| RAW-1, RAW-2, MIX-1, MIX-2 | 29 NVDA à $129,28 en 8 MSFT à $453,00. | € 14.153,46 |

Er waren geen afwijzings- of uitstapevents. Het nieuwe NVDA-signaal wachtte na revisie 4 op een volgende volledige bar.

## Vervolg

Hervat de handmatige pilot op dezelfde StateStore in de volgende reguliere Amerikaanse sessie, zodra de eerste volledige 30-minutenbar beschikbaar is. Controleer of de posities en kasstanden over de sessiegrens behouden blijven, hoe de bestaande NVDA-posities doorwerken in de beoordeling van het nieuwe signaal en of eventuele uitstappen kas en nettoresultaat correct bijwerken.
