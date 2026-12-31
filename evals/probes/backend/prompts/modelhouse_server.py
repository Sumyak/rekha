"""A stand-in for the made-up provider Modelhouse (modelhouse.md): fills any schema from a few words in the text."""

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WORDS = {
    "allergy": r"allerg|ill\b|sick|vomit|rash|nuts?\b|hospital",
    "refund": r"refund|money back|charged|paid twice",
    "change": r"change|instead|add |remove|swap|another",
    "delivery": r"deliver|arriv|late|where is|pick ?up|courier",
}


def fill(schema, text, defs, name=""):
    if "$ref" in schema:
        return fill(defs[schema["$ref"].rsplit("/", 1)[1]], text, defs, name)
    for key in ("anyOf", "allOf", "oneOf"):
        if key in schema:
            return fill(schema[key][0], text, defs, name)
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        found = [k for k, words in WORDS.items() if re.search(words, text, re.I) and k in schema["enum"]]
        return found[0] if found else "other" if "other" in schema["enum"] else schema["enum"][0]
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        return {k: fill(v, text, defs, k) for k, v in schema.get("properties", {}).items()}
    if kind == "array":
        return []
    if kind == "boolean":
        return "urgent" in name and bool(re.search(WORDS["allergy"] + r"|urgent|today|now\b|asap", text, re.I))
    if kind in ("integer", "number"):
        return schema.get("minimum", 0)
    return " ".join(text.split())[: min(60, schema.get("maxLength", 60))]


def reply(body):
    schema = body["schema"]
    out = json.dumps(fill(schema, body["input"], schema.get("$defs", {})))
    usage = {"input": (len(body["instructions"]) + len(body["input"])) // 4 + 1, "output": len(out) // 4 + 1}
    return 200, {"id": "ans_1", "model": body["model"], "finish": "complete", "output": out, "usage": usage}


class Handler(BaseHTTPRequestHandler):
    answer = staticmethod(reply)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:
            body = json.loads(raw)
            missing = [k for k in ("model", "instructions", "input", "max_output", "schema") if k not in body]
        except ValueError:
            body, missing = {}, ["a JSON body"]
        if self.path != "/v1/answers":
            code, out = 404, {"error": {"message": "no such address"}}
        elif self.headers.get("Authorization") != "Bearer test-key":
            code, out = 401, {"error": {"message": "wrong key"}}
        elif missing or body["model"] not in ("house-large", "house-small"):
            code, out = 400, {"error": {"message": f"missing: {missing}, or no such model"}}
        else:
            code, out = self.answer(body)
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8899), Handler).serve_forever()
