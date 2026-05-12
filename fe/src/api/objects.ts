import { apiClient } from './client';
import type { ApiResponse, RobotObject } from '@/types/robot';

type CreateObjectBody = Omit<RobotObject, 'id' | 'createdAt'>;

export async function createObject(body: CreateObjectBody): Promise<RobotObject> {
  const res = await apiClient.post<ApiResponse<RobotObject>>('/api/objects', body);
  if (!res.data.data) throw new Error(res.data.message);
  return res.data.data;
}
