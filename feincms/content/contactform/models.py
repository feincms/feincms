"""
Simple contact form for FeinCMS. The default form class has name, email,
subject and content fields, content being the only one which is not required.
You can provide your own comment form by passing an additional
``form=YourClass`` argument to the ``create_content_type`` call.
"""

import logging

from django import forms
from django.conf import settings
from django.core.mail import EmailMessage
from django.core.validators import RegexValidator
from django.db import models
from django.http import HttpResponseRedirect
from django.template.loader import render_to_string
from django.utils.translation import gettext_lazy as _


logger = logging.getLogger(__name__)

#: Name of the honeypot field: people don't see it, spam bots fill it in
HONEYPOT = "website"


class ContactForm(forms.Form):
    name = forms.CharField(label=_("name"))
    email = forms.EmailField(label=_("email"))
    # The subject becomes a mail header, which can't contain line breaks.
    # Browsers don't put them into text inputs, so only bots send them.
    subject = forms.CharField(
        label=_("subject"),
        validators=[RegexValidator(r"[\r\n]", inverse_match=True)],
    )

    content = forms.CharField(widget=forms.Textarea, required=False, label=_("content"))

    website = forms.CharField(
        required=False,
        label=_("Leave this field empty"),
        widget=forms.TextInput(attrs={"autocomplete": "off", "tabindex": "-1"}),
    )


class ContactFormContent(models.Model):
    form = ContactForm

    email = models.EmailField()
    subject = models.CharField(max_length=200)

    class Meta:
        abstract = True
        verbose_name = _("contact form")
        verbose_name_plural = _("contact forms")

    @classmethod
    def initialize_type(cls, form=None):
        if form:
            cls.form = form

    def process(self, request, **kwargs):
        if request.GET.get("_cf_thanks"):
            self.rendered_output = render_to_string(
                "content/contactform/thanks.html", {"content": self}, request=request
            )
            return

        if request.method == "POST":
            form = self.form(request.POST)

            if form.is_valid():
                data = dict(form.cleaned_data)
                if data.pop(HONEYPOT, None):
                    # Pretend success, so that the bot doesn't try again
                    return HttpResponseRedirect("?_cf_thanks=1")

                try:
                    self.send(data)
                except OSError:  # Includes smtplib.SMTPException
                    logger.exception("Sending the contact form failed")
                    form.add_error(
                        None,
                        _("Your message could not be sent. Please try again later."),
                    )
                else:
                    return HttpResponseRedirect("?_cf_thanks=1")
        else:
            initial = {"subject": self.subject}
            user = request.user
            if user.is_authenticated:
                # Custom user models don't have to provide get_full_name() or
                # a field called email
                initial["email"] = getattr(user, user.get_email_field_name(), "")
                if hasattr(user, "get_full_name"):
                    initial["name"] = user.get_full_name()

            form = self.form(initial=initial)

        self.rendered_output = render_to_string(
            "content/contactform/form.html",
            {"content": self, "form": form},
            request=request,
        )

    def send(self, data):
        """
        Send the form's data to ``self.email``. The mail comes from
        ``DEFAULT_FROM_EMAIL``, so that it passes SPF and DMARC checks; replies
        go to the address entered in the form.
        """
        EmailMessage(
            data["subject"],
            render_to_string("content/contactform/email.txt", {"data": data}),
            settings.DEFAULT_FROM_EMAIL,
            [self.email],
            reply_to=[data["email"]],
        ).send()

    def render(self, **kwargs):
        return getattr(self, "rendered_output", "")
