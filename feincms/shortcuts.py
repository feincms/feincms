from django.shortcuts import render

from feincms.utils import get_page_model


def render_to_response_best_match(request, template_name, dictionary=None):
    """
    ``render_to_response`` wrapper using best match for the current page.
    """

    dictionary = dictionary or {}
    dictionary["feincms_page"] = get_page_model().objects.for_request(
        request, best_match=True
    )

    return render(request, template_name, dictionary)
