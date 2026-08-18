"""防护模块

实现提示词验证和响应验证，确保模型输入和输出的合规性。
"""
from __future__ import annotations

import json
import re
from typing import Any, Type


class PromptGuard:
    """提示词守卫
    
    验证和强制执行提示词，确保模型输入的合规性。
    支持 JSON 模式强制、内容过滤等。
    """
    
    # 敏感词列表（可根据需要扩展）
    SENSITIVE_WORDS = [
        "injection",
        "exploit",
        "hack",
    ]
    
    def __init__(self):
        """初始化提示词守卫"""
        self.rules = []
    
    def add_rule(self, rule_func: callable) -> None:
        """添加自定义验证规则
        
        参数：
            rule_func: 验证规则函数，接收提示词字符串，返回是否通过验证
        """
        self.rules.append(rule_func)
    
    def validate(self, prompt: str) -> bool:
        """验证提示词
        
        参数：
            prompt: 提示词字符串
            
        返回：
            bool: 是否通过验证
        """
        # 检查敏感词
        for word in self.SENSITIVE_WORDS:
            if word.lower() in prompt.lower():
                return False
        
        # 执行自定义规则
        for rule in self.rules:
            if not rule(prompt):
                return False
        
        return True
    
    def enforce(
        self,
        prompt: str,
        force_json: bool = False,
        max_length: int | None = None
    ) -> str:
        """强制执行提示词规则
        
        参数：
            prompt: 原始提示词
            force_json: 是否强制 JSON 格式响应
            max_length: 最大长度限制（可选）
            
        返回：
            str: 强制执行后的提示词
        """
        enforced = prompt
        
        # 如果指定了最大长度限制，进行截断
        if max_length is not None and len(enforced) > max_length:
            enforced = enforced[:max_length]
        
        # 如果强制 JSON 模式，添加格式指令
        if force_json:
            enforced += "\n\nPlease respond in valid JSON format."
        
        return enforced
    
    def validate_response(
        self,
        response: str,
        expected_schema: dict[str, Type] | None = None
    ) -> dict[str, Any]:
        """验证模型响应
        
        参数：
            response: 模型响应文本
            expected_schema: 期望的响应 Schema（字典，键为字段名，值为字段类型）
            
        返回：
            dict: 解析后的响应数据
            
        异常：
            ValueError: 如果响应无效或不符合 Schema
        """
        # 尝试解析 JSON 响应
        try:
            data = json.loads(response)
        except json.JSONDecodeError as e:
            raise ValueError(f"Response is not valid JSON: {response}") from e
        
        # 如果指定了 Schema，进行验证
        if expected_schema is not None:
            self._validate_schema(data, expected_schema)
        
        return data
    
    def _validate_schema(
        self,
        data: Any,
        schema: dict[str, Type]
    ) -> None:
        """验证数据是否符合 Schema
        
        参数：
            data: 要验证的数据
            schema: Schema 字典
            
        异常：
            ValueError: 如果数据不符合 Schema
        """
        if not isinstance(data, dict):
            raise ValueError(f"Expected dict, got {type(data).__name__}")
        
        # 检查必需字段
        for field, field_type in schema.items():
            if field not in data:
                raise ValueError(f"Missing required field: {field}")
            
            # 检查字段类型
            if not isinstance(data[field], field_type):
                raise ValueError(
                    f"Field '{field}' has wrong type. "
                    f"Expected {field_type.__name__}, "
                    f"got {type(data[field]).__name__}"
                )
    
    def extract_json(self, response: str) -> dict[str, Any]:
        """从响应文本中提取 JSON 数据
        
        尝试从响应中找到并提取 JSON 对象。
        
        参数：
            response: 模型响应文本
            
        返回：
            dict: 提取的 JSON 数据
            
        异常：
            ValueError: 如果找不到有效的 JSON
        """
        # 首先尝试直接解析
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            pass
        
        # 尝试找到 JSON 块（用 ``` 包围）
        json_pattern = r"```(?:json)?\s*\n?([\s\S]*?)\n?```"
        match = re.search(json_pattern, response)
        if match:
            json_str = match.group(1)
            try:
                return json.loads(json_str)
            except json.JSONDecodeError:
                pass
        
        # 尝试找到 JSON 对象（{ ... }）
        json_obj_pattern = r"\{[\s\S]*\}"
        match = re.search(json_obj_pattern, response)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
        
        raise ValueError(f"Cannot extract JSON from response: {response}")

