# Google Photos에서 선택한 자료 가져오기

모아의 Google Photos 연결은 **Google Photos Picker API**를 사용합니다. 사용자가 Google 선택 화면에서 고른 사진·영상만 가져오며 전체 보관함을 검색하지 않습니다. Google 서비스 계정, 운영자 공용 사진 계정, 공유 앨범 스크래핑은 사용하지 않습니다.

## 현재 구현과 검증 범위

- Desktop OAuth의 S256 PKCE와 일회용 state를 사용합니다. 콜백은 해당 컴퓨터의 `127.0.0.1` 임시 포트에서만 받습니다.
- 각 로컬 모아 인스턴스에서 회원 본인의 Google 계정을 선택하고 동의합니다. 한 인스턴스에는 한 연결만 유지되며 계정 전환/연결 해제 시 이전 선택 세션을 버립니다. 공유 서버의 여러 회원을 위한 인증 격리 기능은 아닙니다.
- access token, 인증 요청, Picker 세션과 임시 `baseUrl`은 프로세스 메모리에만 있습니다. 프로젝트 JSON, 로그, 저장소, 내보내기에 넣지 않습니다. 재시작 또는 토큰 만료 후 다시 연결합니다. refresh token은 저장하지 않습니다.
- Picker 완료 후 선택 항목을 가져와 실제 바이트를 기존 푸티지 업로드·검증 경로에 전달합니다. 로컬 프로젝트에는 변환·검증된 내 미디어 파일이 저장됩니다. 만료되는 Google URL을 재생 주소로 저장하지 않습니다.
- Google `=dv` 영상은 **Google에서 제공하는 고화질 변환본**이며 원본 파일과 동일하다고 표시하지 않습니다. 영상 처리 상태가 READY일 때만 가져옵니다. 사진은 `=d`를 사용합니다. 기존 모아가 읽지 못하는 이미지/영상 형식은 실패 목록에 표시하므로 기기에서 지원 형식으로 내보내어 파일 선택으로 가져올 수 있습니다.
- 세션당 최대50개, 파일당200MB, 일괄 합계1GB, 가져오기 처리5분 제한입니다. 각 네트워크 요청은 최대90초·동시2개 제한입니다. Google 권장 poll interval과 timeout을 지킵니다.
- 성공한 항목은 같은 세션에서 다시 복사하지 않습니다. 실패 항목은 다시 시도할 수 있습니다. 실패 전 이미 성공한 로컬 파일은 유지됩니다.
- 보안상 API 서버는 고정 Google 호스트, 미디어 서버는 `lh숫자.googleusercontent.com`만 허용하며 리디렉션을 따르지 않습니다. 공개 IP를 검증한 뒤 고정해 TLS로 접속합니다. 인증 헤더를 임의 URL이나 리디렉션 대상에 전달하지 않습니다. Google 응답의 호스트가 지원 범위와 달라지면 자동으로 범위를 넓히지 않고 파일 가져오기를 안내합니다.
- 테스트는 합성 응답·임시 루프백 서버 기반입니다. 이 작업에서 실제 Cloud 프로젝트 설정, 회원 Google 로그인, Google 미디어 다운로드는 수행하지 않았습니다. 실제 계정 E2E 검증은 설정과 명시적 사용자 동의 후 필요합니다.

## 로컬 개발 설정

1. Google Cloud에서 본인 소유 프로젝트를 선택하고 **Google Photos Picker API**를 활성화합니다. 일반 Google Picker API와 다릅니다.
2. OAuth Audience를 사용 목적에 맞게 구성합니다. 새 앱을 생성자 본인 한 계정에서만 쓸 경우 **Personal**을 설정 후보로 검토할 수 있습니다. 기존 External/Internal 앱을 Personal로 바꾸는 것은 지원되지 않습니다. **External / Testing**을 선택했다면 사용할 계정을 테스트 사용자로 등록합니다. 아래 구분과 검증 한계를 먼저 확인합니다.
3. OAuth 클라이언트 유형은 **Desktop app**으로 만듭니다. 다운로드한 JSON의 최상위 키가 `installed`인지 확인합니다. Web application 또는 서비스 계정 JSON은 이 구현에서 지원하지 않습니다.
4. 클라이언트 JSON을 프로젝트/저장소 밖의 개인 설정 폴더에 보관하고 POSIX 시스템에서는 권한을600으로 제한합니다. 예시 위치는 `~/.config/moa/google-photos-client.json`입니다. 실제 파일 내용을 채팅·이슈·로그에 붙이지 않습니다.
5. 모아 실행 환경에 `MOA_GOOGLE_PHOTOS_CLIENT_FILE`을 해당 파일 경로로 설정합니다. 경로는 각 회원 컴퓨터의 값이며 소스에 고정하지 않습니다. 관리 서버를 쓰는 경우 실제 서버 실행 환경에 설정이 전달되어야 합니다.
6. 모아의 Google Photos 연결을 선택해 본인 Google 계정으로 동의하고, Picker에서 필요한 자료만 선택합니다. 모아로 돌아와 선택 완료 확인 후 가져옵니다.

설정이 없으면 기능은 설정 필요 상태로 표시되며 파일·폴더 선택 경로를 계속 사용할 수 있습니다. 이 문서나 코드에 자격 증명 샘플 값은 포함하지 않습니다.

## Personal과 External / Testing의 차이

Google의 [Audience 공식 안내](https://support.google.com/cloud/answer/15549945?hl=en)에 따르면 Personal은 **새 앱의 최초 설정에서 선택하는 생성자 한 계정 전용 모드**입니다. 다른 계정으로 인증하면 `client_user_mismatch`가 발생합니다. Personal은 OAuth 앱 검증·사용자 수 상한·테스트 사용자의7일 토큰 만료 대상이 아닙니다. Personal과 External/Internal 사이의 전환은 지원되지 않으며 Workspace 관리자의 제한은 별도로 적용될 수 있습니다.

External의 Testing은 등록한 테스트 사용자만 이용할 수 있으며, 이 앱처럼 Photos Picker 범위를 요청하면 동의와 발급된 refresh token은7일 후 만료됩니다. 이7일 규칙을 Personal에 적용하면 안 됩니다. 모아 자체의 access token 메모리 보관·토큰 만료 후 재연결 정책은 Audience 선택과 별개입니다.

**Personal은 이 구현의 설정 후보이지 실제 검증된 연결 경로가 아닙니다.** `photospicker.mediaitems.readonly` 범위가 해당 Personal 프로젝트에서 승인되고 선택·다운로드까지 동작하는지는 실제 계정으로 검증하지 않았습니다. 공식 Audience 설명만으로 Photos Picker의 실동작을 보장하지 않습니다. 실제 Cloud 프로젝트나 OAuth 클라이언트를 이 작업에서 생성·변경하지 않았습니다.

## 다른 회원에게 배포할 때

개발자 개인의 토큰·선택 세션·사진을 전달하지 않습니다. 배포 주체가 올바른 Desktop OAuth 클라이언트와 Google Photos API 설정·동의 화면을 관리하고, 공개 배포에 필요한 Google 검증을 완료해야 합니다. 각 회원은 자신의 컴퓨터에서 자신의 계정으로 동의합니다. Personal 클라이언트 하나를 여러 회원에게 공유하는 방식은 생성자 한 계정 제한 때문에 사용할 수 없습니다. 회원마다 별도 Personal 프로젝트를 만드는 방식도 앞서 설명한 미검증 설정 후보입니다. 여러 회원용 공통 클라이언트는 목적에 맞는 External 등의 Audience와 검증 요건을 별도로 마련해야 합니다. 단순히 이 모듈을 복사했다고 Google 인증 설정이나 공개 배포 승인이 완료되는 것은 아닙니다.

## 서버 통합 인터페이스

`google_photos.get_manager()`는 로컬 실행 인스턴스별 관리자를 반환합니다.

- `status()` — 설정·연결·인증 대기 상태만 반환. 비밀 값 없음.
- `begin_auth()` — `authorization_url`, `attempt_id` 반환. UI는 시스템 브라우저로 열고 상태를 확인.
- `disconnect()` — 메모리 연결·세션만 삭제. 이미 가져온 로컬 미디어는 보존.
- `create_session(project_id)` — `session_id`, `picker_uri`, `ready`, `poll_after`, `media` 반환.
- `poll_session(session_id, project_id)` — 권장 주기 전에는 Google에 재요청하지 않음. 미디어 응답은 ID·이름·종류·변환본 표시만 포함.
- `import_selection(session_id, project_id, media_ids, attach_callback)` — 해당 작업방 Picker 선택만 허용. 콜백 인자는 `(bytes, filename)`이며 기존 검증된 푸티지 저장 함수로 연결. 반환값은 성공·실패·중복 목록.

기존 모아의 Host/Origin 검증을 유지한 POST 경로에 연결하고, 프로젝트 존재와 작업방 소유권을 먼저 확인해야 합니다. 타 계정/원격 회원용 공유 서비스로 확대할 때는 별도의 서버 세션·권한 설계가 필요합니다.

## 공식 근거

- [Picker 시작 흐름](https://developers.google.com/photos/picker/guides/get-started-picker)
- [API 및 OAuth 앱 설정](https://developers.google.com/photos/overview/configure-your-app)
- [Desktop OAuth · PKCE · loopback](https://developers.google.com/identity/protocols/oauth2/native-app)
- [Picker 세션 및 pollingConfig](https://developers.google.com/photos/picker/reference/rest/v1/sessions)
- [선택 미디어·임시 URL·다운로드 형식](https://developers.google.com/photos/picker/guides/media-items)
- [영상 처리 상태 필드](https://developers.google.com/photos/picker/reference/rest/v1/mediaItems)
