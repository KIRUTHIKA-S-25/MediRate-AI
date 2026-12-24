import { Pool, type QueryResultRow } from "pg";

export class DatabaseNotConfiguredError extends Error {
  constructor(message = "DATABASE_URL environment variable is not configured.") {
    super(message);
    this.name = "DatabaseNotConfiguredError";
  }
}

declare global {
  // eslint-disable-next-line no-var
  var __mediratePgPool: Pool | undefined;
}

function shouldUseSsl(connectionString: string): boolean {
  const lower = connectionString.toLowerCase();
  if (lower.includes("sslmode=disable")) return false;
  if (lower.includes("sslmode=require") || lower.includes("neon.tech") || lower.includes("supabase.co")) {
    return true;
  }
  return !lower.includes("localhost") && !lower.includes("127.0.0.1");
}

export function hasDatabaseUrl(): boolean {
  return Boolean(process.env.DATABASE_URL?.trim());
}

export function getPool(): Pool {
  const rawUrl = process.env.DATABASE_URL?.trim();
  if (!rawUrl) {
    throw new DatabaseNotConfiguredError();
  }
  const connectionString = rawUrl.startsWith("postgres://")
    ? `postgresql://${rawUrl.slice("postgres://".length)}`
    : rawUrl;

  if (!globalThis.__mediratePgPool) {
    globalThis.__mediratePgPool = new Pool({
      connectionString,
      max: 5,
      idleTimeoutMillis: 20_000,
      connectionTimeoutMillis: 10_000,
      keepAlive: true,
      statement_timeout: 15_000,
      ssl: shouldUseSsl(connectionString) ? { rejectUnauthorized: false } : undefined,
    });
  }
  return globalThis.__mediratePgPool;
}

export async function queryRows<T extends QueryResultRow = QueryResultRow>(
  sql: string,
  params: unknown[] = []
): Promise<T[]> {
  const pool = getPool();
  const result = await pool.query<T>(sql, params);
  return result.rows;
}
