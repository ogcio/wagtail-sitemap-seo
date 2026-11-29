import tempfile
import unittest
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import URLError

import django
from django.conf import settings
from django.core.management.base import CommandError

if not settings.configured:
    settings.configure(
        SECRET_KEY="tests", STATIC_URL="/static/",
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
        INSTALLED_APPS=["django.contrib.auth", "django.contrib.contenttypes",
                        "django.contrib.staticfiles", "wagtail"],
        SEO_MAP_URL="https://example.test/pages.csv", SITEMAP_WRITE_S3=False,
    )
django.setup()

from wagtail_sitemap_seo.management.commands.build_sitemaps import Command
from wagtail_sitemap_seo.root_builder import RootBuilder
from wagtail_sitemap_seo.sub_map_builder import MapBuilder

MODULE = "wagtail_sitemap_seo.root_builder"
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


class SitemapTests(unittest.TestCase):
    def setUp(self):
        self.site = MagicMock()
        self.site.root_url = "https://example.test"
        self.site.root_page.url_path = "/home/"
        self.site.root_page.locale_id = self.site.root_page.locale.id = 1
        with patch(MODULE + ".Site.objects.get", return_value=self.site):
            self.builder = MapBuilder("root.csv")

    def test_fetch_failure_preserves_index(self):
        with tempfile.TemporaryDirectory() as directory:
            index = Path(directory, "root_map.xml")
            index.write_bytes(b"previous index")
            with patch(MODULE + ".Locale.objects.get"), patch(MODULE + ".Site.objects.get", return_value=self.site), patch(MODULE + ".urllib.request.urlopen", side_effect=URLError("offline")):
                with self.assertRaises(CommandError):
                    Command().handle(output_dir=directory, locale="en", root_file="root.csv")
            self.assertEqual(index.read_bytes(), b"previous index")

    def test_index_has_direct_sitemap_entries(self):
        self.builder.root_pages = [SimpleNamespace(title="Visit")]
        with patch(MODULE + ".settings.SITEMAP_WRITE_S3", True), patch(MODULE + ".save_xml") as save:
            self.builder.add_xml_root(self.builder.site_map_init(root=True))
        root = ET.fromstring(save.call_args.args[1])
        self.assertEqual(root.tag, NS + "sitemapindex")
        self.assertEqual(root.findtext(NS + "sitemap/" + NS + "loc"), "https://example.test/sitemap/map_visit.xml")
        self.assertEqual(self.builder.site_map_init().tag, "urlset")

    def test_paths_with_and_without_locale(self):
        en = self.site.root_page.locale
        ga = SimpleNamespace(id=2)
        self.site.root_page.get_translation.return_value.url_path = "/baile/"
        data = b"/visit/\n/services/apply/\n/en/visit/\n/ga/visit/\n/\n"
        with patch(MODULE + ".urllib.request.urlopen", return_value=BytesIO(data)), patch.object(RootBuilder, "_get_locale", side_effect={"en": en, "ga": ga}.get), patch(MODULE + ".Page.objects.live") as live:
            self.builder._load_urls_from_root()
        calls = live.return_value.filter.call_args_list
        self.assertEqual([(c.kwargs["locale"], c.kwargs["url_path"]) for c in calls],
                         [(en, "/home/visit/"), (en, "/home/services/apply/"), (en, "/home/visit/"), (ga, "/baile/visit/"), (en, "/home/")])
