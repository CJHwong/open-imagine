"""Operate the image form's own fields through their public controls."""


def fill_steps(page, value):
    """Set the step count where the model offers a range. A model that fixes it, such as
    Turbo's 8 steps, draws the count as text and no slider, so there is nothing to set."""
    steps = page.locator("#steps")
    if steps.is_visible():
        steps.fill(str(value))
