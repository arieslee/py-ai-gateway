"""防护：提示词验证、JSON 模式强制、响应校验。"""
from __future__ import annotations

import json
import re
from typing import Any, Type


class PromptGuard:
    """提示词守卫：敏感词过滤、JSON 模式强制、Schema 校验。"""

    SENSITIVE_WORDS = [
        "injection",
        "exploit",
        "hack",
    ]

    def __init__(self):
        self.rules = []

    def add_rule(self, rule_func: callable) -> None:
        self.rules.append(rule_func)

    def validate(self, prompt: str) -> bool:
        for word in self.SENSITIVE_WORDS:
            if word.lower() in prompt.lower():
                return False

        for rule in self.rules:
            if not rule(prompt):
                return False

        return True

    def enforce(
        self,
        prompt: str,
        force_json: bool = False,
        max_length: int | None = None,
    ) -> str:
        enforced = prompt

        if max_length is not None and len(enforced) > max_length:
            enforced = enforced[:max_length]

        if force_json:
            enforced += "\n\nPlease respond in valid JSON format."

        return enforced

    def validate_response(
        self,
        response: str,
        expected_schema: dict[str, Type] | None = None,
    ) -> dict[str, Any]:
        """解析 JSON 响应并按 expected_schema 校验字段类型。"""
        try:
            data = json.loads(response)
        except json.JSONDecodeError as e:
            raise ValueError(f"Response is not valid JSON: {response}") from e

        if expected_schema is not None:
            self._validate_schema(data, expected_schema)

        return data

    def _validate_schema(self, data: Any, schema: dict[str, Type]) -> None:
        if not isinstance(data, dict):
            raise ValueError(f"Expected dict, got {type(data).__name__}")

        for field, field_type in schema.items():
            if field not in data:
                raise ValueError(f"Missing required field: {field}")
            if not isinstance(data[field], field_type):
                raise ValueError(
                    f"Field '{field}' has wrong type. "
                    f"Expected {field_type.__name__}, "
                    f"got {type(data[field]).__name__}"
                )

    def extract_json(self, response: str) -> dict[str, Any]:
        """尝试从响应中提取 JSON：先直接解析，再找 ```json``` 块，最后找 { ... }。"""
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            pass

        json_pattern = r"```(?:json)?\s*\n?([\s\S]*?)\n?```"
        match = re.search(json_pattern, response)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass

        json_obj_pattern = r"\{[\s\S]*\}"
        match = re.search(json_obj_pattern, response)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass

        raise ValueError(f"Cannot extract JSON from response: {response}")
