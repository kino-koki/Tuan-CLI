# -*- coding: utf-8 -*-
"""自研本地推理基础层测试 (不依赖模型权重/网络)。

覆盖:
  * model_management: 依赖状态 / provider / 精度 / 设备;
  * latent_formats: 通道数、缩放、空 latent、别名、预览;
  * samplers: sigma 调度单调性、采样器数值稳定性、CFG 混合;
  * conditions: 拼接/混合/平均/区域/时间步。
"""

from __future__ import annotations

import numpy as np
import pytest

from tuan_cli.local import conditions as cond_mod
from tuan_cli.local import latent_formats as lf
from tuan_cli.local import model_management as mm
from tuan_cli.local import samplers as sp


# ---------------------------------------------------------------------------
# model_management
# ---------------------------------------------------------------------------

def test_status_shape_and_ready():
    st = mm.status()
    assert set(st) >= {"ready", "device", "dtype", "versions",
                       "ort_providers", "memory"}
    assert isinstance(st["ready"], bool)
    assert st["device"] in ("cpu", "cuda") or st["device"].startswith("cuda")


def test_default_providers_always_cpu_fallback():
    provs = mm.default_ort_providers()
    assert provs
    # 无论环境如何, CPU provider 必须可用
    assert "CPUExecutionProvider" in mm.available_ort_providers()


def test_torch_dtype_mapping():
    import torch
    assert mm.torch_dtype("fp32") is torch.float32
    assert mm.torch_dtype("fp16") is torch.float16
    assert mm.torch_dtype("bf16") is torch.bfloat16
    with pytest.raises(mm.LocalBackendError):
        mm.torch_dtype("int3")


def test_memory_info_has_platform():
    info = mm.memory_info()
    assert info["device"] and info["platform"] and info["python"]


# ---------------------------------------------------------------------------
# latent_formats
# ---------------------------------------------------------------------------

def test_latent_empty_shape_and_scale():
    fmt = lf.get_latent_format("sd15")
    z = fmt.empty(64, 96, batch=2)
    assert z.shape == (2, 4, 12, 8)
    assert z.dtype == np.float32
    assert np.allclose(z, 0)

    x = np.ones((1, 4, 8, 8), dtype=np.float32)
    assert np.allclose(fmt.process_out(fmt.process_in(x)), x)
    assert np.allclose(fmt.process_in(x), x * 0.18215)


def test_latent_formats_aliases_and_errors():
    assert lf.get_latent_format("SD1.5").channels == 4
    assert lf.get_latent_format("sdxl").scale_factor == pytest.approx(0.13025)
    assert lf.get_latent_format("flux").channels == 16
    with pytest.raises(mm.LocalBackendError):
        lf.get_latent_format("bogus")
    with pytest.raises(mm.LocalBackendError):
        lf.get_latent_format("sd15").empty(65, 64)  # 非 8 的倍数


def test_shape_for_matches_empty_validation():
    """shape_for 与 empty 必须同判: 否则两条 latent 生成路径对非法尺寸行为分叉。"""
    fmt = lf.get_latent_format("sd15")
    assert fmt.shape_for(64, 96, batch=2) == (2, 4, 12, 8)
    assert fmt.shape_for(64, 96, batch=2) == tuple(fmt.empty(64, 96, batch=2).shape)
    with pytest.raises(mm.LocalBackendError):
        fmt.shape_for(65, 64)
    with pytest.raises(mm.LocalBackendError):
        fmt.shape_for(0, 64)


def test_detect_latent_format():
    assert lf.detect_latent_format(4).name == "sd15"
    assert lf.detect_latent_format(4, 0.13025).name == "sdxl"
    assert lf.detect_latent_format(16, 0.3611).name == "flux"
    assert lf.detect_latent_format(16).name == "sd3"


def test_latent_preview_png():
    fmt = lf.get_latent_format("sd15")
    z = np.random.randn(1, 4, 8, 8).astype(np.float32)
    img = lf.latent_preview(z, fmt, size=(32, 32))
    assert img.mode == "RGB" and img.size == (32, 32)


# ---------------------------------------------------------------------------
# samplers
# ---------------------------------------------------------------------------

def _analytic_model(x, sigma, cond=None, **kw):
    """x0 = 0.5x + cond (线性解析模型, 便于检查数值稳定性)。"""
    if cond is None:
        return x * 0.5
    return x * 0.5 + cond


@pytest.mark.parametrize("scheduler", sp.SCHEDULER_NAMES)
def test_sigma_schedules(scheduler):
    s = sp.get_sigmas(scheduler, 8)
    assert len(s) == 9 and s[-1] == 0
    assert np.all(np.diff(s) < 0)
    assert np.all(s[:-1] > 0)


def test_sigma_denoise_shortens():
    full = sp.get_sigmas("normal", 20)
    part = sp.get_sigmas("normal", 20, denoise=0.5)
    assert len(part) < len(full) and part[-1] == 0
    with pytest.raises(mm.LocalBackendError):
        sp.get_sigmas("normal", 20, denoise=0)


def test_sigma_flow_shift():
    plain = sp.get_sigmas("normal", 5)
    shifted = sp.get_sigmas("normal", 5, shift=3.0)
    assert shifted.shape == plain.shape
    assert np.all(np.isfinite(shifted))


@pytest.mark.parametrize("name", sp.SAMPLER_NAMES)
def test_all_samplers_finite(name):
    sigmas = sp.get_sigmas("normal", 6)
    x0 = np.ones((1, 4, 8, 8), dtype=np.float32)
    out = sp.sample(_analytic_model, x0, sigmas, sampler_name=name)
    assert out.shape == x0.shape
    assert np.all(np.isfinite(out))


@pytest.mark.parametrize("name", ("euler", "heun", "ddim", "dpmpp_2m", "lms"))
def test_sampler_survives_final_zero_sigma(name):
    """最终步 sigma 归零不能把输出清零 —— 否则解出的是黑图, 而不是 x0 预测。

    回归: DPM++(2M) 曾用 ``h = log(s/s_next) if s_next > 0 else 0.0``, 最后一步
    代入 ``x = (s_next/s) * x - (exp(-h) - 1) * D`` 得 ``0 * x`` 全零。该更新的
    解析极限是 x0 预测本身 (D), 必须显式走这条支路。
    """
    sigmas = sp.get_sigmas("normal", 4)
    assert sigmas[-1] == 0
    x0 = np.ones((1, 4, 8, 8), dtype=np.float32)
    out = np.asarray(sp.sample(_analytic_model, x0, sigmas, sampler_name=name))
    assert np.all(np.isfinite(out))
    assert np.any(np.abs(out) > 1e-6), f"{name} 在最终步把输出清零了"


def test_dpmpp_2m_matches_analytic_limit():
    """x0 恒等于 x 的模型, DPM++(2M) 收敛步应原样输出 (不退化为 0)。"""
    def _identity(x, sigma, **kw):
        return np.asarray(x, dtype=np.float32)

    sigmas = sp.get_sigmas("normal", 3)
    x0 = np.full((1, 2, 4, 4), 3.0, dtype=np.float32)
    out = sp.sample(_identity, x0, sigmas, sampler_name="dpmpp_2m")
    assert np.allclose(out, 3.0, atol=1e-3)


def test_unknown_sampler_fail_closed():
    with pytest.raises(mm.LocalBackendError):
        sp.sample(_analytic_model, np.zeros((1, 1)), sp.get_sigmas("normal", 3),
                  sampler_name="bogus")


def test_cfg_blends_cond_and_uncond():
    x = np.ones((1, 1), dtype=np.float32)
    cond = np.ones((1, 1), dtype=np.float32) * 2.0
    uncond = np.zeros((1, 1), dtype=np.float32)
    fn = sp.cfg_model_fn(_analytic_model, cond, uncond, cfg_scale=7.0)
    out = fn(x, 1.0)
    # uncond + 7*(cond-uncond); 模型返回 x*0.5+cond → cond 分支 2.5, uncond 0.5
    assert out == pytest.approx(0.5 + 7.0 * (2.5 - 0.5))


def test_cfg_scale_one_skips_uncond():
    x = np.ones((1, 1), dtype=np.float32)
    cond = np.ones((1, 1), dtype=np.float32)
    fn = sp.cfg_model_fn(_analytic_model, cond, None, cfg_scale=7.0)
    # 只有 cond 分支: x*0.5 + cond = 0.5 + 1 = 1.5
    assert fn(x, 1.0) == pytest.approx(1.5)


def test_sample_with_cfg_runs():
    sigmas = sp.get_sigmas("normal", 4)
    x = np.ones((1, 1), dtype=np.float32)
    cond = np.ones((1, 1), dtype=np.float32)
    uncond = np.zeros((1, 1), dtype=np.float32)
    out = sp.sample_with_cfg(_analytic_model, x, sigmas, cond=cond,
                             uncond=uncond, cfg_scale=3.0)
    assert np.isfinite(out).all()


# ---------------------------------------------------------------------------
# conditions
# ---------------------------------------------------------------------------

def test_conditioning_concat_and_len():
    a = cond_mod.Conditioning.from_tensor(np.ones((1, 2)), label="a")
    b = cond_mod.Conditioning.from_tensor(np.zeros((1, 2)), label="b")
    c = a + b
    assert len(c) == 2 and len(a) == 1
    assert c.to_dict()[0]["label"] == "a"


def test_conditioning_combine_and_average():
    a = cond_mod.Conditioning.from_tensor(np.ones((1, 2)))
    b = cond_mod.Conditioning.from_tensor(np.zeros((1, 2)))
    mixed = a.combine(b, 0.25)
    assert np.allclose(mixed.tensor(), 0.75)
    avg = a.average([b])
    assert np.allclose(avg.tensor(), 0.5)


def test_conditioning_area_and_timestep():
    c = cond_mod.Conditioning.from_tensor(np.ones((1, 2)))
    area = c.set_area(64, 32, 8, 4).set_timestep_range(0.1, 0.9)
    meta = area.meta()
    assert meta["area"] == (64, 32) and meta["area_x"] == 8
    assert meta["start_percent"] == 0.1 and meta["end_percent"] == 0.9
    with pytest.raises(mm.LocalBackendError):
        c.set_timestep_range(0.8, 0.2)


def test_conditioning_select_at_timestep_window():
    """标注过时间窗的 entry 只在进度落入窗口时生效 —— 分段提示词的关键。"""
    early = cond_mod.Conditioning.from_tensor(np.full((1, 2), 1.0), label="early")
    late = cond_mod.Conditioning.from_tensor(np.full((1, 2), 0.0), label="late")
    # 前 60% 用 early, 后 40% 用 late; 无标注 entry 始终生效。
    early_win = early.set_timestep_range(0.0, 0.6)
    late_win = late.set_timestep_range(0.6, 1.0)
    both = early_win + late_win
    at_early = both.select_at(0.3)
    assert len(at_early) == 1 and np.allclose(at_early.tensor(), 1.0)
    at_late = both.select_at(0.9)
    assert len(at_late) == 1 and np.allclose(at_late.tensor(), 0.0)
    # 无任何标注 → 原样返回, 不改变混合语义。
    plain = cond_mod.Conditioning.from_tensor(np.full((1, 2), 0.5)) + \
        cond_mod.Conditioning.from_tensor(np.full((1, 2), 0.7))
    assert plain.select_at(0.5) is plain
    assert len(plain.select_at(0.5)) == 2


def test_cfg_model_fn_switches_condition_by_progress():
    """CFG 合成器必须按采样进度切换 cond —— 否则分段提示词是虚假能力。"""
    def model_fn(x, sigma, cond=None, **kw):
        # 每个 batch 样本乘自己的 cond 值 (真实后端按 batch 拆分 cond/uncond)。
        c = np.asarray(cond).reshape(-1)
        return np.asarray(x, dtype=np.float32) * c[:, None]

    early = cond_mod.Conditioning.from_tensor(np.full((1, 1), 2.0), label="early")
    late = cond_mod.Conditioning.from_tensor(np.full((1, 1), 0.5), label="late")
    staged = early.set_timestep_range(0.0, 0.5) + late.set_timestep_range(0.5, 1.0)
    uncond = np.zeros((1, 1), dtype=np.float32)

    fn = sp.cfg_model_fn(model_fn, staged.tensor(), uncond, cfg_scale=2.0,
                         cond_conding=staged, sigma_max=1.0)
    x = np.ones((1, 1), dtype=np.float32)
    # sigma=0.9 → 进度 0.1 → early (cond=2) → 2 * (2*x - 0*x) = 4x
    out_early = fn(x, 0.9)
    # sigma=0.1 → 进度 0.9 → late (cond=0.5) → 2 * (0.5*x - 0*x) = 1x
    out_late = fn(x, 0.1)
    assert np.allclose(out_early, 4.0, atol=1e-5), out_early
    assert np.allclose(out_late, 1.0, atol=1e-5), out_late


def test_cfg_model_fn_switches_uncond_by_progress():
    """分段可自带负向: 该段生效时 CFG 基准用段负向, 而非全局 uncond。

    回归: 每段 negative 此前被静默丢弃 (只消费了正条件), 用户给分段配了
    负向却毫无作用。
    """
    def model_fn(x, sigma, cond=None, **kw):
        c = np.asarray(cond).reshape(-1)
        return np.asarray(x, dtype=np.float32) * c[:, None]

    # early 段: 正 2.0, 负 -1.0 → u + 2*(c-u) = -1 + 2*(2-(-1)) = 5x
    # late 段: 正 2.0, 负 1.0 → u + 2*(c-u) = 1 + 2*(2-1) = 3x
    # 两段负向均与全局 uncond (0.0) 不同 —— 测试才真正区分「用段 negative」
    # 与「误用全局 uncond」两种实现。
    early_cond = cond_mod.Conditioning.from_tensor(
        np.full((1, 1), 2.0), label="early")
    early_cond.entries[0][1]["negative"] = np.full(
        (1, 1), -1.0, dtype=np.float32)
    early_cond = early_cond.set_timestep_range(0.0, 0.5)
    late_cond = cond_mod.Conditioning.from_tensor(
        np.full((1, 1), 2.0), label="late")
    late_cond.entries[0][1]["negative"] = np.ones((1, 1), dtype=np.float32)
    late_cond = late_cond.set_timestep_range(0.5, 1.0)
    staged = early_cond + late_cond

    global_uncond = np.zeros((1, 1), dtype=np.float32)
    fn = sp.cfg_model_fn(model_fn, staged.tensor(), global_uncond, cfg_scale=2.0,
                         cond_conding=staged, sigma_max=1.0)
    x = np.ones((1, 1), dtype=np.float32)
    # sigma=0.9 → 进度 0.1 → early (neg=-1) → -1 + 2*(2+1) = 5x
    out_early = fn(x, 0.9)
    # sigma=0.1 → 进度 0.9 → late (neg=1) → 1 + 2*(2-1) = 3x
    out_late = fn(x, 0.1)
    assert np.allclose(out_early, 5.0, atol=1e-5), out_early
    assert np.allclose(out_late, 3.0, atol=1e-5), out_late


def test_conditioning_shape_mismatch_fail_closed():
    a = cond_mod.Conditioning.from_tensor(np.ones((1, 2)))
    b = cond_mod.Conditioning.from_tensor(np.ones((1, 3)))
    with pytest.raises(mm.LocalBackendError):
        a.combine(b)


def test_conditioning_empty_fail_closed():
    with pytest.raises(mm.LocalBackendError):
        cond_mod.Conditioning.empty().tensor()
