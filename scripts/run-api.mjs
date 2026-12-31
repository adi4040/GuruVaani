import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
const apiDir = path.join(rootDir, "apps", "api");

function findPython() {
  const candidates = [
    path.join(apiDir, ".venv", "Scripts", "python.exe"),
    path.join(apiDir, ".venv", "bin", "python"),
    path.join(rootDir, "venv", "Scripts", "python.exe"),
    path.join(rootDir, "venv", "bin", "python"),
    path.join(rootDir, ".venv", "Scripts", "python.exe"),
    path.join(rootDir, ".venv", "bin", "python"),
  ];

  for (const candidate of candidates) {
    if (existsSync(candidate)) {
      return candidate;
    }
  }

  return process.platform === "win32" ? "python" : "python3";
}

const mode = process.argv[2] ?? "dev";
const python = findPython();

const commandMap = {
  dev: ["-m", "uvicorn", "app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000"],
  test: ["-m", "unittest", "discover", "-s", "tests", "-v"],
};

const args = commandMap[mode];
if (!args) {
  console.error(`Unknown mode "${mode}". Expected "dev" or "test".`);
  process.exit(1);
}

const child = spawn(python, args, {
  cwd: apiDir,
  stdio: "inherit",
  env: process.env,
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    if (!child.killed) {
      child.kill(signal);
    }
  });
}

child.on("error", (err) => {
  console.error(`Failed to start Python (${python}): ${err.message}`);
  process.exit(1);
});

child.on("exit", (code) => {
  process.exit(code ?? 0);
});
