#!/usr/bin/env python3
"""Reconcile the Week 7 lab API with a VLAN and ACL intent file."""

import argparse
import http.client
import ipaddress
import json
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

TOKEN = "/api/v1/auth/token"
VLANS = "/api/v1/vlans"
ACL = "/api/v1/acl/entries"
MAX_ATTEMPTS = 12


class LabError(Exception):
    pass


class Client:
    def __init__(self, url, username, password):
        endpoint = urlsplit(url)
        if endpoint.scheme not in {"http", "https"} or not endpoint.hostname:
            raise LabError("LAB_API_URL must be an absolute HTTP or HTTPS URL")
        self.connection = (
            http.client.HTTPSConnection if endpoint.scheme == "https" else http.client.HTTPConnection
        )
        self.host = endpoint.hostname
        self.port = endpoint.port
        self.prefix = endpoint.path.rstrip("/")
        self.credentials = {"username": username, "password": password}
        self.token = None

    def login(self):
        self.token = self.request("POST", TOKEN, self.credentials)["token"]

    def request(self, method, path, body=None, *, key=None):
        login = path == TOKEN
        if method == "POST" and not login and not key:
            raise LabError("Configuration POST requires an Idempotency-Key")
        if not login and self.token is None:
            self.login()

        headers = {"Accept": "application/json"}
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body, sort_keys=True).encode("utf-8")
        if key:
            headers["Idempotency-Key"] = key

        refreshed = False
        for attempt in range(MAX_ATTEMPTS):
            if not login:
                headers["Authorization"] = f"Bearer {self.token}"
            connection = self.connection(self.host, self.port, timeout=5)
            delay = min(0.5 * 2**attempt, 4) + random.uniform(0, 0.2)
            try:
                connection.request(method, self.prefix + path, body=payload, headers=headers)
                response = connection.getresponse()
                status = response.status
                retry_after = response.getheader("Retry-After")
                data = response.read()
            except (OSError, http.client.HTTPException) as error:
                if login:
                    raise LabError("Login response unavailable") from error
                reason = f"response unavailable ({type(error).__name__})"
            else:
                if 200 <= status < 300:
                    if response.getheader("Idempotent-Replayed") == "true":
                        print(f"{method} {path}: server replayed the original result", flush=True)
                    return json.loads(data) if data else None
                if method == "DELETE" and status == 404:
                    return None
                if not login and status == 401 and not refreshed and attempt + 1 < MAX_ATTEMPTS:
                    print(f"{method} {path}: HTTP 401, logging in again", flush=True)
                    self.login()
                    refreshed = True
                    continue
                if status not in {429, 503}:
                    raise LabError(f"{method} {path}: HTTP {status}")
                reason = f"HTTP {status}"
                if retry_after and retry_after.isdecimal():
                    seconds = int(retry_after)
                    delay = seconds if status == 429 else max(seconds, delay)
            finally:
                connection.close()

            if attempt + 1 == MAX_ATTEMPTS:
                raise LabError(f"{method} {path}: retry limit reached after {reason}")
            print(f"{method} {path}: {reason}, retrying in {delay:.2f}s", flush=True)
            time.sleep(delay)

    def read_state(self):
        return self.request("GET", VLANS)["items"], self.request("GET", ACL)["items"]


@dataclass
class Change:
    method: str
    path: str
    summary: str
    body: dict | None = None


def acl_fields(entry):
    return {
        "action": entry["action"],
        "src": entry["src"],
        "dst": entry["dst"],
        "protocol": entry.get("protocol", "any"),
        "port": entry.get("port"),
        "description": entry.get("description", ""),
    }


def acl_identity(entry):
    return tuple(acl_fields(entry).values())


def read_intent(path):
    source = path.read_text(encoding="utf-8-sig")
    try:
        intent = json.loads(source)
    except json.JSONDecodeError:
        try:
            import yaml
        except ImportError as error:
            raise LabError("Install PyYAML to use YAML outside JSON syntax") from error
        try:
            intent = yaml.safe_load(source)
        except yaml.YAMLError as error:
            raise LabError(f"Invalid YAML in {path}") from error

    if not isinstance(intent, dict):
        raise LabError("Intent must contain a student ID, VLAN list and ACL list")
    student_id = str(intent.get("student_id_last4", ""))
    if not re.fullmatch(r"[0-9]{4}", student_id):
        raise LabError("student_id_last4 must be four digits")
    if not isinstance(intent.get("vlans"), list) or not isinstance(intent.get("acl"), list):
        raise LabError("vlans and acl must both be lists")

    vlans = {}
    for vlan in intent["vlans"]:
        vlan_id, name = vlan["id"], vlan["name"]
        if type(vlan_id) is not int or not 2 <= vlan_id <= 4094 or vlan_id in vlans:
            raise LabError(f"Invalid or repeated VLAN ID: {vlan_id}")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name):
            raise LabError(f"Invalid name for VLAN {vlan_id}")
        vlans[vlan_id] = name

    address_block = ipaddress.ip_network(f"10.{int(student_id[-2:])}.0.0/16")
    acl = {}
    for entry in intent["acl"]:
        rule = acl_fields(entry)
        if rule["action"] not in ("permit", "deny") or rule["protocol"] not in ("any", "tcp", "udp", "icmp"):
            raise LabError("Each ACL entry needs a valid action and protocol")
        for field in ("src", "dst"):
            address = rule[field]
            if not isinstance(address, str) or "/" not in address:
                raise LabError(f"ACL {field} must be a CIDR within {address_block}")
            network = ipaddress.ip_network(address)
            if network.version != 4 or not network.subnet_of(address_block):
                raise LabError(f"ACL {field} must be within {address_block}")
            rule[field] = str(network)
        port = rule["port"]
        if port is not None and (rule["protocol"] not in ("tcp", "udp") or type(port) is not int or not 1 <= port <= 65535):
            raise LabError("ACL ports must be integers from 1 to 65535 and use TCP or UDP")
        if not isinstance(rule["description"], str):
            raise LabError("ACL description must be text")
        identity = acl_identity(rule)
        if identity in acl:
            raise LabError(f"Duplicate ACL entry: {rule['src']} -> {rule['dst']}")
        acl[identity] = rule
    return vlans, acl


def plan(vlans, acl, state):
    current_vlans, current_acl = state
    changes = []
    existing = {row["id"]: row["name"] for row in current_vlans if row["id"] != 1}
    for vlan_id, name in sorted(vlans.items()):
        path = f"{VLANS}/{vlan_id}"
        if vlan_id not in existing:
            changes.append(Change("PUT", path, f"Create VLAN {vlan_id} ({name})", {"name": name}))
        elif existing[vlan_id] != name:
            summary = f"Rename VLAN {vlan_id} ({existing[vlan_id]} -> {name})"
            changes.append(Change("PUT", path, summary, {"name": name}))
    for vlan_id in sorted(existing.keys() - vlans.keys()):
        changes.append(Change("DELETE", f"{VLANS}/{vlan_id}", f"Delete VLAN {vlan_id} ({existing[vlan_id]})"))

    missing = acl.copy()
    for row in sorted(current_acl, key=lambda entry: entry["id"]):
        identity = acl_identity(row)
        if identity in missing:
            del missing[identity]
        else:
            changes.append(Change("DELETE", f"{ACL}/{row['id']}", f"Delete ACL entry {row['id']}"))
    for rule in missing.values():
        summary = f"Add ACL {rule['action']} {rule['src']} -> {rule['dst']} ({rule['protocol']}"
        if rule["port"] is not None:
            summary += f"/{rule['port']}"
        summary += ")"
        changes.append(Change("POST", ACL, summary, rule))
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("intent", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="Print the plan without applying it")
    args = parser.parse_args()

    try:
        vlans, acl = read_intent(args.intent)
        username = os.environ.get("LAB_USERNAME")
        password = os.environ.get("LAB_PASSWORD")
        if not username or not password:
            raise LabError("Set LAB_USERNAME and LAB_PASSWORD in the environment")
        client = Client(os.environ.get("LAB_API_URL", "http://api:8000"), username, password)
        changes = plan(vlans, acl, client.read_state())
        print(f"Plan: {len(changes)} change(s)", flush=True)
        for change in changes:
            print(f"  {change.method} {change.path}: {change.summary}", flush=True)
        if args.dry_run:
            print("Dry run complete. No configuration writes sent.")
            return 0

        for change in changes:
            key = uuid4().hex if change.method == "POST" else None
            client.request(change.method, change.path, change.body, key=key)
        remaining = plan(vlans, acl, client.read_state())
        if remaining:
            print("Verification failed. API state differs from the intent.", file=sys.stderr)
            for change in remaining:
                print(f"  {change.summary}", file=sys.stderr)
            return 1
        print(f"Verified: API matches intent ({len(vlans)} managed VLANs and {len(acl)} ACL entries).")
        return 0
    except (LabError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"Sync failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
