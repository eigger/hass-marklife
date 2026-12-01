<!-- hass-standards:header:start -->
# Marklife for Home Assistant

Marklife Bluetooth 감열 라벨 프린터(P15, P12, M60, P50 및 호환 모델)에 [imagespec](https://github.com/eigger/imagespec) 레이아웃을 인쇄하는 Home Assistant 커스텀 통합입니다.

[English](README.md) | **한국어**

<!-- hass-standards:badges:start -->
[![Release](https://img.shields.io/github/v/release/eigger/hass-marklife?style=flat)](https://github.com/eigger/hass-marklife/releases)
[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5?style=flat)](#설치)
[![Home Assistant minimum](https://img.shields.io/badge/HA-%E2%89%A5%202025.9.0-41BDF5?style=flat)](hacs.json)
[![Tests](https://img.shields.io/github/actions/workflow/status/eigger/hass-marklife/tests.yml?branch=main&style=flat&label=Tests)](https://github.com/eigger/hass-marklife/actions/workflows/tests.yml)
[![Validate](https://img.shields.io/github/actions/workflow/status/eigger/hass-marklife/validate.yml?branch=main&style=flat&label=Validate)](https://github.com/eigger/hass-marklife/actions/workflows/validate.yml)
[![License](https://img.shields.io/github/license/eigger/hass-marklife?style=flat)](LICENSE)
[![Downloads](https://img.shields.io/github/downloads/eigger/hass-marklife/latest/total?style=flat&color=41BDF5&label=Downloads)](https://github.com/eigger/hass-marklife/releases)
<!-- hass-standards:badges:end -->
<!-- hass-standards:header:end -->

## 갤러리

| P15 |
| :---: |
| <img src="docs/images/p15.jpg" width="300" alt="Marklife P15"> |

## 지원 기기

- **동작 검증 완료**: **Marklife P15** (L11 프로토콜 제품군, 384 px 헤드 폭) — 로컬 블루투스 어댑터 및 ESPHome 프록시 지원.
- **호환 제품군**: P12, P11, P7, P1s, M1, M60, X2, P50 및 관련 BLE 모델.
- **미지원 기기**: 블루투스 클래식(Classic) 전용 모델(S8, D210, HM-24-28 등) 및 독자 비공개 프로토콜 모델(D100, X4).
- 전체 모델 목록 및 사양은 [사용자 가이드](docs/ko/user-guide.md#지원-모델)를 참고하세요.

## 요구사항

- **Home Assistant:** 2025.9.0 이상.
- **Bluetooth:** Bluetooth 어댑터 또는 `bluetooth_proxy: active: true`로 설정한 ESPHome Bluetooth 프록시.
- **기기:** 지원되는 Marklife BLE 라벨 프린터.

## 설치

<!-- hass-standards:installation:start -->
[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=eigger&repository=hass-marklife)
<!-- hass-standards:installation:end -->

1. 위 배지를 클릭해 마켓플레이스에서 저장소를 엽니다.
2. 저장소를 직접 추가하려면 **설정 → 마켓플레이스 → 링크에서 추가**에서 <https://github.com/eigger/hass-marklife>을 입력합니다. 안내가 표시되면 GitHub 계정을 연결합니다.
3. **설치**를 선택합니다. 재시작 안내가 표시되면 Home Assistant를 재시작합니다. 설치가 끝나면 [설정](#설정)으로 이동합니다.

## 설정

인쇄 전에 제조사 앱 연결을 해제합니다. **설정 → 기기 및 서비스**에서 발견된 프린터를 확인하거나 **통합 추가 → Marklife**를 선택합니다. 자동 검색이 되지 않으면 프린터 주소와 모델을 입력합니다.

ESPHome 설정과 XIAO W5500 V1.2, M5Stack AtomS3U 등 추천 보드는 [Bluetooth 프록시 안내](https://github.com/eigger/blesession/blob/main/docs/bluetooth.ko.md)를 참고하세요.

## 빠른 시작

`marklife.print` 액션으로 기본 라벨을 인쇄할 수 있습니다:

```yaml
action: marklife.print
target:
  device_id: <기기 ID>
data:
  payload:
    - type: text
      value: "안녕하세요!"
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

## AI 에이전트 / MCP

이 통합은 **Marklife** LLM API를 등록하여 AI 에이전트가 라벨 프린터를 확인하고, 라벨을 디자인하고, 미리보기를 만들 수 있게 합니다. 아래 두 곳 중 한 곳에서 켭니다.

- **Assist:** 설정 > 음성 어시스턴트 > 사용할 어시스턴트 > *Home Assistant 제어* > **Marklife** 추가.
- **MCP 서버:** [Model Context Protocol Server](https://www.home-assistant.io/integrations/mcp_server/) 통합을 추가하고 노출할 API로 **Marklife**를 선택합니다(API 전용 엔드포인트는 `/api/mcp/marklife`).

도구: `list_printers`(프린터, 프린트헤드 너비, dpi, 용지 종류, 배터리, 상태, 마지막 오류), `get_payload_guide`(1비트 흑백 라벨용 요소 레퍼런스), `print_label`.

- **관리자 전용.** 모든 도구가 호출자가 활성 관리자인지 확인합니다.
- **미리보기 우선.** `print_label`은 기본값(`preview=true`)에서 렌더링만 하고 그림을 돌려줍니다. 에이전트가 `preview=false`로 다시 호출하기 전에는 아무것도 인쇄되지 않습니다.
- **인쇄는 프린터별 옵트인.** 인쇄는 라벨을 소모하고 되돌릴 수 없으므로 *AI 인쇄 허용*(설정 > 기기 및 서비스 > Marklife > 구성)은 기본값이 **꺼짐**입니다. 꺼져 있어도 에이전트는 프린터 조회와 미리보기는 할 수 있습니다. 옵션을 저장하면 프린터가 다시 로드됩니다.
- **제한.** 호출당 최대 3장, 프린터당 30초에 한 번 인쇄(미리보기는 5초에 한 번). 프린트헤드보다 넓은 라벨은 프린터에 연결하기 전에 거부됩니다. Marklife 프린터는 장착된 라벨 롤을 알려주지 않으므로 에이전트가 실제 `width`, `height`(및 `paper_type`)를 넘겨야 합니다.
- **신뢰할 수 없는 payload.** 에이전트가 작성한 내용은 자원이 제한된 자식 프로세스에서 축소된 요소 집합(`plot` 제외 전부)으로 렌더링되며, 로컬 파일은 쓸 수 없고 공개 `https` 이미지만 허용됩니다.

## 중요 제한사항

- **단일 연결 제한**: 감열 프린터는 한 번에 하나의 블루투스 연결만 수락합니다. 인쇄 전 스마트폰 앱(Marklife) 연결을 반드시 종료해야 합니다.
- **클래식 블루투스 및 독자 규격 미지원**: 블루투스 클래식이나 독자 프로토콜을 사용하는 기기는 BLE로 제어할 수 없으며 검색 시 거부됩니다.
- **프록시 슬롯 제약**: ESP32 프록시는 동시 연결을 최대 3개까지만 지원합니다. 슬롯 고갈에 유의하세요.

<a name="관련-문서"></a>

## 문서

- [Payload 안내](docs/payload.ko.md) — 전체 액션 예제, 출력 설정 및 렌더러 제한.

- [사용자 가이드](docs/ko/user-guide.md) — 전체 모델 목록, 상세 옵션, 엔티티, 출력 방향 안내 및 `imagespec` 서식 예제.
- [문제 해결](docs/troubleshooting.ko.md) — 흐름 제어(Credit starvation) 튜닝, 패킷 크기 조정, 연결 오류 점검 및 로그 보고 방법.
- [개발 및 테스트](docs/development.md) — 통합 구조, 실제 Home Assistant 테스트 환경 및 표준 채택 안내.
- [블루투스 프록시 가이드](https://github.com/eigger/blesession/blob/main/docs/bluetooth.ko.md) — 공통 하드웨어 및 ESPHome 프록시 설정 가이드.

<!-- hass-standards:support:start -->
## 지원

- [Issues](https://github.com/eigger/hass-marklife/issues): 버그를 신고하거나 기능을 요청하세요.
- [Discussions](https://github.com/eigger/hass-marklife/discussions): 질문하고 사용 경험을 공유하세요.
<!-- hass-standards:support:end -->

<!-- hass-standards:related-projects:start -->
<!-- hass-standards:related-projects:end -->

<!-- hass-standards:license:start -->
## 라이선스

[MIT License](LICENSE) 라이선스로 배포됩니다.

- 프로토콜 코어는 [tomLadder/thermoprint](https://github.com/tomLadder/thermoprint) (MIT)를 기반으로 이식되었습니다.

- 라벨 렌더링을 위한 기본 폰트 `ppb.ttf`가 내장되어 있습니다.
<!-- hass-standards:license:end -->
