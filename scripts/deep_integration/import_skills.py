"""深度融入 - 从 ZCode / CodeArts Agent / Coze 导入技能到 Tuan-CLI。

从以下来源发现并导入 SKILL.md 技能:
- ZCode:  G:\\ZCODE\\resources\\glm\\packages\\*\\skills\\**\\SKILL.md
- CodeArts Agent: F:\\CodeArts Agent\\resources\\app\\extensions\\vscode-codebot\\skills\\**\\SKILL.md
- Coze:  H:\\Coze\\versions\\1.1.46\\resources\\ (无 SKILL.md, 能力经 MCP/原生二进制体现)

使用 Tuan-CLI 的 SkillManager.import_skill 将每个技能复制到用户级 skills/。
"""

from __future__ import annotations

import sys
from pathlib import Path

# 确保能导入 tuan_cli (scripts/deep_integration -> 上级 -> 上级 -> 工作区根)
WORKSPACE = Path(__file__).resolve().parent.parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

# Tuan-CLI 主目录 (用户级技能库)
TUAN_HOME = Path.home() / ".tuan"

# 来源目录
ZCODE_PACKAGES = Path("G:/ZCODE/resources/glm/packages")
CODEARTS_SKILLS = Path("F:/CodeArts Agent/resources/app/extensions/vscode-codebot/skills")
COZE_RESOURCES = Path("H:/Coze/versions/1.1.46/resources")


def discover_zcode_skills() -> list[Path]:
    """发现 ZCode 所有 SKILL.md 文件。"""
    if not ZCODE_PACKAGES.is_dir():
        return []
    return sorted(ZCODE_PACKAGES.rglob("SKILL.md"))


def discover_codearts_skills() -> list[Path]:
    """发现 CodeArts Agent 所有 SKILL.md 文件。"""
    if not CODEARTS_SKILLS.is_dir():
        return []
    return sorted(CODEARTS_SKILLS.rglob("SKILL.md"))


def import_skills(manager, skill_files: list[Path], source: str) -> dict:
    """导入一批技能到 Tuan-CLI SkillManager。"""
    result = {"imported": [], "skipped": [], "errors": []}
    for skill_md in skill_files:
        try:
            imported = manager.import_skill(skill_md)
            if imported is not None:
                result["imported"].append(imported.name)
            else:
                result["skipped"].append(str(skill_md))
        except Exception as exc:  # noqa: BLE001
            result["errors"].append(f"{skill_md.name}: {exc}")
    return result


def main() -> None:
    """主入口: 发现并导入所有技能。"""
    print("=" * 60)
    print("深度融入: 从 ZCode / CodeArts Agent 导入技能")
    print("=" * 60)

    # 初始化 SkillManager
    try:
        from tuan_cli.skills.manager import SkillManager

        manager = SkillManager(home=TUAN_HOME)
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 无法初始化 SkillManager: {exc}")
        return

    # 1. ZCode 技能
    zcode_files = discover_zcode_skills()
    print(f"\n[ZCode] 发现 {len(zcode_files)} 个 SKILL.md")
    zcode_result = import_skills(manager, zcode_files, "zcode")
    print(f"  已导入: {len(zcode_result['imported'])}")
    for name in zcode_result["imported"][:10]:
        print(f"    + {name}")
    if len(zcode_result["imported"]) > 10:
        print(f"    ... (+{len(zcode_result['imported']) - 10} more)")
    if zcode_result["errors"]:
        print(f"  错误: {len(zcode_result['errors'])}")
        for e in zcode_result["errors"][:5]:
            print(f"    ! {e}")

    # 2. CodeArts Agent 技能
    codearts_files = discover_codearts_skills()
    print(f"\n[CodeArts Agent] 发现 {len(codearts_files)} 个 SKILL.md")
    codearts_result = import_skills(manager, codearts_files, "codearts")
    print(f"  已导入: {len(codearts_result['imported'])}")
    for name in codearts_result["imported"][:10]:
        print(f"    + {name}")
    if len(codearts_result["imported"]) > 10:
        print(f"    ... (+{len(codearts_result['imported']) - 10} more)")
    if codearts_result["errors"]:
        print(f"  错误: {len(codearts_result['errors'])}")
        for e in codearts_result["errors"][:5]:
            print(f"    ! {e}")

    # 3. 汇总
    total_imported = len(zcode_result["imported"]) + len(codearts_result["imported"])
    total_skipped = len(zcode_result["skipped"]) + len(codearts_result["skipped"])
    total_errors = len(zcode_result["errors"]) + len(codearts_result["errors"])
    print(f"\n{'=' * 60}")
    print(f"总计: 导入 {total_imported} 个技能, 跳过 {total_skipped}, 错误 {total_errors}")
    print(f"技能库位置: {TUAN_HOME / 'skills'}")
    print("=" * 60)

    # 列出所有导入后的技能
    all_skills = manager.list_all()
    print(f"\n当前 Tuan-CLI 技能库总数: {len(all_skills)}")
    for s in all_skills:
        print(f"  - {s.name}")


if __name__ == "__main__":
    main()
