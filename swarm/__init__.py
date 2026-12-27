import os
from pathlib import Path


def _places(here: Path) -> tuple[Path, Path]:
    """Where Bear's own files are, and where models, projects and voices go. A checkout keeps everything in its own folder.
    Run from an installed package (uvx), that folder is not for user files, so they go to BEAR_HOME."""
    if (here.parent / "config/models.yaml").is_file():
        return here.parent, here.parent
    home = Path(os.getenv("BEAR_HOME") or (Path(os.environ["LOCALAPPDATA"]) / "Bear" if os.getenv("LOCALAPPDATA") else Path.home() / ".bear"))
    app = home / "app"  # made by install.ps1 or install.sh: share its models, they are large
    return here, app if (app / "models").is_dir() else home


ROOT, HOME = _places(Path(__file__).resolve().parent)
MODELS = HOME / "models"


def read_image(path):
    """OpenCV cannot open paths with non-English letters on Windows, so Python reads the bytes."""
    import cv2, numpy as np
    im = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise ValueError(f"not a readable picture: {path}")
    return im


def write_image(path, im) -> None:
    import cv2
    from pathlib import Path as P
    P(path).write_bytes(cv2.imencode(P(path).suffix, im)[1].tobytes())
