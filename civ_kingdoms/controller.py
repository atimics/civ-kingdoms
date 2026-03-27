"""AI Controller — event-driven AI civilizations.

Instead of round-robin, AI civs only think when something meaningful happens:
war, peace, new cities, power shifts, or periodic reviews.
"""
from __future__ import annotations

import asyncio
import json
import random
import threading
import time
from typing import Any

from loguru import logger

from .ai_brain import AIBrain
from .config import Config, CivConfig, PERSONALITIES
from .events import GameDiffer, GameEvent
from .game_state import GameState, load_save_file, parse_game_state
from .game_engine import get_available_techs, get_available_productions
from .save_editor import apply_skill, apply_development, save_game_file
from .server import get_chat_manager


class KingdomController:
    """Event-driven AI civilization controller."""

    def __init__(self, config: Config):
        self.config = config
        self.brains: dict[str, AIBrain] = {}
        self.last_turn: dict[str, int] = {}
        self.game_states: dict[str, GameState] = {}
        self.decision_log: list[dict] = []
        self.event_log: list[dict] = []  # Track events for the dashboard
        self._lock = threading.Lock()
        self.differ = GameDiffer()
        self.memory_dir = config.memory_dir

        for civ_config in config.ai_civs:
            self.brains[civ_config.name.lower()] = AIBrain(
                config, civ_config, persist_dir=self.memory_dir)
            logger.info(f"Initialized AI brain for {civ_config.name} ({civ_config.personality})")

    def _auto_assign_brains(self, state: GameState):
        personality_keys = list(PERSONALITIES.keys())
        existing = {name.lower() for name in self.brains}
        for civ_name, civ_state in state.civilizations.items():
            if civ_name.lower() in existing or civ_state.is_player:
                continue
            pkey = random.choice(personality_keys)
            preset = PERSONALITIES[pkey]
            self.brains[civ_name.lower()] = AIBrain(
                self.config,
                CivConfig(name=civ_name, personality=preset.personality,
                          trait_type=preset.trait_type, trait_description=preset.trait_description,
                          trait_tone=preset.trait_tone),
                persist_dir=self.memory_dir,
            )
            logger.info(f"Auto-assigned: {civ_name} -> {pkey}")

    def on_game_upload(self, game_id: str, filepath: str):
        logger.info(f"Game update: {game_id}")
        try:
            save_data = load_save_file(filepath)
            state = parse_game_state(save_data)
        except Exception as e:
            logger.error(f"Failed to parse save: {e}")
            return

        self._auto_assign_brains(state)

        prev_turn = self.last_turn.get(game_id, -1)
        if state.turn <= prev_turn:
            return

        self.last_turn[game_id] = state.turn
        self.game_states[game_id] = state

        # Detect events
        events = self.differ.diff(state)

        if events:
            for e in events:
                logger.info(f"EVENT [{e.type}] {e.description} -> triggers: {e.triggered_civs}")
                self.event_log.append({
                    "turn": e.turn, "type": e.type,
                    "description": e.description,
                    "triggered": e.triggered_civs,
                })
            if len(self.event_log) > 200:
                self.event_log = self.event_log[-200:]
        else:
            logger.info(f"Turn {state.turn} — no significant events (quiet turn)")

        # Only process if there are civs to trigger
        triggered_civs = set()
        for e in events:
            triggered_civs.update(e.triggered_civs)

        if triggered_civs:
            thread = threading.Thread(
                target=self._process_events,
                args=(game_id, state, save_data, filepath, events, triggered_civs),
                daemon=True,
            )
            thread.start()

    def _send_chat(self, game_id: str, civ_name: str, message: str):
        chat = get_chat_manager()
        try:
            loop = asyncio.new_event_loop()
            loop.run_until_complete(chat.broadcast(game_id, civ_name, message))
            loop.close()
        except Exception as e:
            logger.debug(f"Chat send failed: {e}")

    def _process_events(self, game_id: str, state: GameState, save_data: dict,
                        filepath: str, events: list[GameEvent], triggered_civs: set[str]):
        """Process AI policy sessions for civs triggered by events."""
        modified = False

        # Build event context string for the LLM
        event_context = "\n".join(f"- [{e.type}] {e.description}" for e in events)

        with self._lock:
            for civ_name in triggered_civs:
                brain = self.brains.get(civ_name.lower())
                if not brain:
                    continue
                civ_state = state.civilizations.get(civ_name)
                if not civ_state or not civ_state.is_alive:
                    continue

                # What events triggered this civ?
                my_events = [e for e in events if civ_name in e.triggered_civs]
                trigger_desc = "; ".join(e.description for e in my_events)
                trigger_types = [e.type for e in my_events]

                logger.info(f"\n{'='*50}")
                logger.info(f"[{civ_name}] TRIGGERED by: {trigger_desc}")
                logger.info(f"{'='*50}")

                # Add trigger events to inbox and record in persistent memory
                for e in my_events:
                    brain.add_to_inbox(f"[{e.type.upper()}] {e.description}")
                    # Record key events in persistent memory
                    if e.type == "city_lost" and e.data.get("civ") == civ_name:
                        for city in e.data.get("cities", []):
                            brain.memory.record_city_lost(state.turn, city)
                    elif e.type == "city_founded" and e.data.get("civ") == civ_name:
                        for city in e.data.get("cities", []):
                            brain.memory.record_city_gained(state.turn, city)
                    elif e.type == "war_declared":
                        # Detect betrayal: war declared while we had a treaty
                        aggressor = e.data.get("aggressor", "")
                        if aggressor != civ_name:
                            rel = brain.memory._get_rel(aggressor)
                            if rel.treaties_signed > 0 and rel.trust > 0:
                                brain.memory.record_betrayal(
                                    state.turn, aggressor,
                                    "declared war while we had positive relations"
                                )

                try:
                    save_json = json.dumps(save_data)
                    available_techs = get_available_techs(save_json, civ_name)
                    city_productions = get_available_productions(save_json, civ_name)

                    result = brain.make_policy(
                        game_state=state,
                        available_techs=available_techs,
                        city_productions=city_productions,
                        recent_decisions=self.decision_log,
                        event_types=trigger_types,
                    )

                    if not result:
                        logger.warning(f"[{civ_name}] Empty policy result")
                        continue

                    # Process actions
                    for action in result.get("actions", []):
                        action_type = (action.get("type") or "").upper()
                        target = action.get("target", "")
                        dialogue = action.get("dialogue", "")

                        self._log_decision(game_id, state.turn, civ_name, action)
                        logger.info(f"[{civ_name}] {action_type} -> {target}: {dialogue[:100]}")

                        save_data = apply_skill(save_data, civ_name, action)
                        modified = True

                        # Record to persistent memory
                        if action_type == "DECLARE_WAR" and target:
                            brain.memory.record_war_declared(state.turn, target, we_started=True)
                            target_brain = self.brains.get(target.lower())
                            if target_brain:
                                target_brain.memory.record_war_declared(state.turn, civ_name, we_started=False)
                        elif action_type == "SEEK_PEACE" and target:
                            brain.memory.record_peace(state.turn, target)
                            target_brain = self.brains.get(target.lower())
                            if target_brain:
                                target_brain.memory.record_peace(state.turn, civ_name)
                        elif action_type in ("RESEARCH_AGREEMENT", "MUTUAL_DEFENSE", "FORM_ALLY") and target:
                            brain.memory.record_treaty(state.turn, target, action_type)
                            target_brain = self.brains.get(target.lower())
                            if target_brain:
                                target_brain.memory.record_treaty(state.turn, civ_name, action_type)
                        if dialogue and target and target.lower() != "all":
                            brain.memory.record_chat(state.turn, target, dialogue, from_us=True)
                            target_brain = self.brains.get(target.lower())
                            if target_brain:
                                target_brain.memory.record_chat(state.turn, civ_name, dialogue, from_us=False)

                        if dialogue:
                            self._send_chat(game_id, civ_name, dialogue)

                        # In human mode, add in-game notifications for AI actions
                        if self.config.human_mode and action_type not in ("CHAT", "CHAT_TO_ALL"):
                            from .save_editor import _add_notification
                            personality = brain.civ_config.trait_type
                            _add_notification(
                                save_data,
                                f"[AI {personality}] {civ_name}: {action_type} → {target}"
                            )

                        # Feed into other brains' inboxes
                        for other_name, other_brain in self.brains.items():
                            if other_name == civ_name.lower():
                                continue
                            if action_type == "CHAT_TO_ALL" and dialogue:
                                other_brain.add_to_inbox(f"Turn {state.turn}: {civ_name} announced: \"{dialogue[:80]}\"")
                            elif target and target.lower() == other_name and dialogue:
                                other_brain.add_to_inbox(f"Turn {state.turn}: {civ_name} told you: \"{dialogue[:80]}\"")
                            elif action_type == "DECLARE_WAR":
                                other_brain.add_to_inbox(f"Turn {state.turn}: {civ_name} declared war on {target}!")

                    # Process development
                    tech = result.get("research", "")
                    production = result.get("production", {})
                    strategy = result.get("strategy_note", "")

                    if tech or production:
                        save_data = apply_development(save_data, civ_name, {
                            "technology_choose": tech,
                            "production_choose": production,
                        })
                        modified = True

                        self._log_decision(game_id, state.turn, civ_name, {
                            "type": "DEVELOPMENT",
                            "tech": tech,
                            "production": production,
                            "reasoning": strategy,
                        })
                        logger.info(f"[{civ_name}] Research: {tech or 'N/A'} | Build: {production}")

                    if strategy:
                        logger.info(f"[{civ_name}] Strategy: {strategy}")

                    # Save persistent memory after each civ's turn
                    brain.memory.save()

                except Exception as e:
                    logger.error(f"[{civ_name}] Decision error: {e}", exc_info=True)

                # Brief pause between civs if multiple triggered
                if len(triggered_civs) > 1:
                    delay = 4 if self.config.human_mode else 2
                    time.sleep(delay)

        if modified:
            try:
                save_game_file(save_data, filepath)
                logger.info(f"SAVE MODIFIED: policies applied for {', '.join(triggered_civs)}")
            except Exception as e:
                logger.error(f"Failed to write save: {e}")

    def _log_decision(self, game_id: str, turn: int, civ_name: str, decision: dict):
        entry = {"game_id": game_id, "turn": turn, "civ": civ_name, **decision}
        self.decision_log.append(entry)
        if len(self.decision_log) > 500:
            self.decision_log = self.decision_log[-500:]

    def get_recent_decisions(self, game_id: str = None, civ: str = None, limit: int = 50) -> list[dict]:
        decisions = self.decision_log
        if game_id:
            decisions = [d for d in decisions if d["game_id"] == game_id]
        if civ:
            decisions = [d for d in decisions if d["civ"].lower() == civ.lower()]
        return decisions[-limit:]

    def get_recent_events(self, limit: int = 30) -> list[dict]:
        return self.event_log[-limit:]

    def get_game_summary(self, game_id: str) -> dict | None:
        state = self.game_states.get(game_id)
        if not state:
            return None

        civs_summary = []
        for name, civ in state.civilizations.items():
            brain = self.brains.get(name.lower())
            civs_summary.append({
                "name": name,
                "alive": civ.is_alive,
                "cities": len(civ.cities),
                "army": civ.strength.army,
                "tech": civ.strength.tech,
                "overall": civ.strength.overall,
                "at_war_with": civ.war_civs,
                "friends": civ.friend_civs,
                "personality": brain.civ_config.personality if brain else "player",
                "strategy": brain.last_strategy if brain else "",
            })

        civs_summary.sort(key=lambda x: x["overall"], reverse=True)
        return {
            "game_id": game_id,
            "turn": state.turn,
            "current_player": state.current_player,
            "civilizations": civs_summary,
        }
