"""Print helpers shared by the ``marklife.print`` action and the LLM tools.

Both paths render a label, show it on the printer's image entity and send it
over BLE the same way; only the safety layer in front differs. Nothing here
changes what the action does: the checks that only the LLM tools make
(``check_print_width``, ``resolve_*``) are separate functions the action does
not call.
"""

from __future__ import annotations

import asyncio
import base64
import io
from collections.abc import Callable
from typing import Any

from bleak.exc import BleakError
from blesession.hass import ble_device_or_raise
from homeassistant.components.image import Image
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .const import PRINT_LOCK, redact_addresses
from .marklife_ble import (
    MarklifeDevice,
    MarklifeError,
    find_profile_by_name,
    get_profile,
)
from .marklife_ble.models import DeviceProfile
from .render import DEFAULT_RENDER_HEIGHT, DEFAULT_RENDER_WIDTH

#: Density range every Marklife model accepts (``DeviceProfile.map_density``
#: translates it onto the model's own scale).
MIN_DENSITY = 1
MAX_DENSITY = 3
PAPER_TYPES = ("gap", "continuous")


def profile_of(device: MarklifeDevice) -> DeviceProfile | None:
    """The device profile when it is known without any BLE traffic.

    The profile is resolved on the first Bluetooth session, but a printer added
    by hand names its model and a recognised advertised name implies it, so most
    printers have one before the first print.
    """
    if device.profile is not None:
        return device.profile
    if device.forced_model_id:
        return get_profile(device.forced_model_id)
    return find_profile_by_name(device.ble_data.name)


def max_print_width(device: MarklifeDevice) -> int | None:
    """Printhead width in px when the model is known, else None."""
    profile = profile_of(device)
    return profile.printhead_px if profile else None


def label_render_defaults(device: MarklifeDevice) -> dict[str, int]:
    """The canvas ``marklife.print`` uses when the caller gives no size."""
    return {
        "width": max_print_width(device) or DEFAULT_RENDER_WIDTH,
        "height": DEFAULT_RENDER_HEIGHT,
    }


def check_print_width(image_width: int, max_width: int | None) -> None:
    """Refuse an image wider than the printhead (before any BLE work).

    ``marklife.print`` scales a wider image down instead; an agent that picked
    the size itself gets told so it can fix the drawing.
    """
    if max_width and image_width > max_width:
        raise ServiceValidationError(
            f"Image width {image_width}px exceeds the {max_width}px printhead of "
            "this printer; reduce the width or rotate the image"
        )


def resolve_print_density(device: MarklifeDevice, requested: Any = None) -> int | None:
    """Validate a requested density locally; None keeps the model's default."""
    if requested is None:
        return None
    density = int(requested)
    if not MIN_DENSITY <= density <= MAX_DENSITY:
        raise ServiceValidationError(
            f"Density {density} is not supported; use {MIN_DENSITY} to {MAX_DENSITY}"
        )
    return density


def resolve_paper_type(device: MarklifeDevice, requested: str | None = None) -> str:
    """Validate the paper type against the model before any BLE work."""
    profile = profile_of(device)
    supported = profile.label_config.supported_paper_types if profile else PAPER_TYPES
    paper_type = requested or (profile.defaults.paper_type if profile else "gap")
    if paper_type not in supported:
        raise ServiceValidationError(
            f"Paper type {paper_type!r} is not supported by this printer "
            f"(supported: {', '.join(supported)})"
        )
    return paper_type


def _encode_png(image) -> bytes:
    """Encode the image (in the executor, including Pillow's lazy work)."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


async def publish_image(hass: HomeAssistant, entry_data: dict[str, Any], image) -> str:
    """Show the image on the printer's image entity; return it as a data URL."""
    png = await hass.async_add_executor_job(_encode_png, image)
    entry_data["image_coordinator"].async_set_updated_data(
        (
            Image(content_type="image/png", content=png),
            entry_data["coordinator"].data,
        )
    )
    return f"data:image/png;base64,{base64.b64encode(png).decode('ascii')}"


async def send_print(
    hass: HomeAssistant,
    device: MarklifeDevice,
    image,
    *,
    density: int | None,
    paper_type: str,
    copies: int,
    before_send: Callable[[], None] | None = None,
) -> dict:
    """Print the image over BLE. Raises HomeAssistantError on failure.

    ``before_send`` runs once this job holds the domain lock and again right
    before the printer is contacted (under the printer's own lock), so a check
    that may have changed while the job waited in line can refuse it by raising.
    What it raises is passed through unchanged.
    """
    # Serialise the BLE half domain-wide, not just per printer. Two printers
    # printing at once contend for the same adapter, and an ESP32 proxy only has
    # three connection slots -- overlapping jobs are how credit starvation and
    # half-printed labels happen. Rendering stays parallel.
    lock: asyncio.Lock = hass.data[PRINT_LOCK]

    def resolve_ble_device():
        if before_send is not None:
            before_send()
        return ble_device_or_raise(hass, device.address)

    async with lock:
        if before_send is not None:
            before_send()
        try:
            return await device.print_image(
                resolve_ble_device,
                image,
                density=density,
                paper_type=paper_type,
                copies=copies,
            )
        except (
            MarklifeError,
            BleakError,
            RuntimeError,
            ConnectionError,
            TimeoutError,
        ) as err:
            raise HomeAssistantError(
                f"Failed to print: {redact_addresses(str(err))}"
            ) from err
