"""
This module offers functions and abstract base classes that can be used to
store translated models. There isn't much magic going on here.

Usage example::

    class News(models.Model, TranslatedObjectMixin):
        active = models.BooleanField(default=False)
        created = models.DateTimeField(default=timezone.now)


    class NewsTranslation(Translation(News)):
        title = models.CharField(max_length=200)
        body = models.TextField()


Print the titles of all news entries either in the current language (if
available) or in any other language::

    for news in News.objects.all():
        print(news.translation.title)

Print all the titles of all news entries which have an english translation::

    from django.utils import translation
    translation.activate('en')
    for news in News.objects.filter(translations__language_code='en'):
        print(news.translation.title)
"""

from django.conf import settings
from django.contrib import admin
from django.core.cache import cache
from django.core.exceptions import ObjectDoesNotExist
from django.db import models
from django.db.models import Q
from django.utils import translation
from django.utils.translation import gettext_lazy as _

from feincms.utils import queryset_transform


class _NoTranslation:
    """Simple marker for when no translations exist for a certain object

    Only used for caching."""


def short_language_code(code=None):
    """
    Extract the short language code from its argument (or return the default
    language code).

    >>> str(short_language_code('de'))
    'de'
    >>> str(short_language_code('de-at'))
    'de'
    >>> short_language_code() == short_language_code(settings.LANGUAGE_CODE)
    True
    """
    if code is None:
        code = translation.get_language()

    pos = code.find("-")
    if pos > -1:
        return code[:pos]
    return code


def is_primary_language(language=None):
    """
    Returns true if current or passed language is the primary language for this
    site.  (The primary language is defined as the first language in
    settings.LANGUAGES.)
    """

    if not language:
        language = translation.get_language()

    return language == settings.LANGUAGES[0][0]


def lookup_translations(language_code=None):
    """
    Pass the return value of this function to .transform() to automatically
    resolve translation objects

    The current language is used if ``language_code`` isn't specified.
    """

    def _transform(qs):
        lang_ = language_code if language_code else translation.get_language()

        instance_dict = {}

        # Don't do anything for those who already have a cached translation
        # available
        for instance in qs:
            trans = cache.get(instance.get_translation_cache_key(lang_))
            if trans:
                if trans is _NoTranslation:
                    instance._cached_translation = None
                else:
                    instance._cached_translation = trans
            else:
                instance_dict[instance.pk] = instance

        # We really, really need something in here to continue
        if not instance_dict:
            return

        candidates = next(
            iter(instance_dict.values())
        ).translations.model._default_manager.all()

        if instance_dict:
            _process(candidates, instance_dict, lang_, "iexact", lang_)
        if instance_dict:
            _process(
                candidates, instance_dict, settings.LANGUAGE_CODE, "istartswith", lang_
            )
        if instance_dict:
            for candidate in candidates.filter(parent__pk__in=instance_dict.keys()):
                if candidate.parent_id in instance_dict:
                    _found(instance_dict, candidate, lang_)

        # No translations for the rest
        for instance in instance_dict.values():
            instance._cached_translation = None

    def _found(instance_dict, candidate, language):
        # Cached under the requested language, also when falling back to
        # another one, like get_translation() does
        parent = instance_dict[candidate.parent_id]
        cache.set(parent.get_translation_cache_key(language), candidate)
        parent._cached_translation = candidate
        candidate.parent = parent
        del instance_dict[candidate.parent_id]

    def _process(candidates, instance_dict, lang_, op_, language):
        candidates = candidates.filter(
            Q(parent__pk__in=instance_dict.keys()),
            Q(**{"language_code__" + op_: lang_})
            | Q(**{"language_code__" + op_: short_language_code(lang_)}),
        ).order_by("-language_code")

        for candidate in candidates:
            # The candidate's parent might already have a translation by now
            if candidate.parent_id in instance_dict:
                _found(instance_dict, candidate, language)

    return _transform


class TranslatedObjectManager(queryset_transform.TransformManager):
    """
    This manager offers convenience methods.
    """

    def only_language(self, language=short_language_code):
        """
        Only return objects which have a translation into the given language.

        Uses the currently active language by default.
        """

        return self.filter(
            translations__language_code=(language() if callable(language) else language)
        )


class TranslatedObjectMixin:
    """
    Mixin with helper methods.
    """

    def _get_translation_object(self, queryset, language_code):
        try:
            return queryset.filter(
                Q(language_code__iexact=language_code)
                | Q(language_code__iexact=short_language_code(language_code))
            ).order_by("-language_code")[0]
        except IndexError:
            try:
                return queryset.filter(
                    Q(language_code__istartswith=settings.LANGUAGE_CODE)
                    | Q(
                        language_code__istartswith=short_language_code(
                            settings.LANGUAGE_CODE
                        )
                    )
                ).order_by("-language_code")[0]
            except IndexError:
                try:
                    return queryset.all()[0]
                except IndexError:
                    raise queryset.model.DoesNotExist

    def get_translation_cache_key(self, language_code=None):
        """Return the cache key used to cache this object's translations so we
        can purge on-demand"""
        if not language_code:
            language_code = translation.get_language()
        return ("FEINCMS:%d:XLATION:" % getattr(settings, "SITE_ID", 0)) + "-".join(
            [f"{s}" for s in (self._meta.db_table, self.id, language_code)]
        )

    def get_translation(self, language_code=None):
        if not language_code:
            language_code = translation.get_language()

        key = self.get_translation_cache_key(language_code)

        trans = cache.get(key)

        if trans is None:
            try:
                trans = self._get_translation_object(
                    self.translations.all(), language_code
                )
            except ObjectDoesNotExist:
                trans = _NoTranslation
            cache.set(key, trans)

        if trans is _NoTranslation:
            return None

        # Assign self to prevent additional database queries
        trans.parent = self
        return trans

    @property
    def translation(self):
        if not hasattr(self, "_cached_translation"):
            self._cached_translation = self.get_translation()
        return self._cached_translation

    @property
    def available_translations(self):
        return self.translations.values_list("language_code", flat=True)

    def __str__(self):
        try:
            translation = self.translation
        except ObjectDoesNotExist:
            return self.__class__.__name__

        if translation:
            return f"{translation}"

        return self.__class__.__name__

    def get_absolute_url(self):
        return self.translation.get_absolute_url()

    def purge_translation_cache(self):
        # get_translation() caches per requested language, also when it falls
        # back to another language or finds none, so purging the languages
        # with a translation isn't enough. Requests only activate languages
        # from LANGUAGES; the other two catch codes used outside of those.
        languages = {
            None,  # the active language
            *(code for code, _name in settings.LANGUAGES),
            *self.available_translations,
        }
        cache.delete_many([self.get_translation_cache_key(lang) for lang in languages])

        try:
            del self._cached_translation
        except AttributeError:
            pass


def Translation(model):
    """
    Return a class which can be used as inheritance base for translation models
    """

    class Inner(models.Model):
        parent = models.ForeignKey(
            model, related_name="translations", on_delete=models.CASCADE
        )
        language_code = models.CharField(
            _("language"),
            max_length=10,
            choices=settings.LANGUAGES,
            default=settings.LANGUAGES[0][0],
            editable=len(settings.LANGUAGES) > 1,
        )

        class Meta:
            unique_together = ("parent", "language_code")
            # (beware the above will not be inherited automatically if you
            #  provide a Meta class within your translation subclass)
            abstract = True

        def short_language_code(self):
            return short_language_code(self.language_code)

        def save(self, *args, **kwargs):
            super().save(*args, **kwargs)
            self.parent.purge_translation_cache()

        save.alters_data = True

        def delete(self, *args, **kwargs):
            super().delete(*args, **kwargs)
            self.parent.purge_translation_cache()

        delete.alters_data = True

    return Inner


def admin_translationinline(model, inline_class=admin.StackedInline, **kwargs):
    """
    Returns a new inline type suitable for the Django administration::

        from django.contrib import admin
        from myapp.models import News, NewsTranslation

        admin.site.register(News,
            inlines=[
                admin_translationinline(NewsTranslation),
                ],
            )
    """

    kwargs["extra"] = 1
    kwargs["max_num"] = len(settings.LANGUAGES)
    kwargs["model"] = model
    return type(f"{model.__name__}Inline", (inline_class,), kwargs)
