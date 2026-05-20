// ──────────────────────────────────────────────
// 토스트 유틸 — 경량 알림 시스템
// 외부 라이브러리 없이 DOM 직접 제어
// 추후 shadcn/sonner 등으로 교체 가능
// ──────────────────────────────────────────────

type ToastType = 'success' | 'error' | 'info' | 'warning';

interface ToastOptions {
  duration?: number;
  id?: string;
}

const TOAST_DURATION = 4000;
const CONTAINER_ID = 'jabis-toast-container';

// 같은 id의 토스트가 화면에 있는 동안 중복 호출을 무시 (네트워크 에러 연타 등)
const activeIds = new Set<string>();

function getContainer(): HTMLDivElement {
  let container = document.getElementById(CONTAINER_ID) as HTMLDivElement | null;
  if (!container) {
    container = document.createElement('div');
    container.id = CONTAINER_ID;
    Object.assign(container.style, {
      position: 'fixed',
      top: '16px',
      left: '50%',
      transform: 'translateX(-50%)',
      zIndex: '99999',
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'center',
      gap: '8px',
      pointerEvents: 'none',
    } satisfies Partial<CSSStyleDeclaration>);
    document.body.appendChild(container);
  }
  return container;
}

const ICONS: Record<ToastType, string> = {
  success: '✅',
  error: '❌',
  info: 'ℹ️',
  warning: '⚠️',
};

const BG_COLORS: Record<ToastType, string> = {
  success: 'rgba(22, 163, 74, 0.95)',
  error: 'rgba(220, 38, 38, 0.95)',
  info: 'rgba(37, 99, 235, 0.95)',
  warning: 'rgba(234, 179, 8, 0.95)',
};

function show(type: ToastType, message: string, options?: ToastOptions) {
  const id = options?.id;
  if (id && activeIds.has(id)) return;

  const container = getContainer();
  const duration = options?.duration ?? TOAST_DURATION;

  const el = document.createElement('div');
  Object.assign(el.style, {
    background: BG_COLORS[type],
    color: '#fff',
    padding: '10px 20px',
    borderRadius: '8px',
    fontFamily: "'Inter', 'Geist', sans-serif",
    fontSize: '13px',
    fontWeight: '500',
    boxShadow: '0 4px 20px rgba(0,0,0,0.3)',
    pointerEvents: 'auto',
    opacity: '0',
    transform: 'translateY(-12px)',
    transition: 'opacity 0.25s ease, transform 0.25s ease',
    cursor: 'pointer',
    maxWidth: '420px',
    wordBreak: 'break-word',
  } satisfies Partial<CSSStyleDeclaration>);
  el.textContent = `${ICONS[type]}  ${message}`;
  el.addEventListener('click', () => dismiss(el, id));

  container.appendChild(el);
  if (id) activeIds.add(id);

  // 진입 애니메이션
  requestAnimationFrame(() => {
    el.style.opacity = '1';
    el.style.transform = 'translateY(0)';
  });

  // 자동 퇴장
  setTimeout(() => dismiss(el, id), duration);
}

function dismiss(el: HTMLDivElement, id?: string) {
  el.style.opacity = '0';
  el.style.transform = 'translateY(-12px)';
  setTimeout(() => {
    el.remove();
    if (id) activeIds.delete(id);
  }, 250);
}

/** 토스트 API */
export const toast = {
  success: (msg: string, opts?: ToastOptions) => show('success', msg, opts),
  error: (msg: string, opts?: ToastOptions) => show('error', msg, opts),
  info: (msg: string, opts?: ToastOptions) => show('info', msg, opts),
  warning: (msg: string, opts?: ToastOptions) => show('warning', msg, opts),
};
