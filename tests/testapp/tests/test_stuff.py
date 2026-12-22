# ------------------------------------------------------------------------
# ------------------------------------------------------------------------


import doctest
import io
import os
import shutil
import tempfile
import time
import zoneinfo
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.mail import EmailMessage
from django.core.management import call_command
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.utils import translation
from django.utils.encoding import force_str
from PIL import Image

import feincms
from feincms.extensions.datepublisher import granular_now
from feincms.models import Region, Template
from feincms.module.medialibrary.models import MediaFile
from feincms.templatetags.feincms_thumbnail import CropscaleThumbnailer, Thumbnailer
from feincms.utils import get_object, get_singleton, get_singleton_url, shorten_string
from feincms.utils.tuple import AutoRenderTuple


# ------------------------------------------------------------------------
class Empty:
    """
    Helper class to use as request substitute (or whatever)
    """


class DocTest(TestCase):
    def test_translation_short_language_code(self):
        doctest.testmod(feincms.translations)

    def test_medialibrary_doctests(self):
        doctest.testmod(feincms.module.medialibrary.models)


class ModelsTest(TestCase):
    def test_region(self):
        # Creation should not fail

        r = Region("region", "region title")
        t = Template(
            "base template",
            "base.html",
            (("region", "region title"), Region("region2", "region2 title")),
        )

        # I'm not sure whether this test tests anything at all
        self.assertEqual(r.key, t.regions[0].key)
        self.assertEqual(force_str(r), "region title")


class UtilsTest(TestCase):
    def test_get_object(self):
        self.assertRaises(AttributeError, lambda: get_object("feincms.does_not_exist"))
        self.assertRaises(ImportError, lambda: get_object("feincms.does_not_exist.fn"))
        self.assertIsNone(get_object("feincms.does_not_exist", fail_silently=True))
        self.assertIsNone(get_object("feincms.does_not_exist.fn", fail_silently=True))

        for path in ["", "nodots", ".relative", "trailing.", "two..dots"]:
            for fail_silently in [False, True]:
                with (
                    self.subTest(path=path, fail_silently=fail_silently),
                    self.assertRaisesMessage(ValueError, "is not a dotted path"),
                ):
                    get_object(path, fail_silently=fail_silently)

        self.assertEqual(get_object, get_object("feincms.utils.get_object"))

    def test_shorten_string(self):
        string = shorten_string(
            "Der Wolf und die Grossmutter assen im Wald zu mittag", 15, ellipsis="_"
        )
        self.assertEqual(string, "Der Wolf und_ag")
        self.assertEqual(len(string), 15)

        string = shorten_string(
            "Haenschen-Klein, ging allein, in den tiefen Wald hinein", 15
        )
        self.assertEqual(string, "Haenschen \u2026 ein")
        self.assertEqual(len(string), 15)

        string = shorten_string("Badgerbadgerbadgerbadgerbadger", 10, ellipsis="-")
        self.assertEqual(string, "Badger-ger")
        self.assertEqual(len(string), 10)

    def test_autotuple(self):
        t = AutoRenderTuple(
            ("content/richtext/default.html", {"content": {"text": "hello"}})
        )

        self.assertTrue(isinstance(t, tuple))
        self.assertEqual(str(t).strip(), "hello")


# ------------------------------------------------------------------------
class TimezoneTest(TestCase):
    def test_granular_now_dst_transition(self):
        # 02:10 is ambiguous (DST ends at 03:00). Must not raise (pytz raises
        # AmbiguousTimeError without is_dst) and resolve to the first
        # occurrence (CEST).
        zones = [zoneinfo.ZoneInfo("Europe/Copenhagen")]
        try:
            import pytz  # optional
        except ModuleNotFoundError:
            pass
        else:
            zones.append(pytz.timezone("Europe/Copenhagen"))

        d = datetime(2016, 10, 30, 2, 10)
        for tz in zones:
            with self.subTest(tz=tz):
                g = granular_now(d, default_tz=tz)
                self.assertEqual((g.hour, g.minute), (2, 10))
                self.assertEqual(g.utcoffset(), timedelta(hours=2))

    def test_granular_now_rounding(self):
        d = datetime(2016, 1, 3, 1, 13)
        g = granular_now(d)
        self.assertEqual(d.hour, g.hour)
        self.assertEqual(10, g.minute)

    def test_granular_now_aware(self):
        # Aware values (e.g. timezone.now(), which is in UTC) keep their
        # instant instead of having their wall clock read as local time.
        zones = [zoneinfo.ZoneInfo("Europe/Zurich")]
        try:
            import pytz  # optional
        except ModuleNotFoundError:
            pass
        else:
            zones.append(pytz.timezone("Europe/Zurich"))

        d = datetime(2016, 1, 3, 10, 13, 27, 123, tzinfo=UTC)
        for tz in zones:
            with self.subTest(tz=tz):
                g = granular_now(d, default_tz=tz)
                self.assertEqual(g, datetime(2016, 1, 3, 10, 10, tzinfo=UTC))
                self.assertEqual((g.hour, g.minute), (11, 10))
                self.assertEqual(g.utcoffset(), timedelta(hours=1))

        # Second occurrence of the ambiguous 02:10 (CET) stays the second one
        d = datetime(2016, 10, 30, 1, 12, tzinfo=UTC)
        for tz in zones:
            with self.subTest(tz=tz, ambiguous=True):
                g = granular_now(d, default_tz=tz)
                # Inter-zone comparisons of ambiguous times are always unequal
                # (PEP 495), so compare in UTC
                self.assertEqual(
                    g.astimezone(UTC), datetime(2016, 10, 30, 1, 10, tzinfo=UTC)
                )
                self.assertEqual(g.utcoffset(), timedelta(hours=1))

        # Defaults to the current time zone
        g = granular_now(datetime(2016, 1, 3, 10, 13, tzinfo=UTC))
        self.assertEqual((g.hour, g.minute), (11, 10))


# ------------------------------------------------------------------------


class GetSingletonTest(TestCase):
    def test_errors(self):
        # "base" isn't a singleton template
        with self.assertRaisesMessage(ImproperlyConfigured, "*singleton*"):
            get_singleton("base")
        with self.assertRaisesMessage(ImproperlyConfigured, "not a registered"):
            get_singleton("unknown")

        with self.assertLogs("feincms.utils", "WARNING") as logs:
            self.assertIsNone(get_singleton("base", raise_exception=False))
            self.assertEqual(
                get_singleton_url("base", raise_exception=False), "#broken-link"
            )
        self.assertEqual(len(logs.records), 2)
        self.assertIn("ImproperlyConfigured", logs.output[0])


class TranslationInlineTest(TestCase):
    def test_name(self):
        from feincms.module.medialibrary.models import MediaFileTranslation
        from feincms.translations import admin_translationinline

        self.assertEqual(
            admin_translationinline(MediaFileTranslation).__name__,
            "MediaFileTranslationInline",
        )


class ThumbnailTest(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        media_root = override_settings(MEDIA_ROOT=self.media_root)
        media_root.enable()
        self.addCleanup(media_root.disable)
        self.addCleanup(shutil.rmtree, self.media_root)

    def save_image(self, name, size, mode="RGB", format="PNG"):
        buf = io.BytesIO()
        Image.new(mode, size).save(buf, format)
        default_storage.delete(name)
        return default_storage.save(name, ContentFile(buf.getvalue()))

    def image_size(self, name):
        with default_storage.open(name) as f, Image.open(f) as image:
            return image.size

    def test_stale_thumbnail_regenerates(self):
        name = self.save_image("image.png", (100, 100))
        url = str(Thumbnailer(name, "50x50"))
        miniature = url.removeprefix(settings.MEDIA_URL)
        self.assertEqual(self.image_size(miniature), (50, 50))

        self.save_image(name, (100, 50))
        # Make the original newer than the thumbnail
        later = time.time() + 10
        os.utime(default_storage.path(name), (later, later))
        self.assertEqual(str(Thumbnailer(name, "50x50")), url)
        self.assertEqual(self.image_size(miniature), (50, 25))

    def test_cropscale_rgba_as_jpeg(self):
        # TIFF isn't supported by browsers, the thumbnail is a JPEG
        name = self.save_image("image.tiff", (100, 50), mode="RGBA", format="TIFF")
        url = str(CropscaleThumbnailer(name, "40x40"))
        self.assertIn("_cropscale_40x40", url)
        miniature = url.removeprefix(settings.MEDIA_URL)
        with default_storage.open(miniature) as f, Image.open(f) as image:
            self.assertEqual(
                (image.format, image.mode, image.size), ("JPEG", "RGB", (40, 40))
            )


class MediaFileSaveTest(TestCase):
    def test_missing_file(self):
        # Logging the error used str(self), which fails before the row is saved
        with self.assertLogs("feincms.medialibrary", "ERROR") as logs:
            mediafile = MediaFile.objects.create(file="medialibrary/missing.jpg")
        self.assertIsNotNone(mediafile.pk)
        self.assertIn("medialibrary/missing.jpg", logs.output[0])


class MedialibraryOrphansTest(TestCase):
    def test_orphans(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root)
        os.makedirs(os.path.join(media_root, "medialibrary", "dir"))
        for name in ["used.txt", "dir/orphan.txt"]:
            with open(os.path.join(media_root, "medialibrary", name), "w") as f:
                f.write("content")
        with override_settings(MEDIA_ROOT=media_root):
            MediaFile.objects.create(file="medialibrary/used.txt")

        for root in [media_root, media_root + "/", Path(media_root)]:
            with self.subTest(root=root), override_settings(MEDIA_ROOT=root):
                stdout = io.StringIO()
                call_command("medialibrary_orphans", stdout=stdout)
                self.assertEqual(stdout.getvalue(), "medialibrary/dir/orphan.txt\n")


class ApplicationContentHeadersTest(TestCase):
    def test_update_response_headers(self):
        from feincms.content.application.models import ApplicationContent
        from feincms.module.page.models import Page

        content = Page.content_type_for(ApplicationContent)()
        response = HttpResponse()
        content._update_response_headers(
            None,
            response,
            {
                "Last-Modified": [
                    "Thu, 01 Jan 2026 00:00:00 GMT",
                    "garbage",
                    "Fri, 02 Jan 2026 00:00:00 GMT",
                ],
                "Expires": ["Sat, 03 Jan 2026 00:00:00 GMT", "garbage"],
            },
        )
        # The test settings use TIME_ZONE = "Europe/Zurich"
        self.assertEqual(response["Last-Modified"], "Fri, 02 Jan 2026 00:00:00 GMT")
        self.assertEqual(response["Expires"], "Sat, 03 Jan 2026 00:00:00 GMT")


class LookupTranslationsTest(TestCase):
    def test_explicit_language(self):
        from django.core.cache import cache
        from django.utils import translation

        from feincms.translations import lookup_translations

        mediafile = MediaFile.objects.create(file="somefile.jpg")
        mediafile.translations.create(language_code="en", caption="English")
        mediafile.translations.create(language_code="de", caption="Deutsch")
        cache.clear()
        self.addCleanup(cache.clear)

        with translation.override("de"):
            (mediafile,) = MediaFile.objects.transform(lookup_translations("en"))
            self.assertEqual(mediafile.translation.caption, "English")
            self.assertEqual(mediafile.get_translation("de").caption, "Deutsch")
            self.assertEqual(mediafile.get_translation("en").caption, "English")


class TranslationCacheTest(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.addCleanup(cache.clear)
        self.mediafile = MediaFile.objects.create(file="somefile.jpg")
        self.en = self.mediafile.translations.create(
            language_code="en", caption="English"
        )

    def caption(self, language):
        # A fresh instance, as in the next request
        return MediaFile.objects.get().get_translation(language).caption

    def test_purge_fallback(self):
        self.assertEqual(self.caption("de"), "English")  # cached for "de"

        self.en.caption = "Changed"
        with translation.override("en"):
            self.en.save()

        self.assertEqual(self.caption("de"), "Changed")

    def test_purge_deleted_translation(self):
        de = self.mediafile.translations.create(language_code="de", caption="Deutsch")
        self.assertEqual(self.caption("de"), "Deutsch")  # cached for "de"

        with translation.override("en"):
            de.delete()

        self.assertEqual(self.caption("de"), "English")


class MatchModelStringTest(TestCase):
    def test_match(self):
        from feincms.utils import match_model_string

        self.assertEqual(match_model_string("page.page:1"), ("page", "page", 1))
        self.assertIsNone(match_model_string("pageXpage:1"))
        self.assertIsNone(match_model_string("/page/"))


class ContactFormContentTest(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from feincms.content.contactform.models import ContactFormContent
        from testapp.models import ExampleCMSBase

        cls.content_type = ExampleCMSBase.content_type_for(
            ContactFormContent
        ) or ExampleCMSBase.create_content_type(ContactFormContent)

    def post(self, **data):
        from django.contrib.auth.models import AnonymousUser
        from django.test import RequestFactory

        content = self.content_type(email="office@example.com", subject="Hello")
        request = RequestFactory().post(
            "/",
            {
                "name": "Visitor",
                "email": "visitor@example.org",
                "subject": "Hi",
                **data,
            },
        )
        request.user = AnonymousUser()
        return content, content.process(request)

    @override_settings(DEFAULT_FROM_EMAIL="site@example.com")
    def test_send(self):
        _content, response = self.post(content="Message")
        self.assertEqual(response["Location"], "?_cf_thanks=1")
        (message,) = mail.outbox
        self.assertEqual(message.from_email, "site@example.com")
        self.assertEqual(message.to, ["office@example.com"])
        self.assertEqual(message.reply_to, ["visitor@example.org"])
        self.assertIn("Message", message.body)
        self.assertNotIn("website", message.body)

    def test_initial_data_for_custom_user(self):
        class CustomUser:
            is_authenticated = True
            contact = "user@example.com"

            @classmethod
            def get_email_field_name(cls):
                return "contact"

        content = self.content_type(email="office@example.com", subject="Hello")
        request = RequestFactory().get("/")
        request.user = CustomUser()
        content.process(request)
        self.assertIn('value="user@example.com"', content.render())

        # Django's user model still fills in both
        request.user = User(email="ann@example.com", first_name="Ann", last_name="Lee")
        content.process(request)
        self.assertIn('value="ann@example.com"', content.render())
        self.assertIn('value="Ann Lee"', content.render())

    def test_mail_body_not_escaped(self):
        self.post(name="O'Brien <x> & co")
        self.assertIn("O'Brien <x> & co", mail.outbox[0].body)

    def test_subject_with_newline(self):
        content, response = self.post(subject="Hi\nBcc: victim@example.com")
        self.assertIsNone(response)
        self.assertEqual(mail.outbox, [])
        self.assertIn("Enter a valid value.", content.render())

    def test_honeypot(self):
        _content, response = self.post(website="http://spam.example.com")
        self.assertEqual(response["Location"], "?_cf_thanks=1")
        self.assertEqual(mail.outbox, [])

    def test_send_fails(self):
        with (
            mock.patch.object(EmailMessage, "send", side_effect=OSError("down")),
            self.assertLogs("feincms.content.contactform.models", "ERROR"),
        ):
            content, response = self.post()
        self.assertIsNone(response)
        self.assertIn("could not be sent", content.render())
        self.assertIn('style="display: none"', content.render())


class AppsShimTest(TestCase):
    def test_deprecated(self):
        from feincms import apps
        from feincms.content.application.models import app_reverse

        with self.assertWarnsRegex(DeprecationWarning, "feincms.apps will be removed"):
            self.assertIs(apps.app_reverse, app_reverse)


class VideoContentTest(TestCase):
    def test_render(self):
        from feincms.content.video.models import VideoContent
        from testapp.models import ExampleCMSBase

        content_type = ExampleCMSBase.content_type_for(
            VideoContent
        ) or ExampleCMSBase.create_content_type(VideoContent)

        def render(url):
            return str(content_type(video=url).render())

        youtube = render("https://www.youtube.com/watch?v=zmj1rpzDRZ0")
        self.assertIn(
            '<iframe src="https://www.youtube.com/embed/zmj1rpzDRZ0"', youtube
        )
        # YouTube refuses to play embeds without a referrer
        self.assertIn('referrerpolicy="strict-origin-when-cross-origin"', youtube)
        self.assertIn(
            '<iframe src="//player.vimeo.com/video/123"',
            render("https://vimeo.com/123"),
        )
        # sf.tv is gone, the link is rendered as it is
        self.assertEqual(
            render("http://www.sf.tv/videoplayer/abc").strip(),
            '<a href="http://www.sf.tv/videoplayer/abc">http://www.sf.tv/videoplayer/abc</a>',
        )


class MediaCategoryFormTest(TestCase):
    def test_two_levels(self):
        from feincms.module.medialibrary.forms import MediaCategoryAdminForm
        from feincms.module.medialibrary.models import Category

        a = Category.objects.create(title="A", slug="a")
        b = Category.objects.create(title="B", slug="b", parent=a)
        c = Category.objects.create(title="C", slug="c")

        def form(instance, parent):
            return MediaCategoryAdminForm(
                {"title": instance.title, "slug": instance.slug, "parent": parent.pk},
                instance=instance,
            )

        self.assertTrue(form(c, a).is_valid())
        # A has a subcategory
        self.assertEqual(
            form(a, c).errors["parent"],
            ["Categories with subcategories cannot have a parent."],
        )
        # B isn't a root category
        self.assertIn("parent", form(c, b).errors)
