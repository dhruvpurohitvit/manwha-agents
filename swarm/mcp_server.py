"""Lets an AI assistant start and follow Bear on this computer. Speaks MCP over standard input and output."""
from __future__ import annotations
import re, subprocess, sys
from pathlib import Path
from typing import Literal
from mcp.server.fastmcp import FastMCP
from . import HOME
from .blackboard import Blackboard

server = FastMCP("bear", instructions="Bear turns an idea, short or long, into a painted, voiced manhwa on this computer. Start with make_story, then call story_status until it is finished.")
PROJECTS, running = HOME / "projects", {}


def folder(series: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", series):
        raise ValueError("series: small letters, numbers, - and _")
    return PROJECTS / series


def start(series: str, *words: str) -> str:
    d = folder(series)
    if (p := running.get(series)) and p.poll() is None:
        return "Bear is already working on this series. Check story_status."
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "log.txt", "a", encoding="utf8") as log:  # standard output belongs to the protocol
        running[series] = subprocess.Popen([sys.executable, "-m", "swarm", *words, "--project", str(d)], cwd=HOME, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    return f"Started. The files will appear in {d}. Check story_status."


@server.tool()
def make_story(idea: str, series: str = "my-series", mode: Literal["page", "clip", "chapter", "arc"] = "clip") -> str:
    """Start a new series from the user's own words: one line, or a long plan with characters and Chapter 1:, Chapter 2: and so on (each chapter gets the chosen size). page: a few panels. clip: about a minute of film. chapter: a full book chapter. arc: about 30 minutes."""
    return start(series, "make", "--mode", mode, "--", idea)


@server.tool()
def continue_story(series: str = "my-series", twist: str = "", mode: Literal["page", "clip", "chapter", "arc"] = "clip") -> str:
    """Make the next part of a series with the same people, voices and memory. The twist is optional."""
    if not (folder(series) / "board.db").is_file():
        raise ValueError("there is no such series yet: use make_story")
    return start(series, "make", "--mode", mode, "--", twist)


@server.tool()
def make_book(series: str = "my-series") -> str:
    """Turn the finished parts into a print PDF, an e-book and a reader that also plays the film."""
    return start(series, "book")


@server.tool()
def story_status(series: str = "my-series") -> dict:
    """What is finished, what failed, and where the files are."""
    d = folder(series)
    if not (d / "board.db").is_file():
        return {"state": "nothing yet"}
    b, p = Blackboard(d / "board.db"), running.get(series)
    log = (d / "log.txt").read_text(encoding="utf8").splitlines()[-3:] if (d / "log.txt").is_file() else []
    return {"state": "working" if p and p.poll() is None else "stopped", "tasks": b.counts(), "failed": [x["key"] for x in b.dead()], "last": log,
            "files": [str(f) for f in [d / "episode.mp4", *sorted((d / "book").glob("*.*"))] if f.is_file()]}
