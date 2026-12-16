"""本地 LLM 健康检测模块：检测 LM Studio / LLM 等本地 LLM 服务状态，支持自动重连。

功能：
1. 快速检测本地 LLM 服务是否在线
2. 检测指定模型是否可用
3. 连接失败时自动重试
4. 提供降级状态管理（记录最近一次失败时间）
5. 兼容 LM Studio (端口 1234) 和 LLM (端口 11434)

⚠️ **探针地址必须用 IPv4 字面量 `127.0.0.1`，不能用 `localhost`**（2026-11-04 实测）
---------------------------------------------------------------------------
LM Studio 只监听 **IPv4**（`127.0.0.1:1234`），而 `localhost` 会同时解析出 `::1` 与 `127.0.0.1`。
`urllib` 依次尝试 ⇒ 先连 `::1` ⇒ **连接被丢弃 ⇒ 白等 ~2 s 的 SYN 超时** 才回落 IPv4。
⇒ 实测同一端点：`http://localhost:1234/v1/models` = **2.07 s**，
  `http://127.0.0.1:1234/v1/models` = **0.015 s**。
⇒ 后果：探针把**自己的开销**记成「服务慢」⇒ 每日快照恒报「本地 LLM 响应 ~2000ms」
  ⇒ 一条**假的**延迟告警长期占着告警位（真问题反而被淹没）。
⇒ **别把这里改回 `localhost`**（回归测试见 `tests/test_llm_health.py`）。
"""

from __future__ import annotations

import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

# 健康检测阈值配置
RESPONSE_TIME_WARNING_THRESHOLD = 3000  # 响应时间警告阈值（毫秒）
RESPONSE_TIME_CRITICAL_THRESHOLD = 5000  # 响应时间严重阈值（毫秒）


@dataclass
class LLMStatus:
    """本地 LLM 服务状态。"""

    available: bool
    url: str
    models: list[str] = field(default_factory=list)
    last_check: float = 0.0
    last_error: str = ""
    response_time: float = 0.0


class LLMHealthChecker:
    """本地 LLM 健康检测器。

    支持：
    - 快速检测（超时 3s）
    - 模型可用性检测
    - 失败冷却（避免反复请求已崩溃的服务）
    - 兼容 LM Studio 和 LLM 的 API 端点
    """

    # 单例缓存（按 base_url 分键；2026-09-11 修）
    # 原实现只缓存一个实例：1234 先建实例后，get_instance("...:30000") 会**直接返回 1234 的检查器**，
    # 于是多端点降级链上所有端点的健康判定都等于第一个端点的结论
    # （LM Studio 掉线时 SGLang 也会被判不可用 → 本地降级链永远到不了 SGLang）。
    _instances: ClassVar[dict[str, LLMHealthChecker]] = {}

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:1234",
        check_timeout: float = 3.0,
        cooldown_after_fail: float = 30.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.check_timeout = check_timeout
        self.cooldown_after_fail = cooldown_after_fail
        self._last_fail_time: float = 0.0
        self._cached_status: LLMStatus | None = None

    @classmethod
    def get_instance(cls, base_url: str = "http://127.0.0.1:1234") -> LLMHealthChecker:
        """获取单例实例（按 base_url 分键，多端点链互不串味）。"""
        key = base_url.rstrip("/")
        if key not in cls._instances:
            cls._instances[key] = cls(base_url=key)
        return cls._instances[key]

    @classmethod
    def reset_instance(cls) -> None:
        """重置全部单例（用于测试）。"""
        cls._instances.clear()

    # ── 端点风格判定（2026-09-11 修）──────────────────────────────
    # 原实现写死「base_url 含 1234 才探 /v1/models，否则探 /api/tags」，
    # 导致任何非 LM Studio 的 OpenAI 兼容端点（SGLang :30000 / vLLM / 网关）
    # 被恒判「不可用」。现改为：只有明确 Ollama 端口才走 Ollama 协议。
    _OLLAMA_HINT = "11434"

    def _is_openai_style(self) -> bool:
        """是否按 OpenAI 兼容协议探测（LM Studio / SGLang / vLLM / 网关均属此类）"""
        return self._OLLAMA_HINT not in self.base_url

    def _probe_paths(self) -> list[str]:
        """健康探测候选路径（按序，任一 200 即视为可用）"""
        if self._is_openai_style():
            return ["/v1/models", "/health"]
        return ["/api/tags"]

    def is_available(self) -> bool:
        """快速检测 LLM 端点是否在线（OpenAI 兼容优先，Ollama 兼容保留）。"""
        # 冷却期内直接返回不可用
        if time.time() - self._last_fail_time < self.cooldown_after_fail:
            return False

        last_err: Exception | None = None
        for path in self._probe_paths():
            try:
                req = urllib.request.Request(
                    f"{self.base_url}{path}",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=self.check_timeout) as resp:
                    resp.read()
                self._last_fail_time = 0.0  # 重置失败时间
                return True
            except Exception as e:
                last_err = e

        self._last_fail_time = time.time()
        self._cached_status = LLMStatus(
            available=False,
            url=self.base_url,
            last_check=time.time(),
            last_error=str(last_err),
        )
        return False

    def check_model(self, model: str) -> bool:
        """检测指定模型是否可用。"""
        if not self.is_available():
            return False

        try:
            if self._is_openai_style():
                # OpenAI 兼容端点: 获取模型列表进行匹配
                status = self.get_status()
                return model in status.models

            req = urllib.request.Request(
                f"{self.base_url}/api/show",
                data=f'{{"name":"{model}"}}'.encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=self.check_timeout) as resp:
                import json

                data = json.loads(resp.read())
                return bool(data.get("model"))
        except Exception:
            return False

    def get_status(self) -> LLMStatus:
        """获取完整状态（含模型列表）。"""
        start = time.time()
        try:
            if self._is_openai_style():
                # OpenAI 兼容端点模型列表获取
                req = urllib.request.Request(
                    f"{self.base_url}/v1/models",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=self.check_timeout) as resp:
                    import json

                    data = json.loads(resp.read())
                    models = [m["id"] for m in data.get("data", [])]
                    self._last_fail_time = 0.0
                    status = LLMStatus(
                        available=True,
                        url=self.base_url,
                        models=models,
                        last_check=time.time(),
                        response_time=time.time() - start,
                    )
                    self._cached_status = status
                    return status

            req = urllib.request.Request(
                f"{self.base_url}/api/tags",
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=self.check_timeout) as resp:
                import json

                data = json.loads(resp.read())
                models = [m["name"] for m in data.get("models", [])]
                self._last_fail_time = 0.0
                status = LLMStatus(
                    available=True,
                    url=self.base_url,
                    models=models,
                    last_check=time.time(),
                    response_time=time.time() - start,
                )
                self._cached_status = status
                return status
        except Exception as e:
            self._last_fail_time = time.time()
            status = LLMStatus(
                available=False,
                url=self.base_url,
                last_check=time.time(),
                last_error=str(e),
                response_time=time.time() - start,
            )
            self._cached_status = status
            return status

    def get_cached_status(self) -> LLMStatus | None:
        """获取上次缓存的状态（不发起请求）。"""
        return self._cached_status

    def reset_cooldown(self) -> None:
        """重置冷却期（手动触发重连检测）。"""
        self._last_fail_time = 0.0


def create_llm_health_wrapper(
    fn: Callable[..., str],
    on_unavailable: Callable[..., str] | None = None,
    base_url: str = "http://127.0.0.1:11434",
) -> Callable[..., str]:
    """创建 LLM 健康检测包装器。

    用法：
        def my_llm_call():
            # 实际 LLM 调用
            ...

        def fallback_to_gateway():
            # LLM 不可用时的降级方案
            ...

        safe_call = create_llm_health_wrapper(
            my_llm_call,
            on_unavailable=fallback_to_gateway
        )
        result = safe_call()  # 自动检测健康状态
    """
    checker = LLMHealthChecker.get_instance(base_url)

    def wrapper(*args, **kwargs) -> str:
        if not checker.is_available():
            if on_unavailable:
                print("[llm_health] LLM 不可用，执行降级方案")
                return on_unavailable(*args, **kwargs)
            raise ConnectionError(
                f"LLM 服务不可用: {checker._cached_status.last_error if checker._cached_status else '未知错误'}"
            )
        return fn(*args, **kwargs)

    return wrapper


# 便捷函数
def quick_check(url: str = "http://127.0.0.1:11434") -> bool:
    """快速检测 LLM 是否在线。"""
    checker = LLMHealthChecker(base_url=url)
    return checker.is_available()


def check_model(model: str, url: str = "http://127.0.0.1:11434") -> bool:
    """检测指定模型是否可用。"""
    checker = LLMHealthChecker(base_url=url)
    return checker.check_model(model)


# ---------- 运行时自愈 ----------

# ⚠️ 2026-12-16（WORK.md B1）：旧自愈路径指向 LM Studio 的 vbs（已卸载 ⇒ 文件不存在）。
# 现在拉起命令**配置驱动**：`system/config.yaml → local_chat.autostart`（现役 = Strata :8080）。
# 下面两个常量仅作**遗留兜底**保留（环境变量可覆盖，向后兼容旧测试）。
_LMS_AUTOSTART_VBS_DEFAULT = "AppData/Local/Programs/LM Studio/resources/app/.webpack/start_lm_studio_api.vbs"


def _autostart_vbs_path() -> Path:
    """解析遗留 VBS 路径（仅当配置无 autostart 时的兜底）。"""
    override = os.environ.get("LM_STUDIO_START_VBS")
    if override:
        return Path(override)
    return Path.home() / _LMS_AUTOSTART_VBS_DEFAULT


def _configured_autostart_cmd() -> list[str] | None:
    """从单源配置 `local_chat.autostart` 构造拉起命令（enabled + command 都有才生效）。"""
    lc = _local_chat_cfg()
    auto = lc.get("autostart") if isinstance(lc.get("autostart"), dict) else {}
    cmd = str(auto.get("command") or "").strip()
    if auto.get("enabled") and cmd:
        return [cmd, *[str(a) for a in (auto.get("args") or [])]]
    return None


def configured_local_llm_base() -> str:
    """单源配置里的本地 LLM 基址（`local_chat.url` 推导；读不到则回落旧默认 1234）。"""
    return _local_llm_base(_local_chat_cfg())


# 每进程只自愈一次（防离线-重试死循环），测试可经 reset_self_heal_state() 重置
_self_heal_attempted = False


def _manual_offline_flag() -> Path:
    """手动下线标记文件（用户故意停服务省显存时，自愈不得救活）。

    2026-12-16：新增中性名 `.hub-local-llm-offline`（旧名 `.lmstudio-manual-offline` 仍兼容）。
    """
    home = Path(os.environ.get("USERPROFILE", str(Path.home())))
    new = home / ".hub-local-llm-offline"
    if new.exists():
        return new
    return home / ".lmstudio-manual-offline"


def set_manual_offline(off: bool = True) -> Path:
    """开/关手动下线标记：置位暂停自愈，清除恢复自愈。返回标记路径。"""
    flag = _manual_offline_flag()
    if off:
        flag.touch()
    elif flag.exists():
        flag.unlink()
    return flag


def reset_self_heal_state() -> None:
    """重置自愈尝试标记（测试/长驻进程需要再次自愈时调用）。"""
    global _self_heal_attempted
    _self_heal_attempted = False


def ensure_llm_service(
    base_url: str = "http://127.0.0.1:1234",
    probe_timeout: float = 2.0,
    interval: float = 2.0,
    retries: int = 15,
    start_cmd: list[str] | None = None,
) -> bool:
    """检测本地 LLM 服务，离线则自动拉起一次（运行时自愈）。

    流程：在线 → 直接 True；离线 → 执行 start_cmd（默认 wscript 跑开机自启
    同款 VBS）→ 每 interval 秒探测一次、最多 retries 次等就绪。
    每进程生命周期只自愈一次：二次调用若上次失败直接返回 False，防死循环。
    拉起失败/超时的原因不静默吞掉：写 stderr 供巡检日志取证。
    """
    global _self_heal_attempted

    checker = LLMHealthChecker(base_url=base_url, check_timeout=probe_timeout)
    if checker.is_available():
        return True
    if _manual_offline_flag().exists():
        # 用户手动下线（如停服务省显存），视为有意为之，不自愈
        return False
    if _self_heal_attempted:
        return False
    _self_heal_attempted = True

    import subprocess
    import sys

    cmd = start_cmd or _configured_autostart_cmd() or ["wscript.exe", str(_autostart_vbs_path())]
    if not start_cmd and not _configured_autostart_cmd():
        print(
            "[llm_health] 未配 local_chat.autostart，回退遗留 LM Studio VBS（可能已不存在）",
            file=sys.stderr,
        )
    try:
        subprocess.Popen(  # 配置/固定路径拉起，非用户输入
            cmd,
            creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0),
        )
    except OSError as e:
        print(f"[llm_health] 自愈拉起命令执行失败: {cmd} err={e}", file=sys.stderr)
        return False

    deadline = time.time() + interval * retries
    while time.time() < deadline:
        time.sleep(interval)
        checker.reset_cooldown()  # 绕开 30s 失败冷却，允许即时复测
        if checker.is_available():
            print(f"[llm_health] 自愈成功：LLM 服务已恢复在线 ({base_url})")
            return True
    print(
        f"[llm_health] 自愈失败：{base_url} 在 {interval * retries:.0f}s 内未就绪",
        file=sys.stderr,
    )
    return False


def _local_chat_cfg() -> dict:
    """读单源配置的 `local_chat` 段（读不到返 {}）。"""
    try:
        from common.config import load_engine_config

        lc = (load_engine_config() or {}).get("local_chat")
        return lc if isinstance(lc, dict) else {}
    except Exception:
        return {}


def _local_llm_base(local_cfg: dict) -> str:
    """从 `local_chat.url` 推出健康探针基址（http://h:p）。"""
    url = str(local_cfg.get("url") or "").strip()
    if "/v1/" in url:
        return url.rsplit("/v1/", 1)[0]
    return url.rstrip("/") if url else "http://127.0.0.1:1234"


# 避免短时间内反复拉起（拉起失败后 60s 内不重试）
_ensure_attempt: dict[str, float] = {}


def ensure_local_llm(
    *,
    timeout: float | None = None,
    poll: float = 5.0,
    start_cmd: list[str] | None = None,
    log_path: Path | None = None,
    force: bool = False,
) -> dict:
    """确保本地 LLM 在线；不在线则按配置 `local_chat.autostart` 拉起并等就绪。

    2026-12-15 用户裁定：**去重任务 / 每周健康检查开始前先查状态，没启动就把服务起来**。
    本机现役 = Strata（8080，qwen4-35b-a3b）；首次加载 23GB 权重约 4~6 分钟 ⇒ 默认 timeout 420s。

    返回 `{"ready": bool, "started": bool, "waited": float, "base": str, "message": str}`；
    未配置 autostart 且端点离线 ⇒ ready=False（不抛错，由调用方降级）。
    """
    import tempfile
    import time as _time

    local_cfg = _local_chat_cfg()
    base = _local_llm_base(local_cfg)
    checker = LLMHealthChecker.get_instance(base)
    checker.reset_cooldown()
    if checker.is_available():
        return {"ready": True, "started": False, "waited": 0.0, "base": base, "message": f"本地 LLM 已在线: {base}"}

    auto = local_cfg.get("autostart") if isinstance(local_cfg.get("autostart"), dict) else {}
    cmd: list[str] | None = start_cmd
    if cmd is None:
        command = str(auto.get("command") or "").strip()
        if auto.get("enabled") and command:
            cmd = [command, *[str(a) for a in (auto.get("args") or [])]]
    if not cmd:
        return {
            "ready": False,
            "started": False,
            "waited": 0.0,
            "base": base,
            "message": f"本地 LLM 不在线（{base}），且未配置 local_chat.autostart ⇒ 无法自动拉起",
        }

    now = _time.time()
    if not force and now - _ensure_attempt.get(base, 0.0) < 60.0:
        return {
            "ready": False,
            "started": False,
            "waited": 0.0,
            "base": base,
            "message": f"本地 LLM 不在线（{base}）；60s 内已尝试拉起过，不重复拉起",
        }
    _ensure_attempt[base] = now

    import subprocess
    import sys

    lp = log_path or (Path(tempfile.gettempdir()) / "hub-local-llm-autostart.log")
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    try:
        with open(lp, "ab") as lf:
            subprocess.Popen(  # 配置驱动的本地服务拉起（非用户输入拼接）
                cmd, stdout=lf, stderr=lf, stdin=subprocess.DEVNULL, creationflags=flags, close_fds=True
            )
    except OSError as e:
        return {
            "ready": False,
            "started": False,
            "waited": 0.0,
            "base": base,
            "message": f"拉起命令执行失败: {cmd} err={e}",
        }

    wait = float(timeout if timeout is not None else auto.get("ready_timeout", 420))
    t0 = _time.time()
    print(f"[llm_ensure] 本地 LLM 不在线（{base}）⇒ 已拉起，等就绪（最长 {wait:.0f}s）: {' '.join(cmd[:2])} …")
    while _time.time() - t0 < wait:
        _time.sleep(poll)
        checker.reset_cooldown()  # 绕开 30s 失败冷却，允许即时复测
        if checker.is_available():
            waited = _time.time() - t0
            print(f"[llm_ensure] 本地 LLM 已就绪（{base}，等待 {waited:.0f}s）")
            return {
                "ready": True,
                "started": True,
                "waited": round(waited, 1),
                "base": base,
                "message": f"已拉起并就绪: {base}（{waited:.0f}s）",
            }
    return {
        "ready": False,
        "started": True,
        "waited": round(_time.time() - t0, 1),
        "base": base,
        "message": f"已拉起但 {wait:.0f}s 内未就绪（日志: {lp}）",
    }


if __name__ == "__main__":
    # 自测
    checker = LLMHealthChecker()
    print("=== LLM 健康检测 ===")
    status = checker.get_status()
    print(f"可用: {status.available}")
    print(f"模型: {status.models}")
    print(f"响应时间: {status.response_time:.3f}s")
    if status.last_error:
        print(f"错误: {status.last_error}")
