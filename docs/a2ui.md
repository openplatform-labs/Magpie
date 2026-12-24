# A2UI 관리 화면

Magpie의 관리 화면을 A2UI 메시지로도 제공합니다. 자체 UI가 있는 제품은 이 메시지를 받아 자기 디자인 시스템으로 관리 화면을 표시할 수 있습니다. 기존 Angular 관리 화면은 그대로이며 기본 화면입니다.

- 미리 보기: Magpie 주소의 `/a2ui` (예: `http://localhost:8080/a2ui`)
- 서버: `backend/app/a2ui.py`, 화면: `frontend/src/a2ui/`, 컴포넌트 목록: `docs/a2ui-catalog.json`

A2UI는 여기서 UI 메시지 형식으로만 씁니다. LLM이나 에이전트가 화면을 만들지 않으며 MCP와 A2A는 사용하지 않습니다.

## 버전

2026-12-24에 [공식 저장소](https://github.com/a2ui-project/a2ui)(커밋 `c2e13e5`)와 [v1.0 스펙](https://a2ui.org/specification/v1.0-a2ui/)을 확인했습니다.

| 항목 | 버전 | 라이선스 | 용도 |
|---|---|---|---|
| A2UI 프로토콜 | **1.0** (공식 상태: current) | Apache-2.0 | 서버와 화면이 주고받는 메시지 |
| `a2ui-core` (Python) | 0.10.0 고정 | Apache-2.0 | 테스트 전용. 서버 응답을 공식 검증기로 확인하며 운영 이미지에는 넣지 않습니다 |
| `@a2ui/angular` | 사용하지 않음 | Apache-2.0 | 아래 참고 |

프로토콜은 1.0이지만 공식 패키지는 모두 1.0 이전이며 부 버전마다 호환되지 않는 변경이 있습니다.

### 공식 Angular 렌더러를 넣지 않은 이유

공식 렌더러는 Angular 22를 지원합니다. 그러나 2026-12-24 기준으로 이 저장소의 `npm audit --audit-level=low` 기준을 지키면서 쓸 수 있는 버전이 없습니다.

- 최신 0.20.1은 zod 3을 요구합니다. zod 4.6.6 미만에는 메모리 고갈 취약점(GHSA-mrhx-c7xc-m3w5, high)이 있습니다.
- 0.19.0은 zod 4를 설치하지만 데이터 바인딩이 `[object Object]`로 표시됩니다([4941](https://github.com/a2ui-project/a2ui/issues/4941)).
- zod 4 안의 `zod/v3` 호환 코드를 쓰면 감사는 통과하지만 취약한 코드는 그대로 남습니다.

그래서 `/a2ui` 화면은 Magpie가 쓰는 컴포넌트 9개와 메시지 3개만 지원하는 작은 렌더러를 사용합니다. 추가 패키지는 없습니다. 범용 렌더러가 아니므로 그 밖의 메시지, 컴포넌트와 함수는 거부합니다. zod 4를 지원하는 변경([4884](https://github.com/a2ui-project/a2ui/pull/4884))이 배포되면 공식 렌더러로 바꿀지 다시 판단합니다. 서버 메시지는 바꾸지 않아도 됩니다.

서버 메시지가 공식 렌더러에서도 동작하는지는 저장소 밖의 시험 앱(`@a2ui/angular` 0.20.1, `@a2ui/web_core` 0.19.1)으로 확인했습니다. 화면 5종의 표시, 필수 입력 검사, 액션 전송과 오류 표시를 위 CSP에서 확인했습니다.

## 전송

일반 REST 요청과 응답을 사용합니다. A2UI 1.0은 전송 방식을 정하지 않으며 이 화면에는 스트리밍이 필요하지 않습니다.

| 요청 | 응답 |
|---|---|
| `GET /admin/a2ui/surfaces/{이름}?tz=Asia/Seoul&…` | `{"messages": [deleteSurface, createSurface]}` |
| `POST /admin/a2ui/actions?tz=Asia/Seoul` | `{"messages": [deleteSurface…, createSurface]}` |

POST 본문은 A2UI 1.0의 `action` 메시지 그대로입니다.

```json
{"version": "1.0", "action": {"name": "price_create", "surfaceId": "magpie_prices", "sourceComponentId": "c14",
 "timestamp": "2026-12-24T09:00:00Z", "context": {"model_id": 1, "operation": "generation", "basis": "tokens",
 "currency": "USD", "input_per_million": "1.5", "output_per_million": "10"}}}
```

- `tz`는 IANA 시간대 이름입니다. 시각 표시와 시간대 없는 입력값에 적용합니다. 없거나 서버가 모르는 이름이면 UTC를 쓰며, 시각이 있는 화면에는 적용한 시간대를 표시합니다. 백엔드 이미지에는 `Asia/Calcutta` 같은 옛 이름이 없으므로 `Asia/Kolkata` 같은 현재 이름을 보내세요.
- 거부된 액션은 기존 API와 같은 상태 코드와 `detail`에 `messages`를 더해 응답합니다. 이 메시지를 적용하면 입력을 유지한 채 화면 안에 이유가 표시됩니다.
- 5xx, 408 또는 응답 없음은 결과를 알 수 없는 상태입니다. `messages`가 없으므로 호스트가 직접 안내해야 합니다. 쓰기 요청을 자동으로 다시 보내지 마세요.

## 화면과 액션

| 화면 | 이름 | 액션 → 기존 API |
|---|---|---|
| 모델 | `models`, `model_new`, `model_form` | `model_create` → `POST /admin/models`, `model_update` → `PUT /admin/models/{id}`, `model_set_active`* → `PUT …/active` |
| 모델 가격 | `prices` | `price_create` → `POST /admin/prices` |
| 공급자 | `providers`, `provider_new`, `provider_form`, `provider_name`, `provider_group` | `provider_create` → `POST /admin/providers`(키 제외), `provider_rename` → `PUT …/name`, `provider_set_group` → `PUT …/model-group`, `provider_set_active`* → `PUT …/active`, `provider_key_remove`* → `DELETE …/key` |
| 클라이언트 키 | `keys`, `key_form` | `key_issue` → `POST /admin/api-keys`, `key_update` → `PUT …/{id}`, `key_revoke`* → `DELETE …/{id}` |
| 사용량 | `usage`, `requests`, `request_resolve` | `usage_resolve`* → `POST /admin/usage/requests/{id}/resolve` |
| 감사 이력 | `audit` | 없음 |
| 이력 정리 | `retention`, `retention_confirm` | `retention_apply`* → `POST /admin/retention/apply` |
| 확인 | `confirm` | `*` 표시 액션 중 앞의 네 종류를 확인합니다 |

- 화면은 기존 `/admin/*` 함수가 반환하는 데이터로 만들고, 액션은 기존 함수를 호출합니다. 검증, 잠금과 감사 기록은 기존 API와 같습니다.
- 액션은 위 목록의 이름만 받습니다. 정의하지 않은 이름, 필드와 형식은 422로 거부하고 감사 이력에 남깁니다.
- `*` 표시 액션은 `confirm: true`가 있어야 실행합니다. 화면에서는 대상과 영향을 보여 주는 확인 화면의 버튼만 이 값을 보냅니다. 이력 정리는 삭제 대상 건수를 먼저 보여 줍니다.
- `open`은 화면 이동입니다. `context.surface`와 `context.params`를 GET 요청으로 바꿔 보내세요. 배열 값은 같은 이름을 반복하고, 빈 문자열과 `null`은 뺍니다.

## 인증

기존 관리 API와 같습니다.

- 로컬 관리자 세션(`mga_`)과 초기 관리자 토큰: `Authorization: Bearer …`
- 서명된 관리 프록시 요청(`mgd_`): [신뢰하는 관리 프록시](trusted-management-proxy.md) 규칙을 그대로 따릅니다. GET에는 `magpie:admin:read`, 액션에는 `magpie:admin:write`와 사람 사용자가 필요합니다. `target`에는 `tz`를 포함한 전체 쿼리를 서명하고, 본문은 서명한 바이트 그대로 보내야 합니다.
- 클라이언트 키(`mgp_`)로는 사용할 수 없습니다.

## 저장된 값과 비밀값

- 모델 별칭, 공급자 이름처럼 저장된 값은 데이터 모델에만 넣고 `@path`로 연결합니다. 컴포넌트 구조에는 고정 문구와 번호만 있습니다. 서버 설정인 허용된 API 주소는 예외로 선택지의 값에 들어갑니다.
- A2UI 기본 카탈로그의 `Text`는 Markdown을 해석할 수 있습니다. 이름에 링크나 이미지 문법을 넣을 수 있으므로 해석하지 않는 `PlainText` 컴포넌트를 따로 정의했습니다. **호스트도 `PlainText`를 텍스트 노드로 표시해야 합니다.**
- A2UI의 비밀번호 입력(`obscured`)은 값을 데이터 모델에 저장합니다. 안전한 비밀 입력이 없으므로 Magpie 카탈로그에서 뺐습니다.
- 발급한 클라이언트 키는 A2UI 메시지 밖의 `issued_key` 필드로 한 번만 반환합니다. 호스트가 별도 영역에 표시하고 닫을 때 지워야 합니다. `key_issue`에는 `Idempotency-Key` 헤더가 필요하며, 결과를 확인하지 못한 요청을 다시 보낼 때는 같은 값을 사용하세요.

## 기존 화면에 남는 작업

| 작업 | 이유 |
|---|---|
| 공급자 API 키 등록·교체 | 안전한 비밀 입력이 없습니다 |
| 관리자 계정 생성, 비밀번호 변경, 초기 설정 | 비밀번호 입력이 필요하고, 서명된 프록시로는 관리할 수 없는 기능입니다 |
| 공급자 모델 불러오기, 모델 호출 테스트 | 공급자를 실제로 호출하며 과금될 수 있습니다 |
| 등록된 모델의 용도 변경 | 용도에 따라 입력 항목이 달라집니다. 이 화면에서는 새 모델로 등록하세요 |
| 대시보드 | 이번 범위에 포함하지 않았습니다 |

## 제품에 포함하기

1. 호스트의 A2UI 렌더러에 `docs/a2ui-catalog.json`의 `catalogId`로 카탈로그를 등록합니다. `PlainText`를 제외한 컴포넌트는 A2UI 기본 카탈로그와 같은 형식이므로 기존 구현을 다시 쓸 수 있습니다. 공식 Angular 렌더러에서는 `new BasicCatalogBase({id, extraComponents: [PlainText]})`입니다.
2. 호스트 백엔드가 사용자를 인증하고 권한을 확인한 뒤 요청에 서명해 Magpie로 보냅니다. 서명 키와 `mgd_` 토큰을 브라우저에 보내지 마세요.
3. `models`부터 열고 `messages`를 렌더러에 전달합니다. 새 화면을 받으면 이전 화면을 지웁니다.
4. `open`은 GET으로, 나머지 액션은 메시지 그대로 POST로 보냅니다. 쓰기 요청이 끝날 때까지 화면 입력을 막습니다.

`/a2ui`는 이 순서를 로컬 로그인으로 구현한 예입니다. Magpie의 CSP는 iframe 삽입을 막으므로(`frame-ancestors 'none'`) 페이지가 아니라 메시지를 연동해야 합니다.
