# app/utils/team_mapping.py
"""
Canonical team name normalization and alias mapping used across ingestion scripts.
Includes explicit TEAM_NAME_MAPPING for promoted teams and reverse lookups.
Keep this file focused and deterministic: string transforms, alias lookup,
and a single exported normalizer for general use.
"""

from typing import Optional
import re
import unicodedata

# --- Explicit DB mappings (mainly for Bundesliga / EPL / LaLiga / Serie A / Ligue 1) ---
TEAM_NAME_MAPPING = {
    # Bundesliga
    'Borussia Dortmund': 'Dortmund',
    'FC Bayern München': 'Bayern Munich',
    'RB Leipzig': 'RB Leipzig',
    '1. FC Heidenheim 1846': 'Heidenheim',
    'VfL Wolfsburg': 'Wolfsburg',
    '1. FC Union Berlin': 'Union Berlin',
    'VfB Stuttgart': 'Stuttgart',
    'Sport-Club Freiburg': 'Freiburg',
    'FC Augsburg': 'Augsburg',
    'Eintracht Frankfurt': 'Ein Frankfurt',
    'SV Werder Bremen': 'Werder Bremen',
    'Bayer 04 Leverkusen': 'Leverkusen',
    'TSG Hoffenheim': 'Hoffenheim',
    'FC St. Pauli': 'St Pauli',
    '1. FSV Mainz 05': 'Mainz',
    '1. FC Köln': 'FC Koln',
    'Borussia Mönchengladbach': "M'gladbach",
    'Hamburger SV': 'Hamburg',

    # Premier League
    'Liverpool': 'Liverpool',
    'Bournemouth': 'Bournemouth',
    'Aston Villa': 'Aston Villa',
    'Newcastle': 'Newcastle',
    'Brighton': 'Brighton',
    'Fulham': 'Fulham',
    'Sunderland': 'Sunderland',
    'West Ham': 'West Ham',
    'Spurs': 'Tottenham',
    'Burnley': 'Burnley',
    'Wolves': 'Wolves',
    'Man City': 'Man City',
    "Nott'm Forest": "Nott'm Forest",
    'Brentford': 'Brentford',
    'Chelsea': 'Chelsea',
    'Crystal Palace': 'Crystal Palace',
    'Man Utd': 'Man United',
    'Arsenal': 'Arsenal',
    'Leeds United': 'Leeds',

    # La Liga
    'Girona FC': 'Girona',
    'Rayo Vallecano': 'Vallecano',
    'Villarreal CF': 'Villarreal',
    'Real Oviedo': 'Oviedo',
    'RCD Mallorca': 'Mallorca',
    'FC Barcelona': 'Barcelona',
    'Deportivo Alavés': 'Alaves',
    'Levante UD': 'Levante',
    'Valencia CF': 'Valencia',
    'Real Sociedad': 'Sociedad',
    'Celta': 'Celta',
    'Getafe CF': 'Getafe',
    'Athletic Club': 'Ath Bilbao',
    'Sevilla FC': 'Sevilla',
    'RCD Espanyol de Barcelona': 'Espanol',
    'Atlético de Madrid': 'Ath Madrid',
    'Elche CF': 'Elche',
    'Real Betis': 'Betis',
    'Real Madrid': 'Real Madrid',
    'CA Osasuna': 'Osasuna',

    # Ligue 1
    'Stade Rennais FC': 'Rennes',
    'Olympique de Marseille': 'Marseille',
    'RC Lens': 'Lens',
    'Olympique Lyonnais': 'Lyon',
    'AS Monaco': 'Monaco',
    'Havre Athletic Club': 'Le Havre',
    'OGC Nice': 'Nice',
    'Toulouse FC': 'Toulouse',
    'Stade Brestois 29': 'Brest',
    'LOSC Lille': 'Lille',
    'Angers SCO': 'Angers',
    'Paris FC': 'Paris FC',
    'AJ Auxerre': 'Auxerre',
    'FC Lorient': 'Lorient',
    'FC Metz': 'Metz',
    'RC Strasbourg Alsace': 'Strasbourg',
    'FC Nantes': 'Nantes',
    'Paris Saint-Germain': 'Paris SG',
    'Paris SG': 'Paris SG',

    # Serie A
    'Genoa': 'Genoa',
    'Lecce': 'Lecce',
    'Sassuolo': 'Sassuolo',
    'Napoli': 'Napoli',
    'Milan': 'Milan',
    'Cremonese': 'Cremonese',
    'Roma': 'Roma',
    'Bologna': 'Bologna',
    'Cagliari': 'Cagliari',
    'Fiorentina': 'Fiorentina',
    'Como': 'Como',
    'Lazio': 'Lazio',
    'Atalanta': 'Atalanta',
    'Pisa': 'Pisa',
    'Juventus': 'Juventus',
    'Parma': 'Parma',
    'Udinese': 'Udinese',
    'Hellas Verona': 'Verona',
    'Inter': 'Inter',
    'Torino': 'Torino',
}

NEWLY_PROMOTED_TEAMS = {
    'Hamburger SV',
    'Leeds United',
    'Pisa'
}

REVERSE_TEAM_MAPPING = {v: k for k, v in TEAM_NAME_MAPPING.items()}

# --- Alias map: common variants from feeds -> canonical DB names ---
ALIASES = {
    "manchester united": "Man United",
    "man united": "Man United",
    "man utd": "Man United",
    "manchester city": "Man City",
    "man city": "Man City",
    "nottingham forest": "Nott'm Forest",
    "brighton and hove albion": "Brighton",
    "athletic bilbao": "Ath Bilbao",
    "atletico madrid": "Ath Madrid",
    "espanyol": "Espanol",
    "leeds": "Leeds",
    "tottenham hotspur": "Tottenham",
    "wolverhampton wanderers": "Wolves",
    "newcastle united": "Newcastle",
    "inter milan": "Inter",
    "internazionale": "Inter",
    "psg": "Paris SG",
    "paris saint germain": "Paris SG",
    "bayern munich": "Bayern Munich",
    "bayern": "Bayern Munich",
    "porto": "Porto",
    "benfica": "Benfica",
    "crystal palace": "Crystal Palace",
    "liverpool": "Liverpool",
    "nottingham forest": "Nott'm Forest",
    "sunderland": "Sunderland",
    "tottenham hotspur": "Tottenham",
    "wolves": "Wolves",
    "wolverhampton wanderers": "Wolves",
    "arsenal": "Arsenal",
    "newcastle united": "Newcastle",
    "newcastle": "Newcastle",
    "aston villa": "Aston Villa",
    "fulham": "Fulham",
    "bournemouth": "Bournemouth",
    "man united": "Man United",
    "manchester united": "Man United",
    "man city": "Man City",
    "manchester city": "Man City",
    "brighton and hove albion": "Brighton",
    "brighton": "Brighton",
    "leeds united": "Leeds",
    "leeds": "Leeds",
    "brentford": "Brentford",
    "burnley": "Burnley",
    "vallecano": "Vallecano",
    "athletic bilbao": "Ath Bilbao",
    "eibar": "Eibar",
    "espanyol": "Espanol"
}

# --- Helpers ---
def _strip_accents(s: str) -> str:
    if not isinstance(s, str):
        return s
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join([c for c in nfkd if not unicodedata.combining(c)])

def _compact_whitespace(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()

def _normalize_base(name: str) -> str:
    if name is None:
        return ""
    n = _strip_accents(str(name).strip())
    n = re.sub(r"[^\w\s&-']", " ", n).replace("-", " ").replace("_", " ")
    return _compact_whitespace(n).lower()

# --- Public API ---
def normalize_team_name(name: Optional[str]) -> str:
    if not name:
        return ""
    # First try explicit TEAM_NAME_MAPPING
    if name in TEAM_NAME_MAPPING:
        return TEAM_NAME_MAPPING[name]
    base = _normalize_base(name)
    if base in ALIASES:
        return ALIASES[base]
    # strip FC/CF suffixes
    base = re.sub(r"^(fc|cf|club)\s+", "", base)
    base = re.sub(r"\s+(fc|cf|club)$", "", base).strip()
    if base in ALIASES:
        return ALIASES[base]
    # fallback: title-case
    return " ".join([p.capitalize() if len(p) > 1 else p.upper() for p in base.split()])

def normalize_team_name_alias(name: Optional[str]) -> str:
    if not name:
        return ""
    base = _normalize_base(name)
    if base in ALIASES:
        return ALIASES[base]
    return normalize_team_name(name)

def get_database_name(common_name): return normalize_team_name(common_name)
def get_common_name(database_name): return REVERSE_TEAM_MAPPING.get(database_name, database_name)
def is_newly_promoted(team_name): return normalize_team_name(team_name) in [normalize_team_name(t) for t in NEWLY_PROMOTED_TEAMS]

def map_fixture_teams(fixture_data):
    fixture_data['home_team'] = normalize_team_name(fixture_data.get('home_team'))
    fixture_data['away_team'] = normalize_team_name(fixture_data.get('away_team'))
    return fixture_data

def get_league_from_team(team_name):
    normalized_name = normalize_team_name(team_name)
    bundesliga = ['Dortmund','Bayern Munich','RB Leipzig','Heidenheim','Wolfsburg',
                  'Union Berlin','Stuttgart','Freiburg','Augsburg','Ein Frankfurt',
                  'Werder Bremen','Leverkusen','Hoffenheim','St Pauli','Mainz',
                  'FC Koln',"M'gladbach",'Hamburg']
    premier = ['Liverpool','Bournemouth','Aston Villa','Newcastle','Brighton','Fulham',
               'Sunderland','West Ham','Tottenham','Burnley','Wolves','Man City',
               "Nott'm Forest",'Brentford','Chelsea','Crystal Palace','Man United','Arsenal','Leeds']
    if normalized_name in bundesliga: return 'Bundesliga'
    if normalized_name in premier: return 'EPL'
    return 'Unknown'

def list_aliases() -> dict: return dict(ALIASES)
