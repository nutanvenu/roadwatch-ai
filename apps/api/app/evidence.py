import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError
from starlette import status

from .config import get_settings
from .errors import ApiError

ALLOWED_TYPES = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


@dataclass(frozen=True)
class ProcessedImage:
    mime_type: str
    extension: str
    original: bytes
    original_sha256: str
    derivative: bytes
    derivative_sha256: str
    preview: bytes
    perceptual_hash: str
    width: int
    height: int


def sniff_mime(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _reject(
    code: str, message: str, http_status: int = status.HTTP_422_UNPROCESSABLE_ENTITY
) -> ApiError:
    return ApiError(http_status, code, message, [{"field": "file", "message": message}])


def average_hash(image: Image.Image) -> str:
    small = image.convert("L").resize((8, 8), Image.Resampling.LANCZOS)
    pixels = list(small.getdata())
    mean = sum(pixels) / len(pixels)
    bits = "".join("1" if pixel > mean else "0" for pixel in pixels)
    return f"{int(bits, 2):016x}"


def hamming(left: str, right: str) -> int:
    return bin(int(left, 16) ^ int(right, 16)).count("1")


def _encode(image: Image.Image, fmt: str) -> bytes:
    buffer = io.BytesIO()
    clean = image.convert("RGB") if fmt == "JPEG" else image
    # Re-encoding from pixel data without exif/xmp arguments drops EXIF, XMP and GPS metadata.
    if fmt == "PNG":
        clean.save(buffer, format=fmt)
    else:
        clean.save(buffer, format=fmt, quality=85)
    return buffer.getvalue()


def process_upload(data: bytes, declared_type: str | None) -> ProcessedImage:
    settings = get_settings()
    if len(data) == 0:
        raise _reject("EMPTY_FILE", "The uploaded file is empty")
    if len(data) > settings.max_upload_bytes:
        raise _reject(
            "FILE_TOO_LARGE",
            f"Files must be {settings.max_upload_bytes // (1024 * 1024)} MB or smaller",
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )
    declared = (declared_type or "").split(";")[0].strip().lower()
    if declared not in ALLOWED_TYPES:
        raise _reject(
            "UNSUPPORTED_MEDIA_TYPE",
            "Only JPEG, PNG or WebP images are accepted",
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        )
    sniffed = sniff_mime(data)
    if sniffed != declared:
        raise _reject(
            "MIME_SIGNATURE_MISMATCH",
            "The file contents do not match the declared image type",
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        )
    Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise _reject("CORRUPT_IMAGE", "The image could not be read") from exc
    if image.format != ALLOWED_TYPES[declared]:
        raise _reject(
            "MIME_SIGNATURE_MISMATCH",
            "The file contents do not match the declared image type",
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        )
    fmt = ALLOWED_TYPES[declared]
    oriented = ImageOps.exif_transpose(image)
    if oriented.mode not in ("RGB", "RGBA", "L"):
        oriented = oriented.convert("RGB")
    working = oriented.copy()
    working.thumbnail((1600, 1600))
    derivative = _encode(working, fmt)
    preview_image = oriented.convert("RGB")
    preview_image.thumbnail((480, 480))
    preview_image = preview_image.filter(ImageFilter.GaussianBlur(radius=10))
    preview = _encode(preview_image, "JPEG")
    return ProcessedImage(
        mime_type=declared,
        extension=_EXTENSIONS[declared],
        original=data,
        original_sha256=hashlib.sha256(data).hexdigest(),
        derivative=derivative,
        derivative_sha256=hashlib.sha256(derivative).hexdigest(),
        preview=preview,
        perceptual_hash=average_hash(oriented),
        width=oriented.width,
        height=oriented.height,
    )
