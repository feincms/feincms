from django.contrib import admin
from django.contrib.auth import get_permission_codename
from django.http import Http404
from django.shortcuts import get_object_or_404

from feincms.views import Handler


class PreviewHandler(Handler):
    """
    Preview handler

    The methods used in this handler should not be considered official API.

    *** Everything here is subject to change. ***
    """

    def get_object(self):
        """Get the page by the id in the url here instead."""

        # This might happen when there is a preview request for
        # a page that doesn't exist, and now FeinCMS wants to
        # show a 404 page via FEINCMS_CMS_404_PAGE.
        if len(self.args) < 2:
            return super().get_object()

        # Through the admin's queryset if there is one: pages hidden there
        # can't be previewed either.
        modeladmin = admin.site._registry.get(self.page_model)
        queryset = (
            modeladmin.get_queryset(self.request)
            if modeladmin
            else self.page_model._default_manager.all()
        )
        page = get_object_or_404(queryset, pk=self.args[1])
        # Remove _preview/42/ from URL, the rest of the handler code should not
        # know that anything about previewing. Handler.prepare will still raise
        # a 404 if the extra_path isn't consumed by any content type
        self.request.path = page.get_absolute_url()

        return page

    def may_preview(self, request):
        """
        Only users who may see pages in the admin may preview them; being
        staff isn't enough.
        """
        opts = self.page_model._meta
        return request.user.is_staff and any(
            request.user.has_perm(
                f"{opts.app_label}.{get_permission_codename(action, opts)}"
            )
            for action in ("view", "change")
        )

    def handler(self, request, *args, **kwargs):
        if not self.may_preview(request):
            raise Http404("Not found (not allowed)")
        response = super().handler(request, *args, **kwargs)
        response["Cache-Control"] = "no-cache, must-revalidate, no-store, private"
        return response
