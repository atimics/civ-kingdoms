"""Persistent memory system for AI civilizations.

Each civ maintains a journal of:
- Relationship history (who betrayed them, who helped them)
- Strategic decisions and outcomes
- Key events (wars won/lost, cities gained/lost)
- Personality-colored impressions of other civs

Memory persists across turns and feeds into the LLM prompt,
giving civs the ability to hold grudges, honor alliances,
and learn from past mistakes.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from loguru import logger


@dataclass
class RelationshipMemory:
    """How one civ remembers another."""
    civ_name: str
    trust: float = 0.0  # -100 (mortal enemy) to +100 (blood brothers)
    times_betrayed_us: int = 0
    times_we_betrayed_them: int = 0
    wars_fought: int = 0
    wars_won: int = 0
    wars_lost: int = 0
    treaties_signed: int = 0
    treaties_broken: int = 0
    last_interaction_turn: int = 0
    # Key moments that shaped the relationship
    moments: list[str] = field(default_factory=list)

    def add_moment(self, turn: int, text: str, trust_delta: float = 0):
        self.moments.append(f"[T{turn}] {text}")
        self.trust = max(-100, min(100, self.trust + trust_delta))
        self.last_interaction_turn = turn
        # Keep last 20 moments
        if len(self.moments) > 20:
            self.moments = self.moments[-20:]

    def summary(self) -> str:
        """One-line summary for LLM context."""
        if self.trust > 50:
            tone = "trusted ally"
        elif self.trust > 20:
            tone = "friendly"
        elif self.trust > -20:
            tone = "neutral"
        elif self.trust > -50:
            tone = "distrusted"
        else:
            tone = "hated enemy"

        parts = [f"{self.civ_name}: {tone} (trust {self.trust:+.0f})"]
        if self.times_betrayed_us > 0:
            parts.append(f"betrayed us {self.times_betrayed_us}x")
        if self.wars_fought > 0:
            parts.append(f"wars: {self.wars_won}W/{self.wars_lost}L")
        if self.treaties_signed > 0:
            parts.append(f"{self.treaties_signed} treaties")
        return " | ".join(parts)

    def to_dict(self) -> dict:
        return {
            "civ_name": self.civ_name,
            "trust": self.trust,
            "times_betrayed_us": self.times_betrayed_us,
            "times_we_betrayed_them": self.times_we_betrayed_them,
            "wars_fought": self.wars_fought,
            "wars_won": self.wars_won,
            "wars_lost": self.wars_lost,
            "treaties_signed": self.treaties_signed,
            "treaties_broken": self.treaties_broken,
            "last_interaction_turn": self.last_interaction_turn,
            "moments": self.moments,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "RelationshipMemory":
        return cls(**data)


@dataclass
class StrategicMemory:
    """A civ's record of its own strategic decisions and outcomes."""
    # Journal entries: key decisions and what happened
    journal: list[str] = field(default_factory=list)
    # Grand strategies tried and how they worked
    strategies_tried: list[dict] = field(default_factory=list)
    # Cities gained and lost over time
    cities_gained: list[str] = field(default_factory=list)
    cities_lost: list[str] = field(default_factory=list)
    # Peak and current strength for self-assessment
    peak_army: float = 0
    peak_tech: float = 0
    peak_overall: float = 0
    # What turn we started
    first_turn: int = 0
    last_turn: int = 0

    def add_journal(self, turn: int, entry: str):
        self.journal.append(f"[T{turn}] {entry}")
        self.last_turn = turn
        if len(self.journal) > 50:
            self.journal = self.journal[-50:]

    def record_strategy(self, turn: int, strategy: str, context: str = ""):
        self.strategies_tried.append({
            "turn": turn,
            "strategy": strategy,
            "context": context,
        })
        if len(self.strategies_tried) > 20:
            self.strategies_tried = self.strategies_tried[-20:]

    def update_peaks(self, army: float, tech: float, overall: float):
        self.peak_army = max(self.peak_army, army)
        self.peak_tech = max(self.peak_tech, tech)
        self.peak_overall = max(self.peak_overall, overall)

    def to_dict(self) -> dict:
        return {
            "journal": self.journal,
            "strategies_tried": self.strategies_tried,
            "cities_gained": self.cities_gained,
            "cities_lost": self.cities_lost,
            "peak_army": self.peak_army,
            "peak_tech": self.peak_tech,
            "peak_overall": self.peak_overall,
            "first_turn": self.first_turn,
            "last_turn": self.last_turn,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "StrategicMemory":
        return cls(**data)


class CivMemory:
    """Complete memory for one civilization — relationships + strategy journal."""

    def __init__(self, civ_name: str, persist_dir: str | None = None):
        self.civ_name = civ_name
        self.relationships: dict[str, RelationshipMemory] = {}
        self.strategy = StrategicMemory()
        self._persist_path: Path | None = None

        if persist_dir:
            self._persist_path = Path(persist_dir) / f"{civ_name.lower()}_memory.json"
            self._load()

    def _get_rel(self, other: str) -> RelationshipMemory:
        key = other.lower()
        if key not in self.relationships:
            self.relationships[key] = RelationshipMemory(civ_name=other)
        return self.relationships[key]

    # --- Relationship events ---

    def record_war_declared(self, turn: int, enemy: str, we_started: bool):
        rel = self._get_rel(enemy)
        rel.wars_fought += 1
        if we_started:
            rel.add_moment(turn, f"We declared war on {enemy}", trust_delta=-15)
            self.strategy.add_journal(turn, f"Declared war on {enemy}")
        else:
            rel.add_moment(turn, f"{enemy} declared war on us!", trust_delta=-30)
            self.strategy.add_journal(turn, f"{enemy} declared war on us!")

    def record_peace(self, turn: int, other: str):
        rel = self._get_rel(other)
        rel.add_moment(turn, f"Peace restored with {other}", trust_delta=+5)
        self.strategy.add_journal(turn, f"Made peace with {other}")

    def record_betrayal(self, turn: int, betrayer: str, context: str = ""):
        """When someone breaks a treaty or backstabs us."""
        rel = self._get_rel(betrayer)
        rel.times_betrayed_us += 1
        detail = f" ({context})" if context else ""
        rel.add_moment(turn, f"{betrayer} BETRAYED us{detail}", trust_delta=-40)
        self.strategy.add_journal(turn, f"BETRAYED by {betrayer}{detail}")

    def record_treaty(self, turn: int, other: str, treaty_type: str):
        rel = self._get_rel(other)
        rel.treaties_signed += 1
        rel.add_moment(turn, f"Signed {treaty_type} with {other}", trust_delta=+15)
        self.strategy.add_journal(turn, f"Signed {treaty_type} with {other}")

    def record_war_outcome(self, turn: int, other: str, we_won: bool):
        rel = self._get_rel(other)
        if we_won:
            rel.wars_won += 1
            rel.add_moment(turn, f"Won war against {other}", trust_delta=-5)
            self.strategy.add_journal(turn, f"Won war against {other}")
        else:
            rel.wars_lost += 1
            rel.add_moment(turn, f"Lost war to {other}", trust_delta=-10)
            self.strategy.add_journal(turn, f"Lost war to {other}")

    def record_city_gained(self, turn: int, city: str, from_civ: str = ""):
        self.strategy.cities_gained.append(city)
        src = f" (from {from_civ})" if from_civ else ""
        self.strategy.add_journal(turn, f"Gained city: {city}{src}")

    def record_city_lost(self, turn: int, city: str, to_civ: str = ""):
        self.strategy.cities_lost.append(city)
        dst = f" (to {to_civ})" if to_civ else ""
        self.strategy.add_journal(turn, f"Lost city: {city}{dst}")

    def record_chat(self, turn: int, other: str, message: str, from_us: bool):
        rel = self._get_rel(other)
        if from_us:
            rel.add_moment(turn, f"We told {other}: \"{message[:60]}\"", trust_delta=0)
        else:
            rel.add_moment(turn, f"{other} told us: \"{message[:60]}\"", trust_delta=+2)

    # --- Strategic memory ---

    def record_strategy(self, turn: int, strategy: str):
        self.strategy.record_strategy(turn, strategy)

    def update_strength(self, army: float, tech: float, overall: float):
        self.strategy.update_peaks(army, tech, overall)

    # --- Format for LLM prompt ---

    def format_for_prompt(self, max_lines: int = 30) -> str:
        """Format memory as context for the LLM policy session."""
        lines = []

        # Relationship summaries
        rels = sorted(self.relationships.values(),
                      key=lambda r: abs(r.trust), reverse=True)
        if rels:
            lines.append("## Your Memory — Relationships")
            for rel in rels:
                lines.append(f"- {rel.summary()}")
                # Include most impactful moments
                important = [m for m in rel.moments if any(
                    kw in m.upper() for kw in ["BETRAY", "WAR", "PEACE", "ALLY", "DEFENSE"]
                )]
                for m in important[-3:]:
                    lines.append(f"  {m}")

        # Strategic journal (recent entries)
        if self.strategy.journal:
            lines.append("")
            lines.append("## Your Memory — Recent History")
            for entry in self.strategy.journal[-15:]:
                lines.append(f"- {entry}")

        # Recent strategies
        recent_strats = self.strategy.strategies_tried[-3:]
        if recent_strats:
            lines.append("")
            lines.append("## Your Memory — Strategic Record")
            for s in recent_strats:
                lines.append(f"- Turn {s['turn']}: \"{s['strategy']}\"")

        # Peak assessment
        if self.strategy.peak_overall > 0:
            lines.append("")
            lines.append(f"Peak strength: Army {self.strategy.peak_army:.0f}, "
                        f"Tech {self.strategy.peak_tech:.0f}, "
                        f"Overall {self.strategy.peak_overall:.0f}")

        return "\n".join(lines[:max_lines])

    # --- Persistence ---

    def save(self):
        if not self._persist_path:
            return
        data = {
            "civ_name": self.civ_name,
            "relationships": {k: v.to_dict() for k, v in self.relationships.items()},
            "strategy": self.strategy.to_dict(),
        }
        self._persist_path.parent.mkdir(parents=True, exist_ok=True)
        self._persist_path.write_text(json.dumps(data, indent=2))

    def _load(self):
        if not self._persist_path or not self._persist_path.exists():
            return
        try:
            data = json.loads(self._persist_path.read_text())
            self.relationships = {
                k: RelationshipMemory.from_dict(v)
                for k, v in data.get("relationships", {}).items()
            }
            strat_data = data.get("strategy")
            if strat_data:
                self.strategy = StrategicMemory.from_dict(strat_data)
            logger.info(f"[{self.civ_name}] Loaded memory: {len(self.relationships)} relationships, "
                       f"{len(self.strategy.journal)} journal entries")
        except Exception as e:
            logger.warning(f"[{self.civ_name}] Failed to load memory: {e}")
