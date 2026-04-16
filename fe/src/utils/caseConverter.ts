// ──────────────────────────────────────────────
// 케이스 변환 유틸 — snake_case ↔ camelCase
// Axios 인터셉터에서 사용
// ──────────────────────────────────────────────

/**
 * snake_case 문자열 → camelCase 변환
 * @example snakeToCamelStr('joint_state') // 'jointState'
 */
function snakeToCamelStr(str: string): string {
  return str.replace(/_([a-z])/g, (_, char: string) => char.toUpperCase());
}

/**
 * camelCase 문자열 → snake_case 변환
 * @example camelToSnakeStr('jointState') // 'joint_state'
 */
function camelToSnakeStr(str: string): string {
  return str.replace(/[A-Z]/g, (char) => `_${char.toLowerCase()}`);
}

/**
 * 객체의 모든 키를 재귀적으로 snake_case → camelCase 변환
 * 배열, 중첩 객체 모두 처리
 */
export function snakeToCamel<T>(data: T): T {
  if (data === null || data === undefined) return data;
  if (Array.isArray(data)) return data.map(snakeToCamel) as T;

  if (typeof data === 'object' && !(data instanceof Date)) {
    const result: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(data as Record<string, unknown>)) {
      result[snakeToCamelStr(key)] = snakeToCamel(value);
    }
    return result as T;
  }

  return data;
}

/**
 * 객체의 모든 키를 재귀적으로 camelCase → snake_case 변환
 * 배열, 중첩 객체 모두 처리
 */
export function camelToSnake<T>(data: T): T {
  if (data === null || data === undefined) return data;
  if (Array.isArray(data)) return data.map(camelToSnake) as T;

  if (typeof data === 'object' && !(data instanceof Date)) {
    const result: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(data as Record<string, unknown>)) {
      result[camelToSnakeStr(key)] = camelToSnake(value);
    }
    return result as T;
  }

  return data;
}
