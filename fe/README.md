# DeskMate 프론트엔드 (FE)

React, TypeScript, Vite 조합으로 초기화된 프로젝트이며, 바탕화면(오브젝트) 위에 로봇을 올려 조작하는 로봇 컨트롤 3D 대시보드입니다.

## 기술 스택
*   **Core**: React, TypeScript, Vite
*   **Styling**: Tailwind CSS
*   **3D Visualization**: React Three Fiber (R3F)
*   **State Management**: Zustand

## 폴더 구조 가이드

새로 생성 및 정리된 FE 폴더 구조 역할은 다음과 같습니다. 개발 시 이 컨벤션에 맞춰 코드를 배치해주세요.

```text
fe/
├── public/
│   └── models/          # 3D 모델 파일 (.gltf, .urdf, 텍스처 등 정적 서빙 에셋)
├── src/
│   ├── api/             # API 호출 함수, Axios 인스턴스, 통신 로직
│   ├── assets/
│   │   └── images/      # 빌드가 필요한 이미지 등 정적 에셋
│   ├── components/      # 재사용 가능한 리액트 컴포넌트
│   │   ├── 3d/          # R3F 관련 3D 컴포넌트 (로봇 모델링, Scene 등)
│   │   ├── common/      # 프로젝트 전역 공통 레이아웃 컴포넌트 (Header, Nav 등)
│   │   └── ui/          # 디자인 시스템, 기본 UI 조각 컴포넌트 (shadcn 등)
│   ├── constants/       # 앱 내 환경 변수, URL, 상태 코드, 상수 정의
│   ├── hooks/           # 비즈니스 로직(마우스 트래킹 등)을 분리한 커스텀 훅
│   ├── lib/             # 외부 라이브러리 초기화 설정, 유틸리티 성격의 코드 (utils.ts)
│   ├── pages/           # 라우팅 단위별 최상단 페이지 컴포넌트
│   ├── routes/          # 애플리케이션 라우터 및 네비게이션 가드 설정
│   ├── stores/          # Zustand 기반 전역 스토어 상태 관리 정의
│   ├── types/           # 범용적으로 쓰이는 TypeScript 인터페이스 (api 응답, 로봇상태 등)
│   └── utils/           # 프레임워크와 무관한 계산 로직, 텍스트 포맷 변환 등
```
