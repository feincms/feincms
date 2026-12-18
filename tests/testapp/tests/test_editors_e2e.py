"""
End-to-end tests for the item editor and the tree editor, which run on the
bundled jQuery and jQuery UI.

Run with: tox -e e2e
"""

import os


try:
    import pytest
    from playwright.sync_api import expect

    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False
    pytest = None
    expect = None

from django.contrib.auth.models import User

from feincms.module.page.models import Page


os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")


if PLAYWRIGHT_AVAILABLE:

    @pytest.fixture
    def admin_page(page, live_server):
        User.objects.create_superuser("admin", "admin@test.com", "testpass123")
        # Keep the whole changelist table inside the viewport
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.goto(f"{live_server.url}/admin/login/")
        page.fill("#id_username", "admin")
        page.fill("#id_password", "testpass123")
        page.click('input[type="submit"]')

        errors = []
        page.on("pageerror", errors.append)
        yield page
        assert errors == []

    def drag(page, source, target_x, target_y):
        box = source.bounding_box()
        viewport = page.viewport_size
        # The mouse cannot reach elements outside the viewport
        assert box["x"] + box["width"] <= viewport["width"], (box, viewport)
        assert box["y"] + box["height"] <= viewport["height"], (box, viewport)
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(target_x, target_y, steps=10)
        page.mouse.up()

    # Native drag and drop is unreliable in headless Chromium, dispatch the
    # events like django-content-editor's own tests do
    _DRAG_AFTER = """([source, target]) => {
        const rect = document.querySelector(target).getBoundingClientRect()
        const machine = document.querySelector(".order-machine")
        const handle = document.querySelector(`${source} > h3`)
        const dataTransfer = new DataTransfer()
        for (const [type, el, y] of [
            ["dragstart", handle, rect.top],
            ["dragenter", machine, rect.bottom - 3],
            ["dragover", machine, rect.bottom - 3],
            ["drop", machine, rect.bottom - 3],
            ["dragend", handle, rect.top],
        ]) {
            el.dispatchEvent(new DragEvent(type, {
                bubbles: true, cancelable: true, dataTransfer,
                clientX: rect.left + 20, clientY: y,
            }))
        }
    }"""

    @pytest.mark.django_db
    @pytest.mark.e2e
    def test_item_editor(admin_page, live_server):
        page = admin_page
        test_page = Page.objects.create(
            title="Test Page", slug="test-page", template_key="base"
        )
        test_page.rawcontent_set.create(region="main", ordering=10, text="first")
        test_page.rawcontent_set.create(region="main", ordering=20, text="second")

        # Rich text editors hook into these handlers
        page.add_init_script(
            """
            window.calls = []
            document.addEventListener("DOMContentLoaded", () => {
              // Not on about:blank
              if (!window.contentblock_init_handlers) return
              contentblock_init_handlers.push(() => calls.push("init"))
              contentblock_move_handlers.richify.push((item) => {
                calls.push(`richify ${item[0].id}`)
              })
            })
            """
        )
        page.goto(f"{live_server.url}/admin/page/page/{test_page.pk}/change/")
        page.wait_for_selector(".order-machine")
        expect(page.locator(".order-machine .inline-related:visible")).to_have_count(2)
        page.wait_for_function("window.calls.includes('init')")
        assert "richify rawcontent_set-0" in page.evaluate("window.calls")

        # Add a content block through the plugin buttons
        page.locator(".order-machine-insert-target").first.click()
        page.locator(".plugin-button:has-text('Raw content')").click()
        page.locator("#rawcontent_set-2 textarea").fill("new")
        assert "richify rawcontent_set-2" in page.evaluate("window.calls")

        # The sequence which used to break FeinCMS' formsets: add two blocks,
        # move one of them, delete the other one, save
        page.evaluate("ContentEditor.addContent('rawcontent_set')")
        page.evaluate("ContentEditor.addContent('rawcontent_set')")
        page.locator("#rawcontent_set-3 textarea").fill("deleted")
        page.locator("#rawcontent_set-4 textarea").fill("moved")
        page.evaluate(_DRAG_AFTER, ["#rawcontent_set-4", "#rawcontent_set-0"])
        page.locator("#rawcontent_set-3 .inline-deletelink").click()

        # Move "second" after "moved"
        page.evaluate(_DRAG_AFTER, ["#rawcontent_set-1", "#rawcontent_set-3"])

        page.click("input[name=_continue]")
        expect(page.locator(".messagelist .success")).to_be_visible()
        assert [
            (content.text, content.region)
            for content in test_page.rawcontent_set.order_by("ordering")
        ] == [
            ("first", "main"),
            ("moved", "main"),
            ("second", "main"),
            ("new", "main"),
        ]

    @pytest.mark.django_db
    @pytest.mark.e2e
    def test_tree_editor(admin_page, live_server):
        page = admin_page
        first = Page.objects.create(
            title="First", slug="first", template_key="base", in_navigation=False
        )
        second = Page.objects.create(title="Second", slug="second", template_key="base")

        page.goto(f"{live_server.url}/admin/page/page/")

        # Toggle a boolean through the AJAX checkbox
        page.locator(f"#wrap_in_navigation_{first.pk} input").click()
        expect(page.locator(f"#wrap_in_navigation_{first.pk} input")).to_be_checked()
        page.wait_for_load_state("networkidle")
        first.refresh_from_db()
        assert first.in_navigation

        # Failed requests are reported and the checkbox is reset
        page.route("**/admin/page/page/", lambda route: route.abort())
        checkbox = page.locator(f"#wrap_in_navigation_{second.pk} input")
        expect(checkbox).not_to_be_checked()
        with page.expect_event("dialog") as dialog_info:
            checkbox.click()
        assert "Unable to toggle in_navigation" in dialog_info.value.message
        dialog_info.value.dismiss()
        expect(checkbox).not_to_be_checked()
        page.unroute("**/admin/page/page/")

        def row(page_):
            return page.locator(f'.tree-node[data-pk="{page_.pk}"]').locator(
                "xpath=ancestor::tr"
            )

        # Drag the second page onto the middle of the first one's row
        box = row(first).bounding_box()
        with page.expect_navigation():
            drag(
                page,
                row(second).locator("div.drag-handle"),
                box["x"] + 200,
                box["y"] + box["height"] / 2,
            )
        second.refresh_from_db()
        assert second.parent == first

        # The first page has children now, which can be collapsed
        expect(row(second)).to_be_visible()
        row(first).locator(".tree-node").click()
        expect(row(second)).to_be_hidden()
