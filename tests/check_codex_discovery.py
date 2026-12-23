"""Offline assertions for the shape of the synthetic discovery test."""

import unittest

from codex_discovery import discovered, initial, without_resources


def first(text, tools=None):
    return {
        "input": [
            {"type": "additional_tools", "tools": [{"name": "functions"}]},
            {"type": "message", "role": "developer", "content": [{"text": text}]},
        ],
        "tools": tools or [],
    }


class DiscoveryChecks(unittest.TestCase):
    def test_inline_requires_full_names_and_parameters(self):
        item = {
            "name": "status",
            "type": "function",
            "description": "Read local status",
            "parameters": {"type": "object"},
        }
        group = {"type": "namespace", "name": "mcp__bench", "tools": [item]}
        expected = ["status"]
        control = initial(first("tools"))
        self.assertEqual(initial(first("tools", [group]), inline=expected), control)
        additional = first("tools")
        additional["input"][0]["tools"].append(group)
        self.assertEqual(initial(additional, inline=expected), control)
        for tools in (
            [],
            [group, group],
            [dict(group, defer_loading=True)],
            [dict(group, tools=[item, item])],
            [dict(group, tools=[dict(item, name="other")])],
            [dict(group, tools=[dict(item, parameters={})])],
            [dict(group, tools=[dict(item, defer_loading=True)])],
        ):
            with self.assertRaises(ValueError):
                initial(first("tools", tools), inline=expected)

    def test_resource_helpers_preserve_other_differences(self):
        helpers = [
            {"name": name, "type": "function"}
            for name in (
                "list_mcp_resources",
                "read_mcp_resource",
                "list_mcp_resource_templates",
            )
        ]
        other = {"name": "unrelated"}
        self.assertEqual(
            without_resources((helpers + [other], ["text"])),
            (([other], ["text"]), helpers),
        )
        for tools in (helpers[:2], helpers + [helpers[0]], helpers[:2] + helpers[:1]):
            with self.assertRaises(ValueError):
                without_resources((tools, []))

    def test_only_the_synthetic_marker_is_excluded_from_text_comparison(self):
        plain = initial(first("tools"))
        marked = initial(first("tools\n- mcp__bench\n"))
        self.assertEqual((plain[0], marked[0]), (0, 1))
        self.assertEqual(plain[1], marked[1])
        self.assertNotEqual(marked[1], initial(first("new schema\n- mcp__bench"))[1])
        self.assertNotEqual(marked[1], initial(first("tools", [{"name": "extra"}]))[1])

    def test_inline_or_registered_tools_cannot_pass_as_deferred(self):
        for request in (
            first("mcp__bench__issues_get"),
            first("search_capabilities"),
            first("tools", [{"name": "mcp__bench"}]),
        ):
            with self.assertRaises(ValueError):
                initial(request)

    def test_require_the_expected_discovery_reply(self):
        def reply(text):
            return {
                "type": "custom_tool_call_output",
                "call_id": "call_catalog",
                "output": [{"text": text}],
            }

        output = reply("GF_NAMES=get|status=END")
        self.assertEqual(discovered({"input": [output]}), ["get", "status"])
        for rows in (
            [],
            [reply("GF_NAMES=get|")],
            [output, output],
            [dict(output, call_id="unrelated")],
        ):
            with self.assertRaises(ValueError):
                discovered({"input": rows})


if __name__ == "__main__":
    unittest.main()
