# -*- coding: utf-8 -*-
"""config.validate 单元测试: 类型/范围/枚举/一致性校验 (阶段 16 深度补齐)。

锁定的语义:
  - float 字段接受整数值 (YAML temperature: 1 是合法浮点, 不得报类型错);
  - bool 不得冒充数值 (max_iterations: true 是用户写错, 必须拦截);
  - 越界 / 非法枚举 / 空模型 / 缺 base_url 仍按原契约报错;
  - api_key_env 缺失只给警告, 不读值。
"""
from __future__ import annotations

from tuan_cli.config.validate import validate


def _base() -> dict:
    return {"model.model": "test-model", "model.base_url": "http://localhost:9"}


def test_float_field_accepts_int_value():
    """temperature: 1 (YAML 整数) 是合法 float, 不得报类型错。"""
    errors, warnings = validate({**_base(), "model.temperature": 1})
    assert not any("temperature" in e for e in errors)


def test_bool_not_accepted_as_numeric():
    """bool 是 int 子类, 但 max_iterations: true 不是合法迭代次数, 必须拦截。"""
    errors, warnings = validate({**_base(), "agent.max_iterations": True})
    assert any("max_iterations" in e and "bool" in e for e in errors)


def test_float_value_still_valid():
    errors, warnings = validate({**_base(), "model.temperature": 0.8})
    assert not any("temperature" in e for e in errors)


def test_range_violation_still_flagged():
    errors, warnings = validate({**_base(), "model.temperature": 3.0})
    assert any("温度" not in e and "temperature" in e and "越界" in e for e in errors)


def test_int_field_rejects_float_between_ints():
    """max_iterations: 1.5 不是 int, 应报类型错 (而非被截断)。"""
    errors, warnings = validate({**_base(), "agent.max_iterations": 1.5})
    assert any("max_iterations" in e for e in errors)


def test_missing_model_flagged():
    errors, warnings = validate({**_base(), "model.model": ""})
    assert any("model.model" in e for e in errors)


def test_unknown_provider_needs_base_url():
    errors, warnings = validate({"model.model": "m", "model.provider": "nope"})
    assert any("base_url" in e for e in errors)


def test_api_key_env_missing_warns_only():
    errors, warnings = validate({**_base(), "model.api_key_env": "TUAN_MISSING_ENV_XYZ"})
    assert not any("api_key_env" in e for e in errors)
    assert any("未设置" in w for w in warnings)
