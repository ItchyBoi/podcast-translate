"""Pink-tinted copy of the show artwork, so the German feed is easy to tell apart from the original."""
import subprocess

from . import config, source

ART = config.ROOT / "artwork.jpg"
ART_URL = f"https://raw.githubusercontent.com/{config.REPO}/{config.BRANCH}/artwork.jpg"
# 30% pink (#FF5FA8) over the original
TINT = ("geq=r='r(X,Y)*0.70+255*0.30':g='g(X,Y)*0.70+95*0.30':b='b(X,Y)*0.70+168*0.30',"
        "scale='max(1400,iw)':'max(1400,ih)'")


def ensure(show_image_url: str) -> str:
    if not ART.exists() and show_image_url:
        raw = config.WORK_DIR / "artwork_src"
        config.WORK_DIR.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(source._get(show_image_url))
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), "-vf", TINT, "-q:v", "2",
                        "-frames:v", "1", str(ART)], check=True)
        print("[artwork] created pink artwork")
    return ART_URL if ART.exists() else show_image_url
