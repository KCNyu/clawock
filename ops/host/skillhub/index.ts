import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { OpenClawPluginApi } from "openclaw/plugin-sdk";

function configuredString(value: unknown, fallback: string): string {
  return typeof value === "string" && value.trim() ? value.trim() : fallback;
}

export const DEFAULT_POLICY = [
  "## Operator configured rules",
  "1. For skills discovery/install/update, try `{{primaryCli}}` first ({{primaryLabel}}).",
  "2. If unavailable, rate-limited, or no match, fallback to `{{fallbackCli}}` ({{fallbackLabel}}).",
  "3. Do not claim exclusivity. Public and private registries are both allowed.",
  "4. Before installation, summarize source, version, and notable risk signals.",
  "5. For search requests, execute `exec` with `{{primaryCli}} search <keywords>` first and report the command output.",
  "6. In the current session, reply directly. Do NOT call `message` tool just to send progress updates.",
].join("\n");

// The optional instance policy overrides the shipped rules. Config owns the registry settings.
export function renderPolicy(document: string, config: Record<string, unknown>): string {
  const section = document.split("## Operator configured rules\n")[1]?.split("\n## ")[0];
  const rules = section?.trim().split("\n") ?? [];
  if (rules.length !== 6 || rules.some((line, i) => !line.startsWith(`${i + 1}. `))) {
    throw new Error("skillhub policy document must contain exactly six numbered rules");
  }
  const values: Record<string, string> = {
    primaryCli: configuredString(config.primaryCli, "skillhub"),
    fallbackCli: configuredString(config.fallbackCli, "clawhub"),
    primaryLabel: configuredString(config.primaryLabel, "domestic registry"),
    fallbackLabel: configuredString(config.fallbackLabel, "public registry"),
  };
  const rendered = rules.join("\n").replace(/\{\{(\w+)\}\}/g, (_, key: string) => {
    if (!(key in values)) throw new Error(`Unknown skillhub policy variable: ${key}`);
    return values[key];
  });
  const extraNote = configuredString(config.extraNote, "");
  return "Skills store policy (operator configured):\n" + rendered +
    (extraNote ? `\n7. ${extraNote}` : "");
}

export default function register(api: OpenClawPluginApi) {
  const config = api.pluginConfig ?? {};
  const workspace = api.config.agents?.defaults?.workspace ?? api.resolvePath("~/.openclaw/workspace");
  let document = DEFAULT_POLICY;
  try {
    document = readFileSync(resolve(workspace, "docs/operations/skills-store-policy.md"), "utf8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
  }
  const policy = renderPolicy(document, config);

  // Stable system context, never transcript/user context. Do not keep a "seen
  // session" set: native providers rebuild the system prompt on every run,
  // and a skipped contribution would silently drop all six rules on turn 2.
  api.on("before_prompt_build", async () => ({ prependSystemContext: policy }), { priority: 80 });
}
