#!/usr/bin/env python3
"""
Rule-based extraction: German keyword classification + regex date/location parsing.
No API calls needed - runs entirely locally and free.
"""
import json
import re
from pathlib import Path
from datetime import datetime, timedelta

ROOT = Path(__file__).resolve().parents[1]
RAW_DATA_DIR = ROOT / "data" / "raw"
EXTRACTED_DIR = ROOT / "data" / "extracted"
EXTRACTED_DIR.mkdir(parents=True, exist_ok=True)

# Crime type keyword mapping (German -> our taxonomy).
# MULTI-LABEL: every pattern that matches contributes its label. There is no
# first-match-wins precedence any more — an armed robbery legitimately produces
# both `robbery` and `weapon_offense`. Precision is then tightened by the guards
# in classify_crime_types() below. See docs/TAXONOMY_MULTILABEL.md.
CRIME_KEYWORDS = [
    # Compounds matched directly (Tötungsdelikt/Mordkommission) — \b fails before
    # the German suffix. "leiche" kept but homicide is pruned by the police-shooting
    # / no-victim guard so found-body-without-foul-play doesn't count.
    (r"mordkommission|tötungsdelikt|totschlag|\bmord\b|getötet|\bleiche\b", "homicide"),
    (r"vergewaltigung|sexuelle nötigung|sexuellen? übergriff|sexualdelikt|sexualstraftat", "sexual_assault"),
    (r"sexuelle belästigung|grapschen|anzügliche|exhibitionist|onaniert|entblößte sich", "sexual_harassment"),
    (r"hasskriminalität|fremdenfeindlich|rassistisch|antisemitisch|homophob|queerfeindlich|transphob|volksverhetzung|hitlergruß|hakenkreuz", "hate_crime"),
    (r"schuss(verletzung|waffe)|erschossen|angeschossen|schreckschusswaffe|faustfeuerwaffe|\bschoss\b|schussabgabe|\bmunition\b|messerstich", "weapon_offense"),
    (r"brandstiftung|brandkommissariat|explosion|gesprengt|sprengstoff|in brand", "arson_explosive"),
    (r"raubüberfall|\braub\b|räuberisch|raubkommissariat|raubdelikte|beraubt|ausgeraubt|überfiel", "robbery"),
    (r"einbruch|wohnungseinbruch|eingebrochen", "burglary"),
    (r"körperverletzung|schlugen|geschlagen|angegriffen und verletzt|attackiert|\bstach\b|tätliche[rns]? angriff|niedergestochen|eingestochen|stichverletzung", "general_assault"),
    (r"beleidigung|bedroht|beschimpft|\bbedrohung\b", "verbal_assault"),
    (r"drogen|rauschgift|betäubungsmittel|kokain|cannabis|marihuana", "drug_offenses"),
    (r"sachbeschädigung|beschädigt|graffiti|zerstört|beschmiert|zerkratzt", "property_damage"),
    (r"diebstahl|gestohlen|entwendet|taschendieb", "property_crime"),
    (r"verkehrsunfall|\bunfall\b|kollidierte|zusammenstoß|angefahren|aufgefahren|überschlug|prallte|erfasst.*fahrzeug|fußgänger(in)?.*verletzt|motorrad.*erfasst|verkehrsdelikte", "traffic_incident"),
    (r"haftbefehl|durchsuchung|zeugenaufruf|ermittlungsverfahren|strafvereitelung", "police_procedural"),
]

# Severity weights — used ONLY to pick the legacy scalar `crime_type` (max-severity)
# and, later, the risk score. NEVER to collapse the multi-label set.
# See docs/TAXONOMY_MULTILABEL.md.
SEVERITY = {
    "homicide": 100, "sexual_assault": 92, "robbery": 80, "weapon_offense": 78,
    "arson_explosive": 72, "general_assault": 60, "burglary": 50, "drug_offenses": 42,
    "hate_crime": 40, "property_crime": 30, "property_damage": 22, "traffic_incident": 20,
    "verbal_assault": 12, "sexual_harassment": 15, "police_procedural": 6, "other": 2,
}

# --- Guard pattern fragments (compiled lazily via re.search on lowercased text) ---
_TRAFFIC_STRONG = r"verkehrsunfall|fachkommissariat für verkehrsdelikte|verkehrsermittlungsdienst|verkehrsunfallkommando|verbotene[sn]? (kraftfahrzeug)?rennen|illegale[sn]? (autorennen|rennen)"
_ROBBERY_STRONG = r"raubkommissariat|raubdelikte|räuberische erpressung|schwerer raub|\büberfall|überfallen"
_FORCE_VERB = r"geschlagen|getreten|bedroht|gewürgt|entrissen|niedergeschlagen|festgehalten"
_TAKING = r"geraubt|\bbeute\b|erbeutet|entwendet.*(flücht|entkam)|raubgut|nahmen? .*(bargeld|geld|handy|portemonnaie|geldbörse|tasche) an sich|zu boden.*(handy|portemonnaie|geldbörse|tasche)"
_BIAS = r"fremdenfeindlich|rassistisch|antisemitisch|homophob|queerfeindlich|transphob|volksverhetzung|hitlergruß|hakenkreuz|verfassungsfeindlich|politisch motiviert"
_WEAPON_STRONG = r"schusswaffe|schreckschusswaffe|faustfeuerwaffe|\bschoss\b|schussabgabe|\bmunition\b|messerstich|schussverletzung"
_ARSON_STRONG = r"brandstiftung|brandkommissariat|in brand ge|gesprengt|sprengstoff|explosion|abgebrannt|fackelte"
_HOMICIDE_STRONG = r"mordkommission|tötungsdelikt|versuchte[sn]? mord|versuchtes tötungsdelikt|totschlag"
_POLICE_SHOOTING = r"schusswaffengebrauch (von|durch) polizei|dienstwaffe"
_DEATH = r"getötet|verstarb|tödlich|\bleiche\b|leblos|verstorben"
_DRUG_DEALING = r"betäubungsmittelhandel|drogenhandel|rauschgifthandel|verkaufseinheiten|konsumeinheiten|handel mit|dealer|plantage|drogen.*(beschlagnahmt|sichergestellt)|beschlagnahmt.*(drogen|kokain|cannabis|marihuana)"
_DRUG_INCIDENTAL = r"unter.*(drogen|betäubungsmittel|einfluss)|drogeneinfluss|berauscht|drogentest|drogenschnelltest"
_NONCRIME = r"kein fremdverschulden|keine hinweise auf (ein )?fremdverschulden|todesermittlungsverfahren.*keine hinweise|\bvermisst\b|vermisste[nr]?|vermisstenfahndung|präventionswoche|präventionskampagne|zieht (eine )?bilanz|jahresbilanz|bilanz der|keine vorsatztat"
_DELIBERATE_DAMAGE = r"sachbeschädigung|graffiti|beschmiert|zerkratzt|eingeschlagen|zerstört"
_CRASH = r"verkehrsunfall|\bunfall\b|kollidierte|zusammenstoß|angefahren|aufgefahren|überschlug|prallte|auffuhr|verunglückt|frontal"

_REAL_CRIME = {
    "homicide", "sexual_assault", "sexual_harassment", "robbery", "weapon_offense",
    "arson_explosive", "general_assault", "burglary", "drug_offenses", "hate_crime",
    "property_crime", "property_damage", "traffic_incident", "verbal_assault",
}


def classify_crime_types(text):
    """Return (crime_types: list[str], scalar_crime_type: str, confidence: float).

    Multi-label: all matching base keywords contribute, then deterministic guards
    add/prune labels for precision. `scalar_crime_type` is the max-severity label,
    kept only for legacy single-label consumers until the pipeline is migrated.
    """
    t = text.lower()
    labels = set()
    for pattern, label in CRIME_KEYWORDS:
        if re.search(pattern, t):
            labels.add(label)

    strong = False  # any high-precision guard fired -> confidence 0.9

    # G1 traffic: strong triggers add traffic; crash "beschädigt" that is NOT
    # deliberate vandalism must not count as property_damage.
    if re.search(_TRAFFIC_STRONG, t):
        labels.add("traffic_incident"); strong = True
    if "property_damage" in labels and re.search(r"verkehrsunfall|kollidierte|zusammenstoß", t) \
            and not re.search(_DELIBERATE_DAMAGE, t):
        labels.discard("property_damage")

    # G2 robbery: dedicated commissariat / force-plus-taking heuristic.
    if re.search(_ROBBERY_STRONG, t):
        labels.add("robbery"); strong = True
    if re.search(_FORCE_VERB, t) and re.search(_TAKING, t):
        labels.add("robbery")

    # G3 hate_crime: Staatsschutz co-occurring with a bias token.
    if "staatsschutz" in t and re.search(_BIAS, t):
        labels.add("hate_crime"); strong = True

    # G4 weapon: strong weapon terms — but not when it is only the officer's weapon.
    if re.search(_WEAPON_STRONG, t) and not (
        re.search(_POLICE_SHOOTING, t) and not re.search(r"schoss auf|\bbeute\b|raub|überfall", t)
    ):
        labels.add("weapon_offense")

    # G5 arson: recover deliberate fires (incl. car fires filed as property_damage).
    if re.search(_ARSON_STRONG, t):
        labels.add("arson_explosive"); strong = True

    # G6 homicide: add attempted/Mordkommission; drop the police-shooting boilerplate
    # (Mordkommission takes over after police use their weapon, no victim killed).
    if re.search(_HOMICIDE_STRONG, t):
        labels.add("homicide"); strong = True
    if "homicide" in labels and re.search(_POLICE_SHOOTING, t) and not re.search(_DEATH, t):
        labels.discard("homicide"); labels.add("police_procedural")

    # G7 drug precision: keep only for possession/dealing. Drop a non-dealing drug
    # mention when it is merely "unter Einfluss" OR incidental to another crime
    # (a small find during a robbery/traffic/assault is not a drug offense).
    if re.search(_DRUG_DEALING, t):
        labels.add("drug_offenses"); strong = True
    elif "drug_offenses" in labels and (
            re.search(_DRUG_INCIDENTAL, t) or ((labels & _REAL_CRIME) - {"drug_offenses"})):
        labels.discard("drug_offenses")

    # --- Precision scoping: prune labels that are only incidental to a stronger act ---
    # The taking is part of a robbery/burglary, not a separate property_crime.
    if labels & {"robbery", "burglary"}:
        labels.discard("property_crime")
    # Force in a robbery is the robbery; don't also emit assault/threat (gold treats
    # assault-plus-theft as robbery).
    if "robbery" in labels:
        labels.discard("general_assault")
        labels.discard("verbal_assault")
    # Crash/collateral damage is not Sachbeschädigung. If the report is crash-like
    # (or any traffic label fired) and no deliberate-vandalism term is present, the
    # bare "beschädigt" that triggered property_damage is incidental — drop it.
    if "property_damage" in labels and not re.search(_DELIBERATE_DAMAGE, t) \
            and ("traffic_incident" in labels or re.search(_CRASH, t)):
        labels.discard("property_damage")
    # Collateral damage during a violent/serious act (forced doors, a smashed phone)
    # is incidental, not standalone Sachbeschädigung.
    if "property_damage" in labels and not re.search(_DELIBERATE_DAMAGE, t) and (labels & {
            "homicide", "robbery", "general_assault", "weapon_offense", "sexual_assault"}):
        labels.discard("property_damage")
    # A stolen vehicle that is really a race/flight is a traffic incident, not theft.
    if "property_crime" in labels and re.search(_TRAFFIC_STRONG, t):
        labels.discard("property_crime")
    # verbal_assault is threat/insult ONLY — never alongside a physical/serious act.
    if "verbal_assault" in labels and (labels & {
            "homicide", "sexual_assault", "robbery", "weapon_offense",
            "general_assault", "arson_explosive", "hate_crime"}):
        labels.discard("verbal_assault")
    # Körperverletzung appearing only in a traffic-flight charge list is not an assault.
    if "general_assault" in labels and re.search(_TRAFFIC_STRONG, t) \
            and not re.search(r"schlugen|geschlagen|attackiert|\bstach\b|tätlicher angriff|niedergeschlagen|getreten|gewürgt", t):
        labels.discard("general_assault")

    # G8 other/non-crime exclusivity.
    real = labels & _REAL_CRIME
    if re.search(_NONCRIME, t) and not real:
        labels = {"other"}
    else:
        labels.discard("other")
        if real:
            labels.discard("police_procedural")  # modifier, not a standalone label here

    if not labels:
        return ["other"], "other", 0.3

    ordered = sorted(labels, key=lambda l: -SEVERITY.get(l, 0))
    scalar = ordered[0]
    confidence = 0.9 if strong else (0.3 if labels == {"other"} else 0.7)
    return ordered, scalar, confidence


def classify_crime_type(text):
    """Legacy shim: single (crime_type, confidence). Prefer classify_crime_types()."""
    _, scalar, confidence = classify_crime_types(text)
    return scalar, confidence

# Berlin districts for location matching
BERLIN_DISTRICTS = [
    "Mitte", "Friedrichshain-Kreuzberg", "Friedrichshain", "Kreuzberg",
    "Pankow", "Prenzlauer Berg", "Weißensee", "Charlottenburg-Wilmersdorf",
    "Charlottenburg", "Wilmersdorf", "Spandau", "Steglitz-Zehlendorf",
    "Steglitz", "Zehlendorf", "Tempelhof-Schöneberg", "Tempelhof", "Schöneberg",
    "Neukölln", "Treptow-Köpenick", "Treptow", "Köpenick", "Marzahn-Hellersdorf",
    "Marzahn", "Hellersdorf", "Lichtenberg", "Reinickendorf", "Tegel",
    "Wedding", "Moabit", "Lichtenrade",
]

GENDER_MALE = r"\bmann\b|\bmänner\b|männlich|\d+-jähriger\b|er\b.*tatverdächtig"
GENDER_FEMALE = r"\bfrau\b|\bfrauen\b|weiblich|\d+-jährige\b|fußgängerin"

WEEKDAYS_DE = {
    "montag": 0, "dienstag": 1, "mittwoch": 2, "donnerstag": 3,
    "freitag": 4, "samstag": 5, "sonntag": 6
}


def classify_crime_type(text):
    """Return (crime_type, confidence) based on keyword matching."""
    text_lower = text.lower()
    for pattern, crime_type in CRIME_KEYWORDS:
        if re.search(pattern, text_lower):
            return crime_type, 0.7
    return "other", 0.3


def extract_location(text, place_fallback):
    """Find Berlin district mentioned in text, fallback to report's place field."""
    for district in BERLIN_DISTRICTS:
        if district in text:
            return district
    return place_fallback


def extract_age_and_gender(text):
    """Extract approximate ages and genders for victim/offender."""
    ages = [int(a) for a in re.findall(r"(\d{1,2})-jährig", text)]

    offender_gender = None
    victim_gender = None

    if re.search(GENDER_MALE, text, re.IGNORECASE):
        offender_gender = "male"
    if re.search(GENDER_FEMALE, text, re.IGNORECASE):
        victim_gender = "female"

    offender_age = ages[0] if len(ages) >= 1 else None
    victim_age = ages[1] if len(ages) >= 2 else None

    return offender_age, victim_age, offender_gender, victim_gender


def extract_datetime(text, published_date):
    """
    Try to extract incident datetime from text.
    Published date format: 'Polizeimeldung vom DD.MM.YYYY'
    """
    # Parse published date
    pub_match = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", published_date)
    if not pub_match:
        return None

    pub_day, pub_month, pub_year = map(int, pub_match.groups())
    try:
        pub_dt = datetime(pub_year, pub_month, pub_day)
    except ValueError:
        return None

    # Look for explicit date in text: "DD. Month YYYY" or "DD.MM.YYYY"
    months_de = {
        "januar": 1, "februar": 2, "märz": 3, "april": 4, "mai": 5, "juni": 6,
        "juli": 7, "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12
    }

    explicit_match = re.search(
        r"(\d{1,2})\.\s*(" + "|".join(months_de.keys()) + r")\s*(\d{4})?",
        text, re.IGNORECASE
    )

    incident_date = None
    if explicit_match:
        day = int(explicit_match.group(1))
        month = months_de[explicit_match.group(2).lower()]
        year = int(explicit_match.group(3)) if explicit_match.group(3) else pub_year
        try:
            incident_date = datetime(year, month, day)
        except ValueError:
            incident_date = None

    # Relative date references
    if incident_date is None:
        text_lower = text.lower()
        if "gestern" in text_lower:
            incident_date = pub_dt - timedelta(days=1)
        elif "heute" in text_lower:
            incident_date = pub_dt
        elif "vergangene nacht" in text_lower or "letzte nacht" in text_lower:
            incident_date = pub_dt - timedelta(days=1)
        else:
            # Check for weekday names ("am Dienstag")
            for day_name, day_num in WEEKDAYS_DE.items():
                if day_name in text_lower:
                    # Find most recent occurrence of that weekday before pub_dt
                    delta = (pub_dt.weekday() - day_num) % 7
                    delta = delta if delta > 0 else 7
                    incident_date = pub_dt - timedelta(days=delta)
                    break

    if incident_date is None:
        incident_date = pub_dt  # fallback to publication date

    # Try to extract time of day
    time_match = re.search(r"gegen\s+(\d{1,2})[:.](\d{2})\s*Uhr", text)
    if not time_match:
        time_match = re.search(r"gegen\s+(\d{1,2})\s*Uhr", text)

    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2)) if len(time_match.groups()) > 1 and time_match.group(2) else 0
        incident_date = incident_date.replace(hour=hour, minute=minute)

    return incident_date.isoformat()


def extract_report(report_path):
    """Extract all incidents from a single raw report."""
    with open(report_path, encoding="utf-8") as f:
        report = json.load(f)

    place = report.get("place", "").strip()
    date_published = report.get("date_published", "")

    extracted = []
    for inc in report.get("incidents", []):
        text = inc.get("description", "")
        if not text or len(text) < 20:
            continue

        crime_types, crime_type, confidence = classify_crime_types(text)
        location = extract_location(text, place)
        datetime_str = extract_datetime(text, date_published)
        offender_age, victim_age, offender_gender, victim_gender = extract_age_and_gender(text)

        # Count mentions
        victims_count = 1 if re.search(r"verletzt|opfer|geschädigt", text, re.IGNORECASE) else None
        offenders_count = len(re.findall(r"tatverdächtig", text, re.IGNORECASE)) or None

        extracted.append({
            "incident_number": inc.get("number", ""),
            "crime_type": crime_type,
            "crime_types": crime_types,
            "location": location,
            "datetime_str": datetime_str,
            "victims_count": victims_count,
            "offenders_count": offenders_count,
            "victim_gender": victim_gender,
            "offender_gender": offender_gender,
            "victim_age_approx": victim_age,
            "offender_age_approx": offender_age,
            "confidence": confidence,
            "notes": ""
        })

    return {
        "source_id": report.get("incident_id"),
        "source_url": report.get("url"),
        "extracted_incidents": extracted,
        "extracted_at": datetime.utcnow().isoformat()
    }


def main():
    raw_files = sorted(RAW_DATA_DIR.glob("pressemitteilung.*.json"))

    if not raw_files:
        print("No raw files found.")
        return

    print(f"Processing {len(raw_files)} reports (rule-based, no API)...")

    total_incidents = 0
    crime_type_counts = {}

    for i, report_path in enumerate(raw_files, 1):
        try:
            result = extract_report(report_path)
            out_path = EXTRACTED_DIR / report_path.name
            with open(out_path, "w") as f:
                json.dump(result, f, indent=2)

            for inc in result["extracted_incidents"]:
                total_incidents += 1
                ct = inc["crime_type"]
                crime_type_counts[ct] = crime_type_counts.get(ct, 0) + 1

            if i % 200 == 0:
                print(f"  [{i}/{len(raw_files)}] processed...")
        except Exception as e:
            print(f"  ✗ {report_path.name}: {e}")

    print(f"\n✓ Done. {total_incidents} incidents extracted from {len(raw_files)} reports.")
    print("\nCrime type distribution:")
    for ct, count in sorted(crime_type_counts.items(), key=lambda x: -x[1]):
        print(f"  {ct}: {count}")


if __name__ == "__main__":
    main()
