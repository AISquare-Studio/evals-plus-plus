import ast
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "claude-code"
ENGINE = sorted((PLUGIN / "engine").rglob("*.py"))
NETWORK = {
    "aiohttp",
    "ftplib",
    "http",
    "httpx",
    "imaplib",
    "poplib",
    "requests",
    "smtplib",
    "socket",
    "ssl",
    "telnetlib",
    "urllib",
    "urllib3",
    "websocket",
    "websockets",
    "xmlrpc",
}


def test_the_engine_imports_no_network_module():
    for path in ENGINE:
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                assert name.split(".")[0] not in NETWORK, (path.name, name)


# The badge file renders as an image only inside the SVG namespace: a name, not an address.
SVG_NAMESPACE = "http://www.w3.org/2000/svg"


def test_the_engine_and_launcher_hold_no_web_address_or_download():
    for path in [*ENGINE, PLUGIN / "scripts" / "evals-plus-plus"]:
        text = path.read_text().lower().replace(SVG_NAMESPACE, "")
        for word in ("http://", "https://", "curl ", "wget ", "/dev/tcp"):
            assert word not in text, (path.name, word)
