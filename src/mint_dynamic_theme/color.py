import colorsys
import logging
from functools import lru_cache
from pathlib import Path
from typing import Optional, Tuple

from .config import CONFIG_PATHS

log = logging.getLogger("mint-dynamic-theme")

try:
    from colorthief import ColorThief

    COLORTHIEF_AVAILABLE = True
except ImportError:
    COLORTHIEF_AVAILABLE = False
    log.error("ColorThief not installed.")

# Thresholds
MIN_LIGHTNESS_THRESHOLD = 0.12
MAX_LIGHTNESS_THRESHOLD = 0.88
MIN_SATURATION_GRAYSCALE = 0.08
HIGH_SATURATION_THRESHOLD = 0.3
SAND_LIGHTNESS_THRESHOLD = 0.75
YELLOW_TO_SAND_LIGHTNESS = 0.8
ORANGE_TO_BROWN_LIGHTNESS = 0.3
BLUE_TO_NAVY_LIGHTNESS = 0.25


@lru_cache(maxsize=int(CONFIG_PATHS["cache_size"]))
def _get_dominant_color_cached(
    real_path: str, mtime_ns: int, size: int, resize_max: int
) -> Optional[Tuple[int, int, int]]:
    """Extracts the dominant color.

    The cache key includes the file's real path, modification time and size,
    so replacing the image behind the same path invalidates the cached value.
    """
    if not COLORTHIEF_AVAILABLE:
        return None

    try:
        import io

        from PIL import Image

        # Open image
        img = Image.open(real_path)

        # Fallback for different Pillow versions for LANCZOS filter
        resample_filter = getattr(Image, "Resampling", None)
        if resample_filter is not None:
            filter_type = resample_filter.LANCZOS
        else:
            filter_type = getattr(Image, "LANCZOS", getattr(Image, "ANTIALIAS", 1))

        # Resize maintaining aspect ratio
        img.thumbnail((resize_max, resize_max), filter_type)

        # Save to in-memory bytes stream
        img_bytes = io.BytesIO()
        img.save(img_bytes, format="PNG")
        img_bytes.seek(0)

        # Extract color
        color_thief = ColorThief(img_bytes)
        # Since the image is already small (300x300 max), quality=1 is extremely fast
        # and gives the absolute highest precision.
        color = color_thief.get_color(quality=1)

        if not isinstance(color, (tuple, list)) or len(color) != 3:
            return None

        return (int(color[0]), int(color[1]), int(color[2]))

    except Exception as e:
        log.error(f"Error extracting color from {real_path}: {e}")
        return None


class ColorService:
    @staticmethod
    def get_dominant_color(
        path: str, resize_max: Optional[int] = None
    ) -> Optional[Tuple[int, int, int]]:
        """
        Extracts dominant color from image.
        Optimized by physically resizing image using Pillow with high-quality LANCZOS filter
        to maintain maximum precision while consuming minimal RAM/CPU.

        The cache is invalidated when the file's mtime or size changes.
        """
        file_path = Path(path).expanduser()
        if not file_path.exists() or not file_path.is_file():
            log.error(f"Invalid file: {path}")
            return None

        if resize_max is None:
            resize_max = int(CONFIG_PATHS["color_quality"])

        try:
            stat = file_path.stat()
            real_path = str(file_path.resolve())
        except OSError as e:
            log.error(f"Could not stat image {path}: {e}")
            return None

        return _get_dominant_color_cached(
            real_path, stat.st_mtime_ns, stat.st_size, int(resize_max)
        )

    @staticmethod
    def clear_cache() -> None:
        """Clears the color cache (mainly for tests and config reloads)."""
        _get_dominant_color_cached.cache_clear()

    @staticmethod
    def rgb_to_hsl(r: int, g: int, b: int) -> Tuple[float, float, float]:
        # colorsys.rgb_to_hls returns (h, l, s) where h,l,s are 0-1
        # We need h in 0-360, s, l in 0-1
        h, lightness, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
        return h * 360, s, lightness

    @staticmethod
    def get_theme_name_for_color(r: int, g: int, b: int) -> str:
        h, s, lightness = ColorService.rgb_to_hsl(r, g, b)

        # Grayscale / Low Saturation
        if lightness < MIN_LIGHTNESS_THRESHOLD:
            return "Grey"
        if s < MIN_SATURATION_GRAYSCALE:
            return "Sand" if lightness > SAND_LIGHTNESS_THRESHOLD else "Grey"

        # High Brightness & Saturation
        if (
            lightness > MAX_LIGHTNESS_THRESHOLD
            and s > HIGH_SATURATION_THRESHOLD
            and not (160 <= h <= 260)
        ):
            return "Sand"

        color_ranges = [
            (350, 360, "Pink"),
            (330, 350, "Pink"),
            (300, 330, "Purple"),
            (260, 280, "Navy"),
            (240, 260, "Blue"),
            (220, 240, "Blue"),
            (200, 220, "Aqua"),
            (185, 200, "Teal"),
            (165, 185, "Cyan"),
            (140, 165, "Green"),
            (100, 140, "Green"),
            (80, 100, "Green"),
            (65, 80, "Yellow"),
            (55, 65, "Yellow"),
            (45, 55, "Orange"),
            (35, 45, "Orange"),
            (20, 35, "Red"),
            (0, 20, "Red"),
        ]

        for start, end, name in color_ranges:
            if start <= h < end:
                if name == "Yellow" and lightness > YELLOW_TO_SAND_LIGHTNESS:
                    return "Sand"
                if name == "Orange" and lightness < ORANGE_TO_BROWN_LIGHTNESS:
                    return "Sand"
                if name == "Blue" and lightness < BLUE_TO_NAVY_LIGHTNESS:
                    return "Navy"
                return name

        return "Green"
