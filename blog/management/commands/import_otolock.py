"""Import the content of the Eleventy otolock.net site as posts and notes.

Blog posts and links become posts; notes and photo posts become notes.
Anything already imported is skipped, so it is safe to run more than once and
never overwrites later edits. Webmentions are not sent.
"""

import datetime
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from PIL import Image, ImageOps

from blog.models import Note, Post, PostMedia, Tag


MAX_IMAGE_SIDE = 2000
FRONT_MATTER_RE = re.compile(r"\A---\n(.*?)\n---\n?(.*)\Z", re.DOTALL)
LOCAL_IMAGE_RE = re.compile(r"!\[(?P<alt>[^\]]*)\]\(\./(?P<name>[^)]+)\)")
# Links to old posts, which would break if antoniosantos.io lapses.
OLD_SITE_LINK_RE = re.compile(
    r"\]\(https?://(?:www\.)?antoniosantos\.io(?:/posts?)?(/[^)\s]+)\)"
)
# Eleventy linked bare URLs; Python-Markdown needs them in angle brackets.
FOOTNOTE_RE = re.compile(r"^\[\^[^\]]+\]:.*$", re.MULTILINE)
BARE_URL_RE = re.compile(r"(?<![<(\[])https?://[^\s<>()\[\]]+")


@dataclass
class Entry:
    source: Path
    model: type
    published_at: datetime.datetime
    status: str
    body: str
    tags: list
    slug: str = ""
    fields: dict = field(default_factory=dict)
    # (filename, alt text) for each image stored beside the Markdown file.
    images: list = field(default_factory=list)


class Command(BaseCommand):
    help = "Import posts, links, notes and photos from the otolock.net repository."

    def add_arguments(self, parser):
        parser.add_argument("content_dir", help="The Eleventy content/ directory.")
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be imported without writing anything.",
        )

    def handle(self, *args, content_dir, dry_run, **options):
        root = Path(content_dir)
        if not (root / "blog").is_dir():
            raise CommandError(f"{root} has no blog/ directory.")

        # Read everything first, so a bad file stops the run before any writes.
        entries = [
            read_entry(path, kind)
            for kind in ("blog", "links", "notes", "photos")
            for path in sorted((root / kind).rglob("*.md"))
        ]

        created = 0
        with transaction.atomic():
            for entry in sorted(entries, key=lambda item: item.published_at):
                name = f"{entry.model.__name__.lower()} from {entry.source.relative_to(root)}"
                if already_imported(entry):
                    self.stdout.write(f"skip    {name} (already exists)")
                    continue
                if not dry_run:
                    save_entry(entry)
                created += 1
                self.stdout.write(f"import  {name}")

        verb = "Would import" if dry_run else "Imported"
        self.stdout.write(self.style.SUCCESS(f"{verb} {created} of {len(entries)}."))


def read_entry(path, kind):
    match = FRONT_MATTER_RE.match(path.read_text(encoding="utf-8"))
    if not match:
        raise CommandError(f"{path} has no front matter.")
    data = yaml.safe_load(match.group(1)) or {}
    body = clean_body(match.group(2))
    stem = path.parent.name if path.stem == "index" else path.stem

    tags = data.get("tags") or []
    entry = Entry(
        source=path,
        model=Post if kind in ("blog", "links") else Note,
        published_at=parse_date(data.get("date"), path),
        status="draft" if data.get("draft") else "published",
        body=body,
        tags=[tags] if isinstance(tags, str) else [str(tag) for tag in tags],
    )

    if entry.model is Post:
        entry.slug = slugify(stem)
        entry.fields = {
            "title": data["title"],
            "description": data.get("description", "").strip(),
            "reply_to_url": data.get("inReplyTo", ""),
            "reply_to_title": data.get("inReplyToTitle", ""),
        }
        if data.get("link"):
            label = data.get("linkTitle") or data["link"]
            entry.body = f"[{label}]({data['link']})\n\n{entry.body}"

    photos = data.get("photos") or []
    if photos:
        figures = "\n\n".join(
            f"![{photo.get('alt', '')}]({photo['src']})" for photo in photos
        )
        entry.body = f"{figures}\n\n{entry.body}".strip()

    for image in LOCAL_IMAGE_RE.finditer(entry.body):
        if not (path.parent / image["name"]).is_file():
            raise CommandError(f"{path} refers to a missing image: {image['name']}")
        entry.images.append((image["name"], image["alt"]))

    return entry


def clean_body(body):
    body = OLD_SITE_LINK_RE.sub(r"](\1)", body.strip())
    return FOOTNOTE_RE.sub(
        lambda line: BARE_URL_RE.sub(r"<\g<0>>", line.group(0)), body
    )


def parse_date(value, path):
    if isinstance(value, datetime.datetime):
        parsed = value
    elif isinstance(value, datetime.date):
        parsed = datetime.datetime.combine(value, datetime.time.min)
    else:
        raise CommandError(f"{path} has no usable date.")
    return timezone.make_aware(parsed) if timezone.is_naive(parsed) else parsed


def already_imported(entry):
    if entry.model is Post:
        return Post.objects.filter(slug=entry.slug).exists()
    # Notes have no title or filename slug, so the publish time identifies them.
    return Note.objects.filter(published_at=entry.published_at).exists()


def save_entry(entry):
    body = entry.body
    for name, alt in entry.images:
        media = save_image(entry.source.parent / name, alt)
        body = body.replace(f"](./{name})", f"]({media.file.url})")

    item = entry.model(
        body=body,
        status=entry.status,
        published_at=entry.published_at,
        slug=entry.slug,
        **entry.fields,
    )
    try:
        item.full_clean(exclude=["slug"] if entry.model is Note else None)
    except ValidationError as error:
        raise CommandError(f"{entry.source}: {error}") from error
    item.save()
    item.tags.set([get_tag(name) for name in entry.tags])


def get_tag(name):
    slug = slugify(name)
    return Tag.objects.filter(slug=slug).first() or Tag.objects.create(
        name=name, slug=slug
    )


def save_image(path, alt):
    """Store a resized copy without camera metadata, as Eleventy served it."""
    with Image.open(path) as original:
        image_format = original.format
        image = ImageOps.exif_transpose(original)
        image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        buffer = io.BytesIO()
        options = {"quality": 85} if image_format in {"JPEG", "WEBP"} else {}
        image.save(
            buffer,
            format=image_format,
            icc_profile=original.info.get("icc_profile"),
            exif=b"",
            **options,
        )

    return PostMedia.objects.create(
        title=(alt or path.stem)[:200],
        alt_text=alt[:200],
        file=ContentFile(buffer.getvalue(), name=path.name),
    )
