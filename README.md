<!-- hass-standards:header:start -->
# Marklife for Home Assistant

A Home Assistant custom integration that prints [imagespec](https://github.com/eigger/imagespec) layouts on Marklife Bluetooth thermal label printers, including P15, P12, M60, P50 and compatible models.

**English** | [한국어](README.ko.md)

<!-- hass-standards:badges:start -->
[![Release](https://img.shields.io/github/v/release/eigger/hass-marklife?style=flat)](https://github.com/eigger/hass-marklife/releases)
[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5?style=flat)](#installation)
[![Home Assistant minimum](https://img.shields.io/badge/HA-%E2%89%A5%202025.9.0-41BDF5?style=flat)](hacs.json)
[![Tests](https://img.shields.io/github/actions/workflow/status/eigger/hass-marklife/tests.yml?branch=main&style=flat&label=Tests)](https://github.com/eigger/hass-marklife/actions/workflows/tests.yml)
[![Validate](https://img.shields.io/github/actions/workflow/status/eigger/hass-marklife/validate.yml?branch=main&style=flat&label=Validate)](https://github.com/eigger/hass-marklife/actions/workflows/validate.yml)
[![License](https://img.shields.io/github/license/eigger/hass-marklife?style=flat)](LICENSE)
[![Downloads](https://img.shields.io/github/downloads/eigger/hass-marklife/latest/total?style=flat&color=41BDF5&label=Downloads)](https://github.com/eigger/hass-marklife/releases)
<!-- hass-standards:badges:end -->
<!-- hass-standards:header:end -->

## Gallery

| P15 |
| :---: |
| <img src="docs/images/p15.jpg" width="300" alt="Marklife P15"> |

## Supported devices

- **Tested & Verified**: **Marklife P15** (L11 protocol family, 384 px print head) with local Bluetooth adapters and ESPHome proxies.
- **Compatible Families**: P12, P11, P7, P1s, M1, M60, X2, P50, and related BLE models.
- **Unsupported**: Bluetooth Classic models (S8, D210, HM-24-28, etc.) and proprietary protocols (D100, X4).
- See the [User Guide](docs/user-guide.md#supported-models) for the full model matrix and print head specifications.

## Requirements

- **Home Assistant:** 2025.9.0 or later.
- **Bluetooth:** A Bluetooth adapter or ESPHome Bluetooth proxy with `bluetooth_proxy: active: true`.
- **Device:** A supported Marklife BLE printer.

## Installation

<!-- hass-standards:installation:start -->
[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=eigger&repository=hass-marklife)
<!-- hass-standards:installation:end -->

1. Click the badge above to open the repository in Marketplace.
2. If you need to add it yourself, go to **Settings → Marketplace → Add from link** and enter <https://github.com/eigger/hass-marklife>. Connect GitHub if prompted.
3. Select **Install**. Restart Home Assistant if prompted, then continue to [Configuration](#configuration).

## Configuration

Disconnect vendor mobile apps before printing. Open **Settings → Devices & services** and confirm discovery, or choose **Add integration → Marklife**. If discovery fails, enter the printer address and model.

See the [Bluetooth proxy guide](https://github.com/eigger/blesession/blob/main/docs/bluetooth.md) for ESPHome setup and boards such as XIAO W5500 V1.2 or M5Stack AtomS3U.

## Quick start

Print a basic label via the `marklife.print` action:

```yaml
action: marklife.print
target:
  device_id: <your device id>
data:
  payload:
    - type: text
      value: "Hello World!"
      font: ppb.ttf
      x: 10
      y: 10
      size: 40
    - type: qrcode
      data: "https://www.home-assistant.io"
      x: 270
      y: 10
      width: 80
      height: 80
  width: 384
  height: 96
```

## AI agents / MCP

The integration registers a **Marklife** LLM API, so an AI agent can see your label printers, design a label and preview it. Enable it in either place:

- **Assist:** Settings > Voice assistants > your assistant > *Control Home Assistant* > add **Marklife**.
- **MCP Server:** add the [Model Context Protocol Server](https://www.home-assistant.io/integrations/mcp_server/) integration and select **Marklife** as an exposed API (the API-specific endpoint is `/api/mcp/marklife`).

Tools: `list_printers` (printers, printhead width, dpi, paper types, battery, status, last error), `get_payload_guide` (the element reference for 1-bit black and white labels) and `print_label`.

- **Administrators only.** Every tool checks that the caller is an active administrator.
- **Preview first.** `print_label` renders only and returns the picture by default (`preview=true`). Nothing is printed until the agent repeats the call with `preview=false`.
- **Printing is opt-in per printer.** Printing consumes labels and cannot be undone, so *Allow AI printing* (Settings > Devices & services > Marklife > Configure) is **off** by default. While it is off an agent can still list printers and preview. Saving the option reloads the printer.
- **Limits.** At most 3 copies per call, one print per printer every 30 s (one preview every 5 s). A label wider than the printhead is refused before the printer is contacted. Marklife printers do not report which label roll is loaded, so the agent must pass the real `width` and `height` (and `paper_type`).
- **Untrusted payloads.** What an agent writes is rendered in a resource-limited child process with a reduced element set (everything except `plot`), no local files and only public `https` images.

## Important limitations

- **Single Connection**: BLE thermal printers accept only one active connection at a time. Close the smartphone vendor app before attempting to connect from Home Assistant.
- **Bluetooth Classic & Proprietary**: Models requiring Bluetooth Classic or proprietary protocols cannot be connected via BLE and will be rejected during discovery.
- **Proxy Capacity**: An ESP32 proxy supports up to 3 concurrent BLE connections. Ensure connection slots are not exhausted.

## Documentation

- [Payload guide](docs/payload.md) — Complete action examples, output settings, and renderer limitations.

- [User Guide](docs/user-guide.md) — Comprehensive model table, advanced options, entities, orientation guidelines, and `imagespec` examples.
- [Troubleshooting](docs/troubleshooting.md) — Credit starvation tuning, packet sizes, connection issues, and debug log reporting.
- [Development](docs/development.md) — Repository architecture, real Home Assistant test suite, and standards adoption.
- [Bluetooth Proxy Setup](https://github.com/eigger/blesession/blob/main/docs/bluetooth.md) — General hardware and ESPHome proxy configuration guide.

<!-- hass-standards:support:start -->
## Support

- [Issues](https://github.com/eigger/hass-marklife/issues): Report bugs or request features.
- [Discussions](https://github.com/eigger/hass-marklife/discussions): Ask questions and share your experience.
<!-- hass-standards:support:end -->

<!-- hass-standards:related-projects:start -->
<!-- hass-standards:related-projects:end -->

<!-- hass-standards:license:start -->
## License

Released under the [MIT License](LICENSE).

- Protocol core ported from [tomLadder/thermoprint](https://github.com/tomLadder/thermoprint) (MIT).

- Built-in font `ppb.ttf` included for label rendering.
<!-- hass-standards:license:end -->
