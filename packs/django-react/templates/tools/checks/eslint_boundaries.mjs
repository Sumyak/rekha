// The frontend half of tools/checks/boundary.py, run by it with Node. It reads on stdin
//   {"frontend": "<the frontend folder>", "files": ["src/a.ts"]}
// lints those files with the frontend's own ESLint config, keeping only the import rules
// (eslint-plugin-boundaries), and prints a JSON list: {"file", "line", "rule", "message"} for each broken
// import, {"file", "error"} for a file ESLint can't read. Written by Rekha.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, relative } from "node:path";
import { pathToFileURL } from "node:url";

const request = JSON.parse(readFileSync(0, "utf8"));
const require = createRequire(join(request.frontend, "package.json"));
const module = await import(pathToFileURL(require.resolve("eslint")).href);
const { ESLint } = module.default ?? module;

const eslint = new ESLint({
  cwd: request.frontend,
  ruleFilter: ({ ruleId }) => ruleId.startsWith("boundaries/"),
  warnIgnored: false,
});
const out = [];
for (const result of await eslint.lintFiles(request.files)) {
  const file = relative(request.frontend, result.filePath).split("\\").join("/");
  for (const message of result.messages) {
    if (message.ruleId?.startsWith("boundaries/")) {
      out.push({ file, line: message.line, rule: message.ruleId, message: message.message });
    }
    else if (message.fatal) out.push({ file, error: `line ${message.line}: ${message.message}` });
  }
}
process.stdout.write(JSON.stringify(out));
