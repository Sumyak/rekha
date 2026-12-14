// What the UI rules read from the frontend's code, run by tools/checks/uilib.py with Node. It reads on stdin
//   {"frontend": "<the frontend folder>", "files": ["src/a.tsx"]}
// and prints a JSON object, file -> facts (or {"error"} for a file that can't be parsed):
//   imports  [{source, names, line}]         every import, export-from, import() and require() of a text path;
//            names: [{imported, local}]
//   strings  [{value, line}]                 every string and template text in the code (not comments)
//   jsx      [{name, line, attrs, spread, named, classes, depth}]  every JSX element:
//            attrs   {name: {kind: "str"|"lit"|"expr"|"flag", value}}
//            spread  true when `{...props}` may add attributes
//            named   how a person finds out what it is: "text" | "label" | "none"
//            classes the class names written in its className, however built
//            text    the text written inside it (its own and its children's), spaces folded
//   calls    [{name, object, line, arg0}]    every call by name (`a.b(x)` -> name b, object a); arg0 if text
//   members  {name: first line}             names read as `.name` or taken out by destructuring (`.isError`, `{ error }`)
//   props    [{key, value, line}]           every object property whose value is plain text (`label: "Orders"`)
// It uses the frontend's own TypeScript parser, so what the checks see is what the build compiles.
// Rekha writes it; nothing here judges anything: the rules are in the Python checks.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const request = JSON.parse(readFileSync(0, "utf8"));
const require = createRequire(join(request.frontend, "package.json"));
const loaded = await import(pathToFileURL(require.resolve("typescript-eslint")).href);
const { parser } = loaded.default ?? loaded;

const SKIP = new Set(["parent", "loc", "range", "tokens", "comments", "tsType"]);
const children = (node) =>
  Object.entries(node)
    .filter(([key]) => !SKIP.has(key))
    .flatMap(([, value]) => (Array.isArray(value) ? value : [value]))
    .filter((value) => value && typeof value === "object" && typeof value.type === "string");

function jsxName(name) {
  if (name.type === "JSXIdentifier") return name.name;
  if (name.type === "JSXMemberExpression") return `${jsxName(name.object)}.${name.property.name}`;
  return `${name.namespace.name}:${name.name.name}`;
}

/** The text of a plain string or a template without parts; null for anything computed. */
function plain(node) {
  if (!node) return null;
  if (node.type === "Literal" && typeof node.value === "string") return node.value;
  if (node.type === "TemplateLiteral" && node.expressions.length === 0) return node.quasis[0].value.cooked ?? "";
  return null;
}

/** Every string written inside an expression: `cn("a", on && "b", { c: ok })` gives a, b (and c). */
function stringsIn(node, out = []) {
  if (!node || typeof node !== "object") return out;
  if (node.type === "Literal" && typeof node.value === "string") out.push(node.value);
  else if (node.type === "TemplateElement") out.push(node.value.cooked ?? "");
  else for (const child of children(node)) stringsIn(child, out);
  return out;
}

function attrFact(attr) {
  const value = attr.value;
  if (value === null) return { kind: "flag", value: "true" };
  if (value.type === "Literal") return { kind: "str", value: String(value.value) };
  if (value.type === "JSXExpressionContainer") {
    const text = plain(value.expression);
    if (text !== null) return { kind: "str", value: text };
    if (value.expression.type === "Literal") return { kind: "lit", value: String(value.expression.value) };
  }
  return { kind: "expr", value: "" };
}

const hidden = (attrs) => attrs["aria-hidden"] && ["true", ""].includes(attrs["aria-hidden"].value);
const labelled = (attrs) =>
  ["aria-label", "aria-labelledby", "title", "alt"].some((n) => attrs[n] && !(attrs[n].kind === "str" && !attrs[n].value.trim())) ||
  attrs.children !== undefined ||
  attrs.dangerouslySetInnerHTML !== undefined;

function attrsOf(opening) {
  const attrs = {};
  let spread = false;
  for (const attr of opening.attributes) {
    if (attr.type === "JSXSpreadAttribute") spread = true;
    else attrs[attr.name.type === "JSXNamespacedName" ? `${attr.name.namespace.name}:${attr.name.name.name}` : attr.name.name] = attrFact(attr);
  }
  return { attrs, spread };
}

/** "text" when the element's children say what it is, "label" when an attribute does, else "none". */
function namedBy(element) {
  const { attrs, spread } = attrsOf(element.openingElement);
  if (labelled(attrs) || spread) return "label";
  return childName(element.children);
}

function childName(list) {
  let found = "none";
  for (const child of list) {
    if (child.type === "JSXText") {
      if (child.value.trim()) return "text";
    } else if (child.type === "JSXExpressionContainer") {
      if (child.expression.type !== "JSXEmptyExpression") return "text";
    } else if (child.type === "JSXFragment") {
      const inner = childName(child.children);
      if (inner !== "none") return inner;
    } else if (child.type === "JSXElement") {
      const { attrs, spread } = attrsOf(child.openingElement);
      if (hidden(attrs)) continue;
      if (labelled(attrs) || spread) found = "label";
      else {
        const inner = childName(child.children);
        if (inner !== "none") return inner;
      }
    }
  }
  return found;
}

/** The text written inside a JSX element: its text, and plain strings in braces, with nested elements'. */
function writtenText(list, out = []) {
  for (const child of list) {
    if (child.type === "JSXText") out.push(child.value);
    else if (child.type === "JSXExpressionContainer") {
      const text = plain(child.expression);
      if (text !== null) out.push(text);
    } else if (child.type === "JSXElement" || child.type === "JSXFragment") writtenText(child.children, out);
  }
  return out;
}

function facts(text, file) {
  const ast = parser.parseForESLint(text, {
    sourceType: "module",
    ecmaVersion: "latest",
    ecmaFeatures: { jsx: !file.endsWith(".ts") && !file.endsWith(".mts") && !file.endsWith(".cts") },
    range: true,
    loc: true,
  }).ast;
  const out = { imports: [], strings: [], jsx: [], calls: [], members: {}, props: [] };
  const members = Object.create(null);
  const seen = (name, line) => {
    if (!(name in members)) members[name] = line;
  };
  const walk = (node, depth) => {
    const line = node.loc.start.line;
    switch (node.type) {
      case "ImportDeclaration":
        out.imports.push({
          source: node.source.value,
          names: node.specifiers.map((s) => ({
            imported: s.type === "ImportSpecifier" ? (s.imported.name ?? s.imported.value) : "default",
            local: s.local.name,
          })),
          line,
        });
        break;
      case "ExportNamedDeclaration":
      case "ExportAllDeclaration":
        if (node.source) {
          out.imports.push({
            source: node.source.value,
            names: (node.specifiers ?? []).map((s) => ({
              imported: s.local.name ?? s.local.value,
              local: s.exported.name ?? s.exported.value,
            })),
            line,
          });
        }
        break;
      case "ImportExpression": {
        const source = plain(node.source);
        if (source !== null) out.imports.push({ source, names: [], line });
        break;
      }
      case "Literal":
        if (typeof node.value === "string") out.strings.push({ value: node.value, line });
        break;
      case "TemplateElement":
        out.strings.push({ value: node.value.cooked ?? "", line });
        break;
      case "MemberExpression":
        if (!node.computed && node.property.type === "Identifier") seen(node.property.name, line);
        else if (node.computed && plain(node.property) !== null) seen(plain(node.property), line);
        break;
      case "Property": {
        const key = node.computed ? null : node.key.type === "Identifier" ? node.key.name : plain(node.key);
        const value = plain(node.value);
        if (key !== null && value !== null) out.props.push({ key, value, line });
        break;
      }
      case "ObjectPattern":
        for (const property of node.properties) {
          if (property.type === "Property" && property.key.type === "Identifier") seen(property.key.name, line);
        }
        break;
      case "CallExpression": {
        const callee = node.callee;
        const call = { line, arg0: plain(node.arguments[0]) };
        if (callee.type === "Identifier") out.calls.push({ ...call, name: callee.name, object: null });
        else if (callee.type === "MemberExpression" && !callee.computed && callee.property.type === "Identifier") {
          out.calls.push({
            ...call,
            name: callee.property.name,
            object: callee.object.type === "Identifier" ? callee.object.name : null,
          });
        }
        if (callee.type === "Identifier" && callee.name === "require" && call.arg0 !== null) {
          out.imports.push({ source: call.arg0, names: [], line });
        }
        break;
      }
      case "JSXElement": {
        const { attrs, spread } = attrsOf(node.openingElement);
        const classes = [];
        for (const attr of node.openingElement.attributes) {
          if (attr.type === "JSXAttribute" && attr.name.name === "className" && attr.value) stringsIn(attr.value, classes);
        }
        out.jsx.push({
          name: jsxName(node.openingElement.name),
          line,
          attrs,
          spread,
          named: namedBy(node),
          classes: classes.flatMap((c) => c.split(/\s+/)).filter(Boolean),
          text: writtenText(node.children).join(" ").replace(/\s+/g, " ").trim(),
          depth,
        });
        break;
      }
      default:
    }
    for (const child of children(node)) walk(child, node.type === "JSXElement" ? depth + 1 : depth);
  };
  walk(ast, 0);
  out.members = members;
  return out;
}

const result = {};
for (const file of request.files) {
  try {
    result[file] = facts(readFileSync(join(request.frontend, file), "utf8"), file);
  } catch (error) {
    result[file] = { error: String(error.message ?? error) };
  }
}
process.stdout.write(JSON.stringify(result));
