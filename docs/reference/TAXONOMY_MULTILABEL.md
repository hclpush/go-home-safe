# Crime taxonomy — multi-label (Phase 0 spec)

Source of truth for the multi-label redesign. The classifier emits
`crime_types: list[str]` — **all** applicable labels, no "primary". A rape-homicide
is `["homicide","sexual_assault"]`; an armed robbery is `["robbery","weapon_offense"]`.

## Labels

| label | meaning | notes |
|---|---|---|
| `homicide` | killing or attempted killing (Mord/Totschlag/Tötungsdelikt, incl. *versuchtes*) | excludes police-shooting boilerplate → `police_procedural` |
| `sexual_assault` | rape / sexual coercion / sexual assault / Sexualdelikt | contact/coercion |
| `sexual_harassment` | non-contact sexual offense (exhibitionism, groping-only, sexuelle Belästigung) | |
| `robbery` | theft by force or threat (Raub, räuberische Erpressung, Überfall + Beute) | co-occurs with weapon/assault |
| `weapon_offense` | firearm/knife use central: shots fired, seizures, armed threat | co-occurs with robbery/assault |
| `arson_explosive` | deliberate fire / explosive / Brandstiftung / Sprengung | car fires included |
| `general_assault` | bodily harm / Körperverletzung / tätlicher Angriff not driven by theft | |
| `burglary` | breaking into a building (Wohnungs-/Geschäftseinbruch) | vehicle break-in → `property_crime` |
| `drug_offenses` | possession / dealing (Handel, Verkaufseinheiten, Beschlagnahme) | NOT mere *unter Einfluss* on a traffic case |
| `hate_crime` | bias-motivated (racist/antisemitic/homophobic/queerphobic/right-extremist), Staatsschutz | additive on the underlying act |
| `property_crime` | theft without force or break-in (Diebstahl, Taschendiebstahl, Trickdiebstahl, fraud) | |
| `property_damage` | Sachbeschädigung / graffiti / vandalism | NOT crash damage → `traffic_incident` |
| `traffic_incident` | Verkehrsunfall / illegal race / control-evasion flights | wins over crash "beschädigt" |
| `verbal_assault` | threat/insult **only**, no physical or theft element (Bedrohung/Beleidigung) | tightly scoped; see below |
| `police_procedural` | investigative/administrative acts w/o a classifiable underlying crime (Zeugenaufruf, Haftbefehl, Durchsuchung) | |
| `other` | **non-crime, missing persons, and uncategorized/administrative** content | exclusive — never co-occurs with a real crime label |

### `other` (was `excluded`)
Per the 2026-07-04 decision, there is **no separate `excluded` label**. `other` is the
single catch-all and explicitly means:
- non-crime (kein Fremdverschulden, accident with no foul play, Todesermittlung with no suspicion),
- **missing persons** (Vermisstenfahndung),
- prevention campaigns / press bilanz / event-policing summaries,
- genuine-but-uncategorized crime.

`other` is **exclusive**: if any real crime label fires, drop `other`.

## Co-occurrence (which labels genuinely stack)
Additive guards make these common pairs both-true:
- `robbery` + `weapon_offense` (armed robbery)
- `robbery` + `general_assault` (beaten and robbed)
- `hate_crime` + underlying act (`general_assault` / `verbal_assault` / `property_damage` / `property_crime`)
- `sexual_assault` + (`general_assault` / `robbery` / `property_crime`)
- `arson_explosive` + `property_damage` (burned car)
- `weapon_offense` + `property_damage` (shots into a building)
- `homicide` + mechanism (`weapon_offense` / `sexual_assault`)

Exclusive (never stack with a real crime): `other`, `police_procedural`.

## Severity weights (for the max-severity SCORE only — NOT a label selector)
High → low. Used for the per-incident risk score and an optional single-color map pin;
never to collapse `crime_types`.

```
homicide         100
sexual_assault    92
robbery           80
weapon_offense    78
arson_explosive   72
general_assault   60
burglary          50
drug_offenses     42
hate_crime        40   # modifier-like; scored low so it doesn't mask the base act
property_crime    30
property_damage   22
traffic_incident  20
verbal_assault    12
police_procedural  6
other              2
```
Per-incident severity = `max(weight of its labels)`. Hate_crime is intentionally low so
a hate-motivated assault scores as an assault, not below it.

## Counting conventions
- **Per-label breakdown** ("how many robberies"): count each label independently; totals
  overlap and do NOT sum to the incident count.
- **Incident rate** (risk model): count each incident **once**, label-agnostic.
- **Per-incident severity**: `max` of its label weights.
