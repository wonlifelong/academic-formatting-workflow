"""Out-of-band, one-use approvals. No MCP tool can mint approval receipts."""
import argparse
import json
import os
import re
import secrets
import stat
import sys
import time
from hashlib import sha256
from pathlib import Path
from threading import Lock

from .mcp_safety import AccessError, unsafe_link

REQUEST_ID = re.compile(r"^[a-f0-9]{32}$")
TTL = 15 * 60
MAX_PENDING = 128


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(value):
    return sha256(canonical(value)).hexdigest()


def check_directory(directory):
    path = Path(directory).resolve(strict=True)
    if not path.is_dir() or unsafe_link(path.lstat()):
        raise AccessError("Approval directory must be a private local directory")
    if os.name == "posix":
        info = path.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise AccessError("Approval directory must be owned by the user and mode 0700")
    return path


def approval_path(directory, request_id, suffix):
    if not REQUEST_ID.fullmatch(request_id):
        raise AccessError("Invalid approval request identifier")
    path = directory / f"{request_id}.{suffix}.json"
    if path.exists() and (unsafe_link(path.lstat()) or not path.is_file()):
        raise AccessError("Unsafe approval file")
    return path


def write_new(path, value):
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(canonical(value))


def read_record(path):
    with path.open("rb") as stream:
        data = stream.read(256*1024 + 1)
    if len(data) > 256*1024:
        raise AccessError("Approval record is too large")
    return json.loads(data)


class ApprovalRequired(Exception):
    def __init__(self, view):
        super().__init__("Explicit local user confirmation is required")
        self.view = view


class ApprovalStore:
    def __init__(self, directory, workspace, *, ttl=TTL):
        self.directory = check_directory(directory)
        root = workspace.root
        if self.directory.is_relative_to(root) or root.is_relative_to(self.directory):
            raise AccessError("Approval directory and MCP workspace must be disjoint")
        self.ttl = ttl
        self.pending = {}
        self.lock = Lock()

    def view(self, request):
        identifier = request["id"]
        return {"request_id": identifier, "operation": request["operation"],
                "expires_at_unix": request["expires_at"], "details": {k: v for k, v in request["details"].items()
                            if k not in {"planned_change_sample", "ranges", "endpoint", "model"}},
                "status": "approval_required",
                "user_action": {"command": "paperlint-mcp-approve",
                                "arguments": ["--approval-dir", "<private-directory>", "--request", identifier],
                                "instruction": "The human user must run this command in a separate trusted terminal. "
                                               "The agent must not run it or enter the confirmation challenge."}}

    def issue(self, operation, binding, details):
        with self.lock:
            now = time.time()
            for identifier, request in list(self.pending.items()):
                if request["expires_at"] <= now:
                    self.remove(identifier)
            if len(self.pending) >= MAX_PENDING:
                raise AccessError("Too many pending approval requests")
            identifier = secrets.token_hex(16)
            request = {"id": identifier, "operation": operation, "binding_sha256": digest(binding),
                       "details": details, "challenge": secrets.token_hex(3).upper(),
                       "created_at": now, "expires_at": now + self.ttl}
            write_new(approval_path(self.directory, identifier, "request"), request)
            self.pending[identifier] = request
            return self.view(request)

    def remove(self, identifier):
        self.pending.pop(identifier, None)
        for suffix in ("request", "receipt"):
            path = approval_path(self.directory, identifier, suffix)
            path.unlink(missing_ok=True)

    def consume(self, identifier, operation, binding):
        if not identifier:
            raise AccessError("A matching preview or approval request is required")
        with self.lock:
            request = self.pending.get(identifier)
            if request is None:
                raise AccessError("Approval request is unknown, expired or already used")
            if request["expires_at"] <= time.time():
                self.remove(identifier)
                raise AccessError("Approval request expired")
            if request["operation"] != operation or request["binding_sha256"] != digest(binding):
                raise AccessError("Approval request does not match the current operation or exact input fingerprints")
            receipt_path = approval_path(self.directory, identifier, "receipt")
            if not receipt_path.exists():
                raise ApprovalRequired(self.view(request))
            receipt = read_record(receipt_path)
            if (receipt.get("request_sha256") != digest(request)
                    or receipt.get("challenge_sha256") != sha256(request["challenge"].encode()).hexdigest()
                    or receipt.get("approved") is not True):
                raise AccessError("Invalid local approval receipt")
            self.remove(identifier)  # consume before any mutation or network call

    def require(self, operation, binding, details, identifier=None):
        if identifier is None:
            raise ApprovalRequired(self.issue(operation, binding, details))
        self.consume(identifier, operation, binding)


def approve_request(directory, identifier, *, input_fn=input, output_fn=print):
    """Explicit local CLI action; dependency injection is for isolated tests."""
    directory = check_directory(directory)
    path = approval_path(directory, identifier, "request")
    request = read_record(path)
    if request.get("id") != identifier or request.get("expires_at", 0) <= time.time():
        raise AccessError("Approval request is invalid or expired")
    if not re.fullmatch(r"[A-F0-9]{6}", request.get("challenge", "")):
        raise AccessError("Invalid local approval challenge")
    output_fn(json.dumps({"operation": request["operation"], "details": request["details"]},
                         indent=2, ensure_ascii=True))
    challenge = request["challenge"]
    answer = input_fn(f"To explicitly approve this exact operation, type APPROVE {challenge}: ")
    if answer != f"APPROVE {challenge}":
        output_fn("Approval declined. No receipt created.")
        return False
    receipt = {"approved": True, "request_sha256": digest(request),
               "challenge_sha256": sha256(challenge.encode()).hexdigest()}
    write_new(approval_path(directory, identifier, "receipt"), receipt)
    output_fn("Approved. The server may now execute this exact request once.")
    return True


def main():
    parser = argparse.ArgumentParser(description="Human-operated PaperLint approval terminal")
    parser.add_argument("--approval-dir", required=True)
    parser.add_argument("--request", required=True)
    args = parser.parse_args()
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("An interactive human-controlled terminal is required; piped or scripted approval is disabled.")
    try:
        if not approve_request(args.approval_dir, args.request):
            raise SystemExit(1)
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
