.. _changelog:

Change log
==========

Next version
~~~~~~~~~~~~

- Fixed ``shorten_string`` returning almost the whole string when
  ``max_length`` was too small for the ellipsis, and shortening strings
  which already fit exactly.

- Fixed ``page_is_active`` marking a ``PagePretender`` as active on sibling
  paths which merely share its URL as a prefix (e.g. ``/whatsup2/`` for a
  pretender at ``/whatsup``).

27.0 (2026-12-20)
~~~~~~~~~~~~~~~~~

Thanks to Martin J. Laubach for the code review which found the problems fixed
in this version.

Thanks to Abdullah Bin Shawon for reporting the permission problems fixed in
this version (preview, copying content to translations and symlinks), to
@elit3pwner for reporting the media library's ZIP import creating categories
and the tree editor toggling booleans of hidden objects, and to the F1Security
Team HLML (@HLMLSAMDO) for reporting the ZIP import overwriting hidden media
files.

- Dropped support for Django 4.2. Django 5.2 or better is required now.
- **Security:** The preview (``feincms.contrib.preview``) requires the
  permission to view or change pages; before, every staff user could preview
  every page by its pk, including inactive pages and pages of other sites.
- **Security:** "Copy content from the original" when adding a translation
  only copies the content of an original the user may view, and only the
  content types the user may add. Before, the permission to add pages was
  enough to copy every content of any page, inactive or of another site,
  into a new active page. ``copy_content_from()`` takes ``content_types``
  to copy only some content types.
- **Security:** Only users with the permission to change pages may set
  ``symlinked_page`` (symlinks extension), the field is read-only for the
  others. A symlink shows the content of the linked page whether it is active
  or not and whichever site it belongs to, so the permission to add pages
  was enough to publish any page's content.
- **Security:** The media library's ZIP import only creates the categories of
  an export if the user may add categories; otherwise the files are only added
  to the categories which exist already. ``import_zipfile()`` takes
  ``create_categories``.
- **Security:** The tree editor's boolean toggles (e.g. ``active`` and
  ``in_navigation``) look up the object through the admin's ``get_queryset()``,
  like the change view; before, objects hidden from a user by a custom
  ``get_queryset()`` could be toggled by their pk.
- **Security:** More admin code only uses objects of the admin's
  ``get_queryset()``, so pages and media categories hidden from a user by a
  custom ``get_queryset()`` stay hidden: the preview, prefilling a new page
  from ``?parent=``, the parent filter of the page list, and the categories of
  the media library's ZIP upload, "Add to category" action and category
  filter. Without a registered admin, they use the default manager as before.
- **Security:** Pages hidden from a user by a custom ``get_queryset()`` can't
  become the new parent of a page anymore, neither in the page form nor by
  moving a page next to their children in the tree editor, and they can't
  become the symlinked page (which publishes their content) or the original
  of a translation. Pages which already point to such a page can still be
  saved.
- **Security:** The media library's ZIP import with "overwrite" only replaces
  media files of the media file admin's ``get_queryset()``; an entry whose path
  belongs to a media file hidden from the user is imported as a new media file
  instead. ``import_zipfile()`` takes ``mediafiles``, the media files which may
  be replaced.
- ``Page.get_translation()`` returns the original for the original's
  language instead of raising ``DoesNotExist``, so redirect pages pointing to
  a translation lead to the original in the primary language.
- Saving or deleting a translation (e.g. a media file caption) purges the
  cached translations of all languages in ``LANGUAGES``; before, languages
  which fell back to another translation, or whose translation was deleted,
  kept the old one until the cache expired.
- The media library's ZIP export no longer fails with a server error for
  files modified before 1980 or after 2107; their entries get the nearest
  timestamp ZIP can store.
- ``FEINCMS_FRONTEND_LANGUAGES`` accepts language codes with a region, such
  as ``pt-br``, and three-letter codes; before, only the first two letters
  were compared, so pages in those languages redirected to themselves
  endlessly.
- The media library's ZIP import skips translations whose language code is
  missing, not a string or too long, like other incomplete metadata; before,
  ``"lang": null`` aborted the import with a server error.
- ``add_page_if_missing`` and ``render_to_response_best_match`` use the
  page model set by ``FEINCMS_DEFAULT_PAGE_MODEL``; before, they always used
  ``page.Page``.
- ``copy_content_from()`` and ``replace_content_with()`` run in a
  transaction; before, a failing copy left the object with part of the
  content or, with ``replace_content_with()``, without any content.
- Removed the modules which only raised a ``DeprecationWarning`` pointing to
  the new import path: ``feincms.module.extensions.*`` (use
  ``feincms.extensions.*``), ``feincms.content.medialibrary.models`` (use
  ``feincms.module.medialibrary.contents``) and ``feincms.views.decorators``
  (use ``feincms.content.application.models``).
- Deprecated importing ApplicationContent and its helpers from
  ``feincms.apps``; import them from ``feincms.content.application.models``.
- **Security:** Overwriting existing media files with the media library's ZIP
  import also requires the permissions to change and delete media files; before,
  the permission to add media files was enough.
- **Security:** Moving a node in the tree editor also requires the permission
  to change its new parent; before, only the moved node was checked. Unknown
  or malformed node ids return a 400 response instead of a server error.
- ``feincms.shortcuts.render_to_response_best_match`` works again; it called a
  manager method removed in FeinCMS 1.4.
- Pages with a ``SectionContent`` no longer crash with a ``TypeError`` when
  their content is rendered.
- Saving a ``SectionContent`` whose ``cleanse`` callable only takes the HTML no
  longer crashes with an ``AttributeError`` (a Python 2 leftover).
- ``feincms_load_singleton`` and ``feincms_singleton_url`` log a warning when
  they can't load the singleton with ``DEBUG = False``; before, they silently
  returned nothing or ``#broken-link``. ``get_singleton()`` no longer uses an
  ``assert`` to check that the template is a singleton, which ``python -O``
  would have skipped.
- The media library's ZIP import reads an entry before deleting the file it
  overwrites; before, a corrupt entry left the media file without its file.
- The page admin looks up the original of a new translation
  (``?translation_of=``) through its ``get_queryset()``, so it neither shows
  nor copies the content of pages hidden from the user. Malformed values of
  ``translation_of`` and ``parent`` are ignored instead of crashing the add
  view.
- Inlines created by ``admin_translationinline()`` are named after the
  translation model, e.g. ``MediaFileTranslationInline``; before, all of them
  were called ``ModelBaseInline``.
- The ``thumbnail`` and ``cropscale`` filters regenerate thumbnails when the
  original image is newer; they called a storage method removed in Django 2.0,
  so thumbnails were never updated.
- The ``cropscale`` filter converts images with transparency to RGB when the
  thumbnail is a JPEG; before, it failed and returned the original image.
- ``etag_request_processor`` no longer crashes with a ``TypeError`` when the
  changedate extension isn't registered: ``Page.last_modified()`` takes an
  optional ``request`` now, with and without the extension.
- The changedate extension's ``Last-Modified`` header is correct when
  ``TIME_ZONE`` isn't UTC; before, it was off by the time zone's UTC offset. Pages without
  a modification date no longer crash ``last_modified_response_processor``.
- The ``medialibrary_orphans`` management command works with a ``MEDIA_ROOT``
  which is a ``pathlib.Path`` or lacks a trailing slash; before, it crashed or
  reported every file as orphaned.
- The media library's ZIP import names files ``file.<ext>`` when nothing of
  their name survives ``slugify()`` (e.g. ``中文.jpg``); before, they became
  hidden files such as ``.jpg``. Overwriting no longer crashes when several
  media files share the same file.
- ``debug_sql_queries_response_processor`` labels the total query time with
  ``s`` instead of ``ms``; Django records it in seconds.
- Navigations containing a page which redirects to another page no longer
  crash with a ``TypeError`` when ``FEINCMS_FRONTEND_LANGUAGES`` is set. The
  translations extension uses the active language to translate redirect
  targets when there's no request.
- Pages whose ``redirect_to`` names an unknown model (e.g. one which has been
  removed) no longer crash with a ``LookupError``; ``get_model_instance()``
  returns ``None`` for them.
- The page admin shows the object referenced by ``redirect_to`` next to the
  field again; the widget overrode a method Django stopped calling in 2.1.
- ``Page.objects.best_match_for_path()`` (and therefore the frontend with
  ``best_match=True``) continues with shorter paths when the longest match is
  below an inactive page; before, it gave up and the request ended in a 404.
- Contents nested too deeply render as an empty string; before,
  ``feincms_render_region`` crashed with a ``TypeError`` and
  ``feincms_render_content`` rendered ``None``.
- ``FEINCMS_MEDIAFILE_OVERWRITE`` keeps working after
  ``MediaFile.reconfigure(upload_to=...)``; before, files replaced after such a
  call got a new name when the media file admin had been used before it.
- ``Last-Modified`` and ``Expires`` headers copied from the responses of
  application contents are correct when ``TIME_ZONE`` isn't UTC; before, they
  were off by the time zone's UTC offset. Malformed values are ignored instead
  of crashing.
- ``lookup_translations(language_code)`` caches the translations it finds under
  the language it was asked for; before, it used the active language, so a
  later ``get_translation()`` could return a translation in the wrong language.
- ``redirect_to`` values only reference objects when app label and model name
  are separated by a dot; before, any character matched (e.g. ``pageXpage:1``).
- Raised the minimum version of Pillow to 9.1, which added the
  ``Image.Resampling`` enum the thumbnailers use.
- The ``medialibrary_to_filer`` management command supports custom user models
  and reports missing content types with an error instead of an
  ``AssertionError`` when it is loaded.
- The admin builds its HTML snippets with ``format_html()``, so values such
  as object URLs in the tree editor and template titles are escaped.
- The media library's ZIP export reads the media files through their storage
  and streams them into the archive, so it no longer needs local file paths or
  loads whole files into memory. Entries are dated with the files'
  modification time (or the media file's creation date) instead of the inode
  change time. The export runs a few queries instead of several per file.
- ``PageSitemap`` checks whether the ancestors of pages are active in a
  subquery instead of running one query per page.
- The media library's ZIP export is saved to the media files' storage in a
  ``feincms_exports/`` folder instead of the root of ``MEDIA_ROOT``, so it also
  works with storages such as S3. Exports older than a day are deleted when
  the next export runs. Exports created by earlier versions
  (``export_*.zip`` in ``MEDIA_ROOT``) aren't deleted automatically.
- The media library's ZIP import and export only report expected errors (a
  broken ZIP file, an unknown category, storage errors) as admin messages, and
  log them. Other exceptions aren't hidden behind a message anymore.
- Templates with ``enforce_leaf`` are checked whenever a page is attached to a
  page using them: when adding a page, when changing its parent and when
  moving it in the tree editor. Before, pages with an ``override_url`` or
  inactive pages skipped the check, the tree editor didn't check at all, and
  editing a page checked its stored parent instead of the new one. Pages
  already below such a page can still be edited.
- ``ContactFormContent`` sends its mails from ``DEFAULT_FROM_EMAIL`` with the
  visitor's address as ``Reply-To``; before, the visitor's address was the
  sender, which fails SPF and DMARC checks on most hosts. Sending errors are
  logged and shown in the form instead of being silently ignored. The default
  form has a honeypot field (``website``), hidden by the default template:
  submissions which fill it in aren't sent. Custom ``form.html`` templates
  should hide the field too.
- ``VideoContent`` embeds YouTube videos with an ``<iframe>`` instead of Flash
  (with ``referrerpolicy="strict-origin-when-cross-origin"``, without a
  referrer YouTube refuses to play the video).
  The sf.tv portal has been removed (sf.tv doesn't exist anymore, and the
  template always showed the same video); those links are rendered as links.
- Media library categories with subcategories can't get a parent in the
  admin anymore, which created a third level. Categories have two levels:
  only root categories can be parents.
- Documented how to switch the rich text editor to the bundled TinyMCE 7
  template, and its GPL license. TinyMCE 4 stays the default.
- **Security:** Updated the bundled jQuery from 1.11.3 to 3.7.1 and jQuery UI
  from 1.10.3 to 1.13.3; the old versions have known XSS vulnerabilities.
  Custom admin JavaScript using ``feincms.jQuery`` may need updates for
  jQuery 3, e.g. ``.on("load", ...)`` instead of ``.load(...)``.
- Pages moved to another parent in the page change form get the new URL, and
  so do their descendants; before, django-mptt 0.19+ restored the old one.
  ``Page.save(update_fields=[...])`` also saves the page's own URL when it
  rewrites the descendants' URLs. Loading pages with ``only()`` or ``defer()``
  no longer runs an extra query per page.
- The page form checks whether the URL is taken under the parent the page is
  moved to; before, it checked the current parent.
- ``feincms_nav`` with ``depth`` greater than 1 no longer shows the
  grandchildren of inactive pages; before, the children were hidden but their
  own children showed up.
- With ``FEINCMS_TRANSLATION_POLICY = "EXPLICIT"``, ``?set_language=xx``
  redirects to the same URL without the parameter; before, the redirect kept
  it and redirected again, forever.
- Content blocks with a media file no longer crash the admin form when an
  unknown media file id is entered; the form shows the validation error again.
- Saving a new media file whose file can't be read logs the error again;
  before, the log message itself crashed with a ``ValueError``.
- **Security:** ``{% app_reverse %}`` HTML-escapes the URL it outputs, like
  Django's ``{% url %}``. ``reverse()`` leaves ``'`` and ``&`` in arguments
  alone, so an argument containing ``'`` could break out of a single-quoted
  attribute or a JavaScript string.
- ``feincms_render_region_appcontent`` outputs the application's HTML;
  before, it was escaped and shown as text.
- ``app_reverse`` (and ``{% app_reverse %}``) works again when an application
  is integrated on several pages but none of them is in the active language;
  it uses the first one as intended. Since v26.10.1 it crashed with a
  ``StopIteration``.
- ``ContactForm`` rejects subjects with line breaks with a validation error;
  before, sending the mail failed with a server error (``BadHeaderError``).
- The contact form's plain text mail no longer HTML-escapes what visitors
  entered (``O&#x27;Brien &lt;…&gt;``). Projects with their own
  ``content/contactform/email.txt`` should wrap it in
  ``{% autoescape off %}``.
- The contact form no longer crashes for logged-in users of custom user
  models without ``get_full_name()`` or a field called ``email``; it uses
  ``EMAIL_FIELD`` for the initial email address.


Features
--------

- **Backwards incompatible:** The ``TreeEditor`` is now built on
  django-mptt's ``DraggableMPTTAdmin`` (it requires django-mptt 0.25 or
  better). The drag and drop, collapsing and keyboard navigation code
  comes from django-mptt; FeinCMS keeps the
  editable booleans, object permissions, ``indented_short_title`` and the
  actions column. Changes:

  - The drag handle and expand/collapse toggle live in a new first column,
    ``tree_actions``. The ``#page_marker-<pk>`` and ``.drag_handle``
    elements are gone; use ``.tree-node[data-pk]`` and ``.drag-handle``.
  - The collapsed nodes are stored in the browser's local storage instead of
    a cookie, so everybody starts with a collapsed tree once.
  - "Expand tree" and "Collapse tree" are object tools instead of a
    "Shortcuts" box in the filter sidebar.
  - AJAX requests send ``cmd`` instead of ``__cmd`` (``__cmd`` still works).
    Moves with unknown pks get a "FAIL" response instead of a 400.
  - Moves are logged in the admin log.
  - Pages are 2000 items long by default (``list_per_page``), as in
    django-mptt.
  - The tree editor template doesn't load ``feincms.jQuery`` and
    ``js.cookie.js`` anymore.

v26.12.2 (2026-12-16)
~~~~~~~~~~~~~~~~~~~~~

- Dropped support for Python 3.10, which has reached its end of life. Python
  3.11 or better is required now.
- Dropped support for Django 3.2, which has reached its end of life. Django
  4.2 or better is required now.
- The item editor's add view no longer crashes when a POST request lacks the
  ``template_key``; the form reports the missing field instead.
- ``granular_now()`` (datepublisher extension) no longer emits a deprecation
  warning on Django 4.2, and returns correct offsets for pytz time zones on
  Django 5 and later (it returned the zone's local mean time offset, e.g.
  +00:53 for Europe/Copenhagen).
- ``granular_now()`` (datepublisher extension) converts aware values to the
  time zone before rounding them. Before, it read the UTC wall clock of
  ``timezone.now()`` as local time, so publication dates were off by the time
  zone's UTC offset: pages went live late east of UTC and early west of it,
  and their default publication date was wrong too.
- Fixed the media library's ZIP import losing the categories of media files
  stored in a FeinCMS export.
- The media library's ZIP import no longer aborts halfway or loses
  translations and categories when a FeinCMS export has incomplete or
  malformed metadata, e.g. a file added to the export later on. Entries
  without metadata are imported like files from a plain ZIP file.
- Importing a ZIP file with "overwrite" no longer fails with an
  ``IntegrityError`` when a file to be overwritten already has a caption in
  the default language; the existing caption is kept.
- The media library's ZIP import uses ``/`` in storage paths on Windows too
  when overwriting files; before, the directories of the archive's entries
  were joined with ``\``.
- The media library's ZIP import reads every entry of an archive with
  duplicate file names; before, all of them got the content of the last one.
- **Security:** The media library's ZIP export adds a random part to the file
  name; before, the name only consisted of the site's domain and the date, so
  anyone could guess the URL of an export in the publicly served
  ``MEDIA_ROOT``.

v26.12.1 (2026-12-16)
~~~~~~~~~~~~~~~~~~~~~

- **Security:** Page titles and category names are escaped in the admin's
  list filters; before, a user who could edit them could inject HTML and
  JavaScript into the changelists of other admin users (#753).
- **Security:** The media library admin escapes file names, and the ZIP
  import slugifies the directories of the archive's entries; before, an
  uploaded ZIP file could inject HTML and JavaScript into the media file
  changelist (#754). The import's overwrite mode no longer changes the
  ``upload_to`` of the field shared by all media files.
- **Security:** The translations extension only redirects to targets which
  pass ``url_has_allowed_host_and_scheme()``; before, a path starting with
  ``//`` (e.g. a decoded ``/%2Fevil.example/``) redirected to another host
  (#755).
- **Security:** The media library's actions (adding media files to a category,
  exporting them as a ZIP file) require the change permission; before, users
  with only the view permission could run them (#756).
- Fixed the media library's ZIP export, which always failed.
- Switched the packaging from setuptools to hatchling and ``pyproject.toml``.

v26.10.1 (2026-10-24)
~~~~~~~~~~~~~~~~~~~~~

- Dropped support for Python 3.8 and 3.9; both versions have reached their end
  of life. Python 3.10 or better is required now.
- Replaced the raw SQL ``LENGTH()`` in ``Page.objects.best_match_for_path``
  with Django's ``Length`` database function, fixing page lookups on
  databases without a ``LENGTH`` function such as MSSQL.
- The translations extension no longer stores the language in the session;
  it only uses the language cookie, like Django itself since Django 4.0.
- Clarified the migrations documentation: ``makemigrations`` creates the
  packages referenced in ``MIGRATION_MODULES`` and has to run first.
- Improved the documentation of the ``ct_tracker`` extension.
- Redirects to a page's translation now fall back to the original target if
  the translation is inactive instead of redirecting to a 404.
- Added Django 6.0 and 6.1 and Python 3.14 and 3.15 support.


v26.2.1 (2026-02-11)
~~~~~~~~~~~~~~~~~~~~

- Fixed double submission issue when changing page templates in the admin by
  disabling submit buttons after template change confirmation.
- Added end-to-end tests using Playwright to verify browser-based functionality.
  Run with ``tox -e e2e``.
- Optimized JavaScript performance by using JSON strings instead of inline
  JavaScript structures and removing whitespace from JSON output.
- Removed IE8 compatibility shims (``Array.indexOf``).
- Dropped legacy clearfix CSS hack.


v25.5.1 (2025-05-05)
~~~~~~~~~~~~~~~~~~~~

- Added Python 3.13 support.
- Fixed Django 5.1 compatibility issue with tab generation in admin (fieldsets
  now include ``<details>`` and ``<summary>`` elements).
- Fixed preview handler to properly return 404 instead of 500 when re-entering
  with insufficient arguments.


v24.12.3 (2024-12-21)
~~~~~~~~~~~~~~~~~~~~~

- Fixed tinymce 7 state management.


v24.12.2 (2024-12-20)
~~~~~~~~~~~~~~~~~~~~~

- Fixed tinymce 7 toolbar configuration.


v24.12.1 (2024-12-17)
~~~~~~~~~~~~~~~~~~~~~

- Added a tinymce 7 integration for the richtext content type.
- Fixed documentation example (``User.is_authenticated`` is now a boolean).
- Minor code quality improvements.


v24.8.2 (2024-08-08)
~~~~~~~~~~~~~~~~~~~~

- Minor fixes.


v24.8.1 (2024-08-07)
~~~~~~~~~~~~~~~~~~~~

- Fixed another edge case: JPEGs cannot be saved as RGBA.
- Added Django 5.1 to the CI.


v24.7.1 (2024-07-10)
~~~~~~~~~~~~~~~~~~~~

- Fixed the read the docs build.
- Disabled the CKEditor 4 version nag.


v24.4.2 (2024-04-18)
~~~~~~~~~~~~~~~~~~~~

- Fixed the filters to work with Django 5.


v24.4.1 (2024-04-16)
~~~~~~~~~~~~~~~~~~~~

- Forwarded cookies set by ``ApplicationContent`` apps to the final response.
- Added support for webp image formats to the media library.


v24.4.0 (2024-04-08)
~~~~~~~~~~~~~~~~~~~~

- Fetched the CSRF token value from the input field instead of from the cookie.
  This allows making the CSRF cookie ``httponly``. Thanks to Samuel Lim for the
  contribution!


v23.12.0 (2023-12-22)
~~~~~~~~~~~~~~~~~~~~~

- Added Python 3.12, Django 5.0.
- Closed images after reading their dimensions. Raised the logging level to
  exception when thumbnailing fails. Thanks to Jeroen Pulles for those two
  contributions!


`v23.8.0`_ (2023-08-07)
~~~~~~~~~~~~~~~~~~~~~~~

.. _v23.8.0: https://github.com/feincms/feincms/compare/v23.1.0...v23.8.0

- Made the filter argument of content base's ``get_queryset`` method optional.
  This enables easier interoperability of FeinCMS content types with feincms3
  plugins.
- Added Python 3.11.
- Fixed the Pillow resampling constant.


`v23.1.0`_ (2023-03-09)
~~~~~~~~~~~~~~~~~~~~~~~

.. _v23.1.0: https://github.com/feincms/feincms/compare/v22.4.0...v23.1.0

- Fixed a place where ``ACTION_CHECKBOX_NAME`` was imported from the wrong
  place.
- Dropped the ``is_dst`` argument to ``timezone.make_aware``.
- Added Django 4.1 and 4.2 to the CI matrix.


`v22.4.0`_ (2022-06-02)
~~~~~~~~~~~~~~~~~~~~~~~

.. _v22.4.0: https://github.com/feincms/feincms/compare/v22.3.0...v22.4.0

- Changed the ``template_key`` field type to avoid boring migrations because of
  changing choices.


`v22.3.0`_ (2022-05-17)
~~~~~~~~~~~~~~~~~~~~~~~

.. _v22.3.0: https://github.com/feincms/feincms/compare/v22.2.0...v22.3.0

- The ``render()`` methods of bundled content types have been changed to return
  a tuple instead of a HTML fragment in FeinCMS v22.0.0. This was backwards
  incompatible in some scenarios. Those methods have been changed to return a
  tuple subclass which automatically renders a HTML fragment if evaluated in a
  string context.


`v22.2.0`_ (2022-05-06)
~~~~~~~~~~~~~~~~~~~~~~~

.. _v22.2.0: https://github.com/feincms/feincms/compare/v22.1.0...v22.2.0

- Dropped support for Python < 3.8.
- Fixed the thumbnailing support of the ``MediaFileForeignKey``. It has been
  broken since Django switched to template-based widget rendering.


`v22.1.0`_ (2022-03-31)
~~~~~~~~~~~~~~~~~~~~~~~

.. _v22.1.0: https://github.com/feincms/feincms/compare/v22.0.0...v22.1.0

- Fixed the ``feincms_render_level`` render recursion protection.
- Wrapped the recursive saving of pages in a transaction, so if anything fails
  we have a consistent state.
- Dropped more compatibility code for Django 1.x.
- Made ``medialibrary_orphans`` work again.
- Removed the ``six`` dependency since we're Python 3-only now.
- Updated the pre-commit hooks, cleaned up the JavaScript a bit.


`v22.0.0`_ (2022-01-07)
~~~~~~~~~~~~~~~~~~~~~~~

.. _v22.0.0: https://github.com/feincms/feincms/compare/v1.20.0...v22.0.0

- **Possibly backwards incompatible** Changed all bundled content types'
  ``render()`` methods to return the ``(template_name, context)`` tuple instead
  of rendering content themselves.
- Dropped compatibility guarantees with Python < 3.6, Django < 3.2.
- Added pre-commit.
- The default view was changed to accept the path as a ``path`` keyword
  argument, not only as a positional argument.
- Changed the item editor action buttons CSS to not use transitions so that the
  sprite buttons look as they should.


`v1.20.0`_ (2021-03-22)
~~~~~~~~~~~~~~~~~~~~~~~

- Changed ``#main`` to the more specific ``#feincmsmain`` so that it doesn't
  collide with Django's admin panel markup.
- Stopped the JavaScript code from constructing invalid POST action URLs in the
  change form.
- Renamed the main branch to main.
- Switched to a declarative setup.
- Switched to GitHub actions.
- Sorted imports.
- Reformated the JavaScript code using prettier.
- Added Python up to 3.9, Django up to the main branch (the upcoming 4.0) to
  the CI list.


`v1.19.0`_ (2021-03-04)
~~~~~~~~~~~~~~~~~~~~~~~

- Fixed a bug where the thumbnailer would try to save JPEGs as RGBA.
- Reformatted the code using black, again.
- Added Python 3.8, Django 3.1 to the build.
- Added the Django 3.2 `.headers` property to the internal dummy response used
  in the etag request processor.
- Added a workaround for ``AppConfig``-autodiscovery related crashes. (Because
  ``feincms.apps`` now has more meanings). Changed the documentation to prefer
  ``feincms.content.application.models.*`` to ``feincms.apps.*``.
- Updated the TinyMCE CDN URL to an version which doesn't show JavaScript
  alerts.
- Added missing ``on_delete`` values to the django-filer content types.


`v1.18.0`_ (2020-01-21)
~~~~~~~~~~~~~~~~~~~~~~~

- Added a style checking job to the CI matrix.
- Dropped compatibility with Django 1.7.


`v1.17.0`_ (2019-11-21)
~~~~~~~~~~~~~~~~~~~~~~~

- Added compatibility with Django 3.0.


`v1.16.0`_ (2019-02-01)
~~~~~~~~~~~~~~~~~~~~~~~

- Reformatted everything using black.
- Added a fallback import for the ``staticfiles`` template tag library
  which will be gone in Django 3.0.


`v1.15.0`_ (2018-12-21)
~~~~~~~~~~~~~~~~~~~~~~~

- Actually made use of the timeout specified as
  ``FEINCMS_THUMBNAIL_CACHE_TIMEOUT`` instead of the hardcoded value of
  seven days.
- Reverted the deprecation of navigation extension autodiscovery.
- Fixed the item editor JavaScript and HTML to work with Django 2.1's
  updated inlines.
- Fixed ``TranslatedObjectManager.only_language`` to evaluate callables
  before filtering.
- Changed the ``render`` protocol of content types to allow returning a
  tuple of ``(ct_template, ct_context)`` which works the same way as
  `feincms3's template renderers
  <https://feincms3.readthedocs.io/en/latest/guides/rendering.html>`__.


`v1.14.0`_ (2018-08-16)
~~~~~~~~~~~~~~~~~~~~~~~

- Added a central changelog instead of creating release notes per
  release because development is moving more slowly owing to the stable
  nature of FeinCMS.
- Fixed history (revision) form, recover form and breadcrumbs when
  FeinCMS is used with Reversion 2.0.x. This accommodates refactoring
  that took place in `Reversion 1.9 and 2.0
  <https://django-reversion.readthedocs.io/en/stable/changelog.html>`_.
  If you are upgrading Reversion (rather than starting a new project),
  please be aware of the significant interface changes and database
  migrations in that product, and attempt upgrading in a development
  environment before upgrading a live site.
- Added ``install_requires`` back to ``setup.py`` so that dependencies
  are installed automatically again. Note that some combinations of e.g.
  Django and django-mptt are incompatible -- look at the `Travis CI
  build configuration
  <https://github.com/feincms/feincms/blob/master/.travis.yml>`_ to find
  out about supported combinations.
- Fixed a few minor compatibility and performance problems.
- Added a new ``FEINCMS_THUMBNAIL_CACHE_TIMEOUT`` setting which allows
  caching whether a thumb exists instead of calling ``storage.exists()``
  over and over (which might be slow with remote storages).
- Fixed random reordering of applications by using an ordered dictionary
  for apps.
- Increased the length of the caption field for media file translations.
- Fixed ``feincms.contrib.tagging`` to actually work with Django
  versions after 1.9.x.


.. _v1.14.0: https://github.com/feincms/feincms/compare/v1.13.0...v1.14.0
.. _v1.15.0: https://github.com/feincms/feincms/compare/v1.14.0...v1.15.0
.. _v1.16.0: https://github.com/feincms/feincms/compare/v1.15.0...v1.16.0
.. _v1.17.0: https://github.com/feincms/feincms/compare/v1.16.0...v1.17.0
.. _v1.18.0: https://github.com/feincms/feincms/compare/v1.17.0...v1.18.0
.. _v1.19.0: https://github.com/feincms/feincms/compare/v1.18.0...v1.19.0
.. _v1.20.0: https://github.com/feincms/feincms/compare/v1.19.0...v1.20.0
