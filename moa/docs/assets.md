# 글꼴과 효과음 가져오기

## 앱에 포함된 글꼴

배포 실행(`scripts/run.py`)은 아래 실제 OFL 글꼴을 로컬에서 사용합니다. 인터넷이나 시스템 글꼴 설치가 필요하지 않습니다. 장면 편집의 글꼴 선택에서 적용하면 미리보기와 MP4가 같은 파일을 사용합니다. 원본 레퍼런스 폰트명을 확인한 것은 아니며 Bodoni Moda는 Didot/Bodoni 계열의 가까운 후보입니다.

- [Bodoni Moda 공식 페이지](https://fonts.google.com/specimen/Bodoni+Moda) — 고대비 라틴 세리프. 한글은 Noto Serif KR.
- [Noto Serif KR 공식 페이지](https://fonts.google.com/noto/specimen/Noto+Serif+KR) — 한글 명조.
- Noto Sans KR — 산세리프. Noto Sans Mono — 라틴 고정폭, 한글은 Noto Sans KR.

앱의 `assets/fonts/SOURCES.json`은 정확한 다운로드 주소·버전·SHA256을 기록합니다. 각 `*-OFL.txt`의 저작권·SIL Open Font License 1.1을 함께 보존하세요. 글꼴만 별도 판매할 수 없으며 수정·재배포에는 OFL 조건이 적용됩니다. 외부 사이트에서 다른 글꼴을 다운로드했다고 앱에 자동 등록되지는 않습니다. 임의 TTF/OTF 업로드는 현재 지원하지 않습니다.

## 선택 효과음

3단계 장면 편집의 **글꼴 · 효과음 자료**에서 무료 효과음 페이지 열기 → 원하는 파일 다운로드 → **받은 효과음 파일 추가** → **내 효과음 · 미리 듣고 적용**에서 선택·재생 → **선택 장면에 효과음 적용** 순서로 진행합니다. WAV/MP3/M4A/OGG, 파일당20MB·10초 이하를 지원하며 로컬 WAV로 변환합니다. 선택한 장면만 변경되고 파일은 프로젝트 안에 보관됩니다. 장면이 음원보다 짧으면 출력도 장면 길이에 맞춰 잘립니다.

다음 페이지의 표시는 확인했지만 원본 파일 다운로드·청취·실제 음원 테스트는 수행하지 않았습니다. 원본 파일과 라이선스를 직접 확인한 뒤 사용할 수 있습니다.

| 용도 | 원본 페이지 | 페이지의 라이선스·길이 |
|---|---|---|
| 우시 | [miclonmalvado — Whoosh](https://freesound.org/people/miclonmalvado/sounds/768532/) | CC0 · WAV · 1.070초 |
| 클릭 | [jackosnb — menu_click](https://freesound.org/people/jackosnb/sounds/736912/) | CC0 · WAV · 0.173초 |
| 차임 | [jgreer — Chime sound](https://freesound.org/people/jgreer/sounds/333629/) | CC0 · WAV · 1.578초 |

Freesound 원본 다운로드에는 로그인이 필요합니다. 링크는 파일 자체가 아니라 외부 다운로드 페이지입니다. 별도 후보로 [Kenney Interface Sounds](https://kenney.nl/assets/interface-sounds)는100개 CC0 효과음 팩을 제공합니다. 모아 배포본에는 이 외부 효과음 파일을 넣지 않습니다. 기본 pop/whoosh는 앱 내부 합성 소리이며 레퍼런스 원음을 복제하지 않습니다.
