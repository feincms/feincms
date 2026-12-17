/* global feincms */

// Compatibility layer between django-content-editor and FeinCMS' item editor
// hooks. django-content-editor does the editing; this file runs the rich text
// handlers registered by the templates in feincms_item_editor_includes and
// handles template changes.

// Rich text editors register handlers which run when the content is ready
// (init), before an item is moved or hidden (poorify) and after an item has
// been moved or shown (richify). Handlers receive the item wrapped in
// feincms.jQuery.
window.contentblock_init_handlers = []
window.contentblock_move_handlers = { poorify: [], richify: [] }

{
  const $ = (element) => feincms.jQuery(element)

  document.addEventListener("content-editor:deactivate", (event) => {
    for (const handler of window.contentblock_move_handlers.poorify) {
      handler($(event.detail.inline))
    }
  })
  document.addEventListener("content-editor:activate", (event) => {
    for (const handler of window.contentblock_move_handlers.richify) {
      handler($(event.detail.inline))
    }
  })
  document.addEventListener("content-editor:ready", () => {
    for (const handler of window.contentblock_init_handlers) {
      handler()
    }
  })
}

document.addEventListener("DOMContentLoaded", () => {
  const context = JSON.parse(
    document.getElementById("feincms-item-editor-context").textContent,
  )
  const form = document.querySelector("#content-main form")
  const inputs = form?.querySelectorAll(
    "input[type=radio][name=template_key], select[name=template_key]",
  )
  if (!inputs?.length) return

  const currentTemplate = () =>
    form.querySelector(
      "input[name=template_key]:checked, select[name=template_key]",
    )?.value
  let original = currentTemplate()

  const onTemplateChanged = (event) => {
    const newTemplate = event.target.value
    if (newTemplate === original) return

    const currentRegions = context.templateRegions[original] || []
    const newRegions = context.templateRegions[newTemplate] || []
    const notInNew = currentRegions.filter((key) => !newRegions.includes(key))

    const message = notInNew.length
      ? window.interpolate(
          context.messages.changeTemplateWithMove,
          { source_regions: notInNew, target_region: newRegions[0] },
          true,
        )
      : context.messages.changeTemplate

    if (!window.confirm(message)) {
      // Restore the previous value
      if (event.target.tagName === "SELECT") {
        event.target.value = original
      } else {
        form.querySelector(
          `input[name=template_key][value="${original}"]`,
        ).checked = true
      }
      return
    }

    // Move content from regions the new template doesn't have to its first
    // region
    for (const input of form.querySelectorAll(
      ".inline-related:not(.empty-form) input[name$=-region]",
    )) {
      if (notInNew.includes(input.value)) input.value = newRegions[0]
    }
    original = newTemplate

    const next = document.createElement("input")
    next.type = "hidden"
    next.name = "_continue"
    next.value = "1"
    form.append(next)
    // Click the save button instead of calling form.submit() so that submit
    // handlers (e.g. of FilteredSelectMultiple) run, see #372
    form.querySelector("[type=submit][name=_save]").click()
    // Prevent a double submission while the page reloads
    for (const button of form.querySelectorAll("input[type=submit], button")) {
      button.disabled = true
    }
  }

  for (const input of inputs) {
    input.addEventListener("change", onTemplateChanged)
  }
})
