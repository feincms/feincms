// Editable booleans and object permissions for the TreeEditor. Dragging,
// collapsing and expanding nodes is handled by django-mptt's
// draggable-admin.js.

document.addEventListener("click", async (event) => {
  const input = event.target.closest("[data-inplace]")
  if (!input) return

  const attr = input.dataset.inplaceAttribute
  const body = new FormData()
  body.append("cmd", "toggle_boolean")
  body.append("item_id", input.dataset.inplaceId)
  body.append("attr", attr)

  let cells
  try {
    const response = await fetch(".", {
      method: "POST",
      body,
      headers: {
        "X-CSRFToken": document.querySelector("input[name=csrfmiddlewaretoken]")
          .value,
        "X-Requested-With": "XMLHttpRequest",
      },
    })
    if (!response.ok) throw new Error(await response.text())
    cells = await response.json()
  } catch (error) {
    // Undo the click, the value hasn't been saved
    input.checked = !input.checked
    window.alert(`Unable to toggle ${attr}: ${error.message}`)
    return
  }

  const template = document.createElement("template")
  for (const html of cells) {
    template.innerHTML = html
    const cell = template.content.firstElementChild
    document.getElementById(cell.id)?.replaceWith(cell)
  }
})

document.addEventListener("DOMContentLoaded", () => {
  // Disable things the user cannot do anyway (object level permissions)
  for (const item of document.querySelectorAll(
    "#result_list .tree-item.not-editable",
  )) {
    const row = item.closest("tr")
    row.classList.add("non-editable")
    for (const checkbox of row.querySelectorAll("input[type=checkbox]")) {
      checkbox.disabled = true
    }
    row.querySelector("th a")?.addEventListener("click", (event) => {
      event.preventDefault()
    })
  }
})
