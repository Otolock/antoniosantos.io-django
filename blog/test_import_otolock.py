import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase
from PIL import Image

from .models import Note, Post, PostMedia


class ImportOtolockTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.content = root / "content"
        media = self.settings(MEDIA_ROOT=root / "media")
        media.enable()
        self.addCleanup(media.disable)

        self.write(
            "blog/but the steak.md",
            "title: Steak\ndate: 2026-10-05T19:45:00-04:00\ntags: ai",
            "[Old](https://antoniosantos.io/learning-with-ai/) claim.[^1]\n\n"
            "[^1]: Source - https://example.com/study",
        )
        self.write(
            "links/fun.md",
            'title: Fun\ndate: 2026-10-01T11:25:00-04:00\nlink: "https://example.com/fun"',
            "A blast.",
        )
        self.write("notes/one.md", "date: 2026-10-23T12:07:00-04:00", "A note.")
        self.write(
            "photos/beach/index.md",
            "date: 2026-10-22T17:05:00-04:00\nphotos:\n  - src: ./beach.jpg\n    alt: Beach",
            "Caption.",
        )
        Image.new("RGB", (3000, 1500)).save(self.content / "photos/beach/beach.jpg")

    def write(self, name, front_matter, body):
        path = self.content / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\n{front_matter}\n---\n{body}\n")

    def run_import(self, *args):
        call_command("import_otolock", str(self.content), *args, stdout=StringIO())

    def test_imports_every_content_type_once(self):
        self.run_import()
        self.run_import()

        self.assertEqual(Post.objects.count(), 2)
        self.assertEqual(Note.objects.count(), 2)
        self.assertEqual(PostMedia.objects.count(), 1)

        steak = Post.objects.get(slug="but-the-steak")
        self.assertIn("[Old](/learning-with-ai/)", steak.body)
        self.assertIn('href="https://example.com/study"', steak.body_html)
        self.assertEqual([tag.name for tag in steak.tags.all()], ["ai"])
        self.assertTrue(
            Post.objects.get(slug="fun").body.startswith(
                "[https://example.com/fun](https://example.com/fun)"
            )
        )

        media = PostMedia.objects.get()
        photo = Note.objects.get(slug="note-2026-10-22-1705")
        self.assertIn(f"![Beach]({media.file.url})", photo.body)
        with Image.open(media.file.path) as image:
            self.assertEqual(image.size, (2000, 1000))

    def test_dry_run_writes_nothing(self):
        self.run_import("--dry-run")

        self.assertFalse(Post.objects.exists())
        self.assertFalse(Note.objects.exists())
        self.assertFalse(PostMedia.objects.exists())
