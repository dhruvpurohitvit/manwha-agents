"""Contracts between agents. Anything a model writes must pass through these."""
from __future__ import annotations
from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Framing = Literal["wide", "medium", "over_shoulder", "close", "extreme_close", "action"]
Mood = Literal["night", "dusk", "day", "menace"]
Emotion = Literal["calm", "angry", "determined", "afraid", "sad", "happy", "shocked", "smug"]
Delivery = Literal["speech", "shout", "whisper", "thought", "narration"]
Camera = Literal["dolly_in", "dolly_out", "pan_left", "pan_right", "whip_pan", "dutch_tilt", "impact_shake"]
Angle = Literal["eye", "low", "high", "dutch"]
Predicate = Literal["status", "injury", "has", "lost", "knows", "relationship", "location"]
Genre = Literal["action", "fantasy", "thriller", "comedy", "romance", "drama", "horror", "mystery", "sci-fi", "slice of life"]
Sfx = Literal["none", "impact", "whoosh", "heartbeat", "wind"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Tier(str, Enum):
    CPU = "TIER_CPU"
    LOW = "TIER_6GB"
    OPT = "TIER_8GB"
    HIGH = "TIER_12GB_PLUS"

    @classmethod
    def _missing_(cls, old):  # names used by an older version
        return {"TIER_4_6GB": cls.LOW, "TIER_8GB_OPT": cls.OPT}.get(old)


class CharacterSheet(Strict):
    model_config = ConfigDict(extra="ignore")  # sheets saved by an older version hold fields that are gone
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")
    name: str
    role: str
    voice: str
    # What the painter draws, in the same words in every panel. All of it is invented for the story.
    look: str = ""  # who this is at a glance: age, gender, hair with its colour
    body: str = ""  # height, build and posture
    face: str = ""  # face shape, eyes, nose, skin, marks
    outfit: str = ""  # clothes with their colours
    traits: list[str] = []
    gender: Literal["he", "she", "they"] = "they"
    want: str = ""
    talks: str = ""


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
    mood: Mood = "night"
    present: list[str] = []
    last_line: str = ""
    open_threads: list[str] = []
    answered: str = ""  # the older question this clip closed
    question: str = ""  # the new one it opened


class CastMember(Strict):
    model_config = ConfigDict(extra="ignore")
    id: str
    emotion: Emotion = "calm"


class PanelBlueprint(Strict):
    model_config = ConfigDict(extra="ignore")  # panels saved by an older version may hold fields that are gone
    index: int
    seconds: float = Field(ge=0.8, le=8)
    framing: Framing
    angle: Angle = "eye"
    camera: Camera = "dolly_in"
    place: str = Field(default="", max_length=80)  # where it is, in the story's own words
    action: str = Field(default="", max_length=180)  # what is seen: who does what, with which body movement and object
    mood: Mood = "night"
    cast: list[CastMember] = Field(default=[], max_length=2)
    speaker: str | None = None
    line: str = Field(default="", max_length=140)
    delivery: Delivery = "speech"  # the shape of the bubble and how the voice says it
    sfx: Sfx = "none"
    noise: str = Field(default="", max_length=12)  # a drawn sound word, such as THUD
    peak: bool = False  # the reversal: a splash page in the book, the impact shot in the video
    seed: int = 1

    @field_validator("framing", mode="before")
    @classmethod
    def renamed(cls, v):
        return "action" if v == "clash" else v  # series made by an older version still open

    @model_validator(mode="after")
    def coherent(self):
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
