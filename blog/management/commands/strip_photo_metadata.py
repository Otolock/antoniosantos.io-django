"""Remove metadata from photos that were stored before uploads were cleaned."""

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError

from birdex.models import SightingPhoto
from blog.models import PostMedia
from blog.photo_metadata import stripped_image


class Command(BaseCommand):
    help = "Report stored photos that carry metadata; --apply rewrites them."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Overwrite the stored files. Without this, nothing is changed.",
        )

    def handle(self, *args, apply, **options):
        files = [
            *(media.file for media in PostMedia.objects.all()),
            *(photo.image for photo in SightingPhoto.objects.all()),
        ]
        found = failed = 0
        for field_file in files:
            storage, name = field_file.storage, field_file.name
            try:
                with storage.open(name, "rb") as stored:
                    data = stripped_image(stored.read(), name)
                if data is None:
                    continue
                if apply:
                    _overwrite(storage, name, data)
            except (OSError, ValidationError) as error:
                failed += 1
                self.stderr.write(f"failed  {name}: {error}")
                continue
            found += 1
            self.stdout.write(f"{'cleaned' if apply else 'found  '} {name}")

        verb = "Cleaned" if apply else "Would clean"
        self.stdout.write(f"{verb} {found} of {len(files)} files.")
        if failed:
            raise CommandError(f"{failed} files could not be processed.")


def _overwrite(storage, name, data):
    # The URL must not change. Storage that renames on collision is written
    # in place; R2 is configured to overwrite.
    if getattr(storage, "file_overwrite", False):
        storage.save(name, ContentFile(data))
    else:
        with storage.open(name, "wb") as stored:
            stored.write(data)
