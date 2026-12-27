import type { TriggerSource } from "./types.ts";

export interface GitHubDispatchParams {
  owner: string;
  repo: string;
  workflowFile: string;
  ref: string;
  token: string;
  dryRun: boolean;
  triggerSource: TriggerSource;
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
}

export interface GitHubDispatchResult {
  ok: boolean;
  status: number;
  error?: string;
}

/**
 * Redact known secret values and bearer/PAT token patterns before logging errors.
 */
export function redactSecrets(message: string, secrets: Array<string | undefined>): string {
  let sanitized = String(message || "");
  for (const secret of secrets) {
    if (secret && secret.length >= 6) {
      sanitized = sanitized.split(secret).join("[REDACTED]");
    }
  }
  sanitized = sanitized.replace(/Bearer\s+[A-Za-z0-9._~+/=-]+/gi, "Bearer [REDACTED]");
  sanitized = sanitized.replace(/\b(gh[pousr]_[A-Za-z0-9_]{10,}|github_pat_[A-Za-z0-9_]{10,})\b/g, "[REDACTED]");
  return sanitized.slice(0, 400);
}

/**
 * Trigger a GitHub Actions workflow via the official REST workflow_dispatch API.
 * Expects HTTP 204 No Content on success.
 */
export async function dispatchGitHubWorkflow(
  params: GitHubDispatchParams
): Promise<GitHubDispatchResult> {
  const fetchFn = params.fetchImpl ?? fetch;
  const timeoutMs = params.timeoutMs ?? 15_000;

  const owner = encodeURIComponent(params.owner.trim());
  const repo = encodeURIComponent(params.repo.trim());
  const workflow = encodeURIComponent(params.workflowFile.trim());
  const url = `https://api.github.com/repos/${owner}/${repo}/actions/workflows/${workflow}/dispatches`;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetchFn(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${params.token}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ismanews-scheduler/1.0",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        ref: params.ref,
        inputs: {
          dry_run: params.dryRun ? "true" : "false",
          trigger_source: params.triggerSource,
        },
      }),
      signal: controller.signal,
    });

    if (response.status === 204) {
      return { ok: true, status: 204 };
    }

    const rawBody = await response.text().catch(() => "");
    return {
      ok: false,
      status: response.status,
      error: redactSecrets(
        `GitHub workflow_dispatch returned HTTP ${response.status}: ${rawBody}`,
        [params.token]
      ),
    };
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    return {
      ok: false,
      status: 0,
      error: redactSecrets(`GitHub workflow_dispatch request failed: ${msg}`, [
        params.token,
      ]),
    };
  } finally {
    clearTimeout(timer);
  }
}
