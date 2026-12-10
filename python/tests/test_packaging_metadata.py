"""R008-BF019: 打包元数据契约 —— websockets>=14,<17 与 Python 3.10 支持.

三个场景(任务包 test_tasks, 只读验证, 不发网络):
  1. Python 3.10 可解析依赖 —— pyproject 声明与已装 websockets 元数据的
     specifier 交集运算(本机无 3.10 解释器, 按 contract 分层证据验证
     "可解析性"主张: 声明交集 + 离线锚点);
  2. 当前版本 clean env 可安装 —— 安装态服务器 API 可导入 + 项目版本断言
     (clean venv 的 pip 安装 smoke 命令与输出见
     .dev-flow/R008/evidence/R008-BF019.md);
  3. 依赖包元数据包含 websockets 版本 —— 已安装发行版 METADATA 的
     Requires-Dist 断言.

设计锚点: 后端设计 .dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md
第 160 行 —— websockets 16.1 为最后支持 Python 3.10 的版本, 故上界 <17。
"""
from __future__ import annotations

import importlib.metadata as importlib_metadata
from pathlib import Path

import tomllib
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

PYPROJECT_PATH = Path(__file__).resolve().parent.parent / "pyproject.toml"
PROJECT_DIST_NAME = "debug-control-plane"
EXPECTED_WEBSOCKETS_DECL = "websockets>=14,<17"
# 上游最后支持 Python 3.10 的 websockets 版本(后端设计第 160 行)
LAST_PY310_WEBSOCKETS = "16.1"


def _pyproject() -> dict:
    with PYPROJECT_PATH.open("rb") as fp:
        return tomllib.load(fp)


def _declared_dependencies() -> list[str]:
    return _pyproject()["project"]["dependencies"]


def _requires_dist_lines() -> list[str]:
    metadata = importlib_metadata.metadata(PROJECT_DIST_NAME)
    return metadata.get_all("Requires-Dist") or []


def _websockets_requirement() -> Requirement:
    """已安装发行版 METADATA 中唯一一条 websockets Requires-Dist."""
    lines = [ln for ln in _requires_dist_lines() if Requirement(ln).name == "websockets"]
    assert len(lines) == 1, f"websockets Requires-Dist 应恰好一条, 实际: {lines}"
    return Requirement(lines[0])


# ---------- 场景 1: Python 3.10 可解析依赖(声明交集 + 离线锚点) ----------


def test_requires_python_floor_is_310():
    """requires-python 下界保持 >=3.10(与 websockets <17 上界的依据同源)."""
    assert _pyproject()["project"]["requires-python"] == ">=3.10"


def test_declares_websockets_range_exactly_once():
    """[project].dependencies 精确包含 websockets>=14,<17 且零重复."""
    deps = _declared_dependencies()
    assert EXPECTED_WEBSOCKETS_DECL in deps
    entries = [d for d in deps if Requirement(d).name == "websockets"]
    assert len(entries) == 1, f"websockets 依赖重复声明: {entries}"


def test_websockets_upper_bound_keeps_last_py310_release_resolvable():
    """声明交集运算: >=14,<17 容纳 16.1(最后支持 3.10 的上游版本)并排除 17.0.

    上界语义: 17.x 不再支持 Python 3.10(后端设计第 160 行), 放宽上界
    即破坏 requires-python >=3.10 的可解析性主张。
    """
    spec = SpecifierSet(">=14,<17")
    assert spec.contains("14.0")
    assert spec.contains(LAST_PY310_WEBSOCKETS)
    assert not spec.contains("13.9")
    assert not spec.contains("17.0")


def test_installed_websockets_supports_python_310_offline_anchor():
    """离线锚点: 已装 websockets(如 16.1.1)落在声明范围内且其
    dist-info Requires-Python 覆盖 3.10(纯本地元数据, 不发网络)."""
    dist = importlib_metadata.distribution("websockets")
    installed = dist.version
    assert SpecifierSet(">=14,<17").contains(installed), installed
    py_req = dist.metadata["Requires-Python"]
    assert py_req, "websockets dist-info 缺 Requires-Python"
    assert SpecifierSet(py_req).contains("3.10"), py_req
    # 负向边界: 上游声明的 Python 下界不得低于项目 requires-python 下界
    assert not SpecifierSet(py_req).contains("3.9")


# ---------- 场景 2: 当前版本 clean env 可安装(unit 侧证) ----------


def test_installed_project_version_is_current():
    """安装态发行版版本 == 当前项目版本(clean venv 安装的 unit 侧证)."""
    from debug_control_plane import __version__

    assert importlib_metadata.version(PROJECT_DIST_NAME) == __version__ == _pyproject()["project"]["version"]


def test_server_apis_importable_from_install():
    """安装后服务器 API 可导入: hub.server / mcp_plane.server 均含 main 入口."""
    import debug_control_plane.hub.server as hub_server
    import debug_control_plane.mcp_plane.server as mcp_server

    assert hasattr(hub_server, "main")
    assert hasattr(mcp_server, "main")


# ---------- 场景 3: 依赖包元数据包含 websockets 版本范围 ----------


def test_requires_dist_carries_websockets_range():
    """METADATA Requires-Dist 的 websockets 行同时含 >=14 与 <17.

    setuptools 会规范化 specifier 顺序(如 "websockets<17,>=14"),
    故断言语义标记而非字节序。
    """
    req = _websockets_requirement()
    spec_str = str(req.specifier)
    assert ">=14" in spec_str, spec_str
    assert "<17" in spec_str, spec_str
    assert req.specifier.contains("16.1.1")
    assert not req.specifier.contains("17.0")


def test_declared_range_and_installed_metadata_range_agree():
    """pyproject 声明与安装态 METADATA 的范围行为逐点一致(防漂移)."""
    declared = Requirement(EXPECTED_WEBSOCKETS_DECL)
    installed = _websockets_requirement()
    for probe in ("14.0", "16.1", "16.1.1", "16.9"):
        assert declared.specifier.contains(probe) == installed.specifier.contains(probe), probe
    for probe in ("13.9", "17.0"):
        assert not declared.specifier.contains(probe), probe
        assert not installed.specifier.contains(probe), probe
