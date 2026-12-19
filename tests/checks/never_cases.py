"""What an owner, or the agent for them, plausibly writes as a never's pattern, with the code they mean by it.
The code here is written by hand, from the meaning, and not by the check or by its planted example: so a case
fails when both of those misread a pattern the same way (R080)."""

from __future__ import annotations

from dataclasses import dataclass, field

ALLOWED = "backend/modules/payments/**"


@dataclass(frozen=True)
class Case:
    name: str
    pattern: str
    refused: list[str]  # each is a file's text, in another module
    fine: list[str] = field(default_factory=list)  # near misses, in another module


BACKEND = [
    Case(
        "a host",
        "graph.example.com",
        [
            'import httpx\n\nhttpx.post("https://graph.example.com/v20.0/1/messages")\n',
            'import httpx\n\n\ndef send(i):\n    httpx.post(f"https://graph.example.com/v20.0/{i}/messages")\n',
            'import httpx\n\nhttpx.post("https://" + "graph.example" + ".com" + "/v1")\n',
            'HOST = "graph.example.com"\n',
            'GRAPH_URL = "HTTPS://Graph.Example.com:443/"\n',
            'DOMAIN = "example.com"\n\n\ndef url(path):\n    return f"https://graph.{DOMAIN}/{path}"\n',
            'def url(name):\n    return f"https://{name}.example.com/v1"\n',
            'def url():\n    return "https://%s/v1" % "graph.example.com"\n',
            'def url():\n    return "%s%s" % ("https://graph.", "example.com")\n',
            'def url():\n    return "{}.{}".format("https://graph", "example.com")\n',
            'def url():\n    return "".join(["https://", "graph.", "example.com"])\n',
            'class Client:\n    BASE = "https://graph."\n\n'
            '    def url(self):\n        return self.BASE + "example.com/v1"\n',
            'import http.client\n\nhttp.client.HTTPSConnection("graph.example.com")\n',
            "import graph\n\ngraph.example.com()\n",  # it could be a Python name too: both are looked for
            'URL = "https://key:word@graph.example.com/v1"\n',
        ],
        [
            '"""Only payments calls https://graph.example.com."""\n',
            "# https://graph.example.com is for payments\nX = 1\n",
            'URL = "https://graph.example.com.other.test/v1"\n',
            'URL = "https://photograph.example.com/v1"\n',
            'URL = "https://docs.example.com/graph"\n',
            'TO = "someone@graph.example.com"\n',
        ],
    ),
    Case(
        "a URL with a path",
        "https://api.example.com/v1/charges",
        [
            'URL = "https://api.example.com/v1/charges"\n',
            'URL = "https://api.example.com/v1/charges/9?x=1"\n',
            'URL = "https://api.example.com/v2/charges"\n',  # the next version is the same thing
            'BASE = "https://api.example.com"\n',  # what follows isn't known here
            'def url(path):\n    return f"https://api.example.com/{path}"\n',
            'def url(v):\n    return f"https://api.example.com/v{v}/charges"\n',
        ],
        ['URL = "https://api.example.com/v1/refunds"\n', 'URL = "https://api.example.com/v1/chargeback"\n'],
    ),
    Case(
        "a URL from the service's docs, its blanks not filled in",
        "https://{region}.example.com/{version}/{phone_id}/messages",
        [
            'URL = "https://eu.example.com/v20.0/1234/messages"\n',
            'def url(n):\n    return "https://eu.example.com/v20.0/" + n + "/messages"\n',
        ],
        ['URL = "https://eu.example.com/v20.0/1234/media"\n'],
    ),
    Case(
        "a wildcard host", "*.example.com", ['URL = "https://eu.api.example.com/x"\n'], ['U = "https://example.org"\n']
    ),
    Case("a host in capitals", "Graph.Example.COM", ['URL = "https://graph.example.com/x"\n']),
    Case("a host in quotes", '"graph.example.com"', ['URL = "https://graph.example.com/x"\n']),
    Case(
        "a host with a port",
        "pay.internal:8443",
        ['URL = "https://pay.internal:8443/x"\n', 'URL = "https://" + "pay.internal" + ":8443/x"\n'],
    ),
    Case("an email address", "pay@example.com", ['TO = "pay@example.com"\n'], ['URL = "https://example.com/x"\n']),
    Case("a host with a hyphen", "pay-api.example.com", ['URL = "https://pay-api.example.com/x"\n']),
    Case("a host written as a regex", r"graph\.example\.com", ['URL = "https://graph.example.com/x"\n']),
    Case("an IP address", "10.0.0.5", ['URL = "http://10.0.0.5:8000/x"\n'], ['URL = "http://10.0.0.50/x"\n']),
    Case(
        "an unusual ending", "pay.gateway.zone", ['URL = "https://pay.gateway.zone/x"\n', 'HOST = "pay.gateway.zone"\n']
    ),
    Case(
        "a package",
        "paysdk",
        [
            "import paysdk\n",
            "import paysdk.charges as c\n",
            "from paysdk import Client\n",
            'import importlib\n\nX = importlib.import_module("paysdk")\n',
        ],
        ["import paysdk_notes\n", "def f(order):\n    return order.paysdk\n"],
    ),
    Case("a package in quotes", "`paysdk`", ["import paysdk\n"]),
    Case("a package with a capital", "Paysdk", ["import paysdk\n", "from paysdk import Client\n"]),
    Case("a package and what is in it", "paysdk.*", ["import paysdk\n", "from paysdk.charges import create\n"]),
    Case(
        "an import line", "from paysdk import Client", ["from paysdk import Client\n"], ["from paysdk import Other\n"]
    ),
    Case(
        "a dotted function",
        "requests.post",
        [
            'import requests\n\nrequests.post("/x")\n',
            'from requests import post\n\npost("/x")\n',
            'import requests as r\n\nr.post("/x")\n',
        ],
        [
            'import requests\n\nrequests.get("/x")\n',
            '"""Never call requests.post here."""\n',
            'MESSAGE = "requests.post failed"\n',
        ],
    ),
    Case("a dotted function with brackets", "requests.post()", ['import requests\n\nrequests.post("/x", json={})\n']),
    Case(
        "a function of ours",
        "send_receipt",
        [
            "from modules.payments.api import send_receipt\n",
            "from modules.payments import api\n\napi.send_receipt(1)\n",
            "from modules.payments import api\n\nlater(api.send_receipt)\n",
            "def f(gateway):\n    gateway.send_receipt(1)\n",
        ],
        ["def f(order):\n    return order.send_receipt\n"],
    ),
    Case(
        "a method on an object",
        "objects.raw",
        ['def f(Order):\n    return Order.objects.raw("select 1")\n'],
        ["def f(Order):\n    return Order.objects.all()\n"],
    ),
    Case(
        "an SDK's client class",
        "PayClient",
        [
            "from paysdk import PayClient\n",
            "import paysdk\n\nc = paysdk.PayClient()\n",
            "from paysdk import PayClient as C\n",
        ],
        ["from paysdk import PayClientError\n"],
    ),
    Case(
        "a method of an SDK's client",
        "paysdk.PayClient.charges.create",
        [
            "from paysdk import PayClient\n\nclient = PayClient()\nclient.charges.create(1)\n",
            "import paysdk\n\npaysdk.PayClient().charges.create(1)\n",
            "from paysdk import PayClient\n\n\nclass A:\n    def __init__(self):\n        self.c = PayClient()\n\n"
            "    def go(self):\n        self.c.charges.create(1)\n",
        ],
        ["from paysdk import PayClient\n\nclient = PayClient()\nclient.refunds.create(1)\n"],
    ),
    Case(
        "an environment variable",
        "PAY_API_KEY",
        [
            'import os\n\nKEY = os.environ["PAY_API_KEY"]\n',
            'import os\n\nKEY = os.getenv("PAY_API_KEY")\n',
            "from django.conf import settings\n\nKEY = settings.PAY_API_KEY\n",
        ],
        ['import os\n\nKEY = os.environ["PAY_API_KEY_ID"]\n'],
    ),
    Case(
        "reading an environment variable",
        "os.environ['PAY_API_KEY']",
        ['import os\n\nKEY = os.getenv("PAY_API_KEY")\n'],
    ),
    Case(
        "a phrase",
        "guaranteed results",
        ['TEXT = "Guaranteed results in a week"\n', 'TEXT = "Guaranteed " "results"\n'],
        ['TEXT = "results are not guaranteed"\n', "# guaranteed results\nX = 1\n"],
    ),
    Case("code as text", "objects.raw(", ['def f(Order):\n    return Order.objects.raw("select 1")\n']),
]

FRONTEND = [
    Case(
        "a host",
        "graph.example.com",
        [
            'export const a = () => fetch("https://graph.example.com/v20.0/1");\n',
            "export const a = (i: string) => fetch(`https://graph.example.com/v20.0/${i}`);\n",
            'export const a = "https://" + "graph.example" + ".com/v1";\n',
            'const DOMAIN = "example.com";\nexport const a = (p: string) => `https://graph.${DOMAIN}/${p}`;\n',
            'export const a = ["https://graph", "example.com"].join(".");\n',
            'export const a = <a href="https://graph.example.com/x">Out</a>;\n',
            'export const HOST = "graph.example.com";\n',
            'export const a = { baseURL: "HTTPS://GRAPH.EXAMPLE.COM" };\n',
        ],
        [
            "// https://graph.example.com is for the server\nexport const a = 1;\n",
            'export const a = "https://photograph.example.com";\n',
            'export const a = "https://graph.example.com.other.test";\n',
            'export const a = "mailto:someone@graph.example.com";\n',
        ],
    ),
    Case(
        "a URL with a path",
        "https://api.example.com/v1/charges",
        [
            'export const a = "https://api.example.com/v2/charges";\n',
            'const B = "https://api.example.com";\nexport { B };\n',
        ],
        ['export const a = "https://api.example.com" + "/v1/refunds";\n'],
    ),
    Case(
        "a URL from the service's docs, its blanks not filled in",
        "https://graph.example.com/v20.0/:phoneId/messages",
        [
            'export const a = "https://graph.example.com/v21.0/1234/messages";\n',
            'export const a = (n: string) => "https://graph.example.com/v20.0/" + n + "/messages";\n',
        ],
        ['export const a = "https://graph.example.com/v20.0/1234/media";\n'],
    ),
    Case(
        "a package",
        "paysdk",
        ['import pay from "paysdk";\nexport { pay };\n', 'export const a = () => import("paysdk/lite");\n'],
        ['export const a = "paysdk";\n'],
    ),
    Case("a scoped package", "@pay/client", ['import { x } from "@pay/client";\nexport { x };\n']),
    Case("a package with a hyphen", "pay-client", ['import { x } from "pay-client/lite";\nexport { x };\n']),
    Case("a package with a dot", "pay.js", ['import pay from "pay.js";\nexport { pay };\n']),
    Case(
        "a function",
        "sendReceipt",
        [
            'import { sendReceipt } from "../../shared/links";\nexport const a = sendReceipt;\n',
            "export const a = (api: { sendReceipt: () => void }) => api.sendReceipt();\n",
        ],
        ["export const a = (o: { sendReceipt: boolean }) => o.sendReceipt;\n"],
    ),
    Case(
        "an SDK's client class",
        "PayClient",
        ['import { PayClient } from "paysdk";\nexport const a = new PayClient();\n'],
        ['import { PayClientError } from "paysdk";\nexport { PayClientError };\n'],
    ),
    Case(
        "a dotted function",
        "charges.create",
        [
            "export const a = (c: any) => c.charges.create(1);\n",
            "export const a = (c: any) => c().charges.create(1);\n",
        ],
        ["export const a = (c: any) => c.charges.list(1);\n"],
    ),
    Case("a setting", "VITE_PAY_KEY", ["export const a: unknown = import.meta.env.VITE_PAY_KEY;\n"]),
    Case(
        "a phrase",
        "guaranteed results",
        [
            'export const a = "Guaranteed results";\n',
            "export const a = (\n  <p>\n    Get guaranteed\n    results today\n  </p>\n);\n",
        ],
        ["export const a = <p>results are not guaranteed</p>;\n"],
    ),
]
