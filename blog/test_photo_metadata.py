import io
import tempfile

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import PostMedia
from .photo_metadata import stripped_image


ORIENTATION = 0x0112
GPS = 0x8825
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}


def photo(image_format="JPEG", **options):
    exif = Image.Exif()
    exif[ORIENTATION] = 6
    exif[0x010F] = "Camera maker"
    exif.get_ifd(GPS)[1] = "N"
    buffer = io.BytesIO()
    Image.new("RGB", (8, 4), "red").save(
        buffer, image_format, exif=exif.tobytes(), **options
    )
    return buffer.getvalue()


def tags(data):
    with Image.open(io.BytesIO(data)) as image:
        return dict(image.getexif()), image.info


class StrippedImageTests(SimpleTestCase):
    def test_removes_location_from_every_accepted_format(self):
        for image_format in ("JPEG", "PNG", "WEBP", "AVIF"):
            with self.subTest(image_format):
                cleaned = stripped_image(photo(image_format), "a")

                exif, info = tags(cleaned)
                self.assertNotIn(GPS, exif)
                self.assertNotIn(0x010F, exif)
                self.assertNotIn("xmp", info)
                self.assertIsNone(stripped_image(cleaned, "a"))

    def test_keeps_orientation(self):
        exif, _ = tags(stripped_image(photo(), "a.jpg"))

        self.assertEqual(exif, {ORIENTATION: 6})

    def test_removes_xmp_and_comments(self):
        cleaned = stripped_image(
            photo(xmp=b"<x>18.46,-66.10</x>", comment=b"home"), "a.jpg"
        )

        self.assertNotIn(b"18.46", cleaned)
        self.assertNotIn(b"home", cleaned)

    def test_keeps_animation(self):
        frames = [Image.new("RGB", (4, 4), colour) for colour in ("red", "blue")]
        buffer = io.BytesIO()
        frames[0].save(
            buffer,
            "GIF",
            save_all=True,
            append_images=frames[1:],
            comment=b"home",
        )

        cleaned = stripped_image(buffer.getvalue(), "a.gif")

        with Image.open(io.BytesIO(cleaned)) as image:
            self.assertEqual(image.n_frames, 2)
            self.assertNotIn("comment", image.info)

    def test_leaves_other_files_alone(self):
        self.assertIsNone(stripped_image(b"%PDF-1.7 not an image", "a.pdf"))
        video = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42"
        self.assertIsNone(stripped_image(video, "a.mp4"))

    def test_rejects_images_it_cannot_clean(self):
        heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
        uploads = {
            "HEIC": (heic, "a.heic"),
            "renamed HEIC": (heic, "a.pdf"),
            "broken JPEG": (b"not a jpeg", "a.jpg"),
            "BMP": (photo("BMP"), "a.bmp"),
            "TIFF": (photo("TIFF"), "a.pdf"),
        }

        for label, (data, name) in uploads.items():
            with self.subTest(label), self.assertRaises(ValidationError):
                stripped_image(data, name)


@override_settings(STORAGES=STORAGES)
class StoredPhotoTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = override_settings(MEDIA_ROOT=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)

    def stored_exif(self, media):
        with media.file.open("rb") as stored:
            return tags(stored.read())[0]

    def test_admin_and_composer_uploads_are_cleaned(self):
        self.client.force_login(
            get_user_model().objects.create_superuser(
                username="admin", email="admin@example.com", password="password"
            )
        )
        uploads = {
            "admin:blog_postmedia_add": ("file", {"title": "Admin"}),
            "admin:blog_postmedia_composer_upload": ("files", {}),
        }

        for url, (field, data) in uploads.items():
            with self.subTest(url):
                upload = SimpleUploadedFile("a.jpg", photo(), "image/jpeg")
                self.client.post(reverse(url), {**data, field: upload})

                media = PostMedia.objects.order_by("-pk").first()
                self.assertEqual(self.stored_exif(media), {ORIENTATION: 6})

        self.assertEqual(PostMedia.objects.count(), 2)

    def test_command_changes_nothing_until_applied(self):
        media = PostMedia.objects.create(title="Old")
        # Bypass the upload cleaning to imitate a file stored before it.
        media.file.save("old.jpg", ContentFile(photo()))
        name = media.file.name

        call_command("strip_photo_metadata", stdout=io.StringIO())
        self.assertIn(GPS, self.stored_exif(media))

        call_command("strip_photo_metadata", "--apply", stdout=io.StringIO())
        media.refresh_from_db()
        self.assertEqual(media.file.name, name)
        self.assertEqual(self.stored_exif(media), {ORIENTATION: 6})
