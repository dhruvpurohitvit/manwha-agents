from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"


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
