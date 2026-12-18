from feincms.utils import get_page_model


def add_page_if_missing(request):
    """
    Returns ``feincms_page`` for request.
    """

    page_model = get_page_model()
    try:
        return {
            "feincms_page": page_model.objects.for_request(request, best_match=True)
        }
    except page_model.DoesNotExist:
        return {}
