# Git 워크플로우 가이드

## 브랜치 전략

```
master
├── be        ← 백엔드 통합 브랜치
├── fe        ← 프론트엔드 통합 브랜치
└── embedded  ← 임베디드 통합 브랜치
```

기능 개발은 각 파트 브랜치에서 feature 브랜치를 분기합니다.

```
be → S14P31D101-{티켓번호}-feat-{기능명}
fe → S14P31D101-{티켓번호}-feat-{기능명}
embedded → S14P31D101-{티켓번호}-feat-{기능명}
```

## 브랜치 네이밍 규칙

| 타입 | 형식 | 예시 |
|---|---|---|
| 기능 개발 | `{티켓번호}-feat-{기능명}` | `S14P31D101-216-feat-fastapi` |
| 버그 수정 | `{티켓번호}-fix-{버그명}` | `S14P31D101-300-fix-websocket` |
| 문서 작업 | `{티켓번호}-docs-{문서명}` | `S14P31D101-99-docs-git-workflow` |

## 커밋 메시지 규칙

컨벤셔널 커밋을 따르며, Husky가 브랜치명에서 티켓 ID를 자동으로 삽입합니다.

```
[S14P31D101-216] feat: FastAPI 프로젝트 세팅 및 디렉토리 구조 구성
```

### 커밋 타입

| 타입 | 설명 |
|---|---|
| `feat` | 새로운 기능 추가 |
| `fix` | 버그 수정 |
| `docs` | 문서 수정 |
| `refactor` | 코드 리팩토링 |
| `chore` | 빌드, 설정 변경 |

## MR(Merge Request) 규칙

- feature 브랜치 → 각 파트 브랜치 (`be`, `fe`, `embedded`)로 MR
- 파트 브랜치 → `master`로 MR은 파트 리더가 담당
- MR 템플릿 필수 작성 (`.gitlab/merge_request_templates/` 참고)
- 최소 1명 이상 코드 리뷰 후 머지

## 개발 환경 세팅

```bash
# 저장소 클론
git clone https://lab.ssafy.com/s14-final/S14P31D101.git
cd S14P31D101

# 원클릭 환경 세팅
bash install.sh

# 실행
docker compose up -d
```

## 주의사항

- `.env` 파일은 절대 커밋하지 않습니다 (`.gitignore` 처리됨)
- `be/.env.example`을 복사해서 `be/.env`로 사용합니다
- `node_modules/`, `.venv/` 커밋 금지