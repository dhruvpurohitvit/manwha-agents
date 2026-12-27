"""Contracts between agents. Anything a model writes must pass through these."""
from __future__ import annotations
from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

Framing = Literal["close", "medium", "wide", "clash"]
Mood = Literal["night", "dusk", "day", "menace"]
Emotion = Literal["calm", "angry", "determined", "afraid", "sad", "happy", "shocked", "smug"]
Pose = Literal["stand", "stance", "guard", "point", "slump", "reach", "punch", "arms_crossed", "sit", "walk", "run"]
Camera = Literal["dolly_in", "dolly_out", "pan_left", "pan_right", "whip_pan", "dutch_tilt", "impact_shake"]
Location = Literal["rooftop", "street", "classroom", "corridor", "alley", "forest", "bedroom"]
Angle = Literal["eye", "low", "high"]
Predicate = Literal["status", "injury", "has", "lost", "knows", "relationship", "location"]
Genre = Literal["action", "fantasy", "thriller", "comedy", "romance", "drama", "horror", "mystery", "sci-fi", "slice of life"]
Sfx = Literal["none", "impact", "whoosh", "heartbeat", "wind"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Tier(str, Enum):
    CPU = "TIER_CPU"
    LOW = "TIER_4_6GB"
    OPT = "TIER_8GB_OPT"
    HIGH = "TIER_12GB_PLUS"


class CharacterSheet(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")
    name: str
    role: str
    model: str
    voice: str
    outfit: str = ""
    look: str = ""  # one plain sentence for the painter, the same in every panel
    traits: list[str] = []
    gender: Literal["he", "she", "they"] = "they"
    want: str = ""
    talks: str = ""
    tint: dict[str, str] = {}  # {"hair": "#rrggbb", "top": "#rrggbb"}; empty keeps the model's own colours


class Fact(Strict):
    subject: str
    predicate: str
    object: str
    since: int = 1
    until: int | None = None


class StoryStateHandoff(Strict):
    """Everything the next clip needs, and nothing else."""
    segment: int
    summary: str
    place: str = ""
    location: Location = "street"
    mood: Mood = "night"
    present: list[str] = []
    last_line: str = ""
    open_threads: list[str] = []
    answered: str = ""  # the older question this clip closed
    question: str = ""  # the new one it opened


class CastMember(Strict):
    id: str
    pose: Pose = "stand"
    emotion: Emotion = "calm"


class PanelBlueprint(Strict):
    model_config = ConfigDict(extra="ignore")  # panels saved by an older version may hold fields that are gone
    index: int
    seconds: float = Field(ge=0.8, le=8)
    framing: Framing
    angle: Angle = "eye"
    camera: Camera = "dolly_in"
    place: str = Field(default="", max_length=60)  # where the story says it is, in its own words
    location: Location = "street"  # the 3D stage that comes closest
    mood: Mood = "night"
    cast: list[CastMember] = Field(default=[], max_length=2)
    speaker: str | None = None
    line: str = Field(default="", max_length=140)
    sfx: Sfx = "none"
    peak: bool = False  # the reversal: a splash page in the book, the impact shot in the video
    seed: int = 1

    @model_validator(mode="after")
    def coherent(self):
        if self.framing == "clash" and len(self.cast) != 2:
            raise ValueError("a clash needs exactly two characters")
        if len({c.id for c in self.cast}) != len(self.cast):
            raise ValueError("the same character appears twice")
        if self.line and not self.speaker:
            self.speaker = "narrator"
        return self


class VoiceProfile(Strict):
    id: str
    kind: Literal["builtin", "clone"]
    base: str = ""
    reference: str = ""
    speaker_name: str = ""
    consent: str = ""
    f0: float = 0  # natural pitch of a cloned voice, in Hz
    pitch: float = Field(default=1, ge=.5, le=2)
    formant: float = Field(default=1, ge=.7, le=1.4)
    speed: float = Field(default=1, ge=.6, le=1.6)

    @model_validator(mode="after")
    def consented(self):
        if self.kind == "clone" and not (self.consent.strip() and self.speaker_name.strip() and self.reference):
            raise ValueError("a cloned voice needs a reference, the speaker's name and their recorded consent")
        return self


class SwarmTask(Strict):
    key: str
    kind: str
    segment: int
    payload: dict[str, Any] = {}
    needs: list[str] = []
    priority: float = 0
    gpu: bool = False
    max_attempts: int = 3


class SegmentManifest(Strict):
    segment: int
    title: str
    video: str
    audio: str
    frames: int
    fps: int
    width: int
    height: int
    panels: list[PanelBlueprint]
    checks: list[dict[str, Any]] = []
    ai_generated: bool = True

    @property
    def seconds(self) -> float:
        return self.frames / self.fps
