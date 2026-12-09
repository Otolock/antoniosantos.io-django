from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from webmentions.models import Webmention

from .models import Note, Post
from .tests import TEST_STORAGES


class FeedStartTests(TestCase):
    def test_feeds_leave_out_items_published_before_the_start(self):
        now = timezone.now()
        for slug, age in (("old", 10), ("new", 1)):
            published_at = now - timedelta(days=age)
            Post.objects.create(
                title=slug, slug=slug, body="Body",
                status=Post.PUBLISHED, published_at=published_at,
            )
            Note.objects.create(
                slug=f"{slug}-note", body="Body",
                status=Note.PUBLISHED, published_at=published_at,
            )

        with override_settings(FEED_START=now - timedelta(days=5)):
            everything = self.client.get(reverse("blog:rss")).content.decode()
            posts = self.client.get(reverse("blog:posts_rss")).content.decode()

        for content in (everything, posts):
            self.assertIn("/new/</link>", content)
            self.assertNotIn("/old/</link>", content)
        self.assertIn("/notes/new-note/", everything)
        self.assertNotIn("/notes/old-note/", everything)


class OtolockRedirectTests(TestCase):
    def test_old_addresses_redirect_permanently(self):
        redirects = {
            "/blog/hello-internet/": "/hello-internet/",
            "/blog/but%20the%20steak%20though/": "/but-the-steak-though/",
            "/blog/moving_in_to_cache_hollow/": "/moving_in_to_cache_hollow/",
            "/links/destroy-any-website/": "/destroy-any-website/",
            "/notes/2026-10-23-1207/": "/notes/note-2026-10-23-1207/",
            "/photos/2026-10-22-at-the-beach-in-old-san-juan/": (
                "/notes/note-2026-10-22-1705/"
            ),
            "/feed/feed.xml": "/rss.xml",
            "/feed/posts.xml": "/posts.rss.xml",
        }
        for old, new in redirects.items():
            with self.subTest(old=old):
                self.assertRedirects(
                    self.client.get(old), new,
                    status_code=301, fetch_redirect_response=False,
                )


@override_settings(
    STORAGES=TEST_STORAGES,
    SITE_URL="https://new.example",
    PREVIOUS_SITE_URL="https://old.example",
)
class MovedWebmentionTests(TestCase):
    def test_post_shows_mentions_of_its_old_address(self):
        Post.objects.create(
            title="Post", slug="post", body="Body", status=Post.PUBLISHED
        )
        Webmention.objects.create(
            source_url="https://friend.example/reply",
            target_url="https://old.example/post/",
            status=Webmention.APPROVED,
        )

        response = self.client.get("/post/")

        self.assertContains(response, "https://friend.example/reply")
