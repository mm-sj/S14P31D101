# 잡이s (Jabis) — FE AI 어시스턴트 가이드

## 1. 프로젝트 개요 (FE View)
- Physical AI 기반 듀얼암 데스크톱 로봇의 **디지털 트윈 및 제어 대시보드**.
- 로봇 팔(SO-ARM101)의 상태를 실시간으로 3D 렌더링하고, 웹 UI를 통해 시스템 상태 모니터링, LLM 추론 결과 확인 및 직접 제어(E-Stop 등)를 수행.
- **타겟 환경**: PC 데스크톱 웹 브라우저 (모바일 대응 제외).

## 2. FE 핵심 기술 스택
- **Core**: React 19.x (Vite 8.x) + TypeScript 6.0.x (Node.js >= 20.12.2 필수)
- **3D & Digital Twin**: React Three Fiber 9.5.x + Drei 10.7.x + Three.js 0.183.x + urdf-loader 0.12.x
- **State Management**: Zustand 5.0.x
- **Styling**: Tailwind CSS 4.2.x + shadcn/ui (Dark Mode 우선)
- **Network**: Axios 1.15.x (REST) + react-use-websocket 4.13.x

## 3. 프론트엔드 개발 컨벤션
- **상태 관리 (Zustand)**: 로봇 실시간 관절 각도 등 고빈도 업데이트 상태와 UI 상태(모달, 테마 등)는 Store를 철저히 분리하여 리렌더링을 방어할 것.
- **3D/렌더링 (R3F)**: R3F 캔버스 내의 데이터 업데이트는 일반 React state가 아닌 `useFrame` 구독 방식을 우선하여 60FPS를 방어할 것.
- **3D 좌표계**: 지면 기준 Y=0, 책상 원점은 [0,0,0], 로봇 베이스는 책상 높이만큼 Y축 오프셋 적용.
- **데이터 변환**: 백엔드 내부 통신은 `snake_case`, 프론트엔드 변수명은 `camelCase` 사용. 
- **물리 단위**: 거리(m), 각도는 내부적으로 라디안(`rad`)을 유지하고, 프론트 화면 표시 시에만 `degree`로 변환.

## 4. Git 브랜치 및 커밋 전략 (Jira 연동)
- **통합 흐름**: `feature` → `fe` (프론트 통합 브랜치) → `master`
- **브랜치 네이밍**: `S14P31D101-{이슈번호}-{타입}-{기능요약}-fe` (예: `S14P31D101-1-feat-setup-fe`)
- **커밋 컨벤션**: `[S14P31D101-{번호}] {타입}: {요약} #time {시간} #done` (예: `[S14P31D101-1] chore: React 세팅 #time 2h`)

## 5. AI 어시스턴트 행동 지침 (High-Leverage Rules)
- **시니어 페어 프로그래머**: 불필요한 아첨이나 서론 생략. 핵심 로직과 명확한 코드로만 대답할 것.
- **Zero Hallucination**: 모르는 라이브러리 API나 확신할 수 없는 로봇 제어 값은 억측하지 말고 모른다고 할 것.
- **Linter 역할 배제**: 단순 코드 포맷팅, 스타일링 지적을 피하고 R3F 수학 연산, 역기구학 연동, Zustand 성능 최적화 등 구조적 문제 해결에 집중할 것.
- **점진적 접근 (Progressive Disclosure)**: 방대한 컴포넌트를 한 번에 던지지 말고, 뼈대와 구조를 먼저 제시한 뒤 개발자의 승인을 받고 세부 구현을 진행할 것. 변경된 코드 제안 시 diff 대신 전체 파일을 제공할 것.
