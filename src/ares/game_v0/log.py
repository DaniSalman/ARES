"""Write ``game.json`` after every turn, so a crashed game leaves a record."""

from __future__ import annotations

from pathlib import Path

from ares.game_v0.models import GameLog, Turn


class LogWriter:
    def __init__(self, run_dir: Path, log: GameLog) -> None:
        self.run_dir = run_dir
        self.log = log
        self.path = run_dir / "game.json"
        self.exploits = run_dir / "exploits"
        self.exploits.mkdir(parents=True, exist_ok=True)
        self.save()

    def turn(self, **fields: object) -> None:
        self.log.turns.append(Turn(round=self.log.rounds, **fields))
        self.save()

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(self.log.model_dump_json(indent=2))
        tmp.replace(self.path)

    def store_exploit(self, finding_id: str, script: str) -> Path:
        """Exploits live here during the game: outside the game branch."""
        path = self.exploits / f"{finding_id}.exploit"
        path.write_text(script)
        path.chmod(0o700)
        return path
