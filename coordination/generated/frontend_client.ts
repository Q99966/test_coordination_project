// Generated frontend client stub from the shared api-contract.

export const API_CONTRACT_VERSION = "4";
export const SOURCE_TASK_ID = "task-000013";

export type TaskStatus = "todo" | "doing" | "done" | "blocked" | "review";

export interface TaskItem {
  task_id: string;
  title: string;
  description: string;
  priority: number;
  task_type: string;
  related_document_id?: string;
}

export interface TaskUpdatePayload {
  source_agent_id: string;
  status: TaskStatus;
  summary: string;
  related_document_id?: string;
}

export interface TaskUpdateResponse {
  message_id: string;
  accepted: boolean;
}

export async function fetchTasks(
  baseUrl: string,
  agentId: string,
  status: TaskStatus = "todo",
  limit = 10,
): Promise<TaskItem[]> {
  const params = new URLSearchParams({ status, limit: String(limit) });
  const response = await fetch(`${baseUrl}/api/agents/${agentId}/tasks?${params.toString()}`);
  if (!response.ok) {
    throw new Error(`Task polling failed: ${response.status}`);
  }
  return (await response.json()) as TaskItem[];
}

export async function submitTaskUpdate(
  baseUrl: string,
  taskId: string,
  payload: TaskUpdatePayload,
): Promise<TaskUpdateResponse> {
  const response = await fetch(`${baseUrl}/api/tasks/${taskId}/updates`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new Error(`Task update failed: ${response.status}`);
  }
  return (await response.json()) as TaskUpdateResponse;
}