"""Main entry point — starts the Unciv server + AI controller."""

import argparse
import os
import sys
import threading

from loguru import logger
import uvicorn

from .config import Config, CivConfig, PERSONALITIES, default_config
from .controller import KingdomController
from .server import create_app
from .game_engine import start_jvm


BANNER = """
╔══════════════════════════════════════════════════════════════╗
║                                                              ║
║     ⚔️  CIV KINGDOMS — LLM-Powered Civilization AI  ⚔️       ║
║                                                              ║
║  Watch AI civilizations powered by Claude compete for        ║
║  world domination in Unciv!                                  ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝
"""


def main():
    parser = argparse.ArgumentParser(description="CIV KINGDOMS — LLM-powered Unciv AI")
    parser.add_argument("--port", type=int, default=8080, help="Server port (default: 8080)")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Server host")
    parser.add_argument("--model", type=str, default="", help="LLM model (default: anthropic/claude-sonnet-4)")
    parser.add_argument("--model-routine", type=str, default="", help="Cheap model for routine/quiet turns")
    parser.add_argument("--model-critical", type=str, default="", help="Smart model for wars/crises")
    parser.add_argument("--game-dir", type=str, default="./game_files", help="Game files directory")
    parser.add_argument("--unciv-jar", type=str, default="", help="Path to modified Unciv.jar for game logic")
    parser.add_argument("--api-key", type=str, default="", help="OpenRouter API key (or set GOV_LLM_API_KEY)")
    parser.add_argument("--api-base", type=str, default="", help="API base URL (default: OpenRouter)")
    parser.add_argument("--memory-dir", type=str, default="./civ_memory", help="Directory for persistent AI memory")
    parser.add_argument("--human-mode", action="store_true", help="Enhanced mode for playing against AI civs")
    args = parser.parse_args()

    print(BANNER)

    # Build config
    config = default_config()
    config.server_host = args.host
    config.server_port = args.port
    if args.model:
        config.model = args.model
    if args.model_routine:
        config.model_routine = args.model_routine
    if args.model_critical:
        config.model_critical = args.model_critical
    config.game_files_dir = args.game_dir
    config.memory_dir = args.memory_dir
    config.human_mode = args.human_mode
    if args.api_key:
        config.api_key = args.api_key
    if args.api_base:
        config.api_base_url = args.api_base

    if not config.api_key:
        logger.error("No API key! Set GOV_LLM_API_KEY or OPENROUTER_API_KEY or pass --api-key")
        sys.exit(1)

    # Start JVM if Unciv JAR is available
    if args.unciv_jar:
        config.unciv_jar_path = args.unciv_jar
        start_jvm(args.unciv_jar)

    # Initialize the AI controller
    controller = KingdomController(config)

    logger.info("AI Kingdoms initialized:")
    for civ_config in config.ai_civs:
        logger.info(f"  {civ_config.name:12s} — {civ_config.trait_type} ({civ_config.personality})")

    # Create the server with the controller's callback
    app = create_app(config.game_files_dir, on_upload=controller.on_game_upload)

    # Add API endpoints for monitoring
    @app.get("/api/games")
    async def list_games():
        return {"games": list(controller.game_states.keys())}

    @app.get("/api/game/{game_id}")
    async def game_summary(game_id: str):
        summary = controller.get_game_summary(game_id)
        if not summary:
            return {"error": "Game not found"}
        return summary

    @app.get("/api/decisions")
    async def recent_decisions(game_id: str = None, civ: str = None, limit: int = 50):
        return {"decisions": controller.get_recent_decisions(game_id, civ, limit)}

    @app.get("/api/events")
    async def recent_events(limit: int = 30):
        return {"events": controller.get_recent_events(limit)}

    @app.get("/api/kingdoms")
    async def kingdoms():
        return {
            "kingdoms": [
                {
                    "name": c.name,
                    "personality": c.personality,
                    "trait": c.trait_type,
                    "description": c.trait_description,
                }
                for c in config.ai_civs
            ]
        }

    if config.human_mode:
        @app.get("/api/threat-assessment")
        async def threat_assessment():
            """What do the AIs think of the human player?"""
            assessments = []
            for civ_name, brain in controller.brains.items():
                # Check if this AI has a relationship memory with the human
                for rel_key, rel in brain.memory.relationships.items():
                    # The human player won't be in brains dict
                    if rel_key not in controller.brains:
                        assessments.append({
                            "civ": brain.civ_config.name,
                            "personality": brain.civ_config.trait_type,
                            "target": rel.civ_name,
                            "trust": rel.trust,
                            "wars_fought": rel.wars_fought,
                            "moments": rel.moments[-5:],
                            "strategy": brain.last_strategy,
                        })
            return {"assessments": assessments}

        logger.info(f"  GET /api/threat-assessment — What AIs think of you")

    logger.info(f"\nServer starting on http://{config.server_host}:{config.server_port}")
    logger.info(f"Set this as your multiplayer server URL in Unciv!")
    logger.info(f"\nMonitor endpoints:")
    logger.info(f"  GET /api/kingdoms   — See AI personalities")
    logger.info(f"  GET /api/games      — List active games")
    logger.info(f"  GET /api/game/{{id}}  — Game state summary")
    logger.info(f"  GET /api/decisions   — Recent AI decisions")

    uvicorn.run(app, host=config.server_host, port=config.server_port)


if __name__ == "__main__":
    main()
