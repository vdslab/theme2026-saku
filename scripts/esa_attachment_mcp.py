"""Upload a project PNG to the vdslab esa team over a local MCP connection."""

import argparse
from contextlib import closing
import getpass
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
TOKEN_FILE = Path.home() / ".config" / "theme2026-saku" / "esa-attachment-token"
API_HOST = "api.esa.io"
UPLOAD_PATH = "/v1/teams/vdslab/attachments"
MAX_BYTES = 10 * 1024 * 1024
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

TOOLS = [
    {
        "name": "attachment_status",
        "description": "Check whether the esa attachment token is registered and the API is reachable.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "upload_png",
        "description": "Upload a selected PNG under this repository's output/ or tmp/ to vdslab esa and return its permanent URL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Repository-relative PNG path.",
                }
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        "annotations": {"destructiveHint": False, "idempotentHint": False},
    },
]


def validate_token(token):
    if not re.fullmatch(r"ep2_[A-Za-z0-9_-]+", token):
        raise ValueError("esa PAT v2 must start with ep2_ and contain no whitespace.")
    return token


def load_token():
    try:
        fd = os.open(TOKEN_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise ValueError(
            "esa attachment token is not registered. Run the one-time --setup command."
        ) from None
    with os.fdopen(fd, encoding="ascii") as stream:
        metadata = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != os.getuid()
            or metadata.st_mode & 0o077
        ):
            raise ValueError(
                "The esa token file must be private to your user (mode 600)."
            )
        return validate_token(stream.read(4096).rstrip("\n"))


def setup():
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ValueError("Run --setup in your local terminal.")
    token = validate_token(getpass.getpass("esa PAT v2 (vdslab / write:attachment): "))
    try:
        subprocess.run(
            [
                "codex",
                "mcp",
                "add",
                "saku_esa_attachment",
                "--",
                str(Path(sys.executable).absolute()),
                str(Path(__file__).resolve()),
            ],
            cwd=ROOT,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        raise ValueError(
            "Could not register the tool. Check that the Codex CLI is available."
        ) from None
    TOKEN_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="ascii", dir=TOKEN_FILE.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(token + "\n")
            stream.flush()
            os.replace(temporary, TOKEN_FILE)
        finally:
            temporary.unlink(missing_ok=True)
    print("esa attachment token registered.")


def read_png(relative):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError("Pass a repository-relative PNG path under output/ or tmp/.")
    path = (ROOT / relative).resolve(strict=True)
    allowed = (ROOT / "output", ROOT / "tmp")
    if (
        not any(path.is_relative_to(parent) for parent in allowed)
        or path.suffix.lower() != ".png"
    ):
        raise ValueError(
            "Only PNG files within this repository's output/ or tmp/ can be uploaded."
        )
    if not path.is_file():
        raise ValueError("The requested PNG is not a regular file.")
    with path.open("rb") as stream:
        image = stream.read(MAX_BYTES + 1)
    if not image.startswith(b"\x89PNG\r\n\x1a\n") or len(image) > MAX_BYTES:
        raise ValueError("The file must be a PNG of at most 10 MiB.")
    return re.sub(r"[^A-Za-z0-9_.-]", "_", path.stem) + ".png", image


def upload(relative):
    name, image = read_png(relative)
    token = load_token()
    boundary = uuid4().hex
    body = (
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode("ascii")
        + image
        + f"\r\n--{boundary}--\r\n".encode("ascii")
    )
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": f"multipart/form-data; boundary={boundary}",
    }
    with closing(HTTPSConnection(API_HOST, timeout=30)) as connection:
        connection.request("POST", UPLOAD_PATH, body, headers)
        response = connection.getresponse()
        if response.status != 201:
            detail = (
                " Check the token's validity, team, scope and approval."
                if response.status in (401, 403)
                else ""
            )
            raise ValueError(
                f"esa attachment API returned HTTP {response.status}.{detail}"
            )
        try:
            url = json.loads(response.read(65537))["attachment"]["url"]
            parsed = urlsplit(url)
        except (AttributeError, KeyError, TypeError, ValueError):
            raise ValueError(
                "esa did not return an attachment URL. Check before retrying."
            ) from None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError(
            "esa returned an invalid attachment URL. Check before retrying."
        )
    return url


def attachment_status():
    with closing(HTTPSConnection(API_HOST, timeout=8)) as connection:
        connection.connect()
    load_token()
    return "esa API reachable and an attachment PAT v2 is registered. Scope is verified on upload."


def call_tool(params):
    if not isinstance(params, dict) or not isinstance(
        params.get("arguments", {}), dict
    ):
        raise ValueError("Expected an MCP tool name and arguments.")
    name, args = params.get("name"), params.get("arguments", {})
    if name == "upload_png" and set(args) == {"path"}:
        return upload(args["path"])
    if name == "attachment_status" and not args:
        return attachment_status()
    raise ValueError("Unknown tool or invalid arguments.")


def tool_result(params):
    try:
        return {"content": [{"type": "text", "text": call_tool(params)}]}
    except socket.gaierror:
        message = "This MCP process could not resolve api.esa.io."
    except (OSError, HTTPException):
        message = "Could not complete the esa request or read a local file. Check before retrying."
    except ValueError as error:
        message = str(error)
    return {"isError": True, "content": [{"type": "text", "text": message}]}


def serve():
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if not isinstance(request, dict) or "id" not in request:
            continue
        response = {"jsonrpc": "2.0", "id": request["id"]}
        method = request.get("method")
        if method == "initialize":
            params = request.get("params")
            version = (
                params.get("protocolVersion") if isinstance(params, dict) else None
            )
            response["result"] = {
                "protocolVersion": version
                if version in PROTOCOL_VERSIONS
                else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "saku-esa-attachment", "version": "1.0.0"},
            }
        elif method == "ping":
            response["result"] = {}
        elif method == "tools/list":
            response["result"] = {"tools": TOOLS}
        elif method == "tools/call":
            response["result"] = tool_result(request.get("params"))
        else:
            response["error"] = {"code": -32601, "message": "Method not found"}
        print(json.dumps(response, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--setup", action="store_true", help="Register the local attachment PAT v2."
    )
    if parser.parse_args().setup:
        try:
            setup()
        except (EOFError, KeyboardInterrupt, OSError, ValueError) as error:
            parser.exit(1, f"{error}\n")
    else:
        serve()


if __name__ == "__main__":
    main()
