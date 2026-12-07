"""MCP 客户端：后台一条事件循环线程，对同步代码暴露阻塞接口。

agent 的 React 循环是同步的，MCP SDK 是 async 的。两边的桥接只在这一个文件里，
loop.py 只认识 execute_tool，不知道底下是本地函数还是一个 stdio 子进程。
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import os
import threading
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class McpTimeoutError(RuntimeError):
    """调用超时：server 没在约定时间内返回，通常意味着它已经卡死或退出"""


class McpCallError(RuntimeError):
    """调用失败：进程挂了、协议错、参数校验失败等"""


@dataclass
class ServerSpec:
    """一个 MCP server 的启动参数，对应 .mcp.json 里 mcpServers 的一条"""
    name: str
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None


class McpSession:
    """持有所有 server 的连接：生命周期和进程一致。"""

    def __init__(self, specs: list[ServerSpec], call_timeout: float = 15.0) -> None:
        self._specs = specs
        self._call_timeout = call_timeout  # 单次调用硬超时
        self._loop = asyncio.new_event_loop()  # 后台线程的事件循环
        self._thread = threading.Thread(target=self._run_loop, daemon=True)  # 创建守护线程，start()时执行run_loop
        self._queue: asyncio.Queue | None = None  # 跨线程派活
        self._ready = threading.Event()  # 握手
        self._sessions: dict[str, ClientSession] = {}
        self._error: Exception | None = None
        self._closed = False

    # ---------------- 后台线程 ----------------
    def start(self) -> "McpSession":
        self._thread.start()

        # 等握手完成再返回，否则第一次 list_tools 会撞上空会话
        if not self._ready.wait(timeout=30):
            raise RuntimeError("MCP server 启动超时")
        if self._error is not None:
            raise RuntimeError(f"MCP 连接失败：{self._error}")
        return self

    def _run_loop(self) -> None:
        # anyio/mcp 的连接和调用必须在同一条事件循环、同一个任务里，
        # 所以整段逻辑塞进一个常驻协程，外面用队列给它派活
        asyncio.set_event_loop(self._loop)  # 将这条循环登记为当前线程的当前事件循环
        self._loop.run_until_complete(self._main())  # 阻塞本线程，跑_main()协程直到结束
        self._loop.close()  # 关闭循环，释放其内部资源

    async def _main(self) -> None:
        self._queue = asyncio.Queue()
        try:
            # 上下文对话和连接放在栈下管理
            async with AsyncExitStack() as stack:
                # 遍历 server 启动配置
                for spec in self._specs:
                    params = StdioServerParameters(
                        command=spec.command,
                        args=list(spec.args),
                        # 不显式传环境会丢掉 PATH，venv 里的 python 就起不来
                        env={**os.environ, **spec.env},  # 合并当前进程 和 该 server 的额外环境变量
                        cwd=spec.cwd,
                    )
                    read, write = await stack.enter_async_context(stdio_client(params))  # 拉起子进程，返回读写流
                    session = await stack.enter_async_context(ClientSession(read, write))

                    # initialize + initialized 两次握手 并设置握手超时，避免装死 server 卡死启动
                    await asyncio.wait_for(session.initialize(), timeout=30)
                    self._sessions[spec.name] = session

                self._ready.set()  # 唤醒主线程 start()

                while True:
                    # 从队列中获取 协程函数、送结果回主线程、调用coro_fn要展开的参数
                    coro_fn, fut, args = await self._queue.get()
                    if coro_fn is None:  # 退出信号
                        fut.set_result(None)
                        break
                    try:
                        # 在后台线程的循环里执行协程，把结果塞回 future 交给主线程
                        fut.set_result(await coro_fn(*args))
                    except Exception as e:  # noqa: BLE001
                        fut.set_exception(e)
        except Exception as e:  # noqa: BLE001
            # 连不上时把错误带回主线程，而不是让调用方一直等队列
            self._error = e
            self._ready.set()

    # ---------------- 同步桥 ----------------
    def _submit(self, coro_fn, *args) -> Any:
        """主线程调用它，后台线程干活，结果通过 Future 交回"""

        # 后台线程已挂
        if self._error is not None:
            raise McpCallError(f"MCP 连接失败：{self._error}")

        # 阻塞主线程，直到后台线程返回结果
        fut: concurrent.futures.Future = concurrent.futures.Future()
        # 非阻塞往队列塞元素，线程安全
        self._loop.call_soon_threadsafe(self._queue.put_nowait, (coro_fn, fut, args))
        return fut.result(timeout=self._call_timeout + 5)  # 多等 5s，把超时判定留给 _call 里面的 wait_for，让报错更准确

    async def _list_all(self):
        """汇总所有 server 的工具清单，返回[(server 名，工具对象),...]"""

        out = []
        for name, session in self._sessions.items():
            result = await session.list_tools()
            out.extend((name, tool) for tool in result.tools)
        return out

    async def _call(self, server: str, tool: str, args: dict):
        """在指定 server 上调用一个工具，返回 SDK 的 CallToolResult"""
        session = self._sessions.get(server)
        if session is None:
            raise McpCallError(f"server {server} 未连接")

        try:
            # 单次调用硬超时：server 卡死时不能把 agent 一直挂住
            return await asyncio.wait_for(session.call_tool(tool, args), timeout=self._call_timeout)
        except asyncio.TimeoutError as e:
            raise McpTimeoutError(f"超过 {self._call_timeout:g} 秒没有返回") from e
        except Exception as e:  # noqa: BLE001
            raise McpCallError(str(e)) from e

    def list_all_tools(self) -> list[tuple[str, Any]]:
        """同步拿到所有 server 的工具清单"""
        return self._submit(self._list_all)

    def call_tool(self, server: str, tool: str, args: dict):
        """同步调用某个 server 上的某个工具"""
        return self._submit(self._call, server, tool, args)

    def close(self) -> None:
        if self._closed or self._error is not None:
            return
        self._closed = True
        try:
            self._submit(None)  # 让常驻协程跳出 while，AsyncExitStack 负责关子进程
        finally:
            self._thread.join(timeout=10)
