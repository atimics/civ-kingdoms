"""Game state differ — detects meaningful events between turns.

Compares two GameState snapshots and emits events that should trigger AI responses.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from .game_state import GameState, CivState


@dataclass
class GameEvent:
    """A meaningful game event that may trigger an AI policy session."""
    type: str
    turn: int
    # Civs that should react to this event
    triggered_civs: list[str] = field(default_factory=list)
    # Human-readable description
    description: str = ""
    # Extra data
    data: dict = field(default_factory=dict)


class GameDiffer:
    """Compares game states between turns and emits events."""

    def __init__(self):
        self.prev_state: GameState | None = None
        self.periodic_counter: int = 0
        self.periodic_interval: int = 8  # One civ reviews every N turns
        self.prev_strengths: dict[str, float] = {}

    def diff(self, state: GameState) -> list[GameEvent]:
        """Compare current state to previous and return events."""
        events = []
        prev = self.prev_state

        if prev is None:
            # First turn — trigger a review for the first AI
            self.prev_state = state
            self._snapshot_strengths(state)
            events.append(GameEvent(
                type="game_start", turn=state.turn,
                triggered_civs=[n for n, c in state.civilizations.items() if not c.is_player],
                description="Game started — initial strategy session",
            ))
            return events

        # --- Detect events by comparing prev vs current ---

        for civ_name, civ in state.civilizations.items():
            if civ.is_player or not civ.is_alive:
                continue
            prev_civ = prev.civilizations.get(civ_name)
            if not prev_civ:
                continue

            # War declared (was at peace, now at war)
            for war_civ in civ.war_civs:
                if war_civ not in prev_civ.war_civs:
                    # New war! Both parties react, plus allies
                    involved = {civ_name, war_civ}
                    # Add friends of both sides
                    for ally in civ.friend_civs:
                        involved.add(ally)
                    other = state.civilizations.get(war_civ)
                    if other:
                        for ally in other.friend_civs:
                            involved.add(ally)
                    # Remove player
                    triggered = [c for c in involved if c in state.civilizations and not state.civilizations[c].is_player]
                    events.append(GameEvent(
                        type="war_declared", turn=state.turn,
                        triggered_civs=triggered,
                        description=f"{civ_name} is now at war with {war_civ}",
                        data={"aggressor": civ_name, "defender": war_civ},
                    ))

            # Peace made (was at war, now not)
            for prev_war in prev_civ.war_civs:
                if prev_war not in civ.war_civs:
                    triggered = [c for c in [civ_name, prev_war] if c in state.civilizations and not state.civilizations[c].is_player]
                    events.append(GameEvent(
                        type="peace_made", turn=state.turn,
                        triggered_civs=triggered,
                        description=f"{civ_name} and {prev_war} are now at peace",
                        data={"civ1": civ_name, "civ2": prev_war},
                    ))

            # New city founded
            prev_cities = {c["name"] for c in prev_civ.cities}
            curr_cities = {c["name"] for c in civ.cities}
            new_cities = curr_cities - prev_cities
            if new_cities:
                # Neighbors should react
                neighbors = [n for n in civ.known_civs if n in state.civilizations and not state.civilizations[n].is_player]
                events.append(GameEvent(
                    type="city_founded", turn=state.turn,
                    triggered_civs=neighbors[:2],  # Nearest neighbors react
                    description=f"{civ_name} founded {', '.join(new_cities)}",
                    data={"civ": civ_name, "cities": list(new_cities)},
                ))

            # City lost (conquered or razed)
            lost_cities = prev_cities - curr_cities
            if lost_cities:
                triggered = [civ_name] if not civ.is_player else []
                events.append(GameEvent(
                    type="city_lost", turn=state.turn,
                    triggered_civs=triggered,
                    description=f"{civ_name} lost {', '.join(lost_cities)}",
                    data={"civ": civ_name, "cities": list(lost_cities)},
                ))

            # Happiness crisis
            prev_happy = prev_civ.strength.happiness
            curr_happy = civ.strength.happiness
            if curr_happy < 0 and prev_happy >= 0:
                events.append(GameEvent(
                    type="happiness_crisis", turn=state.turn,
                    triggered_civs=[civ_name] if not civ.is_player else [],
                    description=f"{civ_name} entered a happiness crisis ({curr_happy})",
                    data={"civ": civ_name, "happiness": curr_happy},
                ))

            # Civ defeated
            if not civ.is_alive and prev_civ.is_alive:
                everyone = [n for n in state.civilizations if not state.civilizations[n].is_player and state.civilizations[n].is_alive]
                events.append(GameEvent(
                    type="civ_defeated", turn=state.turn,
                    triggered_civs=everyone,
                    description=f"{civ_name} has been defeated!",
                    data={"civ": civ_name},
                ))

        # Strength shift — someone became dominant
        self._check_strength_shifts(state, events)

        # New diplomatic relationships (friend gained)
        for civ_name, civ in state.civilizations.items():
            if civ.is_player or not civ.is_alive:
                continue
            prev_civ = prev.civilizations.get(civ_name)
            if not prev_civ:
                continue
            new_friends = set(civ.friend_civs) - set(prev_civ.friend_civs)
            for friend in new_friends:
                # Don't double-report (A befriends B = B befriends A)
                if civ_name < friend:
                    events.append(GameEvent(
                        type="friendship_formed", turn=state.turn,
                        triggered_civs=[],  # Info event, no trigger
                        description=f"{civ_name} and {friend} became friends",
                    ))

        # Periodic review — if nothing happened, one civ reviews every N turns
        if not events:
            self.periodic_counter += 1
            if self.periodic_counter >= self.periodic_interval:
                self.periodic_counter = 0
                ai_civs = [n for n, c in state.civilizations.items() if not c.is_player and c.is_alive]
                if ai_civs:
                    # Rotate which civ does the review
                    reviewer = ai_civs[state.turn % len(ai_civs)]
                    events.append(GameEvent(
                        type="periodic_review", turn=state.turn,
                        triggered_civs=[reviewer],
                        description=f"Periodic strategy review for {reviewer}",
                    ))

        # Deduplicate triggered civs across events
        # (a civ shouldn't have two sessions in one turn)
        seen_triggers = set()
        for event in events:
            event.triggered_civs = [c for c in event.triggered_civs if c not in seen_triggers]
            seen_triggers.update(event.triggered_civs)

        self.prev_state = state
        self._snapshot_strengths(state)
        return events

    def _snapshot_strengths(self, state: GameState):
        """Record current civ strengths for next comparison."""
        self.prev_strengths = {}
        for name, civ in state.civilizations.items():
            if civ.is_alive:
                self.prev_strengths[name] = civ.strength.overall

    def _check_strength_shifts(self, state: GameState, events: list[GameEvent]):
        """Detect if any civ became significantly more powerful."""
        if not self.prev_strengths:
            return

        for name, civ in state.civilizations.items():
            if civ.is_player or not civ.is_alive:
                continue
            prev = self.prev_strengths.get(name, 0)
            curr = civ.strength.overall
            if prev == 0:
                continue

            # 50% growth in one turn cycle is significant
            if curr > prev * 1.5 and curr > 100:
                others = [n for n in state.civilizations
                          if n != name and not state.civilizations[n].is_player and state.civilizations[n].is_alive]
                events.append(GameEvent(
                    type="power_surge", turn=state.turn,
                    triggered_civs=others[:2],  # Nearest rivals react
                    description=f"{name} had a major power increase ({prev:.0f} → {curr:.0f})",
                    data={"civ": name, "prev": prev, "curr": curr},
                ))
