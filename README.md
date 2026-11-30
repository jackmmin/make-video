# 🎬 Highlight Studio

긴 영상을 업로드하면 **로컬에서 분석**해 하이라이트 장면을 고르고, 웹 GUI에서 검토·수정한 뒤
**10분 내외(최대 15분) 16:9 롱폼 영상**으로 렌더링합니다. 영상이 외부로 전송되지 않습니다.

```
업로드 → 분석(움직임·음량·[음성·CLIP]) → 점수화 → 후보 생성 → 선별 → [GUI 검토/수정] → 렌더링 → 다운로드
```

## 실행

요구사항: Python 3.11+, Node 18+, **ffmpeg/ffprobe** (PATH에 있어야 함)

```bash
# 백엔드
cd backend && pip install -e ".[dev]"
# 프런트 빌드 (빌드하면 백엔드가 UI까지 함께 서빙: http://localhost:8000)
cd ../frontend && npm install && npm run build
cd ../backend && uvicorn app.main:app --port 8000
```

개발 모드: 백엔드 `uvicorn app.main:app --reload`, 프런트 `npm run dev` (http://localhost:5173, `/api`는 8000으로 프록시).

### 선택형 AI 플러그인 (설치되어 있으면 자동 사용)

| 플러그인 | 설치 | 효과 |
|---|---|---|
| speech (faster-whisper) | `pip install -e ".[speech]"` | 음성 구간 가중치, 검색어가 대사에 나오는 구간 가산 |
| semantic (CLIP) | `pip install -e ".[semantic]"` | "골 넣는 장면" 같은 자연어 조건으로 프레임 검색 |

플러그인이 없어도 움직임·음량 기반 선별은 항상 동작합니다. 검색어를 입력했는데 플러그인이 없으면 화면에 경고가 표시됩니다.

환경변수: `STUDIO_DATA_DIR`, `STUDIO_PROFILES_DIR`, `STUDIO_WHISPER_MODEL`(기본 small),
`STUDIO_CLIP_MODEL`, `STUDIO_ENCODER` (`libx264` | `h264_nvenc` | `auto` — NVIDIA GPU가 있으면 `auto` 권장).

## 구조 (확장 지점)

```
backend/app/
  analysis/   SignalExtractor 플러그인 (motion, loudness, speech, semantic) + 병렬 TimelineAnalyzer
  editing/    scoring(가중치 점수) → candidates(슬라이딩 윈도) → selector(탐욕 선별) → ordering → renderer
  core/       models, ffmpeg 래퍼, profiles(트렌드 프리셋), settings
  services/   HighlightPipeline(퍼사드), JobManager(작업 큐/상태 저장)
  api/        FastAPI 라우트
frontend/     React + Vite + TypeScript (업로드 → 장면 검토/수정 → 결과)
```

- **새 분석 신호 추가**: `SignalExtractor`를 상속하고 `@register_extractor`를 붙이면 끝. 프로필 `weights`에 feature 이름만 넣으면 점수에 반영됩니다.
- **새 정렬 방식**: `OrderStrategy` 구현 후 `ORDER_STRATEGIES`에 등록.
- **트렌드 프리셋 추가**: `backend/profiles/*.json`에 `EditProfile` 필드를 가진 JSON을 넣으면 UI 프리셋 목록에 나타납니다.

```json
{ "name": "my_preset", "label": "내 프리셋", "target_duration": 480, "clip_max": 12,
  "weights": { "motion": 0.4, "loudness_spike": 0.4, "semantic": 0.6 } }
```

## 성능 설계

- 분석은 영상 1회 디코딩(160px, 2fps)과 오디오 1회 디코딩만 사용하며 분석기들이 동시에 실행됩니다. (20분 1080p 영상 약 20초, 4코어 CPU)
- 선별은 prefix-sum 기반 O(n)이고, 목표 길이·검색어 변경 시 캐시된 분석 결과로 즉시 재선별합니다(검색어 변경 시에만 재분석).
- 렌더링은 클립을 병렬 인코딩한 뒤 concat `-c copy`로 재인코딩 없이 합칩니다. (10분 1080p 약 2.5분, CPU 4코어)

## 알려진 제약

- 작업 큐는 프로세스 내부(워커 1개)입니다. 다중 사용자 배포 시 Celery/RQ 등으로 교체하세요 (`JobManager` 경계).
- 편집 화면의 미리보기는 브라우저가 재생 가능한 코덱(H.264 mp4 등)이어야 합니다. 렌더링 자체는 ffmpeg가 읽는 모든 포맷을 지원합니다.
- 장면 컷 검출은 ffmpeg scene score를 사용합니다. 더 정밀한 PySceneDetect/TransNetV2는 `SignalExtractor`로 추가할 수 있습니다.
- speech/semantic 플러그인은 코드가 포함되어 있지만 CI에서는 무거운 모델 의존성 때문에 테스트하지 않습니다.
