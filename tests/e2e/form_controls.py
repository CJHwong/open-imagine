"""Operate the image form's own fields through their public controls."""


def fill_steps(page, value):
    """Set the step count. A model that fixes it, such as Turbo's 8 steps, draws the count as
    text and no slider, so there is nothing to set. Any other model gets the value, with the
    Advanced panel opened for it, so a slider that should be there and is not fails the fill."""
    fixed = page.locator("#steps").evaluate(
        "slider => slider.hidden || (slider.min !== '' && slider.min === slider.max)"
    )
    if fixed:
        return
    panel = page.locator("#advanced")
    closed = not panel.evaluate("panel => panel.open")
    if closed:
        panel.evaluate("panel => { panel.open = true; }")
    page.locator("#steps").fill(str(value))
    if closed:
        panel.evaluate("panel => { panel.open = false; }")
