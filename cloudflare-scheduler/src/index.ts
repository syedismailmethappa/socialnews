import { SchedulerLock } from "./lock.ts";
import { getSchedulerMode, isPlaceholderValue, isTrue, runScheduledTick } from "./scheduler.ts";
import type { Env } from "./types.ts";

export { SchedulerLock };

const handler: ExportedHandler<Env> = {
  async scheduled(controller: ScheduledController, env: Env, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(
      runScheduledTick(
        {
          cron: controller.cron,
          scheduledTime: controller.scheduledTime,
        },
        env
      )
    );
  },

  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") {
      return new Response(
        JSON.stringify({
          service: "ismanews-scheduler",
          status: "ok",
          mode: getSchedulerMode(env),
          dispatchInTestMode: isTrue(env.DISPATCH_IN_TEST_MODE),
          allowLivePublishing: isTrue(env.ALLOW_LIVE_PUBLISHING),
          enableScheduledLivePublishing: isTrue(env.ENABLE_SCHEDULED_LIVE_PUBLISHING),
          configured: {
            backendUrl: !isPlaceholderValue(env.BACKEND_API_URL),
            githubRepo:
              !isPlaceholderValue(env.GITHUB_REPO_OWNER) &&
              !isPlaceholderValue(env.GITHUB_REPO_NAME),
            hasWorkerServiceToken: Boolean(String(env.WORKER_SERVICE_TOKEN ?? "").trim()),
            hasGitHubActionsToken: Boolean(String(env.GITHUB_ACTIONS_TOKEN ?? "").trim()),
          },
          crons: ["*/5 * * * *", "*/15 * * * *", "30 0,12 * * *"],
        }),
        {
          status: 200,
          headers: { "content-type": "application/json; charset=utf-8" },
        }
      );
    }

    // No unauthenticated HTTP trigger endpoints are exposed.
    return new Response(JSON.stringify({ error: "Not found" }), {
      status: 404,
      headers: { "content-type": "application/json; charset=utf-8" },
    });
  },
};

export default handler;
