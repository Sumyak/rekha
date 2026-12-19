// The frontend half of tools/checks/banned_api.py, run by it with Node. It reads on stdin
//   {"frontend": "<the frontend folder>", "checks": [{"id": 0, "kind": "name", "pattern": "Date.now", "files": ["src/a.ts"]}]}
// and prints a JSON list: {"id", "file", "line"} for each use found, {"file", "error"} for a file
// that can't be read, {"id", "error"} for a check that can't run. A check of the kind "owner" (an owner's never)
// carries a `reading`: what its pattern can be, and the regular expressions never_patterns.py made of it. It uses the frontend's own ESLint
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

const UNKNOWN = "\0"; // a part of a string that is known only at run time (as never_patterns.py)

/** The names a file sets once, to the text each holds: `const BASE = "https://…"`. */
function keptNames(ast, visitorKeys) {
  const kept = new Map();
  const walk = (node) => {
    if (node.type === "VariableDeclarator" && node.id.type === "Identifier" && node.init) {
      kept.set(node.id.name, kept.has(node.id.name) ? null : spelled(node.init, kept));
    }
    for (const key of visitorKeys[node.type] ?? []) {
      for (const child of [node[key]].flat()) if (child) walk(child);
    }
  };
  walk(ast);
  return kept;
}

/** What an expression spells, joined as far as the file tells, or null for one that isn't a string. */
function spelled(node, kept) {
  const part = (piece) => spelled(piece, kept) ?? UNKNOWN;
  switch (node.type) {
    case "Literal":
      return typeof node.value === "string" ? node.value : null;
    case "Identifier":
      return kept.get(node.name) ?? null;
    case "TSAsExpression":
    case "TSSatisfiesExpression":
    case "TSNonNullExpression":
      return spelled(node.expression, kept);
    case "TemplateLiteral":
      return node.quasis
        .map((quasi, n) => (quasi.value.cooked ?? "") + (n < node.expressions.length ? part(node.expressions[n]) : ""))
        .join("");
    case "BinaryExpression":
      if (node.operator !== "+") return null;
      if (spelled(node.left, kept) === null && spelled(node.right, kept) === null) return null;
      return part(node.left) + part(node.right);
    case "CallExpression": {
      const { callee } = node;
      if (callee.type !== "MemberExpression" || callee.property.name !== "join") return null;
      if (callee.object.type !== "ArrayExpression" || node.arguments[0]?.type !== "Literal") return null;
      return callee.object.elements.map((piece) => (piece ? part(piece) : "")).join(String(node.arguments[0].value));
    }
    default:
      return null;
  }
}

/** Whether `node` is a piece of a string that is read whole where it ends. */
function isPiece(node) {
  const up = node.parent;
  return (up?.type === "BinaryExpression" && up.operator === "+") || up?.type === "TemplateLiteral";
}

/** The visitor for an owner's never: each thing its pattern can mean, looked for in each way code writes it. */
function ownerVisitor({ names, modules, setting, address, words, text, homes }, context, report, reportAt) {
  const { sourceCode } = context;
  const listeners = {};
  const on = (type, listener) => (listeners[type] ??= []).push(listener);
  const strings = [address, words].filter(Boolean).map((source) => new RegExp(source, "i"));
  if (strings.length > 0) {
    const kept = keptNames(sourceCode.ast, sourceCode.visitorKeys);
    const look = (node) => {
      if (isPiece(node)) return;
      const whole = spelled(node, kept);
      if (whole !== null && strings.some((regex) => regex.test(whole))) report(node);
    };
    for (const type of ["Literal", "TemplateLiteral", "BinaryExpression", "CallExpression"]) on(type, look);
    // The page's text can break a rule about words; an address in it calls nothing.
    const said = words ? new RegExp(words, "i") : null;
    on("JSXText", (node) => said?.test(node.value) && report(node));
  }
  const sources = [...names, ...modules].map((name) => name.toLowerCase());
  const from = (source) => {
    if (source?.type !== "Literal" || typeof source.value !== "string") return;
    const given = source.value.toLowerCase();
    if (sources.some((name) => given === name || given.startsWith(`${name}/`))) report(source);
  };
  if (sources.length > 0) {
    for (const type of ["ImportDeclaration", "ExportNamedDeclaration", "ExportAllDeclaration", "ImportExpression"]) {
      on(type, (node) => from(node.source));
    }
    on("TSExternalModuleReference", (node) => from(node.expression));
    on("CallExpression", (node) => node.callee.name === "require" && from(node.arguments[0]));
  }
  for (const name of names) {
    if (name.includes(".")) {
      on("MemberExpression", (node) => {
        const whole = dotted(node) ?? tail(node);
        if (whole === name || whole.endsWith(`.${name}`)) report(node);
      });
      continue;
    }
    const isClass = /^_*[A-Z]/.test(name);
    const called = (node) => node.parent.type === "CallExpression" && node.parent.callee === node;
    on("ImportSpecifier", (node) => (node.imported.name ?? node.imported.value) === name && report(node));
    on("MemberExpression", (node) => {
      if (!node.computed && node.property.name === name && (isClass || called(node))) report(node);
    });
    on("NewExpression", (node) => node.callee.name === name && report(node));
    on("CallExpression", (node) => node.callee.name === name && report(node));
    on("Program:exit", () => {
      for (const { identifier, isValueReference } of sourceCode.scopeManager.globalScope.through) {
        if (identifier.name === name && isValueReference !== false) report(identifier);
      }
    });
  }
  if (setting && !homes.includes(context.filename.split(/[\\/]frontend[\\/]/).at(-1).replaceAll("\\", "/"))) {
    on("Identifier", (node) => node.name === setting && report(node));
    on("Literal", (node) => node.value === setting && report(node));
  }
  if (text !== null) {
    on("Program:exit", () => {
      for (const match of withoutComments(sourceCode).matchAll(new RegExp(escape(text), "g"))) reportAt(match.index);
    });
  }
  return Object.fromEntries(
    Object.entries(listeners).map(([type, all]) => [type, (node) => all.forEach((listener) => listener(node))]),
  );
}

/** The end of a member chain whose start isn't a plain name: `.charges.create` of `client().charges.create`. */
function tail(node) {
  const { object, property, computed } = node;
  const start = object.type === "MemberExpression" ? tail(object) : object.type === "Identifier" ? object.name : "";
  return `${start}.${computed ? "" : property.name}`;
}

/** The code with its comments blanked out, so a mention in a comment isn't a use. */
function withoutComments(sourceCode) {
  let code = sourceCode.text;
  for (const comment of [...sourceCode.getAllComments()].reverse()) {
    const [start, end] = comment.range; // UTF-16 offsets, as slice counts them
    code = code.slice(0, start) + code.slice(start, end).replace(/[^\r\n]/g, " ") + code.slice(end);
  }
  return code;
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
  if (kind === "owner") return ownerVisitor(check.reading, context, report, reportAt);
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
      const code = withoutComments(context.sourceCode);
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
