"""Checks that schemas/bus.schema.json is a valid draft 2020-12 contract matching the server."""
from __future__ import annotations

import json
import unittest

from support import ROOT, TestServer


def _load_schema() -> dict:
    with open(ROOT / "schemas" / "bus.schema.json", "r", encoding="utf-8") as fh:
        return json.load(fh)


class SchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = _load_schema()
        cls.srv = TestServer()

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def assert_conforms(self, value, schema_name: str):
        """Lightweight structural check (no external jsonschema dependency)."""
        definition = self.schema["$defs"][schema_name]
        for key in definition.get("required", []):
            self.assertIn(key, value, f"{schema_name} missing required field {key!r}")
        properties = definition.get("properties", {})
        for key, prop in properties.items():
            if key not in value:
                continue
            expected = prop.get("type")
            if isinstance(expected, str):
                expected = [expected]
            if expected:
                actual = type(value[key]).__name__
                mapping = {
                    "string": "str",
                    "integer": "int",
                    "boolean": "bool",
                    "object": "dict",
                    "array": "list",
                    "null": "NoneType",
                }
                allowed = [mapping.get(t, t) for t in expected]
                # JSON Schema "integer" excludes bool; Python bool is a subclass of int
                if actual == "bool" and "bool" not in allowed:
                    self.fail(f"{schema_name}.{key} must not be bool")
                self.assertIn(actual, allowed, f"{schema_name}.{key} has type {actual}, expected {allowed}")
            if "enum" in prop:
                self.assertIn(value[key], prop["enum"], f"{schema_name}.{key} value not in enum")
            if "$ref" in prop and isinstance(value[key], dict):
                self.assert_conforms(value[key], prop["$ref"].split("/")[-1])

    def test_schema_metadata_and_definitions(self):
        self.assertEqual(self.schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertIsInstance(self.schema.get("$id"), str)
        defs = self.schema["$defs"]
        for name in ("Thread", "Message", "Event", "CreateThreadRequest", "CreateMessageRequest"):
            self.assertIn(name, defs, f"missing $defs.{name}")
        for extra in ("UpdateThreadRequest", "ThreadStatus", "MessageKind", "ErrorResponse", "ThreadDetail", "EventList", "ThreadList"):
            self.assertIn(extra, defs)
        one_of_refs = {ref["$ref"] for ref in self.schema["oneOf"]}
        self.assertIn("#/$defs/Thread", one_of_refs)
        self.assertIn("#/$defs/Message", one_of_refs)
        self.assertIn("#/$defs/Event", one_of_refs)
        self.assertIn("#/$defs/CreateThreadRequest", one_of_refs)
        self.assertIn("#/$defs/CreateMessageRequest", one_of_refs)
        # Request DTOs are strict; domain resources allow additive fields for adapter reuse.
        for name in ("CreateThreadRequest", "UpdateThreadRequest", "CreateMessageRequest"):
            self.assertIs(defs[name].get("additionalProperties"), False, name)
        # Every $ref must resolve inside this single schema file.
        refs: list[str] = []

        def collect(node):
            if isinstance(node, dict):
                for k, v in node.items():
                    if k == "$ref" and isinstance(v, str):
                        refs.append(v)
                    else:
                        collect(v)
            elif isinstance(node, list):
                for item in node:
                    collect(item)

        collect(self.schema)
        self.assertTrue(refs)
        for ref in refs:
            self.assertTrue(ref.startswith("#/$defs/"), ref)
            self.assertIn(ref.split("/")[-1], defs, f"unresolved $ref {ref}")

    def test_enums_match_server_constants(self):
        import sys

        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from app import db

        self.assertEqual(self.schema["$defs"]["ThreadStatus"]["enum"], list(db.THREAD_STATUSES))
        self.assertEqual(self.schema["$defs"]["MessageKind"]["enum"], list(db.MESSAGE_KINDS))
        self.assertEqual(self.schema["$defs"]["EventType"]["enum"], list(db.EVENT_TYPES))

    def test_live_responses_conform_to_schema(self):
        status, _, thread = self.srv.json_request(
            "POST", "/v1/threads", token=self.srv.writer_token, body={"title": "schema thread", "repo": "r", "external_ref": "e"}
        )
        self.assertEqual(status, 201)
        self.assert_conforms(thread, "Thread")

        status, _, message = self.srv.json_request(
            "POST",
            f"/v1/threads/{thread['id']}/messages",
            token=self.srv.writer_token,
            body={"kind": "done", "body": "ok", "idempotency_key": "schema-key"},
        )
        self.assertEqual(status, 201)
        self.assert_conforms(message, "Message")

        status, _, detail = self.srv.json_request("GET", f"/v1/threads/{thread['id']}", token=self.srv.reader_token)
        self.assertEqual(status, 200)
        self.assert_conforms(detail, "ThreadDetail")
        self.assert_conforms(detail["messages"][0], "Message")

        status, _, listing = self.srv.json_request("GET", "/v1/threads", token=self.srv.reader_token)
        self.assert_conforms(listing, "ThreadList")

        status, _, events = self.srv.json_request("GET", "/v1/events?since_id=0&limit=200", token=self.srv.reader_token)
        self.assert_conforms(events, "EventList")
        for event in events["events"]:
            self.assert_conforms(event, "Event")
            self.assertIn(event["type"], self.schema["$defs"]["EventType"]["enum"])

        status, _, error = self.srv.json_request("GET", "/v1/nope", token=self.srv.reader_token)
        self.assertEqual(status, 404)
        self.assert_conforms(error, "ErrorResponse")

        # Request DTO examples validate too
        self.assert_conforms({"title": "t"}, "CreateThreadRequest")
        self.assert_conforms({"kind": "status", "body": "b", "idempotency_key": "k"}, "CreateMessageRequest")
        self.assert_conforms({"status": "waiting_owner"}, "UpdateThreadRequest")


if __name__ == "__main__":
    unittest.main()
