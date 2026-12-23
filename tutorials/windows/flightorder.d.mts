import type { Page } from "playwright";

export const FLIGHT_ORDER_TIMEOUT_MS: number;
export function flightOrderPath(taskId: number, contestantId: number): string;
export function flightOrder(
  page: Page,
  taskId: number,
  contestantId: number,
  options?: { saveTo?: string; regenerate?: boolean; timeoutMs?: number },
): Promise<string>;
