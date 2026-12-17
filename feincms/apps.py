import warnings


def __getattr__(key):
    # Not imported at the module level: Django imports *.apps modules when
    # looking for AppConfig classes
    if key in {
        "ApplicationContent",
        "app_reverse",
        "app_reverse_lazy",
        "permalink",
        "UnpackTemplateResponse",
        "standalone",
        "unpack",
    }:
        warnings.warn(
            f"Import {key} from feincms.content.application.models,"
            " feincms.apps will be removed.",
            DeprecationWarning,
            stacklevel=2,
        )
        from feincms.content.application import models

        return getattr(models, key)

    raise AttributeError(f"Unknown attribute '{key}'")
