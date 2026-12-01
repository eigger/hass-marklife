"""The LLM API (Assist / MCP Server tools) through a real Home Assistant."""

from __future__ import annotations

import asyncio
import base64
import dataclasses
from io import BytesIO
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

# Older Home Assistant releases import the conversation integration (and so need
# hassil) for the llm helper; without it the integration skips its LLM API.
pytest.importorskip("homeassistant.helpers.llm")

from bleak.backends.device import BLEDevice  # noqa: E402
from homeassistant.core import Context, HomeAssistant  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from homeassistant.helpers import area_registry as ar  # noqa: E402
from homeassistant.helpers import device_registry as dr  # noqa: E402
from homeassistant.helpers import llm  # noqa: E402
from PIL import Image  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.marklife import llm_api  # noqa: E402
from custom_components.marklife.config_flow import OPTIONS_SCHEMA  # noqa: E402
from custom_components.marklife.const import (  # noqa: E402
    CONF_ALLOW_AI_PRINTING,
    DOMAIN,
    PRINT_LOCK,
)
from custom_components.marklife.llm_api import _GUIDE_ELEMENTS, _PRINTS  # noqa: E402
from custom_components.marklife.marklife_ble import MarklifeDevice  # noqa: E402
from custom_components.marklife.untrusted_render import POLICY  # noqa: E402
from tests.components.marklife.conftest import ADDRESS  # noqa: E402

ADDRESS_2 = "11:22:33:44:55:66"
PAYLOAD = [{"type": "text", "value": "hi", "x": 0, "y": 0, "size": 20}]


@pytest.fixture(autouse=True)
def sockets(socket_enabled):
    """The sandbox's child process uses socket pairs."""


@pytest.fixture(autouse=True)
def no_preview_wait(monkeypatch):
    """Most tests run several previews in a row."""
    monkeypatch.setattr(llm_api, "MIN_PREVIEW_INTERVAL_S", 0.0)


@pytest.fixture(autouse=True)
def bluetooth(enable_bluetooth, transport, advertisement):
    """Every printer is in range for every print."""

    def in_range(hass, address, **_kwargs):
        return BLEDevice(address, "P15-0000", details={}, rssi=-50)

    with (
        patch.object(llm_api, "ble_device_or_raise", in_range),
        patch("custom_components.marklife.services.ble_device_or_raise", in_range),
    ):
        yield


@pytest.fixture
def printed():
    """Replace the BLE transfer; each call is recorded."""
    calls: list[dict[str, Any]] = []

    async def fake_print(self, ble_device, image, **kwargs):
        calls.append({"size": image.size, **kwargs})
        return {"status": "ok", "duration": 1.5, "copies": kwargs["copies"]}

    with patch.object(MarklifeDevice, "print_image", fake_print):
        yield calls


async def setup_entry(
    hass: HomeAssistant,
    *,
    address: str = ADDRESS,
    options: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=address,
        title=f"P15-{address[-2:]}",
        data={"address": address, "model": "p15", **(data or {})},
        options=options or {},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def allowed_entry(hass: HomeAssistant, **kwargs: Any) -> MockConfigEntry:
    return await setup_entry(hass, options={CONF_ALLOW_AI_PRINTING: True}, **kwargs)


def device_of(hass: HomeAssistant, address: str) -> dr.DeviceEntry:
    registry = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.unique_id == address:
            devices = dr.async_entries_for_config_entry(registry, entry.entry_id)
            assert devices
            return devices[0]
    raise AssertionError(address)


def ctx(user=None) -> llm.LLMContext:
    return llm.LLMContext(
        platform="test",
        context=Context(user_id=user.id) if user else Context(),
        language="en",
        assistant="conversation",
        device_id=None,
    )


async def raw_call(hass, llm_context, tool: str, args: dict[str, Any]) -> Any:
    instance = await llm.async_get_api(hass, DOMAIN, llm_context)
    for candidate in instance.tools:
        if candidate.name == tool:
            return await candidate.async_call(
                hass, llm.ToolInput(tool_name=tool, tool_args=args), llm_context
            )
    raise AssertionError(tool)


async def call(hass: HomeAssistant, user, tool: str, **args: Any) -> dict[str, Any]:
    result = await raw_call(hass, ctx(user), tool, args)
    return result.data if hasattr(result, "data") else result


@dataclasses.dataclass
class FakeToolResult:
    data: dict[str, Any]
    error: bool = False


# ── registration, admin, feature detection ───────────────────────────────


async def test_api_is_registered_with_its_tools(
    hass: HomeAssistant, hass_admin_user
) -> None:
    await setup_entry(hass)
    apis = {api.id: api for api in llm.async_get_apis(hass)}
    assert apis[DOMAIN].name == "Marklife"
    instance = await llm.async_get_api(hass, DOMAIN, ctx(hass_admin_user))
    tools = {tool.name: tool for tool in instance.tools}
    assert set(tools) == {"list_printers", "get_payload_guide", "print_label"}
    assert "list_printers" in instance.api_prompt
    assert all(tool.integration == DOMAIN for tool in tools.values())
    if hasattr(llm, "ToolAnnotations"):
        assert tools["list_printers"].annotations.read_only
        assert tools["get_payload_guide"].annotations.read_only
        assert tools["print_label"].annotations.destructive
        assert not tools["print_label"].annotations.read_only


@pytest.mark.parametrize("tool", ["list_printers", "get_payload_guide", "print_label"])
async def test_non_admins_are_refused(
    hass: HomeAssistant, hass_read_only_user, tool: str
) -> None:
    await setup_entry(hass)
    args = {"printer": ADDRESS, "payload": PAYLOAD} if tool == "print_label" else {}
    for user in (None, hass_read_only_user):
        with pytest.raises(HomeAssistantError, match="administrators only"):
            await call(hass, user, tool, **args)


async def test_printer_names_reach_the_description_of_admins_only(
    hass: HomeAssistant, hass_admin_user, hass_read_only_user
) -> None:
    await setup_entry(hass)

    async def description(user) -> str:
        instance = await llm.async_get_api(hass, DOMAIN, ctx(user))
        return next(t for t in instance.tools if t.name == "print_label").description

    assert ADDRESS in await description(hass_admin_user)
    assert "preview only" in await description(hass_admin_user)
    assert ADDRESS not in await description(hass_read_only_user)


async def test_tools_return_tool_result_when_home_assistant_has_it(
    hass: HomeAssistant, hass_admin_user, monkeypatch
) -> None:
    await setup_entry(hass)
    monkeypatch.setattr(llm_api, "_ToolResult", FakeToolResult)
    context = ctx(hass_admin_user)
    for tool, args in (
        ("list_printers", {}),
        ("get_payload_guide", {}),
        (
            "print_label",
            {"printer": ADDRESS, "payload": PAYLOAD, "width": 100, "height": 50},
        ),
    ):
        result = await raw_call(hass, context, tool, args)
        assert isinstance(result, FakeToolResult)
        assert isinstance(result.data, dict)


async def test_older_home_assistant_without_tool_result_or_annotations(
    hass: HomeAssistant, hass_admin_user, monkeypatch
) -> None:
    await setup_entry(hass)
    monkeypatch.setattr(llm_api, "_ToolResult", None)
    result = await raw_call(hass, ctx(hass_admin_user), "list_printers", {})
    assert isinstance(result, dict)
    assert len(result["printers"]) == 1
    # No ToolAnnotations: the module attributes are None and the tools declare none.
    monkeypatch.delattr(llm, "ToolAnnotations", raising=False)
    monkeypatch.delattr(llm, "selector_serializer", raising=False)
    import importlib

    module = importlib.reload(llm_api)
    try:
        assert module._READ_ONLY_ANNOTATIONS is None
        assert module._DESTRUCTIVE_ANNOTATIONS is None
        instance = await module.MarklifeLLMAPI(
            hass=hass, id="x", name="x"
        ).async_get_api_instance(ctx(hass_admin_user))
        assert instance.custom_serializer is None or not hasattr(
            llm, "selector_serializer"
        )
        assert {tool.name for tool in instance.tools} == {
            "list_printers",
            "get_payload_guide",
            "print_label",
        }
    finally:
        monkeypatch.undo()
        importlib.reload(llm_api)


# ── list_printers ────────────────────────────────────────────────────────


async def test_list_printers_content(hass: HomeAssistant, hass_admin_user) -> None:
    entry = await allowed_entry(hass)
    await setup_entry(hass, address=ADDRESS_2)
    device = device_of(hass, ADDRESS)
    area = ar.async_get(hass).async_create("Pantry")
    dr.async_get(hass).async_update_device(
        device.id, area_id=area.id, name_by_user="Pantry P15"
    )
    marklife = hass.data[DOMAIN][entry.entry_id]["device"]
    marklife.last_error = "timeout"

    result = await call(hass, hass_admin_user, "list_printers")
    by_address = {p["address"]: p for p in result["printers"]}
    assert set(by_address) == {ADDRESS, ADDRESS_2}
    printer = by_address[ADDRESS]
    assert printer["name"] == "Pantry P15"
    assert printer["device_id"] == device.id
    assert printer["area"] == "Pantry"
    assert printer["dpi"] == 203
    assert printer["px_per_mm"] == 8.0
    assert printer["max_print_width_px"] == 384
    assert printer["ai_printing_allowed"] is True
    assert printer["battery"] == 85
    assert printer["status"] == "cover_closed"
    assert printer["last_error"] == "timeout"
    assert printer["paper"]["supported_types"] == ["gap"]
    assert printer["paper"]["default_type"] == "gap"
    assert printer["paper"]["default_canvas_width_px"] == 384
    assert printer["paper"]["default_canvas_height_px"] == 240
    assert "available" in printer and "printing" in printer
    # The second printer: AI printing off.
    assert by_address[ADDRESS_2]["ai_printing_allowed"] is False

    filtered = await call(hass, hass_admin_user, "list_printers", query="pantry")
    assert [p["address"] for p in filtered["printers"]] == [ADDRESS]


# ── get_payload_guide ────────────────────────────────────────────────────


async def test_payload_guide(hass: HomeAssistant, hass_admin_user) -> None:
    await setup_entry(hass)
    guide = await call(hass, hass_admin_user, "get_payload_guide")
    assert guide["colors"] == ["black", "white"]
    assert guide["default_font"] == "ppb.ttf"
    assert "ppb.ttf" in guide["fonts"]
    assert "203 dpi" in guide["units"]
    assert "plot" not in guide["all_types"]
    assert {"text", "qrcode", "barcode", "datamatrix", "dlimg"} <= set(
        guide["all_types"]
    )
    lines = {line.split(":")[0] for line in guide["elements"]}
    assert lines == set(_GUIDE_ELEMENTS)  # every guided key exists in imagespec's specs
    assert any("preview" in rule for rule in guide["rules"])
    assert guide["example"]

    text = await call(hass, hass_admin_user, "get_payload_guide", element="text")
    assert text["type"] == "text"
    assert any(
        field["name"] == "value" and field.get("required") for field in text["fields"]
    )
    with pytest.raises(HomeAssistantError, match="disallowed"):
        await call(hass, hass_admin_user, "get_payload_guide", element="plot")


async def test_guide_keys_are_real_fields() -> None:
    from imagespec.registry import get_spec

    for name, keys in _GUIDE_ELEMENTS.items():
        spec = get_spec(name)
        assert spec is not None, name
        for key in keys:
            assert spec.field(key) is not None, (name, key)


def test_policy_drops_only_plot() -> None:
    from imagespec.untrusted import ALLOWED_TYPES

    assert POLICY.user_agent == "HomeAssistant-marklife"
    assert ALLOWED_TYPES - POLICY.allowed_types == {"plot"}


# ── print_label: preview ─────────────────────────────────────────────────


def decode(data_url: str) -> Image.Image:
    assert data_url.startswith("data:image/png;base64,")
    return Image.open(BytesIO(base64.b64decode(data_url.split(",", 1)[1])))


async def test_preview_renders_and_does_not_print(
    hass: HomeAssistant, hass_admin_user, printed, transport
) -> None:
    entry = await setup_entry(hass)  # AI printing off: preview still works
    writes = len(transport.writes)
    result = await call(
        hass,
        hass_admin_user,
        "print_label",
        printer=ADDRESS,
        payload=PAYLOAD,
        width=200,
        height=80,
    )
    assert result["status"] == "preview"
    assert result["printer"] == ADDRESS
    assert result["canvas"] == {"width": 200, "height": 80}
    assert result["output"] == {"width": 200, "height": 80}
    image = decode(result["image"])
    assert image.size == (200, 80)
    # 1-bit: only black and white pixels.
    assert {color for _, color in image.convert("RGB").getcolors()} <= {
        (0, 0, 0),
        (255, 255, 255),
    }
    assert printed == []
    assert len(transport.writes) == writes
    # The preview is on the printer's image entity too.
    image_data, _ = hass.data[DOMAIN][entry.entry_id]["image_coordinator"].data
    assert image_data.content[:4] == b"\x89PNG"


async def test_preview_returned_to_the_agent_is_small(
    hass: HomeAssistant, hass_admin_user, monkeypatch
) -> None:
    await setup_entry(hass)
    args = {"printer": ADDRESS, "payload": PAYLOAD, "width": 200, "height": 80}
    result = await call(hass, hass_admin_user, "print_label", **args)
    assert decode(result["image"]).mode == "1"  # 1-bit PNG, not RGB
    # A preview too large for the model's context is left out (the entity has it).
    monkeypatch.setattr(llm_api, "MAX_PREVIEW_DATA_URL", 10)
    result = await call(hass, hass_admin_user, "print_label", **args)
    assert result["status"] == "preview"
    assert "image" not in result
    assert any("too large" in w for w in result["warnings"])


async def test_preview_defaults_to_the_printhead_and_rotates_the_whole_drawing(
    hass: HomeAssistant, hass_admin_user
) -> None:
    await setup_entry(hass)
    result = await call(
        hass, hass_admin_user, "print_label", printer=ADDRESS, payload=PAYLOAD
    )
    assert result["canvas"] == {"width": 384, "height": 240}
    assert any("label size" in w for w in result["warnings"])
    rotated = await call(
        hass,
        hass_admin_user,
        "print_label",
        printer=ADDRESS,
        payload=PAYLOAD,
        width=300,
        height=100,
        rotate=90,
    )
    assert rotated["output"] == {"width": 100, "height": 300}
    assert decode(rotated["image"]).size == (100, 300)


async def test_image_input_becomes_one_dlimg(
    hass: HomeAssistant, hass_admin_user
) -> None:
    await setup_entry(hass)
    buffer = BytesIO()
    Image.new("RGB", (20, 10), "black").save(buffer, "PNG")
    url = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
    with patch.object(
        llm_api,
        "render_untrusted",
        AsyncMock(return_value=Image.new("RGB", (100, 50), "white")),
    ) as render:
        result = await call(
            hass,
            hass_admin_user,
            "print_label",
            printer=ADDRESS,
            image=url,
            width=100,
            height=50,
        )
    assert result["status"] == "preview"
    assert render.call_args.args[1] == [
        {
            "type": "dlimg",
            "x": 0,
            "y": 0,
            "xsize": 100,
            "ysize": 50,
            "url": url,
            "mode": "fit",
        }
    ]
    assert any("black and white" in w for w in result["warnings"])
    with pytest.raises(HomeAssistantError, match="must be an image"):
        await call(
            hass,
            hass_admin_user,
            "print_label",
            printer=ADDRESS,
            image="data:text/plain;base64,aGk=",
        )
    with pytest.raises(HomeAssistantError, match="image"):
        await call(
            hass,
            hass_admin_user,
            "print_label",
            printer=ADDRESS,
            image="http://x/a.png",
        )


async def test_payload_xor_image(hass: HomeAssistant, hass_admin_user) -> None:
    await setup_entry(hass)
    for args in ({}, {"payload": PAYLOAD, "image": "https://example.com/a.png"}):
        with pytest.raises(HomeAssistantError, match="exactly one"):
            await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **args)
    with pytest.raises(HomeAssistantError, match="empty"):
        await call(hass, hass_admin_user, "print_label", printer=ADDRESS, payload=[])


async def test_invalid_payloads_are_refused_before_any_render_or_ble(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    await allowed_entry(hass)
    with patch.object(llm_api, "render_untrusted", AsyncMock()) as render:
        for payload, match in (
            ([{"type": "plot", "data": [{"entity": "sensor.x"}]}], "not allowed"),
            ([{"type": "shell"}], "not allowed"),
            ([{"type": "text", "x": 0}], "Invalid payload"),  # missing value
            (
                [
                    {
                        "type": "dlimg",
                        "x": 0,
                        "y": 0,
                        "xsize": 8,
                        "ysize": 8,
                        "url": "file:///etc/passwd",
                    }
                ],
                None,
            ),
        ):
            with pytest.raises(HomeAssistantError, match=match):
                await call(
                    hass,
                    hass_admin_user,
                    "print_label",
                    printer=ADDRESS,
                    payload=payload,
                    preview=False,
                )
    render.assert_not_called()
    assert printed == []
    assert _PRINTS not in hass.data or not hass.data[_PRINTS]


async def test_width_over_the_printhead_is_refused_before_connecting(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    await allowed_entry(hass)
    with patch.object(llm_api, "render_untrusted", AsyncMock()) as render:
        for args in (
            {"width": 400, "height": 20},
            # rotated: the printed width is 400
            {"width": 20, "height": 400, "rotate": 90},
        ):
            with pytest.raises(HomeAssistantError, match="384px printhead"):
                await call(
                    hass,
                    hass_admin_user,
                    "print_label",
                    printer=ADDRESS,
                    payload=PAYLOAD,
                    preview=False,
                    **args,
                )
    render.assert_not_called()
    assert printed == []
    # A canvas the printhead can take is fine when rotated.
    ok = await call(
        hass,
        hass_admin_user,
        "print_label",
        printer=ADDRESS,
        payload=PAYLOAD,
        width=20,
        height=380,
        rotate=90,
    )
    assert ok["output"] == {"width": 380, "height": 20}


async def test_previews_are_rate_limited(
    hass: HomeAssistant, hass_admin_user, monkeypatch
) -> None:
    monkeypatch.setattr(llm_api, "MIN_PREVIEW_INTERVAL_S", 5.0)
    await setup_entry(hass)
    args = {"printer": ADDRESS, "payload": PAYLOAD, "width": 50, "height": 30}
    await call(hass, hass_admin_user, "print_label", **args)
    with pytest.raises(HomeAssistantError, match="moments ago"):
        await call(hass, hass_admin_user, "print_label", **args)


async def test_unknown_printer_lists_the_candidates(
    hass: HomeAssistant, hass_admin_user
) -> None:
    await setup_entry(hass)
    with pytest.raises(HomeAssistantError, match="Available printers.*" + ADDRESS):
        await call(
            hass, hass_admin_user, "print_label", printer="nope", payload=PAYLOAD
        )


async def test_printer_resolves_by_device_id_and_name(
    hass: HomeAssistant, hass_admin_user
) -> None:
    await setup_entry(hass)
    device = device_of(hass, ADDRESS)
    for ref in (device.id, device.name, ADDRESS.replace(":", "").lower()):
        result = await call(
            hass,
            hass_admin_user,
            "print_label",
            printer=ref,
            payload=PAYLOAD,
            width=50,
            height=30,
        )
        assert result["printer"] == ADDRESS


# ── print_label: real printing ───────────────────────────────────────────


REAL = {"payload": PAYLOAD, "width": 200, "height": 80, "preview": False}


async def test_real_print_needs_the_opt_in(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    await setup_entry(hass)
    with pytest.raises(HomeAssistantError, match="Allow AI printing"):
        await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)
    assert printed == []
    assert not hass.data.get(_PRINTS)


async def test_the_opt_in_is_read_from_the_options_only(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    entry = await setup_entry(hass, data={CONF_ALLOW_AI_PRINTING: True})
    assert llm_api.ai_printing_allowed(entry) is False
    with pytest.raises(HomeAssistantError, match="Allow AI printing"):
        await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)
    assert printed == []


async def test_the_opt_in_is_checked_again_at_print_time(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    """Turned off while the label rendered: nothing is printed, the limit refunded."""
    entry = await allowed_entry(hass)
    real_render = llm_api.render_untrusted

    async def render_then_revoke(*args, **kwargs):
        image = await real_render(*args, **kwargs)
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_ALLOW_AI_PRINTING: False}
        )
        return image

    with patch.object(llm_api, "render_untrusted", render_then_revoke):
        result = await call(
            hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL
        )
    assert result["status"] == "failed"
    assert "Allow AI printing" in result["error"]
    assert printed == []
    assert not hass.data[_PRINTS]
    await hass.async_block_till_done()


async def test_an_unloaded_printer_is_not_printed_on(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    entry = await allowed_entry(hass)
    real_render = llm_api.render_untrusted

    async def render_then_unload(*args, **kwargs):
        image = await real_render(*args, **kwargs)
        await hass.config_entries.async_unload(entry.entry_id)
        return image

    with patch.object(llm_api, "render_untrusted", render_then_unload):
        result = await call(
            hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL
        )
    assert result["status"] == "failed"
    assert "not loaded" in result["error"]
    assert printed == []
    assert not hass.data.get(_PRINTS)


async def test_a_reloaded_printer_is_not_printed_on(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    """The label was rendered for a runtime that has since been replaced."""
    entry = await allowed_entry(hass)
    real_render = llm_api.render_untrusted

    async def render_then_reload(*args, **kwargs):
        image = await real_render(*args, **kwargs)
        await hass.config_entries.async_reload(entry.entry_id)
        return image

    with patch.object(llm_api, "render_untrusted", render_then_reload):
        result = await call(
            hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL
        )
    assert result["status"] == "failed"
    assert "reloaded" in result["error"]
    assert printed == []
    assert not hass.data.get(_PRINTS)


async def _queued_print(hass, user, lock: asyncio.Lock) -> asyncio.Task:
    """Start a real print and return once it waits for `lock` (held by the test)."""
    task = asyncio.ensure_future(
        call(hass, user, "print_label", printer=ADDRESS, **REAL)
    )
    for _ in range(500):
        await asyncio.sleep(0.01)
        if lock._waiters:  # rendered, rate limit taken, now queued
            break
    assert lock._waiters, "the print never queued for the lock"
    assert not task.done()
    return task


async def test_the_opt_in_is_checked_again_after_waiting_for_the_print_lock(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    """Revoked while the job waited behind another printer's job: nothing prints."""
    entry = await allowed_entry(hass)
    lock: asyncio.Lock = hass.data[PRINT_LOCK]
    await lock.acquire()  # another print holds the Bluetooth lock
    try:
        task = await _queued_print(hass, hass_admin_user, lock)
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_ALLOW_AI_PRINTING: False}
        )
    finally:
        lock.release()
    result = await task
    assert result["status"] == "failed"
    assert "Allow AI printing" in result["error"]
    assert printed == []
    assert not hass.data[_PRINTS]  # refunded: nothing was printed


async def test_a_printer_reloaded_while_queued_is_not_printed_on(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    """Saving the options reloads the printer: a queued job must not print on the
    old runtime."""
    entry = await allowed_entry(hass)
    lock: asyncio.Lock = hass.data[PRINT_LOCK]
    await lock.acquire()
    try:
        task = await _queued_print(hass, hass_admin_user, lock)
        await hass.config_entries.async_reload(entry.entry_id)
    finally:
        lock.release()
    result = await task
    assert result["status"] == "failed"
    assert "reloaded" in result["error"]
    assert printed == []
    assert not hass.data[_PRINTS]


async def test_the_opt_in_is_checked_again_right_before_connecting(
    hass: HomeAssistant, hass_admin_user, transport
) -> None:
    """Revoked while the job waited for the printer's own lock (a status poll): the
    real print path refuses before any byte goes out."""
    entry = await allowed_entry(hass)
    device: MarklifeDevice = hass.data[DOMAIN][entry.entry_id]["device"]
    connections = transport.connections
    await device.lock.acquire()  # a poll of this printer is running
    try:
        task = await _queued_print(hass, hass_admin_user, device.lock)
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_ALLOW_AI_PRINTING: False}
        )
    finally:
        device.lock.release()
    result = await task
    assert result["status"] == "failed"
    assert "Allow AI printing" in result["error"]
    assert transport.connections == connections  # never connected
    assert not hass.data[_PRINTS]


async def test_the_print_action_is_not_affected_by_the_opt_in(
    hass: HomeAssistant, printed
) -> None:
    """marklife.print is the owner's own action: no opt-in, no copy cap."""
    await setup_entry(hass)
    await hass.services.async_call(
        DOMAIN,
        "print",
        {"payload": PAYLOAD, "copies": 5},
        blocking=True,
        return_response=True,
    )
    assert printed and printed[0]["copies"] == 5


async def test_the_options_form_does_not_pre_tick_the_opt_in_from_entry_data(
    hass: HomeAssistant,
) -> None:
    entry = await setup_entry(hass, data={CONF_ALLOW_AI_PRINTING: True})
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    key = next(k for k in flow["data_schema"].schema if k == CONF_ALLOW_AI_PRINTING)
    assert (key.description or {}).get("suggested_value") is not True


async def test_real_print_with_the_opt_in(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    await allowed_entry(hass)
    result = await call(
        hass,
        hass_admin_user,
        "print_label",
        printer=ADDRESS,
        density=3,
        paper_type="gap",
        copies=2,
        **REAL,
    )
    assert result["status"] == "printed"
    assert result["copies"] == 2
    assert result["canvas"] == {"width": 200, "height": 80}
    assert result["duration_s"] == 1.5
    assert "image" not in result
    assert printed == [
        {
            "size": (200, 80),
            "density": 3,
            "paper_type": "gap",
            "copies": 2,
        }
    ]


async def test_real_print_reaches_the_printer(
    hass: HomeAssistant, hass_admin_user, transport
) -> None:
    """Without the print_image stub: the label goes out over the (fake) GATT link."""
    await allowed_entry(hass)
    before = len(transport.writes)
    result = await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)
    assert result["status"] == "printed"
    assert len(transport.writes) > before


async def test_copies_are_capped(hass: HomeAssistant, hass_admin_user, printed) -> None:
    await allowed_entry(hass)
    with pytest.raises(HomeAssistantError, match="copies"):
        await call(
            hass, hass_admin_user, "print_label", printer=ADDRESS, copies=4, **REAL
        )
    assert printed == []


async def test_density_and_paper_type_are_validated_before_connecting(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    await allowed_entry(hass)
    for extra in ({"density": 4}, {"density": 0}, {"paper_type": "ribbon"}):
        with pytest.raises(HomeAssistantError):
            await call(
                hass, hass_admin_user, "print_label", printer=ADDRESS, **extra, **REAL
            )
    # The P15 only does gap labels.
    with pytest.raises(HomeAssistantError, match="not supported"):
        await call(
            hass,
            hass_admin_user,
            "print_label",
            printer=ADDRESS,
            paper_type="continuous",
            **REAL,
        )
    assert printed == []
    assert not hass.data.get(_PRINTS)


async def test_real_prints_are_rate_limited_per_printer(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    await allowed_entry(hass)
    await allowed_entry(hass, address=ADDRESS_2)
    await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)
    with pytest.raises(HomeAssistantError, match="moments ago"):
        await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)
    # A preview is not a print, and another printer has its own limit.
    await call(
        hass,
        hass_admin_user,
        "print_label",
        printer=ADDRESS,
        **{**REAL, "preview": True},
    )
    await call(hass, hass_admin_user, "print_label", printer=ADDRESS_2, **REAL)
    assert len(printed) == 2


async def test_failures_before_the_printer_started_refund_the_rate_limit(
    hass: HomeAssistant, hass_admin_user
) -> None:
    await allowed_entry(hass)

    async def fail(self, ble_device, image, **kwargs):
        raise ConnectionError("no route")

    with patch.object(MarklifeDevice, "print_image", fail):
        result = await call(
            hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL
        )
    assert result["status"] == "failed"
    assert "no route" in result["error"]
    assert not hass.data[_PRINTS]  # refunded: nothing was printed

    async def ok(self, ble_device, image, **kwargs):
        return {"status": "ok", "duration": 1, "copies": 1}

    with patch.object(MarklifeDevice, "print_image", ok):
        again = await call(
            hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL
        )
    assert again["status"] == "printed"


async def test_an_unreachable_printer_refunds_the_rate_limit(
    hass: HomeAssistant, hass_admin_user, transport
) -> None:
    """A real failed session that never connected is not a printed label."""
    entry = await allowed_entry(hass)
    transport.fail_connect = True
    result = await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)
    assert result["status"] == "failed"
    assert hass.data[DOMAIN][entry.entry_id]["device"].last_print_report
    assert not hass.data[_PRINTS]


async def test_failures_after_the_job_started_keep_the_rate_limit(
    hass: HomeAssistant, hass_admin_user
) -> None:
    entry = await allowed_entry(hass)

    async def fail_midway(self, ble_device, image, **kwargs):
        self.last_print_report = {"failed_stage": "transfer"}  # labels may be out
        raise ConnectionError("lost")

    with patch.object(MarklifeDevice, "print_image", fail_midway):
        result = await call(
            hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL
        )
    assert result["status"] == "failed"
    assert entry.entry_id in hass.data[_PRINTS]
    with pytest.raises(HomeAssistantError, match="moments ago"):
        await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)


@pytest.mark.parametrize("stage", ["transfer", "finish"])
async def test_real_sessions_that_reached_the_printer_keep_the_rate_limit(
    hass: HomeAssistant, hass_admin_user, transport, stage: str
) -> None:
    """Through the real BLE pipeline: once label data went out (a link lost mid-
    transfer, or no completion answer), labels may have been fed: no refund."""
    from bleak.exc import BleakError

    entry = await allowed_entry(hass)
    first = len(transport.writes)

    def on_write(count: int) -> None:
        if count <= first:
            return
        if stage == "transfer" and count > first + 3:
            raise BleakError("link lost")
        if stage == "finish":
            transport.silent = True  # the printer never confirms the job

    transport.on_write = on_write
    result = await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)
    assert result["status"] == "failed"
    report = hass.data[DOMAIN][entry.entry_id]["device"].last_print_report
    assert report["failed_stage"] == stage
    assert entry.entry_id in hass.data[_PRINTS]  # not refunded


async def test_a_failed_render_refunds_the_rate_limit(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    await allowed_entry(hass)
    with (
        patch.object(
            llm_api,
            "render_untrusted",
            AsyncMock(side_effect=HomeAssistantError("boom")),
        ),
        pytest.raises(HomeAssistantError, match="boom"),
    ):
        await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)
    assert not hass.data[_PRINTS]
    result = await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)
    assert result["status"] == "printed"


async def test_printer_out_of_range_is_refused_without_using_the_rate_limit(
    hass: HomeAssistant, hass_admin_user, printed
) -> None:
    await allowed_entry(hass)

    def out_of_range(hass, address, **_kwargs):
        raise ConnectionError(f"{address} not in range")

    with (
        patch.object(llm_api, "ble_device_or_raise", out_of_range),
        pytest.raises(HomeAssistantError, match="not in range") as excinfo,
    ):
        await call(hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL)
    assert ADDRESS not in str(excinfo.value)  # addresses are redacted
    assert printed == []
    assert not hass.data.get(_PRINTS)


async def test_wait_false_and_slow_prints_answer_in_progress(
    hass: HomeAssistant, hass_admin_user, monkeypatch
) -> None:
    await allowed_entry(hass)
    release = asyncio.Event()
    finished = []

    async def slow(self, ble_device, image, **kwargs):
        await release.wait()
        finished.append(1)
        return {"status": "ok", "duration": 1, "copies": 1}

    with patch.object(MarklifeDevice, "print_image", slow):
        result = await call(
            hass, hass_admin_user, "print_label", printer=ADDRESS, wait=False, **REAL
        )
        assert result["status"] == "in_progress"
        release.set()
        for _ in range(100):
            await hass.async_block_till_done()
            if finished:
                break
            await asyncio.sleep(0.02)
    assert finished

    # With wait, a transfer that outlasts the timeout is still answered.
    monkeypatch.setattr(llm_api, "WAIT_TIMEOUT_S", 0.05)
    monkeypatch.setattr(llm_api, "MIN_PRINT_INTERVAL_S", 0.0)
    hass.data[_PRINTS].clear()
    release.clear()
    with patch.object(MarklifeDevice, "print_image", slow):
        result = await call(
            hass, hass_admin_user, "print_label", printer=ADDRESS, **REAL
        )
        assert result["status"] == "in_progress"
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)


# ── options flow ─────────────────────────────────────────────────────────


async def test_options_flow_has_the_ai_printing_option_off_by_default(
    hass: HomeAssistant,
) -> None:
    entry = await setup_entry(hass)
    assert llm_api.ai_printing_allowed(entry) is False

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["type"] == "form"
    key = next(k for k in flow["data_schema"].schema if k == CONF_ALLOW_AI_PRINTING)
    assert key.default() is False

    done = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {
            "scan_interval": 600,
            "keep_connection": False,
            "tick_ms": 0,
            "starvation_ms": 2000,
            "packet_size_cap": 180,
            CONF_ALLOW_AI_PRINTING: True,
        },
    )
    assert done["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.options[CONF_ALLOW_AI_PRINTING] is True
    assert llm_api.ai_printing_allowed(entry) is True


async def test_the_option_is_not_part_of_the_setup_flow() -> None:
    from custom_components.marklife.config_flow import SETUP_SCHEMA

    assert CONF_ALLOW_AI_PRINTING not in {str(k) for k in SETUP_SCHEMA}
    assert CONF_ALLOW_AI_PRINTING in {str(k) for k in OPTIONS_SCHEMA}
