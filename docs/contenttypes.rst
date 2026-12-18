.. _contenttypes:

==================================================
Content types - what your page content is built of
==================================================

You will learn how to add your own content types and how you can
render them in a template.


What is a content type anyway?
==============================

In FeinCMS, a content type is something to attach as content to a base model,
for example a CMS Page (the base model) may have several rich text components
associated to it (those would be RichTextContent content types).

Every content type knows, amongst other things, how to render itself.
Think of content types as "snippets" of information to appear on a page.


Rendering contents in your templates
====================================

Simple:

::

    <div id="content">
        {% block content %}
        {% for content in feincms_page.content.main %}
            {{ content.render }}
        {% endfor %}
        {% endblock %}
    </div>

    <div id="sidebar">
        {% block sidebar %}
        {% for content in feincms_page.content.sidebar %}
            {{ content.render }}
        {% endfor %}
        {% endblock %}
    </div>


Implementing your own content types
===================================

The minimal content type is an abstract Django model with a :func:`render`
method, nothing else::

    class TextileContent(models.Model):
        content = models.TextField()

        class Meta:
            abstract = True

        def render(self, **kwargs):
            return textile(self.content)


All content types' :func:`render` methods must accept ``**kwargs``. This
allows easily extending the interface with additional parameters. But more
on this later.

FeinCMS offers a method on :class:`feincms.models.Base` called
:func:`create_content_type` which will create concrete content types from
your abstract content types. Since content types can be used for different
CMS base models such as pages and blog entries (implementing a rich text
or an image content once and using it for both models makes lots of sense)
your implementation needs to be abstract. :func:`create_content_type` adds
a few utility methods and a few model fields to build the concrete type,
a foreign key to the base model (f.e. the :class:`Page`) and
several properties indicating where the content block will be positioned
in the rendered result.


.. note::

   The examples on this page assume that you use the
   :class:`~feincms.module.page.models.Page` CMS base model. The principles
   outlined apply for all other CMS base types.


The complete code required to implement and include a custom markdown content
type is shown here::

    from markdown2 import markdown
    from feincms.module.page.models import Page
    from django.db import models

    class MarkdownPageContent(models.Model):
        content = models.TextField()

        class Meta:
            abstract = True

        def render(self, **kwargs):
            return markdown(self.content)

    Page.create_content_type(MarkdownPageContent)


There are three field names you should not use because they are added
by ``create_content_type``: These are ``parent``, ``region`` and ``ordering``.
These fields are used to specify the place where the content will be
placed in the output.


Customizing the render method for different regions
===================================================

The default ``render`` method uses the region key to find a render method
in your concrete content type and calls it. This allows you to customize
the output depending on the region; you might want to show the same
content differently in a sidebar and in the main region for example.
If no matching method has been found a ``NotImplementedError`` is raised.

This ``render`` method tries to be a sane default, nothing more. You can
simply override it and put your own code there if you do not any
differentiation, or if you want to do it differently.

All ``render`` methods should accept ``**kwargs``. Some render methods might
need the request, for example to determine the correct Google Maps API
key depending on the current domain. The two template tags ``feincms_render_region``
and ``feincms_render_content`` pass the current rendering context as a
keyword argument too.

The example above could be rewritten like this::

   {% load feincms_tags %}

    <div id="content">
        {% block content %}
        {% for content in feincms_page.content.main %}
            {% feincms_render_content content request %}
        {% endfor %}
        {% endblock %}
    </div>

    <div id="sidebar">
        {% block sidebar %}
        {% for content in feincms_page.content.sidebar %}
            {% feincms_render_content content request %}
        {% endfor %}
        {% endblock %}
    </div>


Or even like this::

   {% load feincms_tags %}

    <div id="content">
        {% block content %}
        {% feincms_render_region feincms_page "main" request %}
        {% endblock %}
    </div>

    <div id="sidebar">
        {% block sidebar %}
        {% feincms_render_region feincms_page "sidebar" request %}
        {% endblock %}
    </div>


This does exactly the same, but you do not have to loop over the page content
blocks yourself. You need to add the request context processor to your list
of context processors for this example to work.


.. _contenttypes-extramedia:

Extra media for content types
=============================

Some content types require extra CSS or javascript to work correctly. The
content types have a way of individually specifying which CSS and JS files
they need. The mechanism in use is almost the same as the one used in
`form and form widget media`_.

.. _`form and form widget media`: http://docs.djangoproject.com/en/dev/topics/forms/media/

Include the following code in the `<head>` section of your template to include
all JS and CSS media file definitions::

    {{ feincms_page.content.media }}


The individual content types should use a ``media`` property do define the
media files they need::

    from django import forms
    from django.db import models
    from django.template.loader import render_to_string


    class MediaUsingContentType(models.Model):
        album = models.ForeignKey('gallery.Album')

        class Meta:
            abstract = True

        @property
        def media(self):
            return forms.Media(
                css={'all': ('gallery/gallery.css',),},
                js=('gallery/gallery.js',),
                )

        def render(self, **kwargs):
            return render_to_string('content/gallery/album.html', {
                'content': self,
                })


Please note that you can't define a ``Media`` inner class (yet). You have to
provide the ``media`` property yourself. As with form and widget media definitions,
either ``STATIC_URL`` or ``MEDIA_URL`` (in this order) will be prepended to
the media file path if it is not an absolute path already.

Alternatively, you can use the ``media_property`` function from django.forms
to implement the functionality, which then also supports inheritance
of media files::

    from django.forms.widgets import media_property

    class MediaUsingContentType(models.Model):
        class Media:
            js = ('whizbang.js',)

    MediaUsingContentType.media = media_property(MediaUsingContentType)



.. _contenttypes-processfinalize:

Influencing request processing through a content type
=====================================================

Since FeinCMS 1.3, content types are not only able to render themselves, they
can offer two more entry points which are called before and after the response
is rendered. These two entry points are called :func:`process` and :func:`finalize`.

:func:`process` is called before rendering the template starts. The method always
gets the current request as first argument, but should accept ``**kwargs`` for
later extensions of the interface. This method can short-circuit
the request-response-cycle simply by returning any response object. If the return
value is a ``HttpResponse``, the standard FeinCMS view function does not do any
further processing and returns the response right away.

As a special case, if a :func:`process` method returns ``True`` (for successful
processing), ``Http404`` exceptions raised by any other content type on the
current page are ignored. This is especially helpful if you have several
``ApplicationContent`` content types on a single page.

:func:`finalize` is called after the response has been rendered. It receives
the current request and response objects. This function is normally used to
set response headers inside a content type or do some other post-processing.
If this function has any return value, the FeinCMS view will return this value
instead of the rendered response.

Here's an example form-handling content which uses all of these facilities::

    class FormContent(models.Model):
        class Meta:
            abstract = True

        def process(self, request, **kwargs):
            if request.method == 'POST':
                form = FormClass(request.POST)
                if form.is_valid():
                    # Do something with form.cleaned_data ...

                    return HttpResponseRedirect('?thanks=1')

            else:
                form = FormClass()

            self.rendered_output = render_to_string('content/form.html', {
                'form': form,
                'thanks': request.GET.get('thanks'),
                })

        def render(self, **kwargs):
            return getattr(self, 'rendered_output', u'')

        def finalize(self, request, response):
            # Always disable caches if this content type is used somewhere
            response['Cache-Control'] = 'no-cache, must-revalidate'


.. note::

   Please note that the ``render`` method should not raise an exception if
   ``process`` has not been called beforehand.

.. warning::

   The FeinCMS page module views
   guarantee that ``process`` is called beforehand, other modules may not do
   so. ``feincms.module.blog`` for instance does not.


Bundled content types
=====================

Application content
-------------------
.. module:: feincms.content.application.models
.. class:: ApplicationContent()

Used to let the administrator freely integrate 3rd party applications into
the CMS. Described in :ref:`integration-applicationcontent`.

Contact form content
--------------------
.. module:: feincms.content.contactform.models
.. class:: ContactFormContent()

Simple contact form. Also serves as an example how forms might be used inside
content types.

Mails are sent from ``DEFAULT_FROM_EMAIL`` to the address configured in the
content, with the visitor's address as ``Reply-To``. The default form has a
honeypot field called ``website`` against spam; templates rendering the form
have to hide it (the default ``content/contactform/form.html`` does).

Inline files
------------
.. module:: feincms.content.file.models
.. class:: FileContent()

Simple content types holding just a file.
You should probably use the MediaFileContent though.

Inline images
-------------
.. module:: feincms.content.image.models
.. class:: ImageContent()

Simple content types holding just an image with a
position. You should probably use the MediaFileContent though.

Additional arguments for :func:`~feincms.models.Base.create_content_type`:

* ``POSITION_CHOICES``

* ``FORMAT_CHOICES``

Media library integration
-------------------------
.. module:: feincms.module.medialibrary.contents
.. class:: MediaFileContent()

Mini-framework for arbitrary file types with customizable rendering
methods per-filetype.  Add 'feincms.module.medialibrary' to INSTALLED_APPS.

Additional arguments for :func:`~feincms.models.Base.create_content_type`:

* ``TYPE_CHOICES``: (mandatory)

  A list of tuples for the type choice radio input fields.

  This field allows the website administrator to select a suitable presentation
  for a particular media file. For example, images could be shown as thumbnail
  with a lightbox or offered as downloads. The types should be specified as
  follows for this use case::

     ..., TYPE_CHOICES=(('lightbox', _('lightbox')), ('download', _('as download'))),

  The ``MediaFileContent`` tries loading the following templates in order for
  a particular image media file with type ``download``:

  * ``content/mediafile/image_download.html``
  * ``content/mediafile/image.html``
  * ``content/mediafile/download.html``
  * ``content/mediafile/default.html``

  The media file type is stored directly on
  :class:`~feincms.module.medialibrary.models.MediaFile`.

  The file type can also be used to select templates which can be used
  to further customize the presentation of mediafiles, f.e.
  ``content/mediafile/swf.html`` to automatically generate the necessary
  ``<object>`` and ``<embed>`` tags for flash movies.


Raw content
-----------
.. module:: feincms.contents
.. class:: RawContent()

Raw HTML code, f.e. for flash movies or javascript code.


Rich text
---------
.. module:: feincms.contents
.. class:: RichTextContent()

Rich text editor widget, stripped down to the essentials; no media support,
only a few styles activated.

By default, ``RichTextContent`` uses the CDN-served version of TinyMCE 4.9.
This can be customized by overriding ``FEINCMS_RICHTEXT_INIT_TEMPLATE`` and
``FEINCMS_RICHTEXT_INIT_CONTEXT`` in your ``settings.py`` file.

If you only want to provide a different path to the TinyMCE javascript file,
you can do this as follows::

    FEINCMS_RICHTEXT_INIT_CONTEXT = {
        'TINYMCE_JS_URL': '/your_custom_path/tiny_mce.js',
    }

TinyMCE 4 has reached its end of life. FeinCMS also ships an initialization
template for TinyMCE 7, which loads TinyMCE 7.6 from a CDN::

    FEINCMS_RICHTEXT_INIT_TEMPLATE = 'admin/content/richtext/init_tinymce7.html'

It isn't the default because of its license: TinyMCE 7's open source version
is licensed under the GPL (version 2 or later), while FeinCMS uses the BSD
license. Using it under the GPL requires ``license_key: 'gpl'`` in the
``tinymce.init()`` call; otherwise you need a commercial license key. To pass
a license key or other options, extend ``init_tinymce7.html`` in your own
template and override its ``tinymce_init`` block. See TinyMCE's
`license key documentation
<https://www.tiny.cloud/docs/tinymce/latest/license-key/>`_. The template
doesn't use ``TINYMCE_JS_URL``; override its ``tinymce_script`` block to load
TinyMCE from somewhere else.

Additional arguments for :func:`~feincms.models.Base.create_content_type`:

* ``cleanse``:

  Either the dotted python path to a function or a function itself which
  accepts a HTML string and returns a cleansed version of it. A library which
  is often used for this purpose is
  `feincms-cleanse <https://pypi.python.org/pypi/feincms-cleanse>`_.


CKEditor 4
~~~~~~~~~~

Add the following settings to activate `CKEditor 4 <https://ckeditor.com/ckeditor-4/>`_::

    FEINCMS_RICHTEXT_INIT_TEMPLATE = 'admin/content/richtext/init_ckeditor.html'
    FEINCMS_RICHTEXT_INIT_CONTEXT = {
        'CKEDITOR_JS_URL': 'https://cdn.ckeditor.com/4.22.1/standard/ckeditor.js',
    }

CKEditor 4 is end of life; 4.22.1 is the last open source release. Later
versions need a commercial license. The bundled template only works with
CKEditor 4, not with CKEditor 5.


Other rich text libraries
~~~~~~~~~~~~~~~~~~~~~~~~~

Other rich text widgets can be wired up for the RichTextContent.
You would have to write two functions: One which is called when
rich text editing functionality is added ("richify"), and another
one which is called when functionality is removed ("poorify").
The second is necessary because rich text editors do not like
being dragged; when dragging a rich text content type, it is first
poorified and then richified again as soon as the content type has
been dropped into its final position.

To perform those operations
  * Add a function adding the new rich text editor to
    ``contentblock_init_handlers`` and to ``contentblock_move_handlers.richify``
  * Add a function removing the rich text editor to
    ``contentblock_move_handlers.poorify``


Section content
---------------
.. module:: feincms.content.section.models
.. class:: SectionContent()

Combined rich text editor, title and media file.


Template content
----------------
.. module:: feincms.contents
.. class:: TemplateContent()

This is a content type that just renders a template. The available
templates have to be specified when creating the content type::

    Page.create_content_type(TemplateContent, TEMPLATES=(
        ('content/template/something1.html', _('Something 1')),
        ('content/template/something2.html', _('Something 2')),
    ))

Also note that a template content is not sandboxed or specially rendered.
Whatever a django template can do a TemplateContent snippet can do too,
so be careful whom you grant write permissions.


Video inclusion code for youtube, vimeo etc.
--------------------------------------------
.. module:: feincms.content.video.models
.. class:: VideoContent

A easy-to-use content type that automatically generates Flash video inclusion code
from a website link. Currently only YouTube and Vimeo links are supported.



Restricting a content type to a subset of regions
=================================================

Imagine that you have developed a content type which really only makes sense in
the sidebar, not in the main content area. It is very simple to restrict a
content type to a subset of regions, the only thing you have to do is pass a
tuple of region keys to the create_content_type method::

    Page.create_content_type(SomeSidebarContent, regions=('sidebar',))


Note that the restriction only influences the content types shown in the
"Add new item"-dropdown in the item editor. The user may still choose to add
the SomeSidebarContent to the sidebar, for example, and then proceed to move the
content item into the main region.



Design considerations for content types
=======================================

Because the admin interface is already filled with information, it is sometimes
easier to keep the details for certain models outside the CMS content types.
Complicated models do not need to be edited directly in the CMS item editor,
you can instead use the standard Django administration interface for them, and
integrate them into FeinCMS by utilizing foreign keys. Already the bundled
FileContent and ImageContent models can be viewed as bad style in this respect,
because if you want to use a image or file more than once you need to upload it
for every single use instead of being able to reuse the uploaded file. The
media library module and MediaFileContent resolve at least this issue nicely by
allowing the website administrator to attach metadata to a file and
include it in a page by simply selecting the previously uploaded media file.



Configuring and self-checking content types at creation time
============================================================

So you'd like to check whether Django is properly configured for your content
type, or maybe add model/form fields depending on arguments passed at content
type creation time? This is very easy to achieve. The only thing you need to
do is adding a classmethod named :func:`initialize_type` to your content type, and
pass additional keyword arguments to :func:`create_content_type`.

If you want to see an example of these two uses, have a look at the
:class:`~feincms.module.medialibrary.contents.MediaFileContent`.

It is generally recommended to use this hook to configure content types
compared to putting the configuration into the site-wide settings file. This
is because you might want to configure the content type differently
depending on the CMS base model that it is used with.


Obtaining a concrete content type model
=======================================

The concrete content type models are stored in the same module as the CMS base
class, but they do not have a name using which you could import them. Accessing
internal attributes is hacky, so what is the best way to get a hold onto the
concrete content type?

There are two recommended ways. The example use a ``RawContent`` content type and
the Page CMS base class.

You could take advantage of the fact that ``create_content_type`` returns the
created model::

    from feincms.module.page.models import Page
    from feincms.contents import RawContent

    PageRawContent = Page.create_content_type(RawContent)


Or you could use :func:`content_type_for`::

    from feincms.contents import RawContent

    PageRawContent = Page.content_type_for(RawContent)
