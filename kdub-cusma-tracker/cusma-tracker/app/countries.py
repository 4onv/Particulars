"""Shared country codes for extraction, reconciliation and supplier declarations."""
import json
from pathlib import Path
import re
import unicodedata


# ISO 3166-1 alpha-2. Regional and nonregional origins are both valid responses.
COUNTRY_CODES = frozenset("""
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR
GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP
KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS
MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU
RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ
UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW
""".split())

ALIASES = {
    "canada": "CA", "can": "CA", "cdn": "CA", "cana": "CA", "canadaca": "CA",
    "usa": "US", "us": "US", "unitedstates": "US", "etatsunis": "US", "uusa": "US",
    "united states of america": "US", "ee uu": "US", "eeuu": "US", "eua": "US", "etats-unis d'amerique": "US",
    "mex": "MX", "mexico": "MX", "mexique": "MX", "china": "CN", "chine": "CN", "taiwan": "TW",
    "germany": "DE", "allemagne": "DE", "deutschland": "DE", "france": "FR",
}


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _country_key(text):
    return " ".join(strip_accents(text).casefold().replace("’", "'").split())


COUNTRY_NAMES = {
    _country_key(name): code
    for code, names in json.loads(Path(__file__).with_name("country_names.json").read_text(encoding="utf-8")).items()
    for name in names
}


def normalize_country(raw: str) -> str | None:
    value = (raw or "").strip()
    # In free-text declarations "No" or "si" can answer a question. Uppercase
    # NO and SI remain valid ISO codes for Norway and Slovenia.
    if value.lower() in {"no", "si"} and not value.isupper():
        return None
    if value.upper() in COUNTRY_CODES:
        return value.upper()
    key = _country_key(value).removesuffix(".")
    # Only normalize known names and country abbreviations. Removing every
    # non-letter would turn "Canada?", "Canada 60%" and "US/?" into evidence.
    labeled = re.fullmatch(r"(.+)\s+\(([a-z]{2})\)", key)
    if labeled:
        name, code = labeled.groups()
        return code.upper() if COUNTRY_NAMES.get(name) == code.upper() else None
    return COUNTRY_NAMES.get(key) or ALIASES.get(key.replace(".", ""))


def country_from_location(raw: str) -> str | None:
    # This helper receives the value of an explicit melt-and-pour statement.
    # Require a single country across the locality components; never infer
    # from an alternative country, a bare city, or prose about a shipment.
    subdivisions = {"quebec": "CA", "ontario": "CA", "indiana": "US", "ohio": "US", "michigan": "US"}
    if re.search(r"[?/%]|\b(?:not|unknown|unconfirmed|unverified|possibly|pending|inconnu\w*|incertain\w*|non|ou|or)\b",
                 strip_accents(raw), re.I):
        return None
    chunks = [p.strip() for p in re.split(r"[,()]", raw.strip()) if p.strip()]
    if not chunks:
        return None
    # Allow an initial city followed by a recognized subdivision or country.
    codes = [normalize_country(p) or subdivisions.get(_country_key(p)) for p in chunks]
    if codes[0] is None and len(codes) > 1 and re.fullmatch(r"[^\W\d_]+(?:[- ][^\W\d_]+){0,2}", chunks[0]):
        codes = codes[1:]
    return codes[0] if codes[0] and len(set(codes)) == 1 else None
