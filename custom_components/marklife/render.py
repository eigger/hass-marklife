"""Label rendering.

Unchanged from hass-niimbot apart from the font directory: rendering is a
function of the payload and the canvas, not of the printer, so nothing here is
Marklife-specific.
"""

from __future__ import annotations

import os

from homeassistant.components.recorder.history import get_significant_states
from homeassistant.exceptions import HomeAssistantError
from imagespec import RenderContext, RenderError, render

#: Canvas a payload gets when it names no size: the printhead width (passed in
#: by the caller) by this height.
DEFAULT_RENDER_WIDTH = 384
DEFAULT_RENDER_HEIGHT = 240
DEFAULT_FONT = "ppb.ttf"
#: Thermal printing is 1-bit: black ink on a white label.
PALETTE = ["black", "white"]


def _make_context(hass, *, default_font, palette):
    def font_resolver(name):
        base_name = os.path.basename(name)

        # 1. Fonts shipped with this integration
        local_path = os.path.join(os.path.dirname(__file__), "fonts", base_name)
        if os.path.exists(local_path):
            return local_path

        # 2. Home Assistant www/fonts
        www_path = os.path.join(hass.config.path("www/fonts"), base_name)
        if os.path.exists(www_path):
            return www_path

        return None

    def history_provider(entity_ids, start, end):
        return get_significant_states(
            hass,
            start_time=start,
            entity_ids=list(entity_ids),
            significant_changes_only=False,
            minimal_response=True,
            no_attributes=False,
        )

    return RenderContext(
        font_resolver=font_resolver,
        history_provider=history_provider,
        default_font=default_font,
        palette=palette,
    )


def render_image(entity_id, service, hass, default_width: int = DEFAULT_RENDER_WIDTH):
    """Render the service payload into a PIL image.

    ``default_width`` is the print head width of the resolved device profile, so
    a payload that omits ``width`` fills the label edge to edge instead of
    defaulting to an arbitrary canvas.
    """
    try:
        payload, context, options = prepare_render(service, hass, default_width)
        return render(payload=payload, context=context, **options)
    except RenderError as err:
        raise HomeAssistantError(str(err)) from err


def prepare_render(service, hass, default_width: int = DEFAULT_RENDER_WIDTH):
    """Share the actual payload, context and device canvas policy with callers."""
    return (
        service.data.get("payload", ""),
        _make_context(hass, default_font=DEFAULT_FONT, palette=PALETTE),
        {
            "width": service.data.get("width", default_width),
            "height": service.data.get("height", DEFAULT_RENDER_HEIGHT),
            "rotate": service.data.get("rotate", 0),
            "rotate_mode": "image",  # variable label size; rotate the drawing
            "background": service.data.get("background", "white"),
            "dither": False,
        },
    )
