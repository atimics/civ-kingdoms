"""Bridge to Unciv game logic via JPype (Java interop).

Uses CivAgent's modified Unciv.jar to:
- Get available technologies for research
- Get available production options per city
- Simulate game turns forward
- Apply diplomatic decisions
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from loguru import logger

# JPype for Java interop
_jvm_started = False
_GameInfoClass = None


def start_jvm(unciv_jar_path: str):
    """Initialize the JVM with the Unciv JAR loaded."""
    global _jvm_started, _GameInfoClass

    if _jvm_started:
        return

    try:
        import jpype
        import jpype.imports

        jar_path = str(Path(unciv_jar_path).absolute())
        if not os.path.exists(jar_path):
            logger.warning(f"Unciv JAR not found at {jar_path} — game engine features disabled")
            return

        jvm_path = jpype.getDefaultJVMPath()
        jpype.startJVM(jvm_path, f"-Djava.class.path={jar_path}", convertStrings=True)

        _jvm_started = True
        logger.info(f"JVM started with Unciv JAR: {jar_path}")

    except ImportError:
        logger.warning("JPype not installed — game engine features disabled. Install with: pip install jpype1")
    except Exception as e:
        logger.warning(f"Failed to start JVM: {e} — game engine features disabled")


def get_available_techs(save_data_json: str, civ_name: str) -> list[str]:
    """Get technologies available for research.

    Falls back to parsing save data directly if JVM is not available.
    """
    if _jvm_started:
        try:
            from com.unciv.logic.civilization import TechManager
            # Use the civsim bridge
            result = _call_java("getTechToResearchAvailable", save_data_json, civ_name)
            if result:
                return json.loads(result) if isinstance(result, str) else list(result)
        except Exception as e:
            logger.debug(f"Java tech lookup failed, using fallback: {e}")

    # Fallback: parse from save data
    return _fallback_get_techs(save_data_json, civ_name)


def get_available_productions(save_data_json: str, civ_name: str) -> dict[str, list[str]]:
    """Get available production options per city.

    Falls back to basic parsing if JVM is not available.
    """
    if _jvm_started:
        try:
            result = _call_java("getProductionToBuildAvailable", save_data_json, civ_name)
            if result:
                return json.loads(result) if isinstance(result, str) else dict(result)
        except Exception as e:
            logger.debug(f"Java production lookup failed, using fallback: {e}")

    return _fallback_get_productions(save_data_json, civ_name)


def _call_java(method_name: str, *args) -> Any:
    """Call a method on the Unciv game logic via JPype."""
    if not _jvm_started:
        return None
    try:
        import jpype
        # Import the simulator bridge class from CivAgent's modified JAR
        Simulator = jpype.JClass("com.unciv.logic.automation.NextTurnAutomation")
        method = getattr(Simulator, method_name, None)
        if method:
            return method(*args)
    except Exception as e:
        logger.debug(f"Java call {method_name} failed: {e}")
    return None


def _fallback_get_techs(save_data_json: str, civ_name: str) -> list[str]:
    """Extract available techs by parsing save data directly."""
    try:
        save_data = json.loads(save_data_json) if isinstance(save_data_json, str) else save_data_json
        for civ in save_data.get("civilizations", []):
            if civ.get("civName", "").lower() == civ_name.lower():
                tech_manager = civ.get("tech", {})
                researched = set(tech_manager.get("techsResearched", []))
                in_progress = tech_manager.get("currentTechnologyName", "")

                # Get all techs from the ruleset if available
                # Otherwise return what we can infer
                can_research = tech_manager.get("techsToResearch", [])
                if can_research:
                    return [t for t in can_research if t not in researched]

                # Return current research queue
                queue = tech_manager.get("techsInProgress", {})
                return list(queue.keys()) if isinstance(queue, dict) else []
    except Exception as e:
        logger.debug(f"Fallback tech parse failed: {e}")
    return []


def _fallback_get_productions(save_data_json: str, civ_name: str) -> dict[str, list[str]]:
    """Extract available productions by parsing save data directly."""
    try:
        save_data = json.loads(save_data_json) if isinstance(save_data_json, str) else save_data_json
        productions = {}
        for civ in save_data.get("civilizations", []):
            if civ.get("civName", "").lower() == civ_name.lower():
                for city in civ.get("cities", []):
                    city_name = city.get("name", "Unknown")
                    constructions = city.get("cityConstructions", {})
                    # Get the construction queue and what's buildable
                    queue = constructions.get("constructionQueue", [])
                    built = set(constructions.get("builtBuildings", []))
                    current = constructions.get("currentConstructionFromQueue", "")
                    productions[city_name] = [current] if current else queue[:5]
        return productions
    except Exception as e:
        logger.debug(f"Fallback production parse failed: {e}")
    return {}
