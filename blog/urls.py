from django.urls import path
from django.views.generic import RedirectView
from django.contrib.sitemaps.views import sitemap
from django.contrib import admin

from .feeds import LatestPostsFeed, PostsOnlyFeed
from . import views
from .sitemaps import PostSitemap, StaticViewSitemap

app_name = "blog"

admin.site.site_header = "Antonio's Studio"
admin.site.index_title = "Publishing desk"
admin.site.site_title = "Antonio's Studio"

sitemaps = {
    "pages": StaticViewSitemap,
    "posts": PostSitemap,
}

def moved(url=None, pattern_name=None):
    return RedirectView.as_view(url=url, pattern_name=pattern_name, permanent=True)


# Addresses used by the Eleventy version of otolock.net.
otolock_redirects = [
    path("blog/", moved(pattern_name="blog:archive")),
    path("blog/<str:name>/", views.otolock_post_redirect),
    path("links/", moved(pattern_name="blog:archive")),
    path("links/<str:name>/", views.otolock_post_redirect),
    path("notes/2026-10-23-1207/", moved("/notes/note-2026-10-23-1207/")),
    path("photos/", moved(pattern_name="blog:notes")),
    path(
        "photos/2026-10-22-at-the-beach-in-old-san-juan/",
        moved("/notes/note-2026-10-22-1705/"),
    ),
    path("tags/", moved(pattern_name="blog:archive")),
    path("feed/", moved(pattern_name="blog:rss")),
    path("feed/feed.xml", moved(pattern_name="blog:rss")),
    path("feed/posts.xml", moved(pattern_name="blog:posts_rss")),
    # Temporary, in case the site gets its own contact page.
    path("contact/", RedirectView.as_view(url="https://letterbird.co/antoniosantos")),
]

urlpatterns = [
    *otolock_redirects,
    path("", views.home, name="home"),
    path("archive/", views.archive, name="archive"),
    path("notes/", views.notes, name="notes"),
    path("now/", views.now, name="now"),
    path("post/<slug:slug>/", views.legacy_post_redirect, name="legacy_post_detail"),
    path("posts/<slug:slug>/", views.legacy_post_redirect, name="legacy_posts_detail"),
    path("rss.xml", LatestPostsFeed(), name="rss"),
    path("posts.rss.xml", PostsOnlyFeed(), name="posts_rss"),
    path("sitemap.xml", sitemap, {"sitemaps": sitemaps}, name="sitemap"),
    path("media/<slug:slug>/", views.media_detail, name="media_detail"),
    path("notes/<slug:slug>/", views.note_detail, name="note_detail"),
    path("subscribe.html", views.subscribe, name="subscribe"),
    path("subscribe/", views.legacy_subscribe_redirect, name="legacy_subscribe"),
    path("tags/<slug:slug>/", views.tag_detail, name="tag_detail"),
    path("<slug:slug>/", views.post_detail, name="post_detail"),
]
