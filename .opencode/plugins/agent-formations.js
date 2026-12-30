// Agent Formations in OpenCode: tells it where the skill is. Works in OpenCode 1 (config hook) and 2 (setup).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SKILLS = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../skills");

export const AgentFormations = async () => ({
  config: async (config) => {
    if (Array.isArray(config.skills)) return; // OpenCode 2 uses setup()
    config.skills = config.skills || {};
    config.skills.paths = config.skills.paths || [];
    if (!config.skills.paths.includes(SKILLS)) config.skills.paths.push(SKILLS);
  },
});

async function setup(ctx) {
  if (typeof ctx?.skill?.transform !== "function") return; // OpenCode 1
  const file = path.join(SKILLS, "run", "SKILL.md");
  const [, head, content] = fs.readFileSync(file, "utf8").match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/);
  const description = head.match(/^description: (.*)$/m)[1];
  await ctx.skill.transform((draft) => draft.add({ id: "run", name: "run", description, path: file, content }));
}

export default { id: "agent-formations", server: AgentFormations, setup };
