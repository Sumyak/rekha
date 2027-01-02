// What TypeScript files say, as JSON: their imports, what they define and export, and every call with its arguments.
// tools/checks/tsfacts.py runs it and says what each part means. Written by Rekha.
//
//     node tsfacts.mjs <repo root> < {"files": ["backend/...", ...], "texts": {"a name": "source"}}
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const root = process.argv[2];
const ts = createRequire(join(root, "package.json"))("typescript");
const given = JSON.parse(readFileSync(0, "utf8"));
const K = ts.SyntaxKind;

const unwrap = (node) => {
  while (node && (ts.isAsExpression(node) || ts.isSatisfiesExpression(node) || ts.isParenthesizedExpression(node) || ts.isNonNullExpression(node) || ts.isAwaitExpression(node))) node = node.expression;
  return node;
};

function facts(text) {
  const file = ts.createSourceFile("f.ts", text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
  const line = (node) => file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1;
  const source = (node) => node.getText(file);
  const out = { imports: [], exports: {}, defines: {}, calls: [], templates: [], binds: [] };

  const keyOf = (name) => (ts.isIdentifier(name) || ts.isStringLiteralLike(name) || ts.isNumericLiteral(name) ? name.text : source(name));
  // Whether a function's own body has a bare `return`, so what follows may never run.
  const stops = (node) => {
    if (ts.isReturnStatement(node)) return !node.expression;
    return !ts.isFunctionLike(node) && Boolean(ts.forEachChild(node, (each) => stops(each) || undefined));
  };
  // A value as data, as far as it is written out: text, a number, a list, an object, a name, or its source.
  function value(node, depth = 0) {
    node = unwrap(node);
    if (ts.isStringLiteralLike(node)) return { text: node.text };
    if (ts.isNumericLiteral(node)) return { number: Number(node.text) };
    if (node.kind === K.TrueKeyword || node.kind === K.FalseKeyword) return { bool: node.kind === K.TrueKeyword };
    if (ts.isIdentifier(node)) return { name: node.text };
    if (ts.isTemplateExpression(node)) return { template: [node.head.text, ...node.templateSpans.map((span) => span.literal.text)], holes: depth < 6 ? node.templateSpans.map((span) => value(span.expression, depth + 1)) : [], line: line(node) };
    if (ts.isArrayLiteralExpression(node) && depth < 6) return { list: node.elements.map((each) => value(each, depth + 1)), line: line(node) };
    if (ts.isSpreadElement(node)) return { spread: value(node.expression, depth + 1) };
    if (ts.isObjectLiteralExpression(node) && depth < 6) {
      const object = {};
      const spreads = [];
      for (const each of node.properties) {
        if (ts.isPropertyAssignment(each)) object[keyOf(each.name)] = value(each.initializer, depth + 1);
        else if (ts.isShorthandPropertyAssignment(each)) object[each.name.text] = { name: each.name.text };
        else if (ts.isMethodDeclaration(each)) object[keyOf(each.name)] = { function: true, line: line(each) };
        else if (ts.isSpreadAssignment(each)) spreads.push(value(each.expression, depth + 1));
      }
      return { object, spreads, line: line(node) };
    }
    if (ts.isArrowFunction(node) || ts.isFunctionExpression(node)) {
      const body = unwrap(node.body);
      const gives = depth < 6 && body && !ts.isBlock(body) ? value(body, depth + 1) : undefined;
      return { function: true, start: line(node), end: file.getLineAndCharacterOfPosition(node.end).line + 1, params: node.parameters.map((each) => source(each.name)), gives, stops: stops(node.body) };
    }
    if (ts.isCallExpression(node)) {
      const callee = unwrap(node.expression);
      const on = ts.isPropertyAccessExpression(callee) && depth < 6 ? value(callee.expression, depth + 1) : undefined;
      return { call: source(node.expression), on, args: depth < 6 ? node.arguments.map((each) => value(each, depth + 1)) : [], line: line(node) };
    }
    if (ts.isPropertyAccessExpression(node)) {
      const on = value(node.expression, depth);
      const path = on.name ?? on.path ?? (node.expression.kind === K.ThisKeyword ? "this" : undefined);
      if (path) return { path: `${path}.${node.name.text}` };
    }
    if (ts.isElementAccessExpression(node) && (ts.isStringLiteralLike(node.argumentExpression) || ts.isNumericLiteral(node.argumentExpression))) {
      const on = value(node.expression, depth);
      if (on.name ?? on.path) return { path: `${on.name ?? on.path}.${node.argumentExpression.text}` };
    }
    if (ts.isConditionalExpression(node) && depth < 6) return { parts: [value(node.whenTrue, depth + 1), value(node.whenFalse, depth + 1)] };
    if (ts.isBinaryExpression(node) && depth < 6) {
      const joins = [K.PlusToken, K.QuestionQuestionToken, K.BarBarToken, K.AmpersandAmpersandToken].includes(node.operatorToken.kind);
      return joins ? { parts: [value(node.left, depth + 1), value(node.right, depth + 1)] } : { test: true };
    }
    if (ts.isPrefixUnaryExpression(node) || ts.isTypeOfExpression(node)) return { test: true };
    return { source: source(node).slice(0, 300) };
  }
  const signature = (name, node) => {
    const args = node.parameters.map((each) => source(each).replace(/\s+/g, " ").replace(/ = .*$/, "?")).join(", ");
    return `${name}(${args})${node.type ? `: ${source(node.type).replace(/\s+/g, " ")}` : ""}`;
  };
  const parameters = (node) => node.parameters.map((each) => ({ name: source(each.name), type: each.type ? source(each.type) : "", optional: Boolean(each.questionToken ?? each.initializer) }));
  const define = (name, node, shown, text, made = node) => {
    out.defines[name] = { signature: shown.slice(0, 400), line: line(node), text: source(text ?? node) };
    if (ts.isFunctionLike(made)) out.defines[name].params = parameters(made);
  };
  const exported = (node) => (ts.canHaveModifiers(node) ? ts.getModifiers(node) ?? [] : []).some((each) => each.kind === K.ExportKeyword);

  for (const node of file.statements) {
    const names = [];
    if (ts.isImportDeclaration(node)) {
      const clause = node.importClause;
      const bound = [];
      if (clause?.name) bound.push(["default", clause.name.text]);
      const named = clause?.namedBindings;
      if (named && ts.isNamespaceImport(named)) bound.push(["*", named.name.text]);
      else if (named) for (const each of named.elements) bound.push([(each.propertyName ?? each.name).text, each.name.text]);
      out.imports.push({ from: node.moduleSpecifier.text, names: bound, line: line(node), type: clause?.phaseModifier === K.TypeKeyword || Boolean(clause?.isTypeOnly) });
    } else if (ts.isExportDeclaration(node)) {
      const listed = node.exportClause && ts.isNamedExports(node.exportClause) ? node.exportClause.elements.map((each) => [(each.propertyName ?? each.name).text, each.name.text]) : [];
      if (node.moduleSpecifier) {
        out.imports.push({ from: node.moduleSpecifier.text, names: node.exportClause ? listed.map(([real]) => [real, ""]) : [["*", ""]], line: line(node), type: node.isTypeOnly, again: true });
        for (const [real, name] of listed) out.exports[name] = { from: node.moduleSpecifier.text, real, line: line(node) };
        if (!node.exportClause) out.exports["*"] = { from: node.moduleSpecifier.text, real: "*", line: line(node) };
      } else for (const [real, name] of listed) out.exports[name] = { real, line: line(node) };
    } else if (ts.isFunctionDeclaration(node) && node.name) {
      if (node.body || !(node.name.text in out.defines)) define(node.name.text, node, signature(node.name.text, node));
      names.push(node.name.text);
    } else if ((ts.isClassDeclaration(node) || ts.isInterfaceDeclaration(node) || ts.isTypeAliasDeclaration(node)) && node.name) {
      define(node.name.text, node, `${node.name.text} (${ts.isClassDeclaration(node) ? "class" : "type"})`);
      names.push(node.name.text);
    } else if (ts.isVariableStatement(node)) {
      for (const each of node.declarationList.declarations) {
        if (!ts.isIdentifier(each.name)) continue;
        const made = each.initializer && unwrap(each.initializer);
        const shown = made && (ts.isArrowFunction(made) || ts.isFunctionExpression(made)) ? signature(each.name.text, made) : each.name.text;
        define(each.name.text, each, shown, node, made ?? each);
        if (each.initializer) out.defines[each.name.text].value = value(each.initializer);
        names.push(each.name.text);
      }
    }
    if (exported(node)) for (const name of names) out.exports[name] = { real: name, line: line(node) };
  }

  const bind = (name, given, node, place) => out.binds.push({ name, value: given, line: line(node), inside: place.inside?.at(-1) ?? 0 });
  let functions = 0;
  const visit = (node, place) => {
    if (ts.isCatchClause(node)) place = { ...place, caught: node.variableDeclaration ? source(node.variableDeclaration.name) : "" };
    if (ts.isFunctionLike(node)) {
      place = { ...place, inside: [...(place.inside ?? []), ++functions] };
      const up = node.parent;
      const handles = ts.isCallExpression(up) && ts.isPropertyAccessExpression(up.expression) && up.expression.name.text === "catch" && up.arguments[0] === node;
      if (handles) place = { ...place, caught: node.parameters[0] ? source(node.parameters[0].name) : "" };
      else if (place.caught !== undefined) place = { ...place, caught: undefined };
    }
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer) bind(node.name.text, value(node.initializer), node, place);
    if (ts.isVariableDeclaration(node) && ts.isObjectBindingPattern(node.name) && node.initializer) {
      const from = value(node.initializer);
      for (const each of node.name.elements) {
        if (ts.isIdentifier(each.name)) bind(each.name.text, { path: `${from.name ?? from.path ?? "it"}.${source(each.propertyName ?? each.name)}` }, node, place);
      }
    }
    if (ts.isSourceFile(node.parent ?? node) === false && ts.isVariableDeclaration(node) && ts.isIdentifier(node.name)) {
      place = { ...place, bound: node.name.text, top: node.parent.parent.parent === file };
    }
    if (ts.isCallExpression(node) || ts.isNewExpression(node)) {
      if (node.expression.kind === K.ImportKeyword) {
        const from = node.arguments[0] && ts.isStringLiteralLike(node.arguments[0]) ? node.arguments[0].text : "";
        out.imports.push({ from, names: [["*", ""]], line: line(node), type: false, dynamic: true });
      } else {
        const callee = unwrap(node.expression);
        out.calls.push({
          callee: source(callee).replace(/\s+/g, ""),
          method: ts.isPropertyAccessExpression(callee) ? callee.name.text : "",
          on: ts.isPropertyAccessExpression(callee) ? value(callee.expression, 5) : undefined,
          args: (node.arguments ?? []).map((each) => value(each)),
          line: line(node),
          end: file.getLineAndCharacterOfPosition(node.end).line + 1,
          bound: node.parent && unwrap(node.parent.initializer ?? node) === node && ts.isVariableDeclaration(node.parent) ? source(node.parent.name) : "",
          top: ts.isExpressionStatement(node.parent) ? node.parent.parent === file : Boolean(place.top && ts.isVariableDeclaration(node.parent)),
          caught: place.caught,
          thrown: ts.isThrowStatement(node.parent),
          made: ts.isNewExpression(node),
          inside: place.inside ?? [],
        });
      }
    }
    if (ts.isTaggedTemplateExpression(node)) {
      const parts = ts.isTemplateExpression(node.template) ? [node.template.head.text, ...node.template.templateSpans.map((each) => each.literal.text)] : [node.template.text];
      const holes = ts.isTemplateExpression(node.template) ? node.template.templateSpans.map((each) => source(each.expression)) : [];
      out.templates.push({ tag: source(node.tag), parts, holes, line: line(node) });
    }
    ts.forEachChild(node, (child) => visit(child, place));
  };
  visit(file, {});
  return out;
}

const answer = {};
for (const path of given.files ?? []) {
  try {
    answer[path] = facts(readFileSync(join(root, path), "utf8"));
  } catch {
    answer[path] = null; // gone while this ran
  }
}
for (const [name, text] of Object.entries(given.texts ?? {})) answer[name] = facts(text);
process.stdout.write(JSON.stringify(answer));
