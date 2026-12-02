import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

JOBS_DIR = ROOT / "jobs"
ASSETS_DIR = ROOT / "assets"
RUNTIME_DIR = ROOT / "runtime"
PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
MODELS_DIR = ROOT / "models"

# ---- LLM (DeepSeek, OpenAI-compatible) ----
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
MODEL_PLANNER = os.getenv("MODEL_PLANNER", "deepseek-chat")      # or deepseek-reasoner
MODEL_FACTCHECK = os.getenv("MODEL_FACTCHECK", "deepseek-chat")
MODEL_SCENE = os.getenv("MODEL_SCENE", "deepseek-chat")
MODEL_REPAIR = os.getenv("MODEL_REPAIR", "deepseek-chat")
LLM_MAX_CONCURRENCY = int(os.getenv("LLM_MAX_CONCURRENCY", "8"))
# USD per 1M tokens: (cache-hit input, cache-miss input, output). Check api-docs.deepseek.com/quick_start/pricing
PRICES = {
    "deepseek-chat": (0.028, 0.28, 0.42),
    "deepseek-reasoner": (0.028, 0.28, 0.42),
}

# ---- TTS ----
TTS_ENGINE = os.getenv("TTS_ENGINE", "kokoro")
KOKORO_MODEL = Path(os.getenv("KOKORO_MODEL", MODELS_DIR / "kokoro-v1.0.onnx"))
KOKORO_VOICES = Path(os.getenv("KOKORO_VOICES", MODELS_DIR / "voices-v1.0.bin"))
VOICE_NARRATOR = os.getenv("VOICE_NARRATOR", "af_heart")
VOICE_A = os.getenv("VOICE_A", "af_heart")
VOICE_B = os.getenv("VOICE_B", "am_michael")
TTS_SPEED = float(os.getenv("TTS_SPEED", "1.05"))

# ---- video ----
W, H, FPS = 1280, 720, 30
RENDER_WORKERS = int(os.getenv("RENDER_WORKERS", str(os.cpu_count() or 4)))
JPEG_QUALITY = 92
MAX_REPAIR_ROUNDS = 3


def ffmpeg_exe() -> str:
    import shutil
    exe = os.getenv("FFMPEG") or shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


# ---- optional asset upgrade layer (off by default; when off, output is unchanged) ----
def _flag(name, default="false"):
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


ASSET_UPGRADE = _flag("ASSET_UPGRADE")
# "code" (default): diagrams are drawn in code. "library_only": physical objects must come from the external
# SVG libraries (respecting ASSET_SOURCES); code only draws arrows/labels/flows/graphs, and draws an object
# itself only when the library has no usable picture of it.
ASSET_MODE = os.getenv("ASSET_MODE", "code").strip().lower()
# how library pictures are restyled: "rich" (keep shading + lighting/rim/shadow) or "flat" (exact theme palette)
RESTYLE_STYLE = os.getenv("RESTYLE_STYLE", "rich").strip().lower()
ASSET_INDEX_DIR = ROOT / "asset_index"
MANUAL_SOURCES_DIR = ROOT / "manual_sources"
ALLOW_SHARE_ALIKE = _flag("ALLOW_SHARE_ALIKE")
# which indexed sources the upgrade layer may use, e.g. "bioicons,togotv". Empty = all of
# iconify, bioicons, togotv, wikimedia, manual. A single Iconify set is written "iconify:<set>", e.g. "iconify:fluent-emoji-flat".
ASSET_SOURCES = [x.strip().lower() for x in os.getenv("ASSET_SOURCES", "").split(",") if x.strip()]          # CC-BY-SA assets are excluded unless true
EMBED_MODEL = os.getenv("EMBED_MODEL", "minishlab/potion-base-8M")
MODEL_UPGRADE = os.getenv("MODEL_UPGRADE", "deepseek-chat")
CREDITS_SECONDS = float(os.getenv("CREDITS_SECONDS", "3.0"))
# permissive licences accepted into the index (SPDX-style ids after normalisation)
PERMISSIVE = ("MIT", "Apache-2.0", "CC0-1.0", "PD", "ISC", "OFL-1.1", "BSD", "Unlicense", "Attribution")
# Iconify: only illustrative sets by default (mono UI glyph sets are rarely better than a schematic)
ICONIFY_CATEGORIES = [c.strip() for c in os.getenv("ICONIFY_CATEGORIES", "Emoji,Thematic,UI Multicolor,High Detail,High Detail Multicolor").split(",") if c.strip()]
ICONIFY_EXCLUDE_PREFIXES = [c.strip() for c in os.getenv("ICONIFY_EXCLUDE_PREFIXES", "withicons-").split(",") if c.strip()]
WIKIMEDIA_CATEGORIES = [c.strip() for c in os.getenv("WIKIMEDIA_CATEGORIES", "|".join([
    "Electric battery diagrams", "SVG battery icons", "Electrochemical cells", "Internal combustion engine diagrams",
    "Four-stroke cycle", "Simple machines", "SVG gears", "SVG electrical circuits", "SVG Laboratory equipment",
    "SVG laboratory glassware icons", "Distillation", "SVG human anatomy", "SVG heart", "SVG cell biology",
    "SVG cell anatomy", "SVG cell diagrams", "Plain black SVG astronomy icons", "SVG planets", "Solar System diagrams",
])).split("|") if c.strip()]
WIKIMEDIA_MAX_PER_CATEGORY = int(os.getenv("WIKIMEDIA_MAX_PER_CATEGORY", "150"))
WIKIMEDIA_MAX_BYTES = int(os.getenv("WIKIMEDIA_MAX_BYTES", str(1_500_000)))
# Wikimedia's User-Agent policy asks for contact info and throttles anonymous clients heavily.
# Set WIKIMEDIA_CONTACT (an email or URL of yours) in .env for a much faster crawl. Nothing is sent unless you set it.
HTTP_USER_AGENT = "edinsta-asset-indexer/0.1 (" + (os.getenv("WIKIMEDIA_CONTACT") or "local educational video tool") + ")"
