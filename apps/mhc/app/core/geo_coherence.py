"""Contrôle de cohérence géographique — alerte SOS vs destination déclarée.

Le SOS embarque la position GPS du déclenchement ; le voyage déclare un pays
de destination (``destination_countries.code`` ISO alpha-2, ou texte libre via
``ProjetVoyage.destination``). Une position incompatible avec la destination
déclarée (autre continent, autre pays) est un signal de suspicion remonté aux
opérateurs sur l'écran de traitement de l'alerte.

Pas de géocodage externe : la table ci-dessous embarque le centroïde et un
rayon de tolérance par pays (demi-étendue + marge, en km). Les pays absents de
la table donnent une cohérence « non_verifiable » — jamais un faux positif.
"""
import math
import unicodedata
from typing import Dict, Optional, Tuple

# code ISO alpha-2 → (latitude centroïde, longitude centroïde, rayon tolérance km)
COUNTRY_GEO: Dict[str, Tuple[float, float, int]] = {
    # Afrique de l'Ouest / Centre
    "BJ": (9.3, 2.3, 400), "BF": (12.2, -1.6, 450), "CI": (7.5, -5.5, 450),
    "GW": (12.0, -15.0, 250), "GN": (10.0, -10.9, 500), "LR": (6.4, -9.4, 350),
    "ML": (17.6, -4.0, 800), "MR": (20.3, -10.3, 700), "NE": (17.6, 8.1, 800),
    "NG": (9.1, 8.7, 700), "SN": (14.5, -14.5, 350), "SL": (8.5, -11.8, 300),
    "TG": (8.6, 1.0, 300), "GH": (7.9, -1.0, 400), "GM": (13.4, -15.4, 250),
    "CV": (16.0, -24.0, 300),
    # Afrique centrale
    "CM": (5.7, 12.7, 600), "CF": (6.6, 20.9, 600), "TD": (15.5, 18.7, 900),
    "CG": (-0.7, 15.8, 600), "CD": (-2.9, 23.6, 1100), "GA": (-0.8, 11.6, 400),
    "GQ": (1.6, 10.5, 300), "ST": (0.3, 6.6, 200), "AO": (-12.3, 17.5, 800),
    # Afrique du Nord / Est / Australe
    "MA": (31.8, -6.0, 700), "DZ": (28.0, 2.6, 1100), "TN": (34.0, 9.5, 400),
    "LY": (27.0, 17.0, 900), "EG": (26.8, 30.8, 800), "SD": (15.8, 30.2, 900),
    "ET": (9.1, 40.5, 800), "ER": (15.2, 39.8, 400), "DJ": (11.8, 42.6, 200),
    "SO": (5.2, 46.2, 900), "KE": (0.2, 37.9, 550), "UG": (1.4, 32.4, 400),
    "TZ": (-6.4, 34.9, 650), "RW": (-2.0, 29.9, 200), "BI": (-3.4, 29.9, 200),
    "MZ": (-18.7, 35.5, 900), "ZW": (-19.0, 29.9, 500), "ZM": (-13.5, 27.8, 650),
    "MW": (-13.3, 34.3, 500), "NA": (-22.9, 18.5, 800), "BW": (-22.3, 24.7, 600),
    "ZA": (-29.0, 25.0, 900), "LS": (-29.6, 28.2, 200), "SZ": (-26.5, 31.5, 200),
    "MG": (-19.4, 46.7, 900), "MU": (-20.3, 57.5, 200), "SC": (-4.7, 55.5, 300),
    "KM": (-11.9, 43.9, 250), "SS": (7.9, 29.7, 700),
    # Europe
    "FR": (46.6, 2.4, 650), "BE": (50.6, 4.7, 250), "NL": (52.2, 5.3, 250),
    "LU": (49.8, 6.1, 100), "DE": (51.1, 10.4, 550), "CH": (46.8, 8.2, 250),
    "AT": (47.6, 14.1, 400), "IT": (42.8, 12.8, 650), "ES": (40.2, -3.6, 700),
    "PT": (39.6, -8.0, 400), "GB": (54.0, -2.5, 600), "IE": (53.2, -8.2, 300),
    "DK": (56.0, 10.0, 300), "SE": (62.0, 15.0, 800), "NO": (64.5, 12.5, 1000),
    "FI": (64.0, 26.0, 700), "PL": (52.0, 19.4, 500), "CZ": (49.8, 15.5, 350),
    "SK": (48.7, 19.5, 300), "HU": (47.2, 19.5, 350), "RO": (45.9, 25.0, 450),
    "BG": (42.8, 25.5, 350), "GR": (39.0, 22.0, 500), "HR": (45.1, 15.2, 350),
    "SI": (46.1, 14.8, 200), "RS": (44.0, 20.7, 350), "BA": (44.2, 17.7, 250),
    "ME": (42.8, 19.3, 150), "AL": (41.2, 20.0, 200), "MK": (41.6, 21.7, 200),
    "UA": (49.0, 31.0, 800), "BY": (53.5, 28.0, 400), "MD": (47.2, 28.5, 200),
    "LT": (55.3, 23.9, 300), "LV": (56.9, 24.9, 300), "EE": (58.7, 25.0, 250),
    "RU": (60.0, 90.0, 2500), "TR": (39.0, 35.2, 900), "CY": (35.0, 33.0, 150),
    "MT": (35.9, 14.4, 100), "IS": (64.9, -19.0, 300), "MC": (43.7, 7.4, 50),
    # Moyen-Orient
    "SA": (24.0, 45.0, 900), "AE": (24.3, 54.4, 450), "QA": (25.3, 51.2, 150),
    "KW": (29.3, 47.5, 200), "BH": (26.0, 50.6, 100), "OM": (21.5, 56.0, 600),
    "YE": (15.6, 47.9, 600), "IQ": (33.0, 44.0, 600), "IR": (32.5, 54.0, 1000),
    "JO": (31.2, 36.6, 350), "LB": (33.9, 35.9, 150), "IL": (31.0, 34.9, 300),
    "SY": (35.0, 38.5, 450), "PS": (31.9, 35.2, 150),
    # Asie
    "IN": (21.0, 78.0, 1400), "PK": (30.0, 69.0, 900), "BD": (23.7, 90.4, 400),
    "LK": (7.9, 80.8, 300), "NP": (28.3, 84.0, 500), "CN": (35.0, 104.0, 2000),
    "JP": (36.2, 138.3, 1000), "KR": (36.4, 127.9, 400), "TH": (15.5, 101.0, 700),
    "VN": (14.1, 108.3, 900), "KH": (12.6, 105.0, 400), "LA": (18.2, 103.8, 450),
    "MM": (21.9, 96.0, 800), "MY": (4.2, 102.0, 700), "SG": (1.35, 103.8, 100),
    "ID": (-2.5, 118.0, 1800), "PH": (12.9, 121.8, 900), "MN": (46.8, 103.8, 1000),
    "KZ": (48.0, 68.0, 1400), "UZ": (41.4, 64.6, 700), "AF": (34.5, 66.0, 700),
    # Amériques
    "US": (39.8, -98.6, 2200), "CA": (56.0, -106.0, 2200), "MX": (23.6, -102.6, 1100),
    "BR": (-10.8, -52.9, 1900), "AR": (-34.0, -64.0, 1400), "CL": (-30.0, -71.0, 1400),
    "CO": (4.0, -72.0, 900), "PE": (-9.2, -75.0, 1000), "VE": (7.0, -66.0, 900),
    "EC": (-1.8, -78.2, 600), "BO": (-17.0, -64.0, 800), "PY": (-23.4, -58.4, 550),
    "UY": (-32.5, -55.8, 350), "CU": (21.5, -79.5, 700), "DO": (19.0, -70.7, 300),
    "HT": (19.0, -72.3, 250), "PA": (8.5, -80.8, 350), "CR": (9.9, -84.0, 250),
    "GT": (15.8, -90.2, 300), "JM": (18.1, -77.3, 200), "TT": (10.5, -61.3, 150),
    # Océanie
    "AU": (-25.0, 134.0, 2000), "NZ": (-41.8, 172.8, 900), "FJ": (-17.7, 178.0, 400),
    "PG": (-6.3, 147.0, 800), "NC": (-21.3, 165.5, 300), "PF": (-17.7, -149.4, 500),
    # Territoires FR courants
    "GP": (16.2, -61.6, 150), "MQ": (14.6, -61.0, 150), "GF": (4.0, -53.0, 350),
    "RE": (-21.1, 55.5, 150), "YT": (-12.8, 45.2, 100),
}

# Noms français courants → ISO alpha-2 (secours quand le code n'est pas ISO).
COUNTRY_NAME_ALIASES: Dict[str, str] = {
    "france": "FR", "belgique": "BE", "suisse": "CH", "luxembourg": "LU",
    "allemagne": "DE", "espagne": "ES", "portugal": "PT", "italie": "IT",
    "royaume uni": "GB", "royaume-uni": "GB", "angleterre": "GB",
    "pays bas": "NL", "pays-bas": "NL", "irlande": "IE", "grece": "GR",
    "turquie": "TR", "maroc": "MA", "algerie": "DZ", "tunisie": "TN",
    "egypte": "EG", "senegal": "SN", "cote d ivoire": "CI", "cote d'ivoire": "CI",
    "côte d'ivoire": "CI", "mali": "ML", "burkina faso": "BF", "niger": "NE",
    "nigeria": "NG", "benin": "BJ", "togo": "TG", "ghana": "GH", "guinee": "GN",
    "cameroun": "CM", "gabon": "GA", "congo": "CG", "congo brazzaville": "CG",
    "rd congo": "CD", "rdc": "CD", "republique democratique du congo": "CD",
    "tchad": "TD", "centrafrique": "CF", "angola": "AO", "kenya": "KE",
    "tanzanie": "TZ", "ethiopie": "ET", "afrique du sud": "ZA",
    "madagascar": "MG", "mauritanie": "MR", "rwanda": "RW", "burundi": "BI",
    "mozambique": "MZ", "zimbabwe": "ZW", "zambie": "ZM", "namibie": "NA",
    "botswana": "BW", "ouganda": "UG", "djibouti": "DJ", "somalie": "SO",
    "soudan": "SD", "libye": "LY", "iles maurice": "MU", "maurice": "MU",
    "seychelles": "SC", "comores": "KM", "cap vert": "CV", "cap-vert": "CV",
    "etats unis": "US", "etats-unis": "US", "usa": "US", "canada": "CA",
    "mexique": "MX", "bresil": "BR", "argentine": "AR", "chili": "CL",
    "colombie": "CO", "perou": "PE", "venezuela": "VE", "equateur": "EC",
    "bolivie": "BO", "paraguay": "PY", "uruguay": "UY", "cuba": "CU",
    "republique dominicaine": "DO", "haiti": "HT", "panama": "PA",
    "costa rica": "CR", "guatemala": "GT", "jamaique": "JM",
    "chine": "CN", "japon": "JP", "coree du sud": "KR", "inde": "IN",
    "pakistan": "PK", "thailande": "TH", "vietnam": "VN", "viet nam": "VN",
    "cambodge": "KH", "laos": "LA", "birmanie": "MM", "myanmar": "MM",
    "malaisie": "MY", "singapour": "SG", "indonesie": "ID",
    "philippines": "PH", "mongolie": "MN", "kazakhstan": "KZ",
    "afghanistan": "AF", "bangladesh": "BD", "sri lanka": "LK", "nepal": "NP",
    "arabie saoudite": "SA", "emirats arabes unis": "AE", "emirats": "AE",
    "qatar": "QA", "koweit": "KW", "bahrein": "BH", "oman": "OM",
    "yemen": "YE", "irak": "IQ", "iran": "IR", "jordanie": "JO",
    "liban": "LB", "israel": "IL", "syrie": "SY", "australie": "AU",
    "nouvelle zelande": "NZ", "nouvelle-zelande": "NZ", "fidji": "FJ",
    "pologne": "PL", "ukraine": "UA", "russie": "RU", "roumanie": "RO",
    "hongrie": "HU", "republique tcheque": "CZ", "suede": "SE",
    "norvege": "NO", "finlande": "FI", "danemark": "DK", "autriche": "AT",
    "bulgarie": "BG", "croatie": "HR", "serbie": "RS", "albanie": "AL",
    "moldavie": "MD", "bielorussie": "BY", "lituanie": "LT", "lettonie": "LV",
    "estonie": "EE", "islande": "IS", "malte": "MT", "chypre": "CY",
    "monaco": "MC", "guadeloupe": "GP", "martinique": "MQ", "guyane": "GF",
    "la reunion": "RE", "reunion": "RE", "mayotte": "YT",
    "nouvelle caledonie": "NC", "polynesie francaise": "PF",
    "sao tome et principe": "ST", "guinee equatoriale": "GQ",
    "sierra leone": "SL", "liberia": "LR", "gambie": "GM", "lesotho": "LS",
    "eswatini": "SZ", "swaziland": "SZ", "soudan du sud": "SS",
    "papouasie nouvelle guinee": "PG",
}


def _norm(text: Optional[str]) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    return " ".join(s.lower().replace("-", " ").replace("_", " ").split())


def resolve_country_code(code: Optional[str], nom: Optional[str]) -> Optional[str]:
    """Code ISO alpha-2 du pays de destination (None si indéterminé)."""
    if code:
        c = str(code).strip().upper()
        if c in COUNTRY_GEO:
            return c
        # Certains codes sont stockés en alpha-3 ou en toutes lettres.
        alias = COUNTRY_NAME_ALIASES.get(_norm(c))
        if alias:
            return alias
    if nom:
        alias = COUNTRY_NAME_ALIASES.get(_norm(nom))
        if alias:
            return alias
        # Correspondance souple : nom contenu dans un alias (« Côte d'Ivoire »).
        n = _norm(nom)
        for key, iso in COUNTRY_NAME_ALIASES.items():
            if n and (n in key or key in n):
                return iso
    return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance orthodromique en km."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def check_geo_coherence(
    alerte_lat,
    alerte_lng,
    country_code: Optional[str],
    country_nom: Optional[str] = None,
) -> Dict:
    """Compare la position de l'alerte à la destination déclarée.

    Retourne ``{coherence, distance_km, destination}`` avec coherence ∈
    ``coherente`` | ``incoherente`` | ``non_verifiable``.
    """
    result = {"coherence": "non_verifiable", "distance_km": None, "destination": country_nom or country_code}
    if alerte_lat is None or alerte_lng is None:
        return result
    iso = resolve_country_code(country_code, country_nom)
    if not iso:
        return result
    lat, lng, rayon = COUNTRY_GEO[iso]
    dist = haversine_km(float(alerte_lat), float(alerte_lng), lat, lng)
    result["distance_km"] = round(dist)
    result["destination"] = country_nom or iso
    result["coherence"] = "coherente" if dist <= rayon else "incoherente"
    return result


def alerte_geo_flags(alerte, souscription) -> Dict:
    """Flags géo pour une alerte donnée (remonte à la destination du voyage)."""
    country = None
    destination_text = None
    projet = getattr(souscription, "projet_voyage", None) if souscription else None
    if projet is not None:
        country = getattr(projet, "destination_country", None)
        destination_text = getattr(projet, "destination", None)
    flags = check_geo_coherence(
        alerte.latitude,
        alerte.longitude,
        getattr(country, "code", None),
        getattr(country, "nom", None) or destination_text,
    )
    flags["destination"] = (
        getattr(country, "nom", None) or destination_text or flags["destination"]
    )
    return flags
