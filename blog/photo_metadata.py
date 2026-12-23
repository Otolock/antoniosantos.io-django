"""Remove location and camera metadata from photos before they are published.

Only the orientation tag and colour profile are kept. Photos with nothing to
remove are left byte-for-byte as they were, so running this twice is safe.
Images that cannot be cleaned are rejected. Other files, such as PDFs and
videos, are left alone and keep whatever metadata they have.
"""

import io
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, JpegImagePlugin, UnidentifiedImageError


ORIENTATION = 0x0112
METADATA_KEYS = ("exif", "xmp", "XML:com.adobe.xmp", "comment", "photoshop")
FORMATS = {"AVIF", "GIF", "JPEG", "MPO", "PNG", "WEBP"}
IMAGE_EXTENSIONS = {
    ".avif", ".bmp", ".dng", ".gif", ".heic", ".heif", ".jpeg", ".jpg",
    ".jxl", ".png", ".tif", ".tiff", ".webp",
}
# Brands of the HEIF family, which Pillow cannot open without a plugin.
HEIF_BRANDS = {
    b"avif", b"avis", b"heic", b"heim", b"heis", b"heix", b"hevc", b"mif1",
    b"msf1",
}
UNSUPPORTED = "Use an AVIF, GIF, JPEG, PNG, or WebP image."


def stripped_image(data, name):
    """Return a clean copy of the image, or None if it needs no change."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in FORMATS:
                raise ValidationError(UNSUPPORTED)
            if not _has_metadata(image):
                return None
            return _save_without_metadata(image, data)
    except UnidentifiedImageError:
        if Path(name).suffix.lower() in IMAGE_EXTENSIONS or _is_heif(data):
            raise ValidationError(UNSUPPORTED)
        return None
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise ValidationError(
            "Could not remove the metadata from this image."
        ) from error


def stripped_upload(field_file):
    """Return a replacement for a not-yet-saved upload, or None."""
    if not field_file or field_file._committed:
        return None

    upload = field_file.file
    upload.seek(0)
    data = stripped_image(upload.read(), field_file.name)
    upload.seek(0)
    return None if data is None else ContentFile(data, name=field_file.name)


def _is_heif(data):
    if data[4:8] != b"ftyp":
        return False
    size = int.from_bytes(data[:4], "big")
    brands = [data[8:12], *(data[i : i + 4] for i in range(16, min(size, 256), 4))]
    return any(brand in HEIF_BRANDS for brand in brands)


def _has_metadata(image):
    # PNG text chunks can follow the pixels, so decode before looking.
    image.load()
    return (
        image.format == "MPO"
        or any(tag != ORIENTATION for tag in image.getexif())
        or any(key in image.info for key in METADATA_KEYS if key != "exif")
        or bool(getattr(image, "text", None))
    )


def _save_without_metadata(image, data):
    # An MPO is a JPEG with extra frames; only the main photo is kept.
    image_format = "JPEG" if image.format == "MPO" else image.format
    orientation = image.getexif().get(ORIENTATION)
    exif = Image.Exif()
    if orientation:
        exif[ORIENTATION] = orientation

    options = {"icc_profile": image.info.get("icc_profile")}
    if orientation:
        options["exif"] = exif.tobytes()
    if image_format == "JPEG":
        # Reuse the original compression settings to avoid visible loss.
        options["qtables"] = image.quantization
        options["subsampling"] = JpegImagePlugin.get_sampling(image)
    elif image_format == "WEBP":
        options["lossless"] = b"VP8L" in data
        options["quality"] = 95
    elif image_format == "AVIF":
        options["quality"] = 90
    if image.format != "MPO" and getattr(image, "is_animated", False):
        options["save_all"] = True

    for key in METADATA_KEYS:
        image.info.pop(key, None)

    buffer = io.BytesIO()
    image.save(buffer, format=image_format, **options)
    return buffer.getvalue()
