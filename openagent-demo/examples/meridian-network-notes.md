# Meridian Freight — Network notes (internal, rev 4)

Companion to the Operations Handbook. Facts here change a few times a year; the
handbook holds the rules, this file holds the current shape of the network.

## Hubs

| Hub code | City       | Role                    | Cut-off (local) | Sort capacity / night |
|----------|------------|-------------------------|-----------------|-----------------------|
| `HUB-LHR`| London     | EMEA gateway + sort     | 21:30           | 84,000 pieces         |
| `HUB-AMS`| Amsterdam  | EMEA overflow sort      | 22:15           | 41,000 pieces         |
| `HUB-SIN`| Singapore  | APAC gateway + sort     | 23:00           | 96,000 pieces         |
| `HUB-ICN`| Seoul      | APAC north sort         | 20:45           | 38,000 pieces         |
| `HUB-ORD`| Chicago    | AMER gateway + sort     | 22:00           | 110,000 pieces        |
| `HUB-GDL`| Guadalajara| AMER south sort         | 19:30           | 27,000 pieces         |

`HUB-AMS` only opens for overflow when `HUB-LHR` exceeds 90% of sort capacity, and the
decision is made at 18:00 London time — not later.

## Known lane constraints

- **LHR → SIN**: single nightly widebody. A missed cut-off costs a full day, not hours.
  Never quote `MX1` on this lane after 19:00 London.
- **ORD → GDL**: road feeder, 32 h scheduled. Customs at Laredo adds 4–9 h on Mondays.
- **SIN → ICN**: two rotations daily, 06:00 and 18:00. The 18:00 rotation is the one
  that connects to the `MX1` morning delivery wave.
- **AMS → ORD**: chartered twice weekly (Tue, Fri). Anything else routes via LHR.

## Seasonal notes

Lunar New Year closes `HUB-SIN` outbound sort for 36 h and `HUB-ICN` for 24 h. Chicago
snow closures in January and February are the single largest source of `INC-31` in the
network — historically 61% of all `INC-31` hours.

## Escalation contacts (network, not lane)

| Function            | Name            | Coverage        |
|---------------------|-----------------|-----------------|
| Network control desk| Amara Okonjo    | 24/7 rotating   |
| Customs brokerage   | Rafael Duarte   | 06:00–22:00 UTC |
| Fleet engineering   | Sofia Lindqvist | 24/7 on call    |
