"""Parse Unciv save files and extract game state for LLM consumption."""
from __future__ import annotations

import base64
import gzip
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def load_save_file(filepath: str | Path) -> dict:
    """Load and decompress an Unciv save file (gzip + base64 encoded JSON)."""
    path = Path(filepath)
    raw = path.read_bytes()

    # Try raw gzip first
    try:
        decompressed = gzip.decompress(raw)
        return json.loads(decompressed)
    except Exception:
        pass

    # Try base64 + gzip
    try:
        decoded = base64.b64decode(raw)
        decompressed = gzip.decompress(decoded)
        return json.loads(decompressed)
    except Exception:
        pass

    # Try plain JSON
    try:
        return json.loads(raw)
    except Exception:
        pass

    # Try reading as text, then base64 decode
    try:
        text = raw.decode("utf-8").strip()
        decoded = base64.b64decode(text)
        decompressed = gzip.decompress(decoded)
        return json.loads(decompressed)
    except Exception as e:
        raise ValueError(f"Cannot parse save file {filepath}: {e}")


@dataclass
class CivStrength:
    """Strength metrics for a civilization."""
    culture: float = 0
    tech: float = 0
    army: float = 0
    navy: float = 0
    overall: float = 0
    territory: float = 0
    population: float = 0
    production: float = 0
    commerce: float = 0
    happiness: float = 0


@dataclass
class CivState:
    """Parsed state for a single civilization."""
    name: str
    is_player: bool = False
    is_alive: bool = True
    cities: list[dict] = field(default_factory=list)
    strength: CivStrength = field(default_factory=CivStrength)
    known_civs: list[str] = field(default_factory=list)
    war_civs: list[str] = field(default_factory=list)
    friend_civs: list[str] = field(default_factory=list)
    diplomacy: dict[str, Any] = field(default_factory=dict)
    resources: dict[str, int] = field(default_factory=dict)
    techs_researched: list[str] = field(default_factory=list)
    trade_requests: list[dict] = field(default_factory=list)


@dataclass
class GameState:
    """Full parsed game state."""
    game_id: str = ""
    turn: int = 0
    current_player: str = ""
    civilizations: dict[str, CivState] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)
    raw: dict = field(default_factory=dict)


# Stat key mapping from Unciv's internal format
STAT_KEYS = {
    "A": "culture",
    "W": "tech",
    "F": "army",  # also navy
    "S": "overall",
    "T": "territory",
    "N": "population",
    "P": "production",
    "G": "commerce",
    "H": "happiness",
}


def get_civ_strength(civ_data: dict, turn: int) -> CivStrength:
    """Extract strength metrics from a civilization's stats history."""
    stats_history = civ_data.get("statsHistory", {})
    strength = CivStrength()

    # Get the latest stats entry
    if not stats_history:
        return strength

    # statsHistory is keyed by turn number
    latest_key = str(turn) if str(turn) in stats_history else None
    if not latest_key:
        # Find the most recent turn
        try:
            keys = [int(k) for k in stats_history.keys()]
            if keys:
                latest_key = str(max(keys))
        except (ValueError, TypeError):
            return strength

    if not latest_key or latest_key not in stats_history:
        return strength

    stats = stats_history[latest_key]
    if isinstance(stats, dict):
        strength.culture = stats.get("A", stats.get("culture", 0))
        strength.tech = stats.get("W", stats.get("tech", 0))
        strength.army = stats.get("F", stats.get("army", 0))
        strength.overall = stats.get("S", stats.get("overall", 0))
        strength.territory = stats.get("T", stats.get("territory", 0))
        strength.population = stats.get("N", stats.get("population", 0))
        strength.production = stats.get("P", stats.get("production", 0))
        strength.commerce = stats.get("G", stats.get("commerce", 0))
        strength.happiness = stats.get("H", stats.get("happiness", 0))

    return strength


def parse_game_state(save_data: dict) -> GameState:
    """Parse a raw Unciv save file into a structured GameState."""
    state = GameState(
        game_id=save_data.get("gameId", ""),
        turn=save_data.get("turns", 0),
        current_player=save_data.get("currentPlayer", ""),
        raw=save_data,
    )

    civs_data = save_data.get("civilizations", [])

    for civ_data in civs_data:
        civ_name = civ_data.get("civName", "")
        if not civ_name or civ_name == "Barbarians":
            continue
        if "cityStatePersonality" in civ_data:
            continue  # Skip city-states

        civ = CivState(
            name=civ_name,
            is_player="playerId" in civ_data,
            is_alive=not civ_data.get("isDefeated", False),
        )

        # Cities
        for city_data in civ_data.get("cities", []):
            civ.cities.append({
                "name": city_data.get("name", ""),
                "population": city_data.get("population", {}).get("population", 0),
                "is_capital": city_data.get("isCapital", False),
                "current_construction": city_data.get("cityConstructions", {}).get("currentConstructionFromQueue", ""),
            })

        # Strength
        civ.strength = get_civ_strength(civ_data, state.turn)

        # Diplomacy
        diplomacy = civ_data.get("diplomacy", {})
        for other_civ, diplo_data in diplomacy.items():
            if other_civ == "Barbarians" or other_civ == civ_name:
                continue
            status = diplo_data.get("diplomaticStatus", "Peace")
            civ.diplomacy[other_civ] = {
                "status": status,
                "modifiers": diplo_data.get("diplomaticModifiers", {}),
                "influence": sum(diplo_data.get("diplomaticModifiers", {}).values()) if isinstance(diplo_data.get("diplomaticModifiers"), dict) else 0,
            }
            if status == "War":
                civ.war_civs.append(other_civ)
            # Rough friend detection: positive diplomatic modifiers
            elif isinstance(diplo_data.get("diplomaticModifiers"), dict):
                total = sum(diplo_data["diplomaticModifiers"].values())
                if total > 20:
                    civ.friend_civs.append(other_civ)

            civ.known_civs.append(other_civ)

        # Resources
        for resource_data in civ_data.get("detailedCivResources", []):
            name = resource_data.get("resource", resource_data.get("name", ""))
            amount = resource_data.get("amount", 0)
            if name and amount > 0:
                civ.resources[name] = civ.resources.get(name, 0) + amount

        # Techs
        tech_manager = civ_data.get("tech", {})
        civ.techs_researched = tech_manager.get("techsResearched", [])

        # Trade requests
        civ.trade_requests = civ_data.get("tradeRequests", [])

        state.civilizations[civ_name] = civ

    return state


def strength_comparison(a: float, b: float) -> str:
    """Compare two strength values and return a human-readable comparison."""
    if b == 0:
        return "much stronger" if a > 0 else "equal"
    ratio = a / b
    if ratio >= 2.0:
        return "much stronger"
    elif ratio >= 1.5:
        return "stronger"
    elif ratio >= 1.2:
        return "slightly stronger"
    elif ratio >= 0.85:
        return "roughly equal"
    elif ratio >= 0.75:
        return "slightly weaker"
    elif ratio >= 0.5:
        return "weaker"
    else:
        return "much weaker"


def format_game_state_for_llm(state: GameState, civ_name: str) -> dict:
    """Format game state as context for LLM decision-making."""
    civ = state.civilizations.get(civ_name)
    if not civ:
        return {}

    # Strength comparison with all known civs
    strength_info = []
    for other_name, other_civ in state.civilizations.items():
        if other_name == civ_name or not other_civ.is_alive:
            continue
        strength_info.append({
            "civ_name": other_name,
            "tech": other_civ.strength.tech,
            "culture": other_civ.strength.culture,
            "army": other_civ.strength.army,
            "overall": other_civ.strength.overall,
            "vs_you_military": strength_comparison(civ.strength.army, other_civ.strength.army),
            "vs_you_tech": strength_comparison(civ.strength.tech, other_civ.strength.tech),
            "vs_you_overall": strength_comparison(civ.strength.overall, other_civ.strength.overall),
        })

    # Sort by overall strength
    strongest = sorted(strength_info, key=lambda x: x["overall"], reverse=True)

    return {
        "turn": state.turn,
        "civ_name": civ_name,
        "cities": civ.cities,
        "strength": {
            "culture": civ.strength.culture,
            "tech": civ.strength.tech,
            "army": civ.strength.army,
            "overall": civ.strength.overall,
            "happiness": civ.strength.happiness,
            "production": civ.strength.production,
            "commerce": civ.strength.commerce,
        },
        "known_civs": civ.known_civs,
        "war_civs": civ.war_civs,
        "friend_civs": civ.friend_civs,
        "resources": civ.resources,
        "techs_count": len(civ.techs_researched),
        "other_civs": strongest,
        "diplomacy": {
            name: {"status": d["status"], "influence": d["influence"]}
            for name, d in civ.diplomacy.items()
        },
    }
