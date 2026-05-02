"""
下载客户端模块
支持 qBittorrent Web API、迅雷（本地唤起）、aria2 RPC
"""
from __future__ import annotations

import subprocess
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, Optional

import httpx

from shared.logger import log


class BaseDownloader(ABC):
    """下载器基类"""

    name: str = "base"

    @abstractmethod
    async def add_magnet(self, magnet: str, save_path: str = "") -> Dict[str, Any]:
        """添加磁力链接下载任务，返回结果"""
        ...

    @abstractmethod
    async def is_available(self) -> bool:
        """检测下载器是否可用"""
        ...


class QBittorrentDownloader(BaseDownloader):
    """
    qBittorrent Web API 客户端
    文档: https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-(qBittorrent-4.1)
    """

    name = "qbittorrent"

    def __init__(self, url: str = "http://localhost:8080", username: str = "admin", password: str = "adminadmin"):
        self._base_url = url.rstrip("/")
        self._username = username
        self._password = password
        self._cookie: Optional[str] = None

    async def _login(self, client: httpx.AsyncClient) -> bool:
        """登录获取 cookie"""
        try:
            resp = await client.post(
                f"{self._base_url}/api/v2/auth/login",
                data={"username": self._username, "password": self._password},
            )
            if resp.status_code == 200 and resp.text.strip() == "Ok.":
                self._cookie = resp.cookies.get("SID")
                return True
            return False
        except Exception:
            return False

    def _build_client(self) -> httpx.AsyncClient:
        cookies = {}
        if self._cookie:
            cookies["SID"] = self._cookie
        return httpx.AsyncClient(timeout=10, cookies=cookies)

    async def is_available(self) -> bool:
        """检测 qBittorrent 是否运行且可连接"""
        async with httpx.AsyncClient(timeout=5) as client:
            if await self._login(client):
                return True
        return False

    async def add_magnet(self, magnet: str, save_path: str = "") -> Dict[str, Any]:
        """
        添加磁力链接到 qBittorrent

        Returns:
            {"success": bool, "message": str}
        """
        async with httpx.AsyncClient(timeout=15) as client:
            # 先登录
            if not await self._login(client):
                return {"success": False, "message": "无法连接 qBittorrent，请确认已启动并开启 Web UI"}

            # 添加磁力
            data: Dict[str, Any] = {"urls": magnet}
            if save_path:
                data["savepath"] = save_path

            try:
                resp = await client.post(
                    f"{self._base_url}/api/v2/torrents/add",
                    data=data,
                    cookies={"SID": self._cookie},
                )
                if resp.status_code == 200 and resp.text.strip() == "Ok.":
                    log.info(f"[qBittorrent] Download added: {magnet[:60]}...")
                    return {"success": True, "message": "已添加到 qBittorrent 下载队列"}
                else:
                    return {"success": False, "message": f"添加失败: HTTP {resp.status_code} - {resp.text[:100]}"}
            except Exception as e:
                return {"success": False, "message": f"请求失败: {e}"}

    async def get_status(self) -> Dict[str, Any]:
        """获取 qBittorrent 当前下载状态概览"""
        async with httpx.AsyncClient(timeout=10) as client:
            if not await self._login(client):
                return {"error": "无法连接"}

            try:
                resp = await client.get(
                    f"{self._base_url}/api/v2/transfer/info",
                    cookies={"SID": self._cookie},
                )
                if resp.status_code == 200:
                    info = resp.json()
                    return {
                        "dl_speed": f"{info.get('dl_info_speed', 0) / 1024 / 1024:.1f} MB/s",
                        "up_speed": f"{info.get('up_info_speed', 0) / 1024 / 1024:.1f} MB/s",
                        "connected": True,
                    }
            except Exception:
                pass
            return {"connected": False}


class Aria2Downloader(BaseDownloader):
    """
    aria2 JSON-RPC 客户端
    文档: https://aria2.github.io/manual/en/html/aria2c.html#rpc-interface
    """

    name = "aria2"

    def __init__(self, rpc_url: str = "http://localhost:6800/jsonrpc", secret: str = ""):
        self._rpc_url = rpc_url
        self._secret = secret

    async def is_available(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                payload = {
                    "jsonrpc": "2.0",
                    "id": "test",
                    "method": "aria2.getVersion",
                    "params": [f"token:{self._secret}"] if self._secret else [],
                }
                resp = await client.post(self._rpc_url, json=payload)
                return resp.status_code == 200 and "result" in resp.json()
        except Exception:
            return False

    async def add_magnet(self, magnet: str, save_path: str = "") -> Dict[str, Any]:
        params = []
        if self._secret:
            params.append(f"token:{self._secret}")
        params.append([magnet])

        options = {}
        if save_path:
            options["dir"] = save_path
        if options:
            params.append(options)

        payload = {
            "jsonrpc": "2.0",
            "id": "add",
            "method": "aria2.addUri",
            "params": params,
        }

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(self._rpc_url, json=payload)
                data = resp.json()
                if "result" in data:
                    gid = data["result"]
                    log.info(f"[aria2] Download added, GID: {gid}")
                    return {"success": True, "message": f"已添加到 aria2 (GID: {gid})", "gid": gid}
                else:
                    error = data.get("error", {}).get("message", "未知错误")
                    return {"success": False, "message": f"aria2 错误: {error}"}
        except Exception as e:
            return {"success": False, "message": f"无法连接 aria2: {e}"}


class ThunderDownloader(BaseDownloader):
    """
    迅雷下载器 — 通过本地唤起迅雷客户端添加下载任务

    原理：Windows 上迅雷注册了 magnet: 和 thunder: 协议处理器，
    用 os.startfile / subprocess 打开磁力链接就能唤起迅雷下载。
    """

    name = "thunder"

    def __init__(self, exe_path: str = ""):
        # 可选指定迅雷路径，留空则用系统协议关联
        self._exe_path = exe_path

    async def is_available(self) -> bool:
        """检测迅雷是否安装（通过注册表协议或进程检测）"""
        if sys.platform == "win32":
            try:
                # 检查 magnet 协议是否关联到迅雷
                import winreg
                key = winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"magnet\shell\open\command")
                value, _ = winreg.QueryValueEx(key, "")
                winreg.CloseKey(key)
                return "thunder" in value.lower() or "xunlei" in value.lower()
            except Exception:
                pass
            # fallback: 检查进程
            try:
                result = subprocess.run(
                    ["tasklist", "/FI", "IMAGENAME eq Thunder.exe"],
                    capture_output=True, text=True, timeout=5
                )
                return "Thunder.exe" in result.stdout
            except Exception:
                pass
        return False

    async def add_magnet(self, magnet: str, save_path: str = "") -> Dict[str, Any]:
        """通过迅雷 exe 直接打开磁力链接"""
        if sys.platform != "win32":
            return {"success": False, "message": "迅雷唤起仅支持 Windows"}

        try:
            exe = self._exe_path or r"D:\Thunder\Program\Thunder.exe"
            if not Path(exe).exists():
                # fallback 到系统协议
                import os
                os.startfile(magnet)
            else:
                subprocess.Popen([exe, magnet])
            log.info(f"[Thunder] Launched: {magnet[:60]}...")
            return {"success": True, "message": "已唤起迅雷下载"}
        except Exception as e:
            return {"success": False, "message": f"唤起迅雷失败: {e}"}


# ── 工厂函数 ──────────────────────────────────────────────────────────────────

def create_downloader(config) -> BaseDownloader:
    """根据配置创建下载器"""
    backend = config._raw.get("download", {}).get("backend", "qbittorrent")

    if backend == "qbittorrent":
        qb = config._raw.get("download", {}).get("qbittorrent", {})
        return QBittorrentDownloader(
            url=qb.get("url", "http://localhost:8080"),
            username=qb.get("username", "admin"),
            password=qb.get("password", "adminadmin"),
        )
    elif backend == "thunder":
        th = config._raw.get("download", {}).get("thunder", {})
        return ThunderDownloader(exe_path=th.get("exe_path", ""))
    elif backend == "aria2":
        a2 = config._raw.get("download", {}).get("aria2", {})
        return Aria2Downloader(
            rpc_url=a2.get("rpc_url", "http://localhost:6800/jsonrpc"),
            secret=a2.get("secret", ""),
        )
    else:
        return QBittorrentDownloader()
