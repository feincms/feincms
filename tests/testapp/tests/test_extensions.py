from datetime import UTC, datetime
from unittest import mock

from django.conf import settings as django_settings
from django.contrib.sites.models import Site
from django.http import HttpResponse
from django.template.defaultfilters import slugify
from django.test import RequestFactory, TestCase
from django.utils import translation

from feincms import settings as feincms_settings
from feincms.extensions.changedate import (
    dt_to_utc_timestamp,
    last_modified_response_processor,
)
from feincms.extensions.translations import (
    translation_allowed_language,
    translation_set_language,
    translations_request_processor_explicit,
    translations_request_processor_standard,
    user_has_language_set,
)
from feincms.module.page.models import BasePage, Page
from feincms.module.page.processors import etag_request_processor


class TranslationTestCase(TestCase):
    def setUp(self):
        Page.register_templates(
            {
                "key": "base",
                "title": "Standard template",
                "path": "feincms_base.html",
                "regions": (
                    ("main", "Main content area"),
                    ("sidebar", "Sidebar", "inherited"),
                ),
            }
        )
        self.site_1 = Site.objects.all()[0]

        # create a bunch of pages
        en = self.create_default_page_set(language="en")
        de = self.create_default_page_set(language="de", title="Testseite")
        de.translation_of = en
        de.save()
        de.parent.translation_of = en.parent
        de.parent.save()
        self.page_de = de.parent
        self.page_en = en.parent

    def create_page(self, title="Test page", parent=None, **kwargs):
        defaults = {
            "template_key": "base",
            "site": self.site_1,
            "in_navigation": False,
            "active": False,
        }
        defaults.update(kwargs)
        return Page.objects.create(
            title=title,
            slug=kwargs.get("slug", slugify(title)),
            parent=parent,
            **defaults,
        )

    def create_default_page_set(self, **kwargs):
        return self.create_page("Test child page", parent=self.create_page(**kwargs))

    def testPage(self):
        page = Page()
        self.assertTrue(hasattr(page, "language"))
        self.assertTrue(hasattr(page, "translation_of"))
        self.assertEqual(self.page_de.translation_of, self.page_en)
        self.assertEqual(self.page_de.original_translation, self.page_en)

        # TODO:  add request tests
        # with translation.override('de'):

    def test_redirect_to_target_without_request(self):
        Page.objects.update(active=True)
        redirect = self.create_page(
            "Redirect", active=True, redirect_to=self.page_en.get_absolute_url()
        )
        with mock.patch.object(
            feincms_settings, "FEINCMS_FRONTEND_LANGUAGES", ["en", "de"]
        ):
            with translation.override("de"):
                self.assertEqual(redirect.get_navigation_url(), "/testseite/")
            with translation.override("en"):
                self.assertEqual(redirect.get_navigation_url(), "/test-page/")

    def test_translation_allowed_language(self):
        with mock.patch.object(
            feincms_settings, "FEINCMS_FRONTEND_LANGUAGES", ["de", "pt-br", "ast"]
        ):
            self.assertEqual(translation_allowed_language("pt-br"), "pt-br")
            self.assertEqual(translation_allowed_language("ast"), "ast")
            # The generic language allows its variants, not the other way round
            self.assertEqual(translation_allowed_language("de-ch"), "de-ch")
            self.assertEqual(translation_allowed_language("pt"), "en")
            self.assertEqual(translation_allowed_language("fr"), "en")

    def test_allowed_regional_language_redirects_once(self):
        page = Page(language="pt-br")
        with mock.patch.object(
            feincms_settings, "FEINCMS_FRONTEND_LANGUAGES", ["en", "pt-br"]
        ):
            with translation.override("en"):
                response = translations_request_processor_standard(
                    page, RequestFactory().get("/x/")
                )
            # Before, the cookie was set to the primary language, and the
            # next request redirected again
            c_key = django_settings.LANGUAGE_COOKIE_NAME
            self.assertEqual(response.cookies[c_key].value, "pt-br")
            with translation.override("pt-br"):
                self.assertIsNone(
                    translations_request_processor_standard(
                        page, RequestFactory().get("/x/")
                    )
                )

    def test_get_translation_of_original_language(self):
        self.assertEqual(self.page_de.get_translation("en"), self.page_en)
        self.assertEqual(self.page_en.get_translation("en"), self.page_en)
        self.assertEqual(self.page_en.get_translation("de"), self.page_de)

    def test_redirect_to_translated_target(self):
        Page.objects.update(active=True)
        redirect = self.create_page(
            "Redirect", active=True, redirect_to=self.page_de.get_absolute_url()
        )
        with translation.override("en"):
            self.assertEqual(redirect.get_navigation_url(), "/test-page/")
        with translation.override("de"):
            self.assertEqual(redirect.get_navigation_url(), "/testseite/")

    def test_user_has_language_set_ignores_session(self):
        factory = RequestFactory()
        request = factory.get(self.page_en.get_navigation_url())
        request.session = {"_language": "en"}
        self.assertEqual(user_has_language_set(request), False)

    def test_user_has_language_set_with_cookie(self):
        factory = RequestFactory()
        request = factory.get(self.page_en.get_navigation_url())
        request.COOKIES[django_settings.LANGUAGE_COOKIE_NAME] = "en"

        self.assertEqual(user_has_language_set(request), True)

    def test_translation_set_language_does_not_use_session(self):
        factory = RequestFactory()
        request = factory.get(self.page_de.get_navigation_url())
        request.session = {}
        response = translation_set_language(request, "de")

        self.assertEqual(request.LANGUAGE_CODE, "de")
        self.assertEqual(request.session, {})
        c_key = django_settings.LANGUAGE_COOKIE_NAME
        self.assertEqual(response.cookies[c_key].value, "de")

    def test_translation_set_language_to_cookie(self):
        factory = RequestFactory()
        request = factory.get(self.page_en.get_navigation_url())
        response = translation_set_language(request, "en")

        self.assertEqual(request.LANGUAGE_CODE, "en")

        c_key = django_settings.LANGUAGE_COOKIE_NAME
        self.assertEqual(response.cookies[c_key].value, "en")

    def test_explicit_set_language_redirects_once(self):
        factory = RequestFactory()
        c_key = django_settings.LANGUAGE_COOKIE_NAME
        request = factory.get("/de/about/", {"set_language": "de", "x": 1})
        response = translations_request_processor_explicit(self.page_de, request)
        self.assertEqual(response["Location"], "/de/about/?x=1")
        self.assertEqual(response.cookies[c_key].value, "de")

        # The redirect target renders, instead of redirecting again
        request = factory.get(response["Location"])
        request.COOKIES[c_key] = "de"
        self.assertIsNone(
            translations_request_processor_explicit(self.page_de, request)
        )

    def test_translation_set_language_redirects_to_same_host(self):
        # A server which decodes /%2Fevil.example/ passes //evil.example/ on
        factory = RequestFactory()
        for path, location in [
            ("//evil.example/about/", "/"),
            ("///evil.example/", "/"),
            ("/\\evil.example/", "/%5Cevil.example/?x=1"),
            ("/\t/evil.example/", "/%09/evil.example/?x=1"),
            ("/de/about/", "/de/about/?x=1"),
        ]:
            with self.subTest(path=path):
                request = factory.get("/", {"x": 1}, PATH_INFO=path)
                response = translation_set_language(request, "de")
                self.assertEqual(response["Location"], location)

        # Also when the set_language parameter is removed from the target
        for path, location in [
            ("//evil.example/about/", "/"),
            ("///evil.example/", "/"),
            ("/\\evil.example/", "/%5Cevil.example/?x=1"),
            ("/de/about/", "/de/about/?x=1"),
        ]:
            with self.subTest(path=path, set_language=True):
                request = factory.get(
                    "/", {"set_language": "de", "x": 1}, PATH_INFO=path
                )
                response = translation_set_language(request, "de")
                self.assertEqual(response["Location"], location)


class ChangedateTestCase(TestCase):
    def test_dt_to_utc_timestamp(self):
        # The test settings use TIME_ZONE = "Europe/Zurich"
        self.assertEqual(
            dt_to_utc_timestamp(datetime(2026, 1, 1, tzinfo=UTC)), 1767225600
        )

    def test_last_modified_response_processor(self):
        page = Page(modification_date=None)
        response = HttpResponse()
        last_modified_response_processor(page, None, response)
        self.assertFalse(response.has_header("Last-Modified"))

        page.modification_date = datetime(2026, 1, 1, tzinfo=UTC)
        last_modified_response_processor(page, None, response)
        self.assertEqual(response["Last-Modified"], "Thu, 01 Jan 2026 00:00:00 GMT")

    def test_etag_request_processor_without_changedate(self):
        page = Page()
        request = RequestFactory().get("/")
        with mock.patch.object(Page, "last_modified", BasePage.last_modified):
            self.assertIsNone(etag_request_processor(page, request))
