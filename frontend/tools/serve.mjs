/**
 * Runs the production build the way the Docker image does: the standalone
 * server with the static files next to it. `next start` does not support that
 * output. Run `npm run build` first. Settings come from the environment: see
 * .env.example.
 */
import { cpSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const server = `${root}.next/standalone`;
if (!existsSync(`${server}/server.js`)) throw new Error("There is no build. Run: npm run build");
cpSync(`${root}.next/static`, `${server}/.next/static`, { recursive: true });
cpSync(`${root}public`, `${server}/public`, { recursive: true });
await import(`${server}/server.js`);
