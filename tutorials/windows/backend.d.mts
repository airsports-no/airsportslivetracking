export const DEFAULT_BACKEND_COMMAND: string;
export const backendCommand: () => string;
export function backend(command: string, args?: string[], options?: { timeoutMs?: number }): Promise<any>;
export function rememberAccount(info: { email: string; displayName: string; userId?: number } | { manual: true }): void;
export function account(): { email: string; displayName: string };
export function accountUserId(): number | null;
