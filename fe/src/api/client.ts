// ──────────────────────────────────────────────
// Axios 클라이언트 — baseURL, 인터셉터, 에러 처리
// snake_case → camelCase 자동 변환 포함
// ──────────────────────────────────────────────

import axios from 'axios';
import type { AxiosError, InternalAxiosRequestConfig } from 'axios';
import type { ApiResponse } from '@/types/robot';
import { snakeToCamel, camelToSnake } from '@/utils/caseConverter';
import { toast } from '@/utils/toast';

// ─── Axios 인스턴스 ──────────────────────────

export const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_URL ?? '',
  timeout: 10_000,
  headers: {
    'Content-Type': 'application/json',
  },
});

// ─── Request 인터셉터 ────────────────────────
// 프론트엔드 camelCase → 백엔드 snake_case

apiClient.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => {
    if (config.data && typeof config.data === 'object') {
      config.data = camelToSnake(config.data);
    }

    if (config.params && typeof config.params === 'object') {
      config.params = camelToSnake(config.params);
    }

    return config;
  },
  (error: AxiosError) => Promise.reject(error),
);

// ─── Response 인터셉터 ───────────────────────
// 백엔드 snake_case → 프론트엔드 camelCase + 공통 에러 처리

apiClient.interceptors.response.use(
  (response) => {
    if (response.data && typeof response.data === 'object') {
      response.data = snakeToCamel(response.data);
    }
    return response;
  },
  (error: AxiosError<ApiResponse<null>>) => {
    const status = error.response?.status;
    const serverMessage = error.response?.data
      ? (snakeToCamel(error.response.data) as ApiResponse<null>).message
      : undefined;

    // 네트워크 에러 (서버 미응답)
    if (!error.response) {
      toast.error('서버에 연결할 수 없습니다. 네트워크를 확인해주세요.', {
        id: 'network-error',
      });
      return Promise.reject(error);
    }

    // HTTP 상태별 공통 에러 메시지
    switch (status) {
      case 400:
        toast.error(serverMessage ?? '잘못된 요청입니다.');
        break;
      case 404:
        toast.error(serverMessage ?? '요청한 리소스를 찾을 수 없습니다.');
        break;
      case 409:
        toast.error(serverMessage ?? '현재 상태에서 수행할 수 없는 작업입니다.');
        break;
      case 500:
        toast.error(serverMessage ?? '서버 내부 오류가 발생했습니다.');
        break;
      default:
        toast.error(serverMessage ?? `요청 실패 (${status})`);
    }

    return Promise.reject(error);
  },
);

// ─── 제네릭 요청 헬퍼 ────────────────────────
// ApiResponse<T> 래퍼에서 data를 꺼내서 반환

/** ApiResponse<T> 래퍼에서 data만 추출하여 반환 */
export async function unwrapResponse<T>(
  request: Promise<{ data: ApiResponse<T> }>,
): Promise<T> {
  const { data: apiResponse } = await request;

  if (apiResponse.code !== 0) {
    const msg = apiResponse.message || '알 수 없는 오류';
    toast.error(msg);
    throw new Error(msg);
  }

  return apiResponse.data as T;
}
