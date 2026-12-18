# ------------------------------------------------------------------------
# ------------------------------------------------------------------------

"""
This extension adds a language field to every page. When calling the request
processors the page's language is activated.
Pages in secondary languages can be said to be a translation of a page in the
primary language (the first language in settings.LANGUAGES), thereby enabling
deeplinks between translated pages.

It is recommended to activate
:class:`django.middleware.locale.LocaleMiddleware` so that the correct language
will be activated per user even for non-FeinCMS managed views such
as Django's administration tool.
"""

# ------------------------------------------------------------------------
import logging
from urllib.parse import urlsplit, urlunsplit

from django.conf import settings as django_settings
from django.db import models
from django.http import HttpRequest, HttpResponseRedirect
from django.utils import translation
from django.utils.html import format_html, format_html_join
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _

from feincms import extensions, settings
from feincms._internal import monkeypatch_method, monkeypatch_property
from feincms.translations import is_primary_language


# ------------------------------------------------------------------------
logger = logging.getLogger(__name__)

LANGUAGE_COOKIE_NAME: str = django_settings.LANGUAGE_COOKIE_NAME

PRIMARY_LANGUAGE: str = django_settings.LANGUAGES[0][0]


# ------------------------------------------------------------------------
def user_has_language_set(request: HttpRequest) -> bool:
    """
    Determine whether the user has explicitely set a language earlier on.
    This is taken later on as an indication that we should not mess with the
    site's language settings, after all, the user's decision is what counts.
    """
    return LANGUAGE_COOKIE_NAME in request.COOKIES


# ------------------------------------------------------------------------
def translation_allowed_language(select_language: str) -> str:
    """
    Check for feincms specific set of allowed front end languages. A language
    is allowed if it or its generic language is listed (``pt`` allows
    ``pt-br``).
    """
    allowed = settings.FEINCMS_FRONTEND_LANGUAGES
    if allowed and not (
        select_language in allowed
        or select_language.split("-", maxsplit=1)[0] in allowed
    ):
        select_language = PRIMARY_LANGUAGE

    return select_language


# ------------------------------------------------------------------------
def translation_set_language(
    request: HttpRequest, select_language: str
) -> HttpResponseRedirect | None:
    """
    Set and activate a language, if that language is available.
    """

    select_language = translation_allowed_language(select_language)

    if translation.check_for_language(select_language):
        fallback = False
    else:
        # The page is in a language that Django has no messages for.
        # We display anyhow, but fall back to primary language for
        # other messages and other applications. It is *highly* recommended to
        # create a new django.po for the language instead of
        # using this behaviour.
        select_language = PRIMARY_LANGUAGE
        fallback = True

    translation.activate(select_language)
    request.LANGUAGE_CODE = translation.get_language()  # type: ignore

    if request.method == "GET" and not fallback:
        # Set a cookie for the language so that it persists when users change
        # their location to somewhere not under the control of the CMS.
        # Only do this when request method is GET (mainly, do not abort
        # POST requests)
        # The path may start with several slashes (e.g. if the server decoded
        # /%2Fevil.example/), which browsers would treat as another host.
        target = request.get_full_path()
        if not url_has_allowed_host_and_scheme(
            target,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            target = "/"
        elif "set_language" in request.GET:
            # Redirect without the parameter: with the EXPLICIT policy, it
            # would set the language and redirect again, forever. The target
            # is a path on this host here, so only its query changes.
            query = request.GET.copy()
            del query["set_language"]
            target = urlunsplit(urlsplit(target)._replace(query=query.urlencode()))
        response = HttpResponseRedirect(target)
        response.set_cookie(str(LANGUAGE_COOKIE_NAME), select_language, samesite="Lax")
        return response


# ------------------------------------------------------------------------
def translations_request_processor_explicit(page, request):
    # If this page is just a redirect, don't do any language specific setup
    if page.redirect_to:
        return

    # Until further notice, the user might be wanting to switch to the
    # page's language...
    desired_language = page.language

    # ...except if the user explicitely wants to switch language
    if "set_language" in request.GET:
        desired_language = request.GET["set_language"]
    # ...or the user already has explicitely set a language, bail out and
    # don't change it for them behind their back
    elif user_has_language_set(request):
        return

    return translation_set_language(request, desired_language)


# ------------------------------------------------------------------------
def translations_request_processor_standard(page, request):
    # If this page is just a redirect, don't do any language specific setup
    if getattr(page, "redirect_to", None):
        return

    if page.language == translation.get_language():
        return

    return translation_set_language(request, page.language)


# ------------------------------------------------------------------------
def get_current_language_code(request):
    language_code = getattr(request, "LANGUAGE_CODE", None)
    if language_code is None:
        logger.warning(
            "Could not access request.LANGUAGE_CODE. Is 'django.middleware."
            "locale.LocaleMiddleware' in MIDDLEWARE?"
        )
    return language_code


# ------------------------------------------------------------------------
class Extension(extensions.Extension):
    def handle_model(self):
        cls = self.model

        cls.add_to_class(
            "language",
            models.CharField(
                _("language"),
                max_length=10,
                choices=django_settings.LANGUAGES,
                default=PRIMARY_LANGUAGE,
            ),
        )
        cls.add_to_class(
            "translation_of",
            models.ForeignKey(
                "self",
                on_delete=models.CASCADE,
                blank=True,
                null=True,
                verbose_name=_("translation of"),
                related_name="translations",
                limit_choices_to={"language": PRIMARY_LANGUAGE},
                help_text=_("Leave this empty for entries in the primary language."),
            ),
        )

        if hasattr(cls, "register_request_processor"):
            if settings.FEINCMS_TRANSLATION_POLICY == "EXPLICIT":
                cls.register_request_processor(
                    translations_request_processor_explicit, key="translations"
                )
            else:  # STANDARD
                cls.register_request_processor(
                    translations_request_processor_standard, key="translations"
                )

        if hasattr(cls, "get_redirect_to_target"):
            original_get_redirect_to_target = cls.get_redirect_to_target

            @monkeypatch_method(cls)
            def get_redirect_to_target(self, request=None):
                """
                Find an acceptable redirect target. If this is a local link,
                then try to find the page this redirect references and
                translate it according to the user's language. This way, one
                can easily implement a localized "/"-url to welcome page
                redirection.
                """
                target = original_get_redirect_to_target(self, request)
                if target and target.find("//") == -1:
                    # Not an offsite link http://bla/blubb
                    try:
                        page = cls.objects.page_for_path(target)
                        # Without a request (e.g. in the navigation), use
                        # the active language
                        language = (
                            get_current_language_code(request)
                            if request is not None
                            else translation.get_language()
                        ) or PRIMARY_LANGUAGE
                        language = translation_allowed_language(language)
                        page = page.get_translation(language)
                        # Fall back to the original target if the
                        # translation isn't available to visitors.
                        if page.is_active():
                            target = page.get_absolute_url()
                    except cls.DoesNotExist:
                        pass
                return target

        @monkeypatch_method(cls)
        def available_translations(self):
            if not self.id:  # New, unsaved pages have no translations
                return []

            if hasattr(cls.objects, "apply_active_filters"):
                filter_active = cls.objects.apply_active_filters
            else:

                def filter_active(queryset):
                    return queryset

            if is_primary_language(self.language):
                return filter_active(self.translations.all())
            elif self.translation_of:
                # reuse prefetched queryset, do not filter it
                res = [
                    t
                    for t in filter_active(self.translation_of.translations.all())
                    if t.language != self.language
                ]
                res.insert(0, self.translation_of)
                return res
            else:
                return []

        @monkeypatch_method(cls)
        def get_original_translation(self, *args, **kwargs):
            if is_primary_language(self.language):
                return self
            if self.translation_of:
                return self.translation_of
            logger.debug(
                "Page pk=%d (%s) has no primary language translation (%s)",
                self.pk,
                self.language,
                PRIMARY_LANGUAGE,
            )
            return self

        @monkeypatch_property(cls)
        def original_translation(self):
            return self.get_original_translation()

        @monkeypatch_method(cls)
        def get_translation(self, language):
            original = self.original_translation
            # The original isn't among its own translations
            if original.language == language:
                return original
            return original.translations.get(language=language)

    def handle_modeladmin(self, modeladmin):
        extensions.prefetch_modeladmin_get_queryset(
            modeladmin, "translation_of__translations", "translations"
        )

        def available_translations_admin(self, page):
            # Do not use available_translations() because we don't care
            # whether pages are active or not here.
            translations = [page]
            translations.extend(page.translations.all())
            if page.translation_of:
                translations.append(page.translation_of)
                translations.extend(page.translation_of.translations.all())
            translations = {p.language: p.id for p in translations}

            links = []

            for key, _title in django_settings.LANGUAGES:
                if key == page.language:
                    continue

                if key in translations:
                    links.append(
                        format_html(
                            '<a href="{}/" title="{}">{}</a>',
                            translations[key],
                            _("Edit translation"),
                            key.upper(),
                        )
                    )
                else:
                    links.append(
                        format_html(
                            '<a style="color:#baa" href="add/?translation_of='
                            '{}&amp;language={}" title="{}">{}</a>',
                            page.id,
                            key,
                            _("Create translation"),
                            key.upper(),
                        )
                    )

            return format_html_join(" | ", "{}", ((link,) for link in links))

        available_translations_admin.short_description = _("translations")
        modeladmin.__class__.available_translations_admin = available_translations_admin

        if hasattr(modeladmin, "add_extension_options"):
            modeladmin.add_extension_options("language", "translation_of")

        modeladmin.extend_list(
            "list_display", ["language", "available_translations_admin"]
        )
        modeladmin.extend_list("list_filter", ["language"])
        modeladmin.extend_list("raw_id_fields", ["translation_of"])


# ------------------------------------------------------------------------
