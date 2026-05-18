// ──────────────────────────────────────────────
// 케이스 변환 유틸 — snake_case ↔ camelCase
// Axios 인터셉터에서 사용
// ──────────────────────────────────────────────

/**
 * snake_case 문자열 → camelCase 변환
 * 숫자 포함 키도 처리 — position_3d → position3d
 * @example snakeToCamelStr('joint_state') // 'jointState'
 * @example snakeToCamelStr('position_3d') // 'position3d'
 */
function snakeToCamelStr(str: string): string {
  return str.replace(/_([a-z0-9])/g, (_, char: string) => char.toUpperCase());
}

/**
 * camelCase 문자열 → snake_case 변환
 * 숫자 경계도 처리 — position3d → position_3d
 * @example camelToSnakeStr('jointState') // 'joint_state'
 * @example camelToSnakeStr('position3d') // 'position_3d'
 */
function camelToSnakeStr(str: string): string {
  return str
    .replace(/([a-z])([A-Z])/g, '$1_$2')
    .replace(/([a-z])([0-9])/g, '$1_$2')
    .toLowerCase();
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
