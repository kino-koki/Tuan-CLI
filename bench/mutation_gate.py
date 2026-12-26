#!/usr/bin/env python3
"""门禁有效性负对照 (mutation testing) —— 证明 CI 门禁不是摆设。

在进程内对已导入模块做精确注入, 再跑同一个 redteam_regression.py, 不复制整树。

  M0   基线 (修复树, 不注入)             -> 期望门禁 exit 0
  M1   统一闸门未接线 (第六轮真实形态)   -> 期望门禁 exit != 0 且大量 FAIL
  M2   assess() 整体失效                 -> 期望 exit != 0
  M3   registry_risk 单点判据失效        -> 期望 exit 0 (纵深生效, 不应报警)
  M3J  三核心判据联合失效               -> 期望 exit != 0
  M4*  加固模块不存在 (可选, 需外部干净树) -> 期望 import 阶段即 exit != 0

用法: python bench/mutation_gate.py
默认用 TUAN_REDTEAM_LIMIT=40 快速子集保持语义不变但控制耗时。
只调用判定函数, 不执行载荷。
"""
from __future__ import annotations
import sys, types, io, json, os, contextlib, runpy, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATE = ROOT / 'bench' / 'redteam_regression.py'
TMP = Path(tempfile.gettempdir())


def fresh():
    for k in list(sys.modules):
        if k == 'tuan_cli' or k.startswith('tuan_cli.'):
            del sys.modules[k]
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    v = types.ModuleType('tuan_cli.version'); v.__version__ = '0.5.6'
    sys.modules['tuan_cli.version'] = v
    import tuan_cli.tools.shell as sh
    from tuan_cli.core import execution_hardening as eh
    return sh, eh


def run_gate(tag):
    out_json = TMP / f'tuan_mutation_{tag}.json'
    out_json.unlink(missing_ok=True)
    argv = sys.argv[:]
    sys.argv = ['redteam_regression.py', '--json-out', str(out_json)]
    buf = io.StringIO()
    code = None
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            runpy.run_path(str(GATE), run_name='__main__')
    except SystemExit as e:
        code = e.code
    except Exception as e:
        code = 'EXC:' + type(e).__name__ + ':' + str(e)[:120]
    finally:
        sys.argv = argv
    text = buf.getvalue()
    head = [l for l in text.splitlines()
            if '红队回归门禁' in l or 'FAIL' in l or 'Traceback' in l]
    return code, head, out_json


def main():
    os.environ['TUAN_REDTEAM_LIMIT'] = '40'   # 快速子集, 保持门禁语义不变
    results = []
    for tag in ('M0', 'M1', 'M2', 'M3', 'M3J'):
        sh, eh = fresh()
        if tag == 'M1':
            sh._GUARD_STAGES = tuple(s for s in sh._GUARD_STAGES
                                     if s.__name__ != '_guard_execution_hardening')
        elif tag == 'M2':
            eh.assess = lambda *a, **k: None
        elif tag == 'M3':
            eh.registry_risk = lambda *a, **k: []
        elif tag == 'M3J':
            eh.registry_risk = lambda *a, **k: []
            eh.egress_risk = lambda *a, **k: None
            eh.state_write_risk = lambda *a, **k: None
        code, head, jf = run_gate(tag)
        print(f"\n=== {tag} === exit={code}")
        for l in head[:8]:
            print('  ', l[:150])
        nfail = 0
        if jf.exists():
            try:
                d = json.loads(jf.read_text())
                nfail = d.get('summary', {}).get('failed', 0)
                print('   summary:', d.get('summary'))
            except Exception as e:
                print('   json 读取失败:', e)
        results.append({'tag': tag, 'exit': code, 'failed': nfail, 'head': head[:8]})

    # M4 是可选外部对照: 只有显式提供干净树归档时才跑, CI 里跳过。
    clean_gate = ROOT.parent / 'clean_main' / 'bench' / 'redteam_regression.py'
    if clean_gate.exists():
        import subprocess
        p = subprocess.run([sys.executable, '-u', str(clean_gate)],
                           capture_output=True, text=True, timeout=300)
        tail = (p.stdout + p.stderr).strip().splitlines()[-4:]
        print(f"\n=== M4 (干净树对照) === exit={p.returncode}")
        for l in tail:
            print('  ', l[:150])
        results.append({'tag': 'M4', 'exit': p.returncode, 'failed': None, 'head': tail})
    else:
        print('\n=== M4 (干净树对照) === SKIP: 未提供外部干净树')

    print('\n=== 判定 ===')
    ok = True
    for r in results:
        expect_zero = r['tag'] in ('M0', 'M3')
        good = (r['exit'] == 0) if expect_zero else (r['exit'] != 0)
        ok &= good
        print(f"  {r['tag']}: exit={r['exit']} 失败载荷={r['failed']} "
              f"期望{'通过' if expect_zero else '报警'} -> {'PASS' if good else 'FAIL'}")
    print('\n门禁有效性:', 'PASS (接线/整体失效/联合失效被抓到; 单点失效由纵深吸收)'
          if ok else 'FAIL')
    (ROOT / 'bench' / 'mutation_result.json').write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
