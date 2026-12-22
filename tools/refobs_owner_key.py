#!/usr/bin/env python3
"""Offline Owner key and approval signing CLI (Issue #1297, Lane G).

The Owner generates one production Ed25519 key, prints the public registry
entry and signs an :class:`~refobs.approval.ApprovalRecord` locally. No agent
ever handles the private key: it stays encrypted on disk under a passphrase
that is read from a terminal prompt, stdin or a 0600 file. A passphrase is
never accepted on the command line: ``--passphrase`` is refused without
echoing its value, and any other unrecognized or invalid argument produces a
fixed message that never repeats raw argv text. That does not make argv-based
secret entry safe in general; the OS process list and shell history are
outside this tool's control. If the terminal cannot suppress echo, the prompt
fails closed instead of reading an echoed line.

This tool is host-only and offline. It executes nothing, reads no ROM or media,
and makes no System Card ABI claim. The production Owner key registry stays
empty by design; adding a printed entry to it is an Owner-approved, reviewed
change outside this tool.
"""
import argparse
import getpass
import json
import os
import stat
import sys
import tempfile
import warnings

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from refobs import approval
from refobs.contract import Limits, Refused

KEY_FILE_SCHEMA = "refobs-owner-private-key/v1"
_MAX_INPUT = 1 << 20
_KEY_FILE_FIELDS = {
    "schema",
    "key_id",
    "not_before",
    "not_after",
    "public_key",
    "private_key",
}


def _canonical_json(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def _read_bytes(path, unavailable_code):
    try:
        with open(os.fspath(path), "rb") as handle:
            raw = handle.read(_MAX_INPUT)
            if handle.read(1):
                raise Refused(unavailable_code)
    except Refused:
        raise
    except (OSError, TypeError, ValueError):
        raise Refused(unavailable_code) from None
    return raw


def _load_json(path, unavailable_code, malformed_code):
    raw = _read_bytes(path, unavailable_code)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise Refused(malformed_code) from None


def _clean_passphrase(value):
    value = value.rstrip("\r\n")
    if not value:
        raise Refused("OWNER_KEY_PASSPHRASE_REQUIRED")
    return value


def _passphrase_from_file(path):
    try:
        descriptor = os.open(os.fspath(path), os.O_RDONLY)
    except (OSError, TypeError, ValueError):
        raise Refused("OWNER_KEY_PASSPHRASE_UNAVAILABLE") from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
            raise Refused("OWNER_KEY_PASSPHRASE_FILE_INSECURE")
        raw = os.read(descriptor, _MAX_INPUT)
        if os.read(descriptor, 1):
            raise Refused("OWNER_KEY_PASSPHRASE_UNAVAILABLE")
    except Refused:
        raise
    except OSError:
        raise Refused("OWNER_KEY_PASSPHRASE_UNAVAILABLE") from None
    finally:
        os.close(descriptor)
    try:
        value = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("OWNER_KEY_PASSPHRASE_UNAVAILABLE") from None
    return _clean_passphrase(value)


class _RefusePassphraseArgv(argparse.Action):
    """Refuse a passphrase given on argv without echoing its value."""

    def __call__(self, parser, namespace, values, option_string=None):
        raise Refused("OWNER_KEY_PASSPHRASE_ARGV_REFUSED")


class _OwnerKeyArgumentParser(argparse.ArgumentParser):
    """Argument parser whose errors never repeat raw argv text."""

    def error(self, message):
        raise Refused("OWNER_KEY_ARGUMENT_INVALID")


def _passphrase(args):
    """Read the passphrase; it is never accepted on the command line."""
    if args.passphrase_file is not None:
        return _passphrase_from_file(args.passphrase_file)
    if args.passphrase_stdin:
        try:
            value = sys.stdin.readline()
        except (OSError, ValueError):
            raise Refused("OWNER_KEY_PASSPHRASE_UNAVAILABLE") from None
        return _clean_passphrase(value)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            value = getpass.getpass("Owner key passphrase: ")
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        raise Refused("OWNER_KEY_PASSPHRASE_UNAVAILABLE") from None
    return _clean_passphrase(value)


def _registry_entry(key_id, public_key, not_before, not_after):
    """Validate the metadata through OwnerKey and return one registry entry."""
    key = approval.OwnerKey(
        key_id=key_id,
        public_key=public_key,
        not_before=not_before,
        not_after=not_after,
    )
    return {
        "key_id": key.key_id,
        "public_key": key.public_key_hex,
        "not_before": key.not_before,
        "not_after": key.not_after,
        "revoked": False,
    }


def _unlink_quietly(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _write_key_file(path, document):
    data = (json.dumps(document, sort_keys=True, indent=2) + "\n").encode("utf-8")
    try:
        descriptor = os.open(os.fspath(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise Refused("OWNER_KEY_EXISTS") from None
    except (OSError, TypeError, ValueError):
        raise Refused("OWNER_KEY_UNWRITABLE") from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
            raise Refused("OWNER_KEY_PERMISSIONS_INVALID")
        with os.fdopen(descriptor, "wb", closefd=False) as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except Refused:
        _unlink_quietly(path)
        raise
    except OSError:
        _unlink_quietly(path)
        raise Refused("OWNER_KEY_UNWRITABLE") from None
    finally:
        os.close(descriptor)


def _write_atomic(path, data):
    target = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(target)) or "."
    try:
        descriptor, temporary = tempfile.mkstemp(prefix=".owner-key-", dir=directory)
    except OSError:
        raise Refused("APPROVAL_OUTPUT_UNWRITABLE") from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
            raise Refused("APPROVAL_OUTPUT_PERMISSIONS_INVALID")
        with os.fdopen(descriptor, "wb", closefd=False) as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.close(descriptor)
        descriptor = -1
        os.replace(temporary, target)
        temporary = None
    except Refused:
        raise
    except OSError:
        raise Refused("APPROVAL_OUTPUT_UNWRITABLE") from None
    finally:
        if descriptor != -1:
            os.close(descriptor)
        if temporary is not None:
            _unlink_quietly(temporary)


def _load_private_key(path, passphrase):
    """Decrypt one key file and return (private key, validated registry entry)."""
    document = _load_json(path, "OWNER_KEY_UNAVAILABLE", "OWNER_KEY_MALFORMED")
    if type(document) is not dict or set(document) != _KEY_FILE_FIELDS:
        raise Refused("OWNER_KEY_MALFORMED")
    if document["schema"] != KEY_FILE_SCHEMA:
        raise Refused("OWNER_KEY_MALFORMED")
    encrypted = document["private_key"]
    if not isinstance(encrypted, str):
        raise Refused("OWNER_KEY_MALFORMED")
    try:
        private_key = serialization.load_pem_private_key(
            encrypted.encode("ascii"), password=passphrase.encode("utf-8")
        )
    except (ValueError, TypeError, UnicodeError):
        raise Refused("OWNER_KEY_PASSPHRASE_INVALID") from None
    if not isinstance(private_key, Ed25519PrivateKey):
        raise Refused("OWNER_KEY_INVALID")
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    if document["public_key"] != public_key.hex():
        raise Refused("OWNER_KEY_INVALID")
    entry = _registry_entry(
        document["key_id"], public_key, document["not_before"], document["not_after"]
    )
    return private_key, entry


def _record_from_payload(payload):
    """Rebuild an ApprovalRecord and refuse unless its canonical form is identical."""
    if type(payload) is not dict:
        raise Refused("APPROVAL_PAYLOAD_MALFORMED")
    limits = payload.get("limits")
    if type(limits) is not dict:
        raise Refused("APPROVAL_PAYLOAD_MALFORMED")
    try:
        record = approval.ApprovalRecord(
            schema=payload["schema"],
            approval_id=payload["approval_id"],
            key_id=payload["key_id"],
            environment_id=payload["environment_id"],
            environment_key_fingerprint=payload["environment_key_fingerprint"],
            executor_id=payload["executor_id"],
            slot=payload["slot"],
            entry=payload["entry"],
            run_id=payload["run_id"],
            rom_sha256=payload["rom_sha256"],
            bram_image_sha256=payload["bram_image_sha256"],
            limits=Limits(
                max_calls=limits["max_calls"],
                max_instructions=limits["max_instructions"],
                max_seconds=limits["max_seconds_ms"] / 1000,
            ),
            save_data_protected=payload["save_data_protected"],
            issued_at=payload["issued_at_ms"] / 1000,
            not_after=payload["not_after_ms"] / 1000,
            nonce=payload["nonce"],
        )
    except Refused:
        raise
    except (KeyError, TypeError, ValueError):
        raise Refused("APPROVAL_PAYLOAD_MALFORMED") from None
    try:
        canonical = _canonical_json(payload)
    except (TypeError, ValueError):
        raise Refused("APPROVAL_PAYLOAD_MALFORMED") from None
    if _canonical_json(record.canonical_payload()) != canonical:
        raise Refused("APPROVAL_PAYLOAD_DRIFT")
    return record


def _print_entry(entry):
    print(entry["public_key"])
    print(json.dumps(entry, sort_keys=True))


def _cmd_keygen(args):
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    entry = _registry_entry(args.key_id, public_key, args.not_before, args.not_after)
    passphrase = _passphrase(args)
    encrypted = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(passphrase.encode("utf-8")),
    ).decode("ascii")
    _write_key_file(
        args.out,
        {
            "schema": KEY_FILE_SCHEMA,
            "key_id": entry["key_id"],
            "not_before": entry["not_before"],
            "not_after": entry["not_after"],
            "public_key": entry["public_key"],
            "private_key": encrypted,
        },
    )
    _print_entry(entry)


def _cmd_show(args):
    passphrase = _passphrase(args)
    _, entry = _load_private_key(args.key, passphrase)
    _print_entry(entry)


def _cmd_sign(args):
    payload = _load_json(
        args.approval, "APPROVAL_PAYLOAD_UNAVAILABLE", "APPROVAL_PAYLOAD_MALFORMED"
    )
    record = _record_from_payload(payload)
    passphrase = _passphrase(args)
    private_key, entry = _load_private_key(args.key, passphrase)
    if record.key_id != entry["key_id"]:
        raise Refused("APPROVAL_KEY_ID_MISMATCH")
    signature = private_key.sign(record.signing_bytes()).hex()
    document = {"record": record.canonical_payload(), "signature": signature}
    _write_atomic(
        args.out, (json.dumps(document, sort_keys=True, indent=2) + "\n").encode("utf-8")
    )


def _cmd_verify(args):
    registry = approval.OwnerKeyRegistry.load(args.registry)
    document = _load_json(
        args.signed, "APPROVAL_SIGNED_UNAVAILABLE", "APPROVAL_SIGNED_MALFORMED"
    )
    if type(document) is not dict or set(document) != {"record", "signature"}:
        raise Refused("APPROVAL_SIGNED_MALFORMED")
    record = _record_from_payload(document["record"])
    signed = approval.SignedApproval(record=record, signature=document["signature"])
    if not registry.is_configured:
        raise Refused("APPROVAL_REGISTRY_UNCONFIGURED")
    key = registry.get(record.key_id)
    if key is None:
        raise Refused("APPROVAL_KEY_UNKNOWN")
    if key.revoked:
        raise Refused("APPROVAL_KEY_REVOKED")
    expected = approval.environment_key_fingerprint(
        environment_id=record.environment_id,
        key_id=record.key_id,
        public_key=key.public_key,
    )
    if record.environment_key_fingerprint != expected:
        raise Refused("APPROVAL_ENVIRONMENT_KEY_MISMATCH")
    try:
        Ed25519PublicKey.from_public_bytes(key.public_key).verify(
            bytes.fromhex(signed.signature), record.signing_bytes()
        )
    except Exception:
        raise Refused("APPROVAL_SIGNATURE_INVALID") from None
    print("VERIFIED")


def _add_passphrase_options(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--passphrase-file",
        metavar="PATH",
        help="read the passphrase from a regular file with mode 0600",
    )
    group.add_argument(
        "--passphrase-stdin",
        action="store_true",
        help="read the passphrase from one line on stdin",
    )
    parser.add_argument(
        "--passphrase",
        metavar="VALUE",
        action=_RefusePassphraseArgv,
        default=argparse.SUPPRESS,
        help=argparse.SUPPRESS,
    )


def _parser():
    parser = _OwnerKeyArgumentParser(
        prog="refobs_owner_key.py",
        description="Offline Owner Ed25519 key generation and approval signing.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    keygen = commands.add_parser("keygen", help="generate an encrypted Owner key")
    keygen.add_argument("--out", required=True, metavar="PATH")
    keygen.add_argument("--key-id", required=True, metavar="ID")
    keygen.add_argument("--not-before", required=True, type=float, metavar="T")
    keygen.add_argument("--not-after", required=True, type=float, metavar="T")
    _add_passphrase_options(keygen)
    keygen.set_defaults(handler=_cmd_keygen)

    show = commands.add_parser("show", help="print the public registry entry")
    show.add_argument("--key", required=True, metavar="PATH")
    _add_passphrase_options(show)
    show.set_defaults(handler=_cmd_show)

    sign = commands.add_parser("sign", help="sign one canonical approval payload")
    sign.add_argument("--key", required=True, metavar="PATH")
    sign.add_argument("--approval", required=True, metavar="FILE")
    sign.add_argument("--out", required=True, metavar="FILE")
    _add_passphrase_options(sign)
    sign.set_defaults(handler=_cmd_sign)

    verify = commands.add_parser("verify", help="verify one signed approval")
    verify.add_argument("--registry", required=True, metavar="FILE")
    verify.add_argument("--signed", required=True, metavar="FILE")
    verify.set_defaults(handler=_cmd_verify)

    return parser


def main(argv=None):
    try:
        args = _parser().parse_args(argv)
        args.handler(args)
    except Refused as error:
        print(f"REFUSED: {error.code}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
