"""代码智能层 (B7): LSP client / 插件 LSP 声明 / 符号导航 / 深审信任门控。

纯 Python 零外部依赖; LSP 走 stdio JSON-RPC (Content-Length 帧),
进程创建复用 ``core.proc.popen_new_session`` (受 child_guard 统一覆盖),
不新开子进程出口、不联网、不悄悄执行插件声明的命令 (需显式 start)。
"""
from .lsp_client import LspClient, encode_frame, decode_frames
from .plugin_lsp import build_client, list_plugin_lsp, lsp_spec_from_manifest
from .symbols import SymbolIndex, fallback_from_source
from .ultrareview import ultrareview

__all__ = ["LspClient", "encode_frame", "decode_frames", "build_client",
           "list_plugin_lsp", "lsp_spec_from_manifest", "SymbolIndex",
           "fallback_from_source", "ultrareview"]
