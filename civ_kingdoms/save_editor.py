"""Edit Unciv save files to apply LLM decisions.

All functions take a save_data dict and return the modified dict.
Ported from CivAgent's civsim/utils.py with simplifications.
"""
from __future__ import annotations

import base64
import gzip
import json
from pathlib import Path
from typing import Any

from loguru import logger


# --- Helpers ---

def get_civ_index(save_data: dict, civ_name: str) -> int | None:
    """Find civilization index by name (case-insensitive)."""
    for i, civ in enumerate(save_data.get("civilizations", [])):
        if civ.get("civName", "").lower() == civ_name.lower():
            return i
    return None


def fix_civ_name(save_data: dict, civ_name: str) -> str:
    """Get the exact civ name as stored in the save (correct casing)."""
    for civ in save_data.get("civilizations", []):
        if civ.get("civName", "").lower() == civ_name.lower():
            return civ["civName"]
    return civ_name


def get_player_index(save_data: dict) -> int | None:
    """Get index of the human player."""
    for i, civ in enumerate(save_data.get("civilizations", [])):
        if civ.get("playerType") == "Human" and "playerId" in civ:
            return i
    return 0


# --- Save/Load ---

def save_game_file(save_data: dict, filepath: str):
    """Write save data back to file in Unciv's expected format."""
    json_str = json.dumps(save_data, separators=(",", ":"))
    compressed = gzip.compress(json_str.encode("utf-8"))
    # Unciv expects base64-encoded gzip
    encoded = base64.b64encode(compressed)
    Path(filepath).write_bytes(encoded)
    logger.info(f"Saved game file: {filepath} ({len(encoded)} bytes)")


# --- Tech ---

def set_tech_research(save_data: dict, civ_name: str, tech_name: str) -> dict:
    """Set what technology a civ is researching."""
    ind = get_civ_index(save_data, civ_name)
    if ind is None:
        return save_data

    tech = save_data["civilizations"][ind].setdefault("tech", {})
    tech["techsToResearch"] = [tech_name]
    logger.info(f"[{civ_name}] Now researching: {tech_name}")
    return save_data


# --- Production ---

def set_city_production(save_data: dict, civ_name: str, city_name: str, production: str) -> dict:
    """Set what a city is building."""
    ind = get_civ_index(save_data, civ_name)
    if ind is None:
        return save_data

    for city in save_data["civilizations"][ind].get("cities", []):
        if city.get("name", "").lower() == city_name.lower():
            constructions = city.setdefault("cityConstructions", {})
            constructions["constructionQueue"] = [production]
            constructions["currentConstructionFromQueue"] = production
            logger.info(f"[{civ_name}] {city['name']} now building: {production}")
            return save_data

    logger.warning(f"[{civ_name}] City not found: {city_name}")
    return save_data


# --- Diplomacy ---

def _add_notification(save_data: dict, text: str):
    """Add a notification visible to the human player."""
    player_ind = get_player_index(save_data)
    if player_ind is not None:
        notifs = save_data["civilizations"][player_ind].setdefault("notifications", [])
        notifs.insert(0, {
            "category": "Diplomacy",
            "text": text,
            "icons": ["OtherIcons/Diplomacy"],
        })


def declare_war(save_data: dict, civ1: str, civ2: str) -> dict:
    """civ1 declares war on civ2."""
    ind1 = get_civ_index(save_data, civ1)
    ind2 = get_civ_index(save_data, civ2)
    name1 = fix_civ_name(save_data, civ1)
    name2 = fix_civ_name(save_data, civ2)
    if ind1 is None or ind2 is None:
        return save_data

    diplo1 = save_data["civilizations"][ind1].get("diplomacy", {}).get(name2, {})
    if not diplo1 or diplo1.get("diplomaticStatus") != "Peace":
        return save_data

    # Set war status
    save_data["civilizations"][ind1]["diplomacy"][name2].pop("diplomaticStatus", None)
    save_data["civilizations"][ind2]["diplomacy"][name1].pop("diplomaticStatus", None)
    save_data["civilizations"][ind1]["diplomacy"][name2]["flagsCountdown"] = {
        "DeclinedPeace": 10, "DeclaredWar": 10,
    }
    save_data["civilizations"][ind2]["diplomacy"][name1]["flagsCountdown"] = {
        "DeclinedPeace": 10, "DeclaredWar": 10,
    }
    # Clear any trades
    save_data["civilizations"][ind1]["diplomacy"][name2]["trades"] = []
    save_data["civilizations"][ind2]["diplomacy"][name1]["trades"] = []

    _add_notification(save_data, f"[{name1}] has declared war on [{name2}]!")
    logger.info(f"WAR: {name1} declares war on {name2}")
    return save_data


def make_peace(save_data: dict, civ1: str, civ2: str) -> dict:
    """Restore peace between two civs."""
    ind1 = get_civ_index(save_data, civ1)
    ind2 = get_civ_index(save_data, civ2)
    name1 = fix_civ_name(save_data, civ1)
    name2 = fix_civ_name(save_data, civ2)
    if ind1 is None or ind2 is None:
        return save_data

    diplo1 = save_data["civilizations"][ind1].get("diplomacy", {}).get(name2, {})
    if not diplo1 or diplo1.get("diplomaticStatus") == "Peace":
        return save_data

    save_data["civilizations"][ind1]["diplomacy"][name2]["diplomaticStatus"] = "Peace"
    save_data["civilizations"][ind2]["diplomacy"][name1]["diplomaticStatus"] = "Peace"
    save_data["civilizations"][ind1]["diplomacy"][name2]["flagsCountdown"] = {}
    save_data["civilizations"][ind2]["diplomacy"][name1]["flagsCountdown"] = {}

    _add_notification(save_data, f"[{name1}] has restored peace with [{name2}]!")
    logger.info(f"PEACE: {name1} makes peace with {name2}")
    return save_data


def _add_trade(save_data: dict, ind1: int, ind2: int, name1: str, name2: str, offer: dict):
    """Add a bilateral trade offer to both civs' diplomacy."""
    for ind, other_name in [(ind1, name2), (ind2, name1)]:
        diplo = save_data["civilizations"][ind].get("diplomacy", {}).get(other_name, {})
        if not diplo:
            continue
        trades = diplo.setdefault("trades", [])
        trades.append(offer)


def open_borders(save_data: dict, civ1: str, civ2: str, duration: int = 30) -> dict:
    """Open borders between two civs."""
    ind1 = get_civ_index(save_data, civ1)
    ind2 = get_civ_index(save_data, civ2)
    name1 = fix_civ_name(save_data, civ1)
    name2 = fix_civ_name(save_data, civ2)
    if ind1 is None or ind2 is None:
        return save_data

    offer = {
        "theirOffers": [{"class": "com.unciv.logic.trade.TradeOffer", "name": "Open Borders", "type": "Agreement", "duration": duration}],
        "ourOffers": [{"class": "com.unciv.logic.trade.TradeOffer", "name": "Open Borders", "type": "Agreement", "duration": duration}],
    }
    _add_trade(save_data, ind1, ind2, name1, name2, offer)
    _add_notification(save_data, f"[{name1}] and [{name2}] have opened borders!")
    logger.info(f"BORDERS: {name1} <-> {name2} open borders")
    return save_data


def research_agreement(save_data: dict, civ1: str, civ2: str) -> dict:
    """Sign a research agreement between two civs."""
    ind1 = get_civ_index(save_data, civ1)
    ind2 = get_civ_index(save_data, civ2)
    name1 = fix_civ_name(save_data, civ1)
    name2 = fix_civ_name(save_data, civ2)
    if ind1 is None or ind2 is None:
        return save_data

    offer = {
        "theirOffers": [{"class": "com.unciv.logic.trade.TradeOffer", "name": "Research Agreement", "type": "Treaty", "amount": 201, "duration": 25}],
        "ourOffers": [{"class": "com.unciv.logic.trade.TradeOffer", "name": "Research Agreement", "type": "Treaty", "amount": 201, "duration": 25}],
    }
    _add_trade(save_data, ind1, ind2, name1, name2, offer)

    # Set flags
    for ind, other in [(ind1, name2), (ind2, name1)]:
        flags = save_data["civilizations"][ind].get("diplomacy", {}).get(other, {}).get("flagsCountdown")
        if flags is not None:
            flags["ResearchAgreement"] = 25

    _add_notification(save_data, f"[{name1}] and [{name2}] signed a Research Agreement!")
    logger.info(f"RESEARCH PACT: {name1} <-> {name2}")
    return save_data


def defensive_pact(save_data: dict, civ1: str, civ2: str, duration: int = 20) -> dict:
    """Form a defensive pact between two civs."""
    ind1 = get_civ_index(save_data, civ1)
    ind2 = get_civ_index(save_data, civ2)
    name1 = fix_civ_name(save_data, civ1)
    name2 = fix_civ_name(save_data, civ2)
    if ind1 is None or ind2 is None:
        return save_data

    offer = {
        "theirOffers": [{"class": "com.unciv.logic.trade.TradeOffer", "name": "Defensive Pact", "type": "Treaty", "duration": duration}],
        "ourOffers": [{"class": "com.unciv.logic.trade.TradeOffer", "name": "Defensive Pact", "type": "Treaty", "duration": duration}],
    }
    _add_trade(save_data, ind1, ind2, name1, name2, offer)

    # Set diplomatic status and flags
    for ind, other in [(ind1, name2), (ind2, name1)]:
        diplo = save_data["civilizations"][ind].get("diplomacy", {}).get(other, {})
        if diplo:
            diplo["diplomaticStatus"] = "DefensivePact"
            diplo.setdefault("flagsCountdown", {})["DefensivePact"] = duration

    _add_notification(save_data, f"[{name1}] and [{name2}] signed a Defensive Pact!")
    logger.info(f"DEFENSE PACT: {name1} <-> {name2}")
    return save_data


# --- Apply LLM decisions ---

SKILL_TO_ACTION = {
    "DECLARE_WAR": "declare_war",
    "SEEK_PEACE": "make_peace",
    "OPEN_BORDERS": "open_borders",
    "RESEARCH_AGREEMENT": "research_agreement",
    "MUTUAL_DEFENSE": "defensive_pact",
    "FORM_ALLY": "form_ally",
}


def apply_skill(save_data: dict, civ_name: str, skill: dict) -> dict:
    """Apply a single LLM skill decision to the save data."""
    skill_type = skill.get("type", "").upper()
    target = skill.get("target", "")

    if skill_type == "DECLARE_WAR" and target:
        return declare_war(save_data, civ_name, target)
    elif skill_type == "SEEK_PEACE" and target:
        return make_peace(save_data, civ_name, target)
    elif skill_type == "OPEN_BORDERS" and target:
        return open_borders(save_data, civ_name, target)
    elif skill_type == "RESEARCH_AGREEMENT" and target:
        return research_agreement(save_data, civ_name, target)
    elif skill_type == "MUTUAL_DEFENSE" and target:
        return defensive_pact(save_data, civ_name, target)
    elif skill_type == "FORM_ALLY" and target:
        save_data = open_borders(save_data, civ_name, target)
        save_data = research_agreement(save_data, civ_name, target)
        save_data = defensive_pact(save_data, civ_name, target)
        return save_data
    elif skill_type == "PRIORITIZE_UNIT" and target:
        # Move a unit type to the front of production queues
        # target = unit name, we find the best city to build it
        return prioritize_unit(save_data, civ_name, target)
    # CHAT, CHAT_TO_ALL, BUY_LUXURY — no save edit needed (logged only)
    return save_data


def set_tile_improvement(save_data: dict, civ_name: str, city_name: str, tile_pos: dict, improvement: str) -> dict:
    """Queue a tile improvement for a worker in a city's territory.

    tile_pos should be {"x": int, "y": int} or we pick the best unimproved tile.
    """
    ind = get_civ_index(save_data, civ_name)
    if ind is None:
        return save_data

    # Find the tile in the map and set its improvement
    tile_map = save_data.get("tileMap", {}).get("tileList", [])
    for tile in tile_map:
        pos = tile.get("position", {})
        if pos.get("x") == tile_pos.get("x") and pos.get("y") == tile_pos.get("y"):
            tile["improvement"] = improvement
            logger.info(f"[{civ_name}] Set tile improvement at ({pos['x']},{pos['y']}): {improvement}")
            return save_data

    logger.warning(f"[{civ_name}] Tile not found at position {tile_pos}")
    return save_data


def prioritize_unit(save_data: dict, civ_name: str, unit_name: str) -> dict:
    """Set the highest-production city to build a specific unit."""
    ind = get_civ_index(save_data, civ_name)
    if ind is None:
        return save_data

    cities = save_data["civilizations"][ind].get("cities", [])
    if not cities:
        return save_data

    # Pick city with highest production
    best_city = max(cities, key=lambda c: c.get("cityConstructions", {}).get("productionOverflow", 0))
    city_name = best_city.get("name", "")
    constructions = best_city.setdefault("cityConstructions", {})
    queue = constructions.get("constructionQueue", [])

    # Don't interrupt if already building this unit
    if queue and queue[0] == unit_name:
        return save_data

    # Insert at front of queue
    constructions["constructionQueue"] = [unit_name] + [q for q in queue if q != unit_name]
    constructions["currentConstructionFromQueue"] = unit_name
    logger.info(f"[{civ_name}] {city_name} now prioritizing: {unit_name}")
    return save_data


def apply_development(save_data: dict, civ_name: str, dev: dict) -> dict:
    """Apply tech and production choices to the save data."""
    tech = dev.get("technology_choose", "")
    if tech:
        save_data = set_tech_research(save_data, civ_name, tech)

    production = dev.get("production_choose", {})
    for city_name, item in production.items():
        save_data = set_city_production(save_data, civ_name, city_name, item)

    return save_data
