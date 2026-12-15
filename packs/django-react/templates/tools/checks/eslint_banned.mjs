// The frontend half of tools/checks/banned_api.py, run by it with Node. It reads on stdin
//   {"frontend": "<the frontend folder>", "checks": [{"id": 0, "kind": "name", "pattern": "Date.now", "files": ["src/a.ts"]}]}
// and prints a JSON list: {"id", "file", "line"} for each use found, {"file", "error"} for a file
// that can't be read, {"id", "error"} for a check that can't run. It uses the frontend's own ESLint
// and TypeScript parser, without the repo's ESLint config, and `eslint-disable` comments don't
// count. Written by Rekha.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const request = JSON.parse(readFileSync(0, "utf8"));
const require = createRequire(join(request.frontend, "package.json"));
const load = async (name) => {
  const module = await import(pathToFileURL(require.resolve(name)).href);
  return module.default ?? module;
};
const { Linter } = await load("eslint");
const { parser } = await load("typescript-eslint");

const escape = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
// What makes a TODO tracked: `TODO(ABC-12)`, `TODO(#12)` or `TODO(2027-01-31)` (as banned_api.py).
const TRACKED = /\(([^()]*?(#\d+|\b[A-Z][A-Z0-9]*-\d+\b|\b\d{4}-\d{2}-\d{2}\b)[^()]*)\)/y;

/** `a.b.c` for a member chain of plain names (`import.meta.env`, `process["env"]`), else null. */
function dotted(node) {
  switch (node.type) {
    case "Identifier":
      return node.name;
    case "MetaProperty":
      return `${node.meta.name}.${node.property.name}`;
    case "ChainExpression":
    case "TSNonNullExpression":
    case "TSAsExpression":
    case "TSSatisfiesExpression":
      return dotted(node.expression);
    case "MemberExpression": {
      const object = dotted(node.object);
      const { property } = node;
      let name = null;
      if (!node.computed && property.type === "Identifier") name = property.name;
      else if (node.computed && property.type === "Literal" && typeof property.value === "string") name = property.value;
      return object === null || name === null ? null : `${object}.${name}`;
    }
    default:
      return null;
  }
}

/** The visitor for one check: each node it reports is one use of what the check bans. */
function visitor(check, context) {
  const { kind, pattern } = check;
  const report = (node) => context.report({ node, messageId: "banned" });
  const reportAt = (index) => context.report({ loc: context.sourceCode.getLocFromIndex(index), messageId: "banned" });
  const fromModule = (source) =>
    source?.type === "Literal" &&
    typeof source.value === "string" &&
    (source.value === pattern || source.value.startsWith(`${pattern}/`));
  const imports = {
    ImportDeclaration: (node) => fromModule(node.source) && report(node),
    ExportNamedDeclaration: (node) => fromModule(node.source) && report(node),
    ExportAllDeclaration: (node) => fromModule(node.source) && report(node),
    ImportExpression: (node) => fromModule(node.source) && report(node),
    TSExternalModuleReference: (node) => fromModule(node.expression) && report(node),
    CallExpression: (node) =>
      node.callee.type === "Identifier" && node.callee.name === "require" && fromModule(node.arguments[0]) && report(node),
  };
  if (kind === "module") return imports;
  if (kind === "name" && pattern.includes(".")) {
    return { MemberExpression: (node) => dotted(node) === pattern && report(node) };
  }
  if (kind === "name") {
    // A module of that name, or a global of that name (a reference no declaration in the file explains).
    return {
      ...imports,
      "Program:exit": () => {
        for (const reference of context.sourceCode.scopeManager.globalScope.through) {
          if (reference.identifier.name === pattern && reference.isValueReference !== false) {
            report(reference.identifier);
          }
        }
      },
    };
  }
  if (kind === "selector") return { [pattern]: report };
  if (kind === "todo") {
    const tags = new RegExp(`\\b(?:${pattern.split("|").map(escape).join("|")})\\b`, "g");
    return {
      Program: () => {
        for (const comment of context.sourceCode.getAllComments()) {
          for (const match of comment.value.matchAll(tags)) {
            TRACKED.lastIndex = match.index + match[0].length;
            if (!TRACKED.test(comment.value)) reportAt(comment.range[0] + 2 + match.index);
          }
        }
      },
    };
  }
  // text or regex: the code with its comments blanked out, so a mention in a comment isn't a use.
  const search = kind === "text" ? new RegExp(escape(pattern), "g") : new RegExp(pattern, "gm");
  return {
    "Program:exit": () => {
      let code = context.sourceCode.text;
      for (const comment of [...context.sourceCode.getAllComments()].reverse()) {
        const [start, end] = comment.range; // UTF-16 offsets, as slice counts them
        code = code.slice(0, start) + code.slice(start, end).replace(/[^\r\n]/g, " ") + code.slice(end);
      }
      for (const match of code.matchAll(search)) reportAt(match.index);
    },
  };
}

const out = [];
const rules = {};
for (const check of request.checks) {
  try {
    if (check.kind === "regex") new RegExp(check.pattern);
    rules[`c${check.id}`] = {
      meta: { type: "problem", schema: [], messages: { banned: "banned" } },
      create: (context) => visitor(check, context),
    };
  } catch (error) {
    out.push({ id: check.id, error: String(error.message ?? error) });
  }
}

const byFile = new Map();
for (const check of request.checks) {
  if (!rules[`c${check.id}`]) continue;
  for (const file of check.files) {
    if (!byFile.has(file)) byFile.set(file, []);
    byFile.get(file).push(check.id);
  }
}

const linter = new Linter({ configType: "flat", cwd: request.frontend });
for (const [file, ids] of byFile) {
  let text;
  try {
    text = readFileSync(join(request.frontend, file), "utf8");
  } catch (error) {
    out.push({ file, error: String(error.message ?? error) });
    continue;
  }
  const config = [
    {
      files: ["**/*.{ts,tsx,mts,cts,js,jsx,mjs,cjs}"], // `**/*` alone matches no file in ESLint's flat config
      languageOptions: {
        parser,
        sourceType: "module",
        ecmaVersion: "latest",
        parserOptions: { ecmaFeatures: { jsx: true } },
      },
      linterOptions: { noInlineConfig: true, reportUnusedDisableDirectives: "off" },
      plugins: { banned: { rules } },
      rules: Object.fromEntries(ids.map((id) => [`banned/c${id}`, "error"])),
    },
  ];
  let messages;
  try {
    messages = linter.verify(text, config, { filename: join(request.frontend, file) });
  } catch (error) {
    out.push({ file, error: String(error.message ?? error) });
    continue;
  }
  for (const message of messages) {
    if (message.ruleId === null && !message.fatal && message.message.includes("noInlineConfig")) {
      continue; // an `eslint-disable` comment, which (as meant) changes nothing here
    }
    if (message.ruleId?.startsWith("banned/c") && !message.fatal) {
      out.push({ id: Number(message.ruleId.slice("banned/c".length)), file, line: message.line });
    } else {
      // A parse error, or anything else ESLint says: never let it pass as "nothing found".
      out.push({ file, error: `line ${message.line}: ${message.message}` });
    }
  }
}
process.stdout.write(JSON.stringify(out));
