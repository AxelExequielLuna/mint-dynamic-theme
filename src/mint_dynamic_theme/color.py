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


def _prepare_image_bytes(real_path: str, resize_max: int):
    """Decodes and resizes an image into an in-memory PNG buffer."""
    import io

    from PIL import Image

    img = Image.open(real_path)

    # Fallback for different Pillow versions for LANCZOS filter
    resample_filter = getattr(Image, "Resampling", None)
    if resample_filter is not None:
        filter_type = resample_filter.LANCZOS
    else:
        filter_type = getattr(Image, "LANCZOS", getattr(Image, "ANTIALIAS", 1))

    # Resize maintaining aspect ratio
    img.thumbnail((resize_max, resize_max), filter_type)

    img_bytes = io.BytesIO()
    img.save(img_bytes, format="PNG")
    img_bytes.seek(0)
    return img_bytes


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
        color_thief = ColorThief(_prepare_image_bytes(real_path, resize_max))
        # Since the image is already small (300x300 max), quality=1 is extremely fast
        # and gives the absolute highest precision.
        color = color_thief.get_color(quality=1)

        if not isinstance(color, (tuple, list)) or len(color) != 3:
            return None

        return (int(color[0]), int(color[1]), int(color[2]))

    except Exception as e:
        log.error(f"Error extracting color from {real_path}: {e}")
        return None


@lru_cache(maxsize=int(CONFIG_PATHS["cache_size"]))
def _get_palette_cached(
    real_path: str, mtime_ns: int, size: int, resize_max: int, color_count: int
) -> Tuple[Tuple[int, int, int], ...]:
    if not COLORTHIEF_AVAILABLE:
        return ()
    try:
        color_thief = ColorThief(_prepare_image_bytes(real_path, resize_max))
        palette = color_thief.get_palette(color_count=color_count, quality=1)
        return tuple(
            (int(c[0]), int(c[1]), int(c[2]))
            for c in palette
            if isinstance(c, (tuple, list)) and len(c) == 3
        )
    except Exception as e:
        log.error(f"Error extracting palette from {real_path}: {e}")
        return ()


def _vibrant_score(color: Tuple[int, int, int]) -> float:
    h, s, lightness = ColorService.rgb_to_hsl(*color)
    if lightness < 0.15 or lightness > 0.9:
        return -1.0
    # Prefer saturated colors that are neither too dark nor too bright.
    return s * (1.0 - abs(lightness - 0.5) * 1.2)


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
    def get_palette(
        path: str, color_count: int = 8, resize_max: Optional[int] = None
    ) -> Tuple[Tuple[int, int, int], ...]:
        """Returns a palette of dominant colors for an image."""
        file_path = Path(path).expanduser()
        if not file_path.exists() or not file_path.is_file():
            log.error(f"Invalid file: {path}")
            return ()

        if resize_max is None:
            resize_max = int(CONFIG_PATHS["color_quality"])

        try:
            stat = file_path.stat()
            real_path = str(file_path.resolve())
        except OSError as e:
            log.error(f"Could not stat image {path}: {e}")
            return ()

        return _get_palette_cached(
            real_path,
            stat.st_mtime_ns,
            stat.st_size,
            int(resize_max),
            max(2, min(16, int(color_count))),
        )

    @staticmethod
    def get_vibrant_color(
        path: str, resize_max: Optional[int] = None
    ) -> Optional[Tuple[int, int, int]]:
        """Picks the most vivid color from the palette.

        Falls back to the dominant color when no palette entry is suitable.
        """
        palette = ColorService.get_palette(path, resize_max=resize_max)
        if not palette:
            return ColorService.get_dominant_color(path, resize_max=resize_max)

        best = max(palette, key=_vibrant_score)
        if _vibrant_score(best) < 0:
            return ColorService.get_dominant_color(path, resize_max=resize_max)
        return best

    @staticmethod
    def get_rgb_for_image(
        path: str, color_mode: Optional[str] = None, resize_max: Optional[int] = None
    ) -> Optional[Tuple[int, int, int]]:
        """Returns the RGB color for an image using the configured strategy."""
        mode = (color_mode or "dominant").lower()
        if mode == "vibrant":
            return ColorService.get_vibrant_color(path, resize_max=resize_max)
        return ColorService.get_dominant_color(path, resize_max=resize_max)

    @staticmethod
    def get_color_name_for_image(
        path: str, color_mode: Optional[str] = None, resize_max: Optional[int] = None
    ) -> Optional[str]:
        """Extracts the RGB color for an image and maps it to a theme color."""
        rgb = ColorService.get_rgb_for_image(
            path, color_mode=color_mode, resize_max=resize_max
        )
        if not rgb:
            return None
        return ColorService.get_theme_name_for_color(*rgb)

    @staticmethod
    def clear_cache() -> None:
        """Clears the color caches (mainly for tests and config reloads)."""
        _get_dominant_color_cached.cache_clear()
        _get_palette_cached.cache_clear()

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
            (280, 330, "Purple"),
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
                    return "Brown"
                if name == "Blue" and lightness < BLUE_TO_NAVY_LIGHTNESS:
                    return "Navy"
                return name

        return "Green"
