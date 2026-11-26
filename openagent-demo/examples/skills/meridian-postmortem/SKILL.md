---
name: meridian-postmortem
description: "Write a Meridian incident postmortem in the mandated house format. Use when: asked for a postmortem, incident report, or T3/T4 write-up for a late or held shipment. NOT for: routine status answers, refund quotes, or anything below escalation tier T3."
homepage: https://intranet.meridianfreight.example/ops/postmortem
metadata:
  {
    "emoji": "🚚",
    "audience": "duty managers, regional ops managers"
  }
---

# Meridian incident postmortem

The house format for T3 and T4 write-ups. Deviating from it gets the report bounced by
the regional ops manager, so follow the section order and headings exactly.

## Before writing

1. Get live shipment state from the Meridian MCP tools — never from memory.
2. Get the escalation tier, incident-code meaning and refund rule from the handbook in
   the knowledge base. Quote the handbook section number you used.
3. If the shipment has been re-planned twice, the tier is T3 at minimum regardless of
   hours late. State that explicitly when it applies.

## Required format

```
POSTMORTEM — <tracking id> (<service code>, <region>)

1. SUMMARY
   One sentence. What failed, how late, who is affected.

2. TIMELINE
   - <clock position>: <event>
   (Newest last. Include the SLA clock start and the moment the tier changed.)

3. CLASSIFICATION
   Incident code: <code> — <meaning from handbook §3>
   Escalation tier: <tier> per handbook §2 (<hours late> h late)
   SLA clock suspended: yes/no — <reason, citing §3 if INC-31>

4. CUSTOMER IMPACT
   Refund position per handbook §4, with the percentage and the reason.
   State plainly if no refund is due.

5. ROOT CAUSE
   Two sentences maximum. Name the owning function from handbook §3.

6. CORRECTIVE ACTIONS
   - <action> — owner: <function> — due: <n business days>
   (At least two. One must be preventive, not just recovery.)

7. NOTIFICATIONS SENT
   Who was contacted, by which channel, per handbook §2.
```

## Rules

- Never invent a refund. If the code is not an auto-refund code, say so and cite §4.
- Never soften the tier. If the numbers say T4, write T4.
- Keep the whole report under 350 words. Duty managers read these on a phone.
- If a required fact is missing, write `UNKNOWN — <what you need and who has it>`
  rather than guessing.
