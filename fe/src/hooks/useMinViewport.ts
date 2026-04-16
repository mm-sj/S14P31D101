// ──────────────────────────────────────────────
// useMinViewport — 최소 해상도 감지 훅
//
// 🔰 브라우저 창이 최소 해상도(1280×720)를 만족하는지 감지합니다.
// Layout에서 조건부 렌더링에 사용됩니다.
// ──────────────────────────────────────────────

import { useState, useEffect } from 'react';

const MIN_WIDTH = 1280;
const MIN_HEIGHT = 720;

export function useMinViewport() {
  const [isValid, setIsValid] = useState(() =>
    window.innerWidth >= MIN_WIDTH && window.innerHeight >= MIN_HEIGHT,
  );

  useEffect(() => {
    const check = () => {
      setIsValid(window.innerWidth >= MIN_WIDTH && window.innerHeight >= MIN_HEIGHT);
    };

    window.addEventListener('resize', check);
    return () => window.removeEventListener('resize', check);
  }, []);

  return isValid;
}
