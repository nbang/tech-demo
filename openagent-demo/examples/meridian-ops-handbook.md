# Meridian Freight — Operations Handbook (internal, rev 11)

This handbook is the single source of truth for dispatch decisions. It is deliberately
specific: the numbers below exist nowhere else, so an assistant that answers correctly
must have retrieved them.

## 1. Service levels

| Service code | Product name      | Transit commitment | SLA clock starts | Grace window |
|--------------|-------------------|--------------------|------------------|--------------|
| `MX1`        | Meridian Express  | 24 h door-to-door  | at pickup scan   | 45 min       |
| `MX2`        | Meridian Priority | 48 h door-to-door  | at pickup scan   | 3 h          |
| `MSF`        | Meridian Standard | 5 business days    | at origin depot  | 12 h         |
| `MBK`        | Meridian Bulk     | 9 business days    | at vessel load   | 36 h         |

A shipment is **late** when it passes the transit commitment plus its grace window.
The grace window is never applied twice — an already-late shipment that is re-planned
keeps its original clock.

## 2. Escalation matrix

| Hours late | Tier | Who is notified                       | Response deadline |
|------------|------|---------------------------------------|-------------------|
| 0–4        | T1   | duty dispatcher                       | 30 min            |
| 4–12       | T2   | duty dispatcher + lane owner          | 20 min            |
| 12–24      | T3   | regional ops manager                  | 10 min            |
| over 24    | T4   | regional ops manager + VP Operations  | immediate         |

T3 and above require a written postmortem within **two business days**. T4 additionally
requires customer contact by phone, not email, within one hour of the tier change.

## 3. Incident codes

| Code    | Meaning                                    | Owner       | Auto-refund |
|---------|--------------------------------------------|-------------|-------------|
| `INC-11`| Customs hold, documentation incomplete     | brokerage   | no          |
| `INC-12`| Customs hold, inspection queue             | brokerage   | no          |
| `INC-21`| Linehaul mechanical failure                | fleet       | yes         |
| `INC-22`| Linehaul driver unavailable                | fleet       | yes         |
| `INC-31`| Weather closure at origin or destination   | none        | no          |
| `INC-32`| Port or airport congestion                 | lane owner  | no          |
| `INC-41`| Mis-sort at hub                            | hub manager | yes         |
| `INC-42`| Damage in transit                          | hub manager | yes         |
| `INC-51`| Consignee unreachable after three attempts | last mile   | no          |

`INC-31` is the only code that suspends the SLA clock, and only for the hours the
closure was officially in effect. Weather that merely slows a lane does not qualify —
use `INC-32`.

## 4. Refund policy

Auto-refund codes credit the freight charge (not duties or insurance) at 100% for `MX1`,
50% for `MX2`, and 0% for `MSF` and `MBK`. Refunds above 2,000 USD need dual approval
from the regional ops manager and finance. Never promise a refund on a `INC-11` — a
documentation hold is the shipper's responsibility under our standard terms.

## 5. Re-planning rules

1. An `MX1` shipment may be upgraded to air at dispatcher discretion below 500 USD of
   incremental cost. Above that, the lane owner approves.
2. Never split a `MBK` consignment across two vessels without written shipper consent.
3. A shipment that has already been re-planned twice must go to T3 regardless of hours
   late. Repeat re-planning is treated as a lane defect, not a shipment defect.

## 6. Regions and lane owners

| Region | Lane owner       | Working hours (local) | Escalation phone |
|--------|------------------|-----------------------|------------------|
| `emea` | Priya Raghunathan| 07:00–19:00           | +44 20 7000 1100 |
| `apac` | Chen Wei         | 08:00–20:00           | +65 6000 2200    |
| `amer` | Diego Salcedo    | 06:00–18:00           | +1 312 000 3300  |

Outside working hours, route T1 and T2 to the follow-the-sun desk; T3 and T4 always
page the named lane owner directly.
