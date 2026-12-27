# WearLoop 스토리 V2 3단계 모의심사 (2026-12-27)

대상: `docs/submission_v2.md` (1인칭 영어 평문, 소제목·기호 나열 없음)
요강 확인: `hackthefashion-global-26.devpost.com` Overview 페이지 (2026-12-27 접속). 심사 기준은 Technological Implementation 25% · Design & User Experience 25% · Potential Impact 25% · Quality & Originality of the Idea 25%. 제출물은 소스 저장소(MIT 라이선스 포함), 프로젝트 설명, 스크린샷, 1~3분 공개 데모 영상(YouTube), 테스트 접근(링크 또는 빌드), Responsible AI(동의·AI 라벨). 마감은 연장되어 페이지 표기 `2027-01-22 08:45 KST (GMT+9)`.

## 1단계 소리 내어 읽기

문단을 하나씩 소리 내어 읽으며 걸리는 곳을 고쳤다.

- 1문단은 반품과 옷장 속 방치를 견줘 왜 이 앱을 만들었는지가 바로 잡힌다. "89,000 won worn twelve times is 7,417 won a wear" 수치가 22일 라이브 런의 실제 기록(89,000원·12회·7,417원/wear)과 일치하는지 대조했다. 맞음.
- 8문단 "One retry on the way back"이 말로 읽으면 어색해 "A retry soon after"로 다듬었다.
- 12문단 테스트 나열 문장이 311자로 길어 두 문장으로 끊었다("They also cover ...").
- 15문단 "the useful part of WearLoop turned out to be the wardrobe it already had"가 순환해 "the useful half of WearLoop turned out to be the wardrobe you already own"으로 고쳤다.
- 14문단에 V2 변경(내레이션 슬라이드 → 22일 라이브 데이터로 로컬 앱을 실제 녹화, 새 API 호출 없음, 이번에 고친 UI 4건)을 솔직하게 적었다.

## 2단계 남의 시점(바쁜 심사자)

- 첫 두 문장에 개인적 이유(온라인 구매, 반품, 옷장에 남은 옷)가 있어 계속 읽힌다. 2문단에서 무엇을 만들었는지 네 단계로 한 번에 파악된다.
- 회의적인 심사자가 던질 질문에 본문이 먼저 답한다.
  - 진짜 Clothsy API를 쓴 것인가: `POST /images`(사진·옷 사진), `garmentImageUrl` URL 경로 둘 다 라이브 런에서 사용, `POST /tryons` + `Idempotency-Key` + 202 → `GET /tryons/{id}` 2.5초 폴링, 실제 렌더 4건의 대기 시간(10분 37초·10분 34초·17분 12초·16분 15초), `rate_limited` 1건과 재시도 성공을 수치와 함께 적음(5~8문단).
  - 동의와 AI 라벨을 지켰는가: 동의 게이트(브라우저·서버 이중), 결과 파일의 XMP 라벨을 그대로 보존, 카드 배지와 alt text, 승인 후에만 보관(3·9문단).
  - 한계를 숨기지 않았는가: 데모 사진이 Pexels 스톡 모델, 가격·착용 횟수는 예시, 호스팅 URL 없음(서버 키 필요), 단일 JSON 저장, 10~17분은 해커톤 피크 값(13문단).
  - 재현 가능한가: pytest 155개(네트워크·키 없이 통과), GitHub Actions 매 푸시 실행, 공개 저장소에 라이브 런 데이터 동봉, 영상은 로컬 앱 실제 화면 녹화(12·14문단).
- 아쉬운 점: 호스팅 URL이 없다는 점은 심사자가 바로 실행해 보기 어렵게 만든다. 본문이 demo/live 실행법과 데이터 위치를 밝히고, 영상이 실행 화면이라는 것으로 보완했다고 판단. Devpost의 별도 링크 필드(GitHub Repo)로도 접근 가능.

## 3단계 요강·심사 기준 대입

- Technological Implementation 25%: Clothsy API 3단계 실연동(업로드 → 202 시작 → 2.5초 폴링), flat payload·Idempotency-Key 재사용, 202 폴링과 재시작 후 이어받기, SCREAMING_CASE 코드의 정규화, 429/5xx 백오프·Retry-After 존중·비재시도 코드 구분, XMP AI 라벨 보존, 24시간 만료 자동 재업로드, 사전 검증(매직바이트·4MB·https·동의), 155 테스트와 CI.
- Design & User Experience 25%: 한 페이지 네 단계, 동의 전 업로드 차단, 대기 시간 타이머와 작업 id 표시, 실패 카드의 API 메시지와 Try again, 승인 게이트, wear 기록 시 cost per wear 즉시 갱신, 반응형(이번에 데스크톱 폼·모바일 행·사진 선택기 초기화·문구 수정).
- Potential Impact 25%: 구매 전 중복 체크와 cost per wear로 옷장 낭비와 반품을 줄이는 직접적인 도구. 라이브 예시(129,000원 크롭 데님 자켓 → 4개 겹침, 100%, 43회 손익분기).
- Quality & Originality of the Idea 25%: 보통 try-on은 매장 상품을 내 몸에 입혀 팔기 위한 것이지만, WearLoop은 반대로 "이미 가진 옷"을 입혀 새로 사지 않게 한다. Styling & Wardrobe 트랙과 맞고, 타깃은 온라인 쇼핑을 많이 하는 대학생·20~30대.
- 요강 요구사항: 공개 데모 영상 1분 47초(1~3분, YouTube 공개, 앱 실행 화면 녹화, Clothsy 연동 과정 노출), 공개 소스 저장소(MIT), 프로젝트 설명(본문), 스크린샷 6장(갤러리), Responsible AI(동의 게이트·AI 라벨·스톡 사진 출처 표기).

## 검사 결과

- 글자수 9,711자(공백 포함, 끝 개행 제외), 1,759단어, 16문단, 소제목 0개, 목록 0개, 문장 89개(최장 262자).
- 금지 기호 검사: `—`, `–`, `•`, `■`, `→`, `✓`, `★`, 백틱, `**`, `##`, `·`, `×`, `₩`, 굽은따옴표, 이모지 0건. 비ASCII 문자 0건(통화는 "won"으로 표기). `\n` 이스케이프 흔적 없음. 큰따옴표 0건.
- 수치 대조: 4 pieces, 27 wears, 9,926 / 5,778 / 17,000 / 7,417 / 29,500 won a wear, 52,000·68,000·89,000·59,000 won, 10m 37s·10m 34s·17m 12s·16m 15s, 7.6 s rate_limited, 12 starts/min, 129,000 won → 4 overlaps·100%·43 wears, 155 tests 모두 `data/store.json`·`data/live_run_status.json`·pytest 실제 결과와 일치.
