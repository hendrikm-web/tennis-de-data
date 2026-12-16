from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class MatchRecord:
    date: str | None = None
    competition: str | None = None
    player_name: str | None = None
    player_id: str | None = None
    player_lk: str | None = None
    opponent_name: str | None = None
    opponent_id: str | None = None
    opponent_lk: str | None = None
    set_scores: list[str] = field(default_factory=list)
    result: str | None = None
    lk_change: str | None = None
    source: str | None = None
    match_type: str | None = None
    own_partners: list["OpponentRecord"] = field(default_factory=list)
    opponent_pair: str | None = None
    own_pair: str | None = None
    opponents: list["OpponentRecord"] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class OpponentRecord:
    name: str
    lk: str | None = None
    player_id: str | None = None


@dataclass
class PlayerRecord:
    dataset: str
    player_id: str
    retrieved_at: str
    internal_profile_id: str | None = None
    name: str | None = None
    leistungsklasse: str | None = None
    association: str | None = None
    nationality: str | None = None
    club: str | None = None
    club_id: str | None = None
    matches: list[MatchRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["matches"] = [match.to_dict() for match in self.matches]
        return data

    @classmethod
    def create(cls, player_id: str) -> "PlayerRecord":
        return cls(
            dataset="player",
            player_id=player_id,
            retrieved_at=datetime.now().astimezone().isoformat(),
        )
