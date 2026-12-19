# Thanks to http://www.djangosnippets.org/snippets/1051/
#
# Authors: Marinho Brandao <marinho at gmail.com>
#          Guilherme M. Gondim (semente) <semente at taurinus.org>


from operator import itemgetter

from django.contrib.admin.filters import ChoicesFieldListFilter
from django.db.models import Count
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _

from feincms.utils import shorten_string


class LookupChoicesMixin:
    """
    Offer ``self.lookup_choices`` (pairs of pk and title) as choices
    """

    def choices(self, changelist):
        yield {
            "selected": self.lookup_val is None,
            "query_string": changelist.get_query_string({}, [self.lookup_kwarg]),
            "display": _("All"),
        }

        # A list, since Django 5 supports multiple selections
        lookup_vals = self.lookup_val

        for pk, title in self.lookup_choices:
            yield {
                "selected": lookup_vals is not None and str(pk) in lookup_vals,
                "query_string": changelist.get_query_string({self.lookup_kwarg: pk}),
                "display": title,
            }


class ParentFieldListFilter(LookupChoicesMixin, ChoicesFieldListFilter):
    """
    Improved list_filter display for parent Pages by nicely indenting hierarchy

    In theory this would work with any mptt model which uses a "title"
    attribute.

    my_model_field.page_parent_filter = True
    """

    def __init__(self, field, request, params, model, model_admin, field_path=None):
        super().__init__(field, request, params, model, model_admin, field_path)

        # Only pages the user may see in this admin
        queryset = model_admin.get_queryset(request)
        parent_ids = (
            queryset.exclude(parent=None)
            .values_list("parent__id", flat=True)
            .order_by("parent__id")
            .distinct()
        )
        parents = (
            queryset.filter(pk__in=parent_ids)
            # The admin's ordering may differ, keep the tree's
            .order_by(model._mptt_meta.tree_id_attr, model._mptt_meta.left_attr)
            .values_list("pk", "title", "level")
        )
        self.lookup_choices = [
            (
                pk,
                format_html(
                    "{}{}",
                    mark_safe("&nbsp;&nbsp;" * level),
                    shorten_string(title, max_length=25),
                ),
            )
            for pk, title, level in parents
        ]

    def title(self):
        return _("Parent")


class CategoryFieldListFilter(LookupChoicesMixin, ChoicesFieldListFilter):
    """
    Customization of ChoicesFilterSpec which sorts in the user-expected format

    my_model_field.category_filter = True
    """

    def __init__(self, field, request, params, model, model_admin, field_path=None):
        super().__init__(field, request, params, model, model_admin, field_path)

        # Restrict results to categories which are actually in use:
        related_model = field.remote_field.model
        related_name = field.related_query_name()

        # Only categories the user may see in the admin, if it has one for them
        related_admin = model_admin.admin_site._registry.get(related_model)
        categories = (
            related_admin.get_queryset(request)
            if related_admin
            else related_model._default_manager.all()
        )

        self.lookup_choices = sorted(
            (
                (i.pk, f"{i} ({i._related_count})")
                for i in categories.annotate(
                    _related_count=Count(related_name)
                ).exclude(_related_count=0)
            ),
            key=itemgetter(1),
        )

    def title(self):
        return _("Category")
