"""Shared country codes for extraction, reconciliation and supplier declarations."""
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
    "canada": "CA", "cdn": "CA", "cana": "CA", "canadaca": "CA",
    "usa": "US", "us": "US", "unitedstates": "US", "etatsunis": "US", "uusa": "US",
    "mexico": "MX", "mexique": "MX", "china": "CN", "chine": "CN", "taiwan": "TW",
    "germany": "DE", "allemagne": "DE", "deutschland": "DE", "france": "FR",
}


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize_country(raw: str) -> str | None:
    value = (raw or "").strip()
    if value.upper() in COUNTRY_CODES:
        return value.upper()
    return ALIASES.get(re.sub(r"[^a-z]", "", strip_accents(value).lower()))


def country_from_location(raw: str) -> str | None:
    location = strip_accents(raw or "").lower()
    if re.search(r"\b(?:indiana|usa|united states|ohio|michigan)\b|\bu\.s\.", location):
        return "US"
    if re.search(r"\b(?:quebec|canada|ontario|shawinigan|hamilton)\b", location):
        return "CA"
    if re.search(r"\b(?:mexico|saltillo)\b", location):
        return "MX"
    return None
