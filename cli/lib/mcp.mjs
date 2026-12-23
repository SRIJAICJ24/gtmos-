/**
 * `npx gopilot mcp` -- connect GoPilot to an AI assistant.
 *
 * One command with two readers. An assistant launches it with pipes attached
 * and gets the MCP server. A person runs it in a terminal, where the server
 * would only sit there waiting for JSON, so they get the config to paste.
 */

import { spawn } from "node:child_process";
import { delimiter, join } from "node:path";
import process from "node:process";

import { PYTHON_MIN, findPython } from "./prereqs.mjs";

/**
 * Points at this checkout by absolute path rather than through `npx gopilot`.
 * Assistants launch servers from their own directory, where npx would look the
 * name up on the public registry instead of finding this project. The full path
 * to node is used because desktop apps often do not inherit a shell's PATH.
 */
export function clientConfig(root, node = process.execPath) {
  return {
    mcpServers: {
      gopilot: { command: node, args: [join(root, "cli", "gopilot.mjs"), "mcp"] },
    },
  };
}

/** The server needs only the standard library and one package in this repo. */
export function serverEnv(root, env = process.env) {
  const paths = [root, join(root, "packages", "entity-safety"), env.PYTHONPATH];
  return { ...env, PYTHONPATH: paths.filter(Boolean).join(delimiter) };
}

function printInstructions(root) {
  console.log(`
  Connect GoPilot to your AI assistant

  1. Keep GoPilot running in another terminal:   npx gopilot
  2. Paste this into your assistant's MCP settings:

${JSON.stringify(clientConfig(root), null, 2)}

  3. Restart the assistant and ask it:
     "Which of my companies should I contact this week, and why?"

  It can add, research, rank and flag companies. It cannot approve or send
  anything. To make it read-only, add "env": { "GOPILOT_MCP_READ_ONLY": "1" }.
`);
}

export function runMcp(root) {
  if (process.stdin.isTTY) {
    printInstructions(root);
    return;
  }
  // stdout belongs to the protocol from here on; anything said goes to stderr.
  const python = findPython();
  if (!python.ok) {
    console.error(`GoPilot needs Python ${PYTHON_MIN} or newer on PATH.`);
    process.exit(1);
  }
  const child = spawn(
    python.command,
    [...python.prefix, "-m", "services.mcp_server.main"],
    { cwd: root, env: serverEnv(root), stdio: "inherit", windowsHide: true },
  );
  for (const signal of ["SIGINT", "SIGTERM"]) {
    process.on(signal, () => child.kill(signal));
  }
  child.on("error", (error) => {
    console.error(`Could not start the MCP server: ${error.message}`);
    process.exit(1);
  });
  child.on("exit", (code) => process.exit(code ?? 0));
}
