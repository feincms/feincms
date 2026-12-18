# ------------------------------------------------------------------------
# ------------------------------------------------------------------------


from django.core.exceptions import PermissionDenied
from django.db import models, transaction
from django.db.models import Q
from django.db.models.functions import Length
from django.http import Http404
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from mptt.models import MPTTModel, TreeManager

from feincms import settings
from feincms.models import create_base_model
from feincms.module.mixins import ContentModelMixin
from feincms.module.page import processors
from feincms.utils import get_model_instance, match_model_string, shorten_string
from feincms.utils.managers import ActiveAwareContentManagerMixin


# ------------------------------------------------------------------------
class BasePageManager(ActiveAwareContentManagerMixin, TreeManager):
    """
    The page manager. Only adds new methods, does not modify standard Django
    manager behavior in any way.
    """

    # The fields which should be excluded when creating a copy.
    exclude_from_copy = ["id", "tree_id", "lft", "rght", "level", "redirect_to"]

    def page_for_path(self, path, raise404=False):
        """
        Return a page for a path. Optionally raises a 404 error if requested.

        Example::

            Page.objects.page_for_path(request.path)
        """

        stripped = path.strip("/")

        try:
            page = self.active().get(_cached_url=f"/{stripped}/" if stripped else "/")

            if not page.are_ancestors_active():
                raise self.model.DoesNotExist("Parents are inactive.")

            return page

        except self.model.DoesNotExist:
            if raise404:
                raise Http404()
            raise

    def best_match_for_path(self, path, raise404=False):
        """
        Return the best match for a path. If the path as given is unavailable,
        continues to search by chopping path components off the end.

        Tries hard to avoid unnecessary database lookups by generating all
        possible matching URL prefixes and choosing the longest match.

        Page.best_match_for_path('/photos/album/2008/09') might return the
        page with url '/photos/album/'.
        """

        paths = ["/"]
        path = path.strip("/")

        if path:
            tokens = path.split("/")
            paths += [
                "/{}/".format("/".join(tokens[:i])) for i in range(1, len(tokens) + 1)
            ]

        try:
            page = (
                self.active()
                .filter(_cached_url__in=paths)
                .annotate(_url_length=Length("_cached_url"))
                .order_by("-_url_length")[0]
            )

            if not page.are_ancestors_active():
                raise IndexError("Parents are inactive.")

            return page

        except IndexError:
            if raise404:
                raise Http404()

        raise self.model.DoesNotExist

    def in_navigation(self):
        """
        Returns active pages which have the ``in_navigation`` flag set.
        """

        return self.active().filter(in_navigation=True)

    def toplevel_navigation(self):
        """
        Returns top-level navigation entries.
        """

        return self.in_navigation().filter(parent__isnull=True)

    def for_request(self, request, raise404=False, best_match=False, path=None):
        """
        Return a page for the request

        Does not hit the database more than once for the same request.

        Examples::

            Page.objects.for_request(request, raise404=True, best_match=False)

        Defaults to raising a ``DoesNotExist`` exception if no exact match
        could be determined.
        """

        if not hasattr(request, "_feincms_page"):
            path = path or request.path_info or request.path

            if best_match:
                request._feincms_page = self.best_match_for_path(
                    path, raise404=raise404
                )
            else:
                request._feincms_page = self.page_for_path(path, raise404=raise404)

        return request._feincms_page


# ------------------------------------------------------------------------
class PageManager(BasePageManager):
    pass


PageManager.add_to_active_filters(Q(active=True), key="is_active")


# ------------------------------------------------------------------------
class BasePage(create_base_model(MPTTModel), ContentModelMixin):
    active = models.BooleanField(_("active"), default=True)

    # structure and navigation
    title = models.CharField(
        _("title"),
        max_length=200,
        help_text=_("This title is also used for navigation menu items."),
    )
    slug = models.SlugField(
        _("slug"),
        max_length=150,
        help_text=_("This is used to build the URL for this page"),
    )
    parent = models.ForeignKey(
        "self",
        verbose_name=_("Parent"),
        blank=True,
        on_delete=models.CASCADE,
        null=True,
        related_name="children",
    )
    # Custom list_filter - see admin/filterspecs.py
    parent.parent_filter = True
    in_navigation = models.BooleanField(_("in navigation"), default=False)
    override_url = models.CharField(
        _("override URL"),
        max_length=255,
        blank=True,
        help_text=_(
            "Override the target URL. Be sure to include slashes at the "
            "beginning and at the end if it is a local URL. This "
            "affects both the navigation and subpages' URLs."
        ),
    )
    redirect_to = models.CharField(
        _("redirect to"),
        max_length=255,
        blank=True,
        help_text=_("Target URL for automatic redirects or the primary key of a page."),
    )
    _cached_url = models.CharField(
        _("Cached URL"),
        max_length=255,
        blank=True,
        editable=False,
        default="",
        db_index=True,
    )

    class Meta:
        ordering = ["tree_id", "lft"]
        abstract = True

    objects = PageManager()

    def __str__(self):
        return self.short_title()

    def is_active(self):
        """
        Check whether this page and all its ancestors are active
        """

        if not self.pk:
            return False

        # No need to hit DB if page itself is inactive
        if not self.active:
            return False

        pages = self.__class__.objects.active().filter(
            tree_id=self.tree_id, lft__lte=self.lft, rght__gte=self.rght
        )
        return pages.count() > self.level

    is_active.short_description = _("is active")

    def are_ancestors_active(self):
        """
        Check whether all ancestors of this page are active
        """

        if self.is_root_node():
            return True

        queryset = PageManager.apply_active_filters(self.get_ancestors())
        return queryset.count() >= self.level

    def short_title(self):
        """
        Title shortened for display.
        """
        return shorten_string(self.title)

    short_title.admin_order_field = "title"
    short_title.short_description = _("title")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Cache a copy of the loaded _cached_url value so we can reliably
        # determine whether it has been changed in the save handler. Read it
        # from __dict__: accessing a deferred _cached_url would load it, and
        # Model.refresh_from_db() (called by django-mptt's save() before moving
        # a node) would then copy the stale database value over the URL
        # save() just computed. A deferred value counts as unknown (None), so
        # save() updates the descendants.
        self._original_cached_url = self.__dict__.get("_cached_url")

    def save(self, *args, **kwargs):
        """
        Overridden save method which updates the ``_cached_url`` attribute of
        this page and all subpages. Quite expensive when called with a page
        high up in the tree.
        """

        cached_page_urls = {}

        # determine own URL
        if self.override_url:
            self._cached_url = self.override_url
        elif self.is_root_node():
            self._cached_url = f"/{self.slug}/"
        else:
            self._cached_url = f"{self.parent._cached_url}{self.slug}/"

        cached_page_urls[self.id] = self._cached_url

        # The descendants' URLs are rewritten below, so this page's URL has to
        # be saved too
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "_cached_url" not in update_fields:
            kwargs["update_fields"] = [*update_fields, "_cached_url"]

        with transaction.atomic():
            super().save(*args, **kwargs)

            # If our cached URL changed we need to update all descendants to
            # reflect the changes. Since this is a very expensive operation
            # on large sites we'll check whether our _cached_url actually changed
            # or if the updates weren't navigation related:
            if self._cached_url != self._original_cached_url:
                pages = self.get_descendants().order_by("lft")

                for page in pages:
                    if page.override_url:
                        page._cached_url = page.override_url
                    else:
                        # cannot be root node by definition
                        page._cached_url = (
                            f"{cached_page_urls[page.parent_id]}{page.slug}/"
                        )

                    cached_page_urls[page.id] = page._cached_url
                    super(BasePage, page).save()  # do not recurse

    save.alters_data = True

    def delete(self, *args, **kwargs):
        if not settings.FEINCMS_SINGLETON_TEMPLATE_DELETION_ALLOWED:
            if self.template.singleton:
                raise PermissionDenied(
                    _(
                        "This {page_class} uses a singleton template, and "
                        "FEINCMS_SINGLETON_TEMPLATE_DELETION_ALLOWED=False"
                    ).format(page_class=self._meta.verbose_name)
                )
        super().delete(*args, **kwargs)

    delete.alters_data = True

    def get_absolute_url(self):
        """
        Return the absolute URL of this page.
        """
        # result url never begins or ends with a slash
        url = self._cached_url.strip("/")
        if url:
            return reverse("feincms_handler", args=(url,))
        return reverse("feincms_home")

    def get_navigation_url(self):
        """
        Return either ``redirect_to`` if it is set, or the URL of this page.
        """

        if self.redirect_to:
            return self.get_redirect_to_target()
        return self._cached_url

    def etag(self, request):
        """
        Generate an etag for this page.
        An etag should be unique and unchanging for as long as the page
        content does not change. Since we have no means to determine whether
        rendering the page now (as opposed to a minute ago) will actually
        give the same result, this default implementation returns None, which
        means "No etag please, thanks for asking".
        """
        return

    def last_modified(self, request):
        """
        Generate a last modified date for this page.
        Since a standard page has no way of knowing this, we always return
        "no date" -- this is overridden by the changedate extension.
        """
        return

    def get_redirect_to_page(self):
        """
        This might be overriden/extended by extension modules.
        """

        if not self.redirect_to:
            return None

        # It might be an identifier for a different object
        whereto = match_model_string(self.redirect_to)
        if not whereto:
            return None

        return get_model_instance(*whereto)

    def get_redirect_to_target(self, request=None):
        """
        This might be overriden/extended by extension modules.
        """

        target_page = self.get_redirect_to_page()
        if target_page is None:
            return self.redirect_to

        return target_page.get_absolute_url()

    @classmethod
    def register_default_processors(cls):
        """
        Register our default request processors for the out-of-the-box
        Page experience.
        """
        cls.register_request_processor(
            processors.redirect_request_processor, key="redirect"
        )
        cls.register_request_processor(
            processors.extra_context_request_processor, key="extra_context"
        )


# ------------------------------------------------------------------------
class Page(BasePage):
    class Meta:
        ordering = ["tree_id", "lft"]
        verbose_name = _("page")
        verbose_name_plural = _("pages")
        app_label = "page"
        # not yet # permissions = (("edit_page", _("Can edit page metadata")),)


Page.register_default_processors()

# ------------------------------------------------------------------------
