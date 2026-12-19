"""同步器：单一写入者 + 暂存区提升 + 去重/冲突 + 人工确认 + Git 提交"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time as _t
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

CST = timezone(timedelta(hours=8))

from common.authority import CARD_DIRS  # 参与 INDEX 渲染的卡目录（单一事实源）
from common.constants import HIGH_RISK  # 高风险类型：rule + methodology
from common.frontmatter import (
    DEFAULT_GRADE_BY_DIR,
    Card,
    infer_evidence,
    read_card,
    today_iso,
    try_read_card,
    validate_card,
    write_card,
)
from common.vector import cosine, vector
from tools.dedup import candidates as dedup_candidates
from tools.dedup import decide as dedup_decide
from tools.memory_diff import record as record_diff

# 权威区 type→目录映射
#
# ⚠️ 2026-10-09 体检修正：注释曾写「仅 5 个权威区 / exp 不再自动提升」。该口径已过期——
# **experience 于 2026-09-10 由用户拍板升级进权威区**（`hub.config.yaml` 的
# `authority_dirs` 与 `common/authority.py::AUTHORITY_DIRS` 均为 6 目录，
# 由 `tests/test_authority_single_source.py` 看守）。本映射仍**不含 `exp`**：
# exp 草稿走 `_move_non_authority_draft` 的**归档改挪**路径（落 `experience/`，不改 status、
# 不做去重），这是 2026-09-02 用户指令「改挪而非删除」的保留语义；
# {"要不要让 exp 草稿也走去重/提升主路径"} 属待用户裁定，未擅自改。
TYPE_DIR = {
    "rule": "rules",
    "blueprint": "blueprints",
    "methodology": "methodology",
    "longterm": "longterm",
    "project": "projects",
}

# 归档型草稿（不在 TYPE_DIR）的改挪目标：**按 type 选自有目录**，避免改挪顺手制造
# type↔目录 不一致（lint 的 P0 `type_dir` 维度会报红）。
# 依据：`common/authority.py::DIR2TYPE`（目录为准）。未知 type 仍回落 experience/（历史行为）。
MOVE_DIR = {"exp": "experience", "note": "notes", "retro": "retro"}
MOVE_FALLBACK_DIR = "experience"

# create 自动入区的相似度第二判据（2026-09-26）：LLM 判 create 且 target=null、
# 但 confidence 漏写（parse_decision 填 0.0）时，用**确定性相似度**兜底——
# 向量预过滤无强相似候选（最高 cosine < 此值）→ 放行自动入区；>= 阈值仍交人工。
# 实测 2026-09-26 三张真实 conf=0.0 卡：0.664/0.655/0.696 均 < 0.75（会放行）。
# 护栏测试：test_ingest_llm_create_missing_conf_strong_sim_still_conflicts（>=0.75 必红）。
CREATE_AUTO_MAX_SIM = 0.75
# （2026-09-02 清理）原 _NON_AUTH_TYPES = {exp,note,retro} 为死常量：定义后无消费，
# 跳过逻辑实际由 TYPE_DIR.get(card.type) is None 分支承担（sync.py ingest 内），已删除。
# HIGH_RISK 已统一到 common/constants.py（含 rule + methodology）

# 与 bootstrap_hub 一致：注入本地身份，保证未配置全局 user.name/email 也能提交（不污染全局配置）
GIT_ID = ["-c", "user.name=AgentMemoryHub", "-c", "user.email=hub@local"]


def _git(repo: Path, *args: str) -> str:
    """运行 git 子命令；返回 stdout，失败时透传真实 stderr（与 bootstrap 的 _run_git 一致）"""
    cmd = ["git", "-C", str(repo), *args]
    try:
        r = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf-8")
        return r.stdout or ""
    except subprocess.CalledProcessError as e:
        stderr = (e.stderr or "").strip()
        raise RuntimeError(f"git 命令失败: {' '.join(cmd)}\n{stderr or e}") from e


def _snapshot_dirty(root: Path) -> set[str]:
    """操作开始前的「他人现场」快照：当前已 dirty 的路径（含未跟踪），供 _commit 豁免。

    V1.3 (2026-09-19): 修 §4 工作区守护缺陷 —— 原 _commit 无条件 `git add -A`，会把
    操作期间**其它进程/平台**未提交的改动一并卷进本次 commit。实证：ingest 提交
    f93742e 卷入 nightly.log / retro/log.md / cross-platform-sync-rule.md /
    candidate-1.md 删除 共 4 项。现改为「只提交本次操作新产生的改动」。

    残留边界（已知，远优于 add -A）：快照之后才被别人改脏的路径仍会被纳入。引擎侧写入
    都在 _WriteLock 内（其它引擎操作无法并发），故窗口仅剩不持锁的外部编辑器。
    """
    # -uall: 未跟踪文件逐条列出（默认会把整个未跟踪目录折叠成 "dir/"，
    #        那样"本次新产出"落在全新目录里时会算不出差异 → 静默漏提交）
    out = _git(root, "-c", "core.quotepath=false", "status", "--porcelain", "-uall")
    dirty: set[str] = set()
    for line in out.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip()
        if " -> " in path:  # rename 记录形如 "old -> new"
            old, new = path.split(" -> ", 1)
            dirty.update({old.strip(), new.strip()})
        else:
            dirty.add(path)
    return dirty


def _protect_minus_own(protect: set[str], root: Path, own_paths: list[Path]) -> set[str]:
    """§4 守护精化：把操作自身会删除/搬走的路径交回提交域（2026-12-18 实测缺口）。

    缺陷：文件被外部编辑者先改脏 ⇒ 进入 protect 快照 ⇒ 操作随后删除它
    （confirm 的 `src.unlink` / ingest 的草稿搬移），删除却被守护从 `mine` 豁免 ⇒
    HEAD 仍跟踪旧文件：切分支复活「幽灵」（pending 重弹告警 / 草稿重复 ingest），
    工作区长期挂着未提交删除。操作自身消费掉的文件，其删除属于「本次产生的
    改动」，不应算「他人现场」。

    只对仓库根内路径做 discard（porcelain 口径：仓库根相对、posix 分隔符）；
    仓库外路径保守保留豁免。
    """
    repo = _repo_root(root)
    out = set(protect)
    for p in own_paths:
        try:
            rel = p.resolve().relative_to(repo)
        except ValueError:  # 仓库外：算不出仓库根相对路径，保留豁免
            continue
        out.discard(rel.as_posix())
    return out


def _append_log(root: Path, op: str, title: str) -> None:
    """retro/log.md append-only 时间线：## [YYYY-MM-DD] <op> | <title>"""
    log = root / "retro" / "log.md"
    log.parent.mkdir(parents=True, exist_ok=True)
    # ⚠️ `newline="\n"` 必须写（2026-10-05 修）：log.md 是 **append-only**，基础是 LF。
    # 缺它的后果：Windows 文本模式下 `\n` 被翻译成 `\r\n` ⇒ 每次 ingest 都向 LF 文件
    # 追加 CRLF 行 → **混合行尾**（实测 retro/log.md：LF×2239 + CRLF×8，巡检 encoding 步 FAIL）。
    # 为何其它写方没爆：都走**整文件重写**（全 CRLF 也算“一致”），只有追加写会把两种行尾混在一起。
    # 同类纪律：`rules/chinese-text-encoding-discipline`（7 环之“文件读写：显式 encoding”）。
    with open(log, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"## [{today_iso()}] {op} | {title}\n")


def append_log(root: Path, op: str, title: str) -> None:
    _append_log(root, op, title)


def _authority_cards(root: Path) -> list[Card]:
    cards = []
    # 仅扫 6 个权威区目录
    # V1.2 (2026-09-10): 新增 experience/ —— trae-work-ruff-format-batch-bug.md 实证
    # 经验卡也可被 sync --push 推到各平台（避免 "not-found" 阻断）
    for sub in (
        "rules",
        "blueprints",
        "methodology",
        "longterm",
        "projects",
        "experience",
    ):
        d = root / sub
        if not d.exists():
            continue
        for p in sorted(d.glob("*.md")):
            card = try_read_card(p)
            if card is not None:
                cards.append(card)
    return cards


def _find_duplicate(root: Path, card: Card, threshold: float = 0.7) -> Card | None:
    """语义相似度判断是否与权威区已有卡片重复（内容冲突不覆盖）"""
    cv = vector(card.body)
    for c in _authority_cards(root):
        if cosine(cv, vector(c.body)) >= threshold:
            return c
    return None


def _sync_index_before_commit(root: Path, names: list[str]) -> None:
    """把 INDEX 渲染产物同步到本次入库的卡——**必须在 `_commit` 之前**（卡与索引同批提交）。

    2026-10-09 体检（当日实测复现 2 次）：旧顺序是「先提交卡 → 再跑 post_ingest_hook 渲染
    INDEX」，而 pre-commit 的 l0 渲染一致性门禁（作用域含卡文件）会因「卡已暂存、INDEX 未更新」
    **阻断 ingest 自己的提交** ⇒ ingest 返回 `git 命令失败`、hook 又因 `status != ok` 被跳过
    ⇒ 卡与 INDEX 双双滞留未提交（历史靠人工补提交）。

    失败不阻断：仅告警；后续 hook/人工仍可补救（hook 现在也会提交渲染产物）。
    """
    try:
        from scripts.post_ingest_hook import sync_indices  # 局部 import：避开启动期循环依赖

        # lock=False：本调用点已在 `with _WriteLock(root)` 内；该锁是文件锁、**不可重入**，
        # 而 render_index.write 自己会取锁 ⇒ 不声明“已有主”会以「写锁被持续占用」告败（实测）。
        written = sync_indices(root, names, lock=False)
        if written:
            print(f"[sync] INDEX 已同步（随本次提交入库）：{sorted(written)}")
    except Exception as e:  # noqa: BLE001 - 渲染失败不得阻断入库本身
        print(f"[sync] INDEX 同步失败（不阻断提交）：{type(e).__name__}: {e}", file=sys.stderr)


# ── 提交自洽（2026-11-13 修 l0 死锁）────────────────────────────────────────
#
# 缺陷事实（2026-11-13 实测）：pre-commit 的 l0 门禁（scripts/gate_runner.py::gate_l0）
# 把 **git index 物化**成目录后重渲染 INDEX，再与 index 里的 INDEX 产物比对
# ⇒ **判据对象是「暂存态」**，不是工作树态。
# 旧流程里 INDEX 的渲染发生在 `_snapshot_dirty` **之后**：INDEX.md 早就 dirty
# ⇒ 被 protect 排除 ⇒ 不进 mine ⇒ 提交里带的是**陈旧 INDEX**（缺本轮新卡）
# ⇒ l0 拿「暂存态的卡」重渲染后与「暂存态的 INDEX」比对 ⇒ 不一致 ⇒ 阻断提交
# ⇒ 该批产物永久滞留暂存区 ⇒ 之后**每一次**提交都被同一个 l0 挡下（流水线整体卡死）。
#
# 修法（两条同时成立才算修好）：
#   ① 提交内容自洽：提交里的 INDEX 必须与**该提交里的卡集合**一致（不得有幽灵登记）；
#   ② 工作树仍自洽：提交后工作树的 INDEX 必须与**工作树里的卡集合**一致。
# 二者的卡集合可能不同（工作树里有他人未提交的卡）⇒ **必须渲染两份**：
#   提交树（HEAD + 本次产物）⇒ 进提交；工作树 ⇒ 留在工作树。


def _git_env(repo: Path, env: dict[str, str], *args: str) -> str:
    """带环境变量跑 git（临时索引靠 GIT_INDEX_FILE 指定）；失败透传 stderr。

    为何要临时索引：`git commit` 提交的是**整个索引** ⇒ 别人已 `git add` 但未提交
    的改动会被一并带走（破坏 §4 工作区守护）。用临时索引可以**精确**提交
    「HEAD + 本次产物 + 配套渲染产物」，且**不改动**真实索引里别人的暂存项。
    """
    cmd = ["git", "-C", str(repo), *args]
    full_env = os.environ.copy()
    full_env.update(env)
    try:
        r = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf-8", env=full_env)
        return r.stdout or ""
    except subprocess.CalledProcessError as e:
        stderr = (e.stderr or "").strip()
        stdout = (e.stdout or "").strip()
        # ⚠ `git commit` 的「nothing to commit」等提示走 **stdout**（不是 stderr）
        # ⇒ 只带 stderr 时报错只剩 exit 1，信息为零 ⇒ 这里两边都带。
        raise RuntimeError(f"git 命令失败: {' '.join(cmd)}\n{stderr or stdout or e}") from e


def _repo_root(repo: Path) -> Path:
    """git 仓库根（中枢仓通常 == 中枢根；分开时路径一律按仓库根算）。"""
    return Path(_git(repo, "rev-parse", "--show-toplevel").strip())


def _staged_paths(repo: Path) -> set[str]:
    """**索引**里已暂存的路径（仓库根相对，posix 风格）。"""
    out = _git(repo, "-c", "core.quotepath=false", "diff", "--cached", "--name-only")
    return {ln.strip() for ln in out.splitlines() if ln.strip()}


def _hub_rel_prefix(repo: Path) -> str:
    """中枢根相对 git 仓库根的 posix 前缀（中枢仓 == 仓库根时为空串）。"""
    try:
        rel = os.path.relpath(Path(repo).resolve(), _repo_root(repo).resolve())
    except ValueError:  # 跨盘符（罕见）：退化为「中枢根 == 仓库根」的假设
        return ""
    return "" if rel == "." else Path(rel).as_posix()


def _hub_rel(rel: str, prefix: str) -> str:
    """仓库相对路径 → 中枢相对路径（中枢仓 == 仓库根时原样返回）。"""
    if not prefix:
        return rel
    if rel == prefix:
        return ""
    if rel.startswith(prefix + "/"):
        return rel[len(prefix) + 1 :]
    return rel


def _affects_index(rel: str, prefix: str) -> bool:
    """该（仓库相对）路径是否影响 INDEX 渲染：权威区卡文件 或 渲染产物本身。"""
    from scripts.render_index import EXPERIENCE_NAME, FULL_NAME, L0_NAME

    if rel in (L0_NAME, FULL_NAME, EXPERIENCE_NAME):
        return True
    hub_rel = _hub_rel(rel, prefix)
    if not hub_rel:
        return False
    p = PurePosixPath(hub_rel)
    return bool(p.suffix.lower() == ".md" and p.parts and p.parts[0] in CARD_DIRS)


def _index_blob_sha(repo: Path, rel: str) -> str | None:
    """索引里某路径的 blob sha（不在索引里则 None）。"""
    out = _git(repo, "ls-files", "-s", "--", rel)
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            return parts[1]
    return None


def _render_index_for_tree(tree_hub: Path, prefix: str) -> dict[str, Path]:
    """在**提交树**上渲染 INDEX 产物 → {仓库相对路径: 树内文件路径}。

    为何渲染到提交树而不是工作树：提交里的 INDEX 必须与**该提交里的卡集合**一致；
    工作树里可能有**他人未提交的卡**，把它们写进本次提交的 INDEX 即「幽灵登记」
    （INDEX 列了本次提交里不存在的卡）⇒ l0 门禁必然判不一致 ⇒ 死锁复发。

    渲染失败 ⇒ **fail-closed**（抛 RuntimeError，不提交）：提交一个自相矛盾的
    INDEX 只会把「可执行的报错」换成 l0 的一句「跑 --write 修复」（而那一句
    在暂存态上跑依然失败）——这正是本次要消灭的失败形态。
    """
    from scripts.render_index import EXPERIENCE_NAME, FULL_NAME, L0_NAME
    from scripts.render_index import write as render_write

    errs = render_write(tree_hub, lock=False)
    if errs:
        raise RuntimeError(
            "本次提交无法自洽：提交树上的 INDEX 渲染失败（fail-closed，已放弃本次提交）。\n"
            + "\n".join(f"  - {e}" for e in errs)
            + "\n请先修好上述卡（frontmatter/字段非法），或把它们移出权威区目录，再重跑本轮；"
            "本次提交已放弃（**未产生任何提交**，工作树里的改动仍在，可直接重试）。"
        )
    out: dict[str, Path] = {}
    for name in (L0_NAME, FULL_NAME, EXPERIENCE_NAME):
        rel = f"{prefix}/{name}" if prefix else name
        out[rel] = tree_hub / name
    return out


def _rerender_worktree(root: Path) -> None:
    """提交后重渲染**工作树**的 INDEX 产物（保证工作树态自洽）。

    为何要重渲染：本次提交带的是「提交树专属」的 INDEX（不含他人未提交的卡），
    而工作树的 INDEX 必须反映**工作树**里的卡 ⇒ 两者本就可能不同 ⇒ 提交后重渲染，
    工作树才回到「INDEX == 工作树的卡集合」这一不变式。
    失败只告警：工作树不自洽是**先前**就存在的问题，不该让已成功的提交回滚。
    """
    try:
        from scripts.render_index import write as render_write

        errs = render_write(root, lock=False)
        if errs:
            print(f"[sync] 工作树 INDEX 重渲染失败（不阻断提交）：{errs}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001 - 重渲染失败不得回滚已成功的提交
        print(
            f"[sync] 工作树 INDEX 重渲染异常（不阻断提交）：{type(e).__name__}: {e}",
            file=sys.stderr,
        )


def _repair_staged_index(root: Path, foreign_staged: set[str], prefix: str) -> None:
    """让**暂存区整体**自洽：INDEX 产物必须与「即将提交的内容」一致。

    为何需要：本次提交只带走了自己的产物，但**别人已 `git add` 却未提交**的卡改动
    仍留在暂存区 ⇒ 暂存区与 INDEX 产物不一致 ⇒ **下一个**提交（无论谁做）都会被
    l0 门禁挡下（2026-11-13 实测：88 路径批次永久滞留 ⇒ 之后每次提交都被同一个
    l0 挡下 ⇒ 流水线整体卡死）。修法：把暂存区物化成树 → 在那棵树上渲染 INDEX
    → 把渲染结果写回暂存区 ⇒ 下一个提交能过。
    只改**渲染产物**，不碰别人已暂存的卡内容。
    """
    if not any(_affects_index(p, prefix) for p in foreign_staged):
        return  # 暂存区里没有别人的卡/渲染产物 ⇒ 暂存区天然自洽
    from scripts.render_index import EXPERIENCE_NAME, FULL_NAME, L0_NAME
    from scripts.render_index import write as render_write

    repo = _repo_root(root)
    names = (L0_NAME, FULL_NAME, EXPERIENCE_NAME)
    with tempfile.TemporaryDirectory(prefix="hub-index-") as td:
        tree = Path(td) / "tree"
        tree.mkdir(parents=True, exist_ok=True)  # checkout-index 不会自建前缀根目录
        _git(repo, "checkout-index", "-a", f"--prefix={tree}{os.sep}")
        tree_hub = tree / prefix if prefix else tree
        before = {name: _index_blob_sha(repo, f"{prefix}/{name}" if prefix else name) for name in names}
        errs = render_write(tree_hub, lock=False)
        if errs:
            print(
                "[sync] ⚠️ 暂存区里存在他人未提交的卡变动，但暂存区的 INDEX 渲染失败：\n"
                + "\n".join(f"  - {e}" for e in errs)
                + "\n收口建议：先修好上述卡（暂存区的 INDEX 产物必须与**暂存区的卡集合**一致，"
                "否则下一个提交仍会被 l0 门禁挡下）；修好后重跑一次入库，"
                "引擎会自动把暂存区的 INDEX 重渲染并暂存。",
                file=sys.stderr,
            )
            return
        changed: list[str] = []
        for name in names:
            rel = f"{prefix}/{name}" if prefix else name
            blob = _git(repo, "hash-object", "-w", "--path", rel, str(tree_hub / name)).strip()
            if blob != before.get(name):
                _git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}")
                changed.append(name)
        if changed:
            print(
                f"[sync] 暂存区自洽修复：已重渲染并暂存 {changed}"
                "（暂存区里存在他人未提交的卡变动 ⇒ 否则下一个提交会被 l0 门禁挡下）"
            )


def _commit_scoped(root: Path, message: str, mine: list[str]) -> None:
    """只提交本次操作自己的产物：**HEAD + mine + 配套的 INDEX 渲染产物**。

    两条不变式（2026-11-13 修 l0 死锁）：
      ① 提交内容自洽 —— 提交里的 INDEX 与**该提交里的卡集合**一致（无幽灵登记）；
      ② 工作树仍自洽 —— 提交后工作树的 INDEX 与**工作树里的卡集合**一致。

    为何用**临时索引**：`git commit` 提交的是整个索引 ⇒ 别人已 `git add` 但未
    提交的改动会被一并带走。临时索引让提交内容 = HEAD + 本次产物（+ 渲染产物），
    真实索引里别人的暂存项原样保留。
    """
    repo = _repo_root(root)
    prefix = _hub_rel_prefix(root)
    parent_sha = _git(repo, "rev-parse", "HEAD").strip()
    foreign_staged = _staged_paths(repo)  # 他人已暂存项：提交后必须仍在暂存区
    touched = [p for p in mine if _affects_index(p, prefix)]
    rendered: dict[str, Path] = {}
    with tempfile.TemporaryDirectory(prefix="hub-commit-") as td:
        tmp = Path(td)
        env = {"GIT_INDEX_FILE": str(tmp / "index")}
        tree = tmp / "tree"
        tree.mkdir(parents=True, exist_ok=True)  # checkout-index 不会自建前缀根目录
        # 提交树 = HEAD + 本次产物（工作树内容；删除也会被正确记录）
        _git_env(repo, env, "read-tree", "HEAD")
        _git_env(repo, env, "add", "--", *mine)
        _git_env(repo, env, "checkout-index", "-a", f"--prefix={tree}{os.sep}")
        if touched:
            tree_hub = tree / prefix if prefix else tree
            rendered = _render_index_for_tree(tree_hub, prefix)
            for rel, path in rendered.items():
                blob = _git_env(repo, env, "hash-object", "-w", "--path", rel, str(path)).strip()
                _git_env(repo, env, "update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}")
        _git_env(repo, env, *GIT_ID, "commit", "-m", message)
    new_sha = _git(repo, "rev-parse", "HEAD").strip()
    # 真实索引对齐新 HEAD（本次产物 + 本次的渲染产物）；他人已暂存项原样保留
    reset_paths = sorted((set(mine) | set(rendered)) - foreign_staged)
    if reset_paths:
        _git(repo, "reset", "-q", "--", *reset_paths)
    _record_commit(root, parent_sha, new_sha, message)
    if touched:
        _rerender_worktree(root)
    _repair_staged_index(root, foreign_staged, prefix)


def _commit(root: Path, message: str, protect: set[str] | None = None) -> None:
    """提交变更：只提交本次操作新产生的改动；无变更时跳过；Git 失败透传 stderr

    V1.4 (2026-11-13): 提交**自洽** + 不卷入他人已暂存项（修 l0 门禁死锁）。
      - 提交内容 = HEAD + 本次产物 + **配套的 INDEX 渲染产物**（在提交树上渲染）
        ⇒ 提交里的 INDEX 与该提交里的卡严格一致 ⇒ l0 门禁不再误挡（详见
        `_commit_scoped` 与本文件顶部「提交自洽」注释）。
      - 用临时索引提交 ⇒ 别人已 `git add` 但未提交的改动**不会**被带走。

    V1.3 (2026-09-19): 新增 protect（_snapshot_dirty 产物）。
      protect 有值 → 只提交本次新变化，绝不卷入他人未提交改动
      protect=None → 兼容旧调用，退回 add -A 并打印告警

    V1.1 (2026-09-08): T10 Phase 2 —— commit_ledger 双平台协调。
    每次 commit 前在 .sync/state/commit_ledger.jsonl 写一行：
      {ts, who, intent, parent_sha, new_sha, branch}
    - who = env HERMES_PLATFORM（hermes/trae/code/workbuddy/dsh）
    - parent_sha = commit 前 HEAD
    - new_sha = commit 后 HEAD（commit 后再回填）
    这样 reset --hard 必须先写 ledger 一行说明理由。
    """
    if not _git(root, "status", "--porcelain").strip():
        return
    if protect is None:
        print("[sync] 警告: _commit 未给 protect 快照, 退回 git add -A（可能卷入他人改动）")
        _git(root, "add", "-A")
        parent_sha = _git(root, "rev-parse", "HEAD").strip()
        _git(root, *GIT_ID, "commit", "-m", message)
        new_sha = _git(root, "rev-parse", "HEAD").strip()
        _record_commit(root, parent_sha, new_sha, message)
        return
    mine = sorted(_snapshot_dirty(root) - protect)
    if not mine:
        return
    _commit_scoped(root, message, mine)


def _record_commit(root: Path, parent_sha: str, new_sha: str, intent: str) -> None:
    """记一行到 .sync/state/commit_ledger.jsonl。失败仅 warning 不阻断。

    V1.0 (2026-09-08): T10 Phase 2 —— 双平台协调 commit ledger。
    """
    import json
    import os
    import time

    ledger = root / ".sync" / "state" / "commit_ledger.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    who = os.environ.get("HERMES_PLATFORM", "unknown")
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD").strip() or "unknown"
    rec = {
        "ts": int(time.time()),
        "who": who,
        "intent": intent[:200],  # 截断超长 commit message
        "parent_sha": parent_sha,
        "new_sha": new_sha,
        "branch": branch,
        "action": "commit",
    }
    try:
        with ledger.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as e:
        import warnings

        warnings.warn(f"commit_ledger 写入失败：{e}", stacklevel=2)


class _WriteLock:
    """写前锁：单写者 + 僵尸检测 + 指数退避（双平台协调方法论 Phase 1.1）

    锁文件 = .sync/locks/writer.lock，内容 = <pid>
    - 检测僵尸：PID 不存活 + mtime > LOCK_TIMEOUT（5 分钟）→ 自动清
    - 撞锁：退避 1s/2s/4s 重试，最多 3 次
    - 仍失败：raise RuntimeError 提示走 schedule.toml 错峰

    V1.0 (2026-09-08): user 选 C 实施完整 3 阶段。

    2026-12-15：**intent 域**（`domain=`）。缺省 None = 全局写锁 `writer.lock`
    （权威区写入用，语义不变）；`domain="stats"` = `.sync/locks/stats.lock`
    （只写 `.sync/state/` 的运营数据，如检索命中账本）⇒ 记账不再与 ingest/commit
    抢同一把全局写锁（之前检索命中写 reuse 计数也会去抢 writer.lock）。
    """

    LOCK_TIMEOUT = 300
    LOCK_MAX_RETRY = 3
    LOCK_BACKOFF_BASE = 1.0

    def __init__(self, root: Path, domain: str | None = None):
        self.domain = (domain or "writer").strip() or "writer"
        self.lock = root / ".sync" / "locks" / f"{self.domain}.lock"
        import uuid

        self._signature = f"{os.getpid()}|{uuid.uuid4().hex[:12]}|{self._hostname()}|{int(_t.time())}|{self.domain}"

    @staticmethod
    def _hostname() -> str:
        import socket

        try:
            return socket.gethostname()
        except OSError:
            return "unknown"

    @staticmethod
    def _pid_alive(pid: int) -> bool:
        try:
            if os.name == "nt":
                import subprocess

                r = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=2,
                )
                return bool(r.stdout) and str(pid) in r.stdout
            os.kill(pid, 0)
            return True
        except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
            return False

    def _read_lock(self):
        try:
            text = self.lock.read_text(encoding="utf-8").strip()
            lines = text.splitlines()
            first = lines[0] if lines else ""
            parts = first.split("|") if "|" in first else (first, "", "", "")
            pid = int(parts[0]) if parts[0].isdigit() else None
            mtime = self.lock.stat().st_mtime
            return pid, mtime
        except (FileNotFoundError, ValueError, IndexError):
            return None, None

    def _is_zombie(self) -> bool:
        pid, mtime = self._read_lock()
        if pid is None or mtime is None:
            return False
        if self._pid_alive(pid):
            return False
        import time as _t

        return _t.time() - mtime > self.LOCK_TIMEOUT

    def __enter__(self):
        for attempt in range(self.LOCK_MAX_RETRY):
            self.lock.parent.mkdir(parents=True, exist_ok=True)
            try:
                # P1-8 修复（2026-12-19 审查批2）：os.open(O_CREAT|O_EXCL) 原子创建。
                # 旧实现 exists()→write_text 非原子：窗口内他人抢先持锁会被静默覆盖
                # （偷锁），违 L0 单写者铁律。O_EXCL 保证「要么创建成功、要么失败」。
                fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                if self._is_zombie():
                    # 僵尸锁 unlink 前重读确认（旧实现直接 unlink 也是 TOCTOU：
                    # 窗口内他人刚抢到的新锁会被误删）。
                    if self._is_zombie():
                        self.lock.unlink(missing_ok=True)
                    continue
                if attempt < self.LOCK_MAX_RETRY - 1:
                    _t.sleep(self.LOCK_BACKOFF_BASE * (2**attempt))
                    continue
                break
            else:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(self._signature + chr(10))
                return self
        raise RuntimeError(
            f"写锁被持续占用（重试 {self.LOCK_MAX_RETRY} 次失败）。"
            "请检查 .sync/locks/writer.lock 持锁进程，或走 schedule.toml 错峰。"
        )

    def __exit__(self, *exc):
        try:
            text = self.lock.read_text(encoding="utf-8").strip()
            sig_uuid = self._signature.split("|")[1] if "|" in self._signature else ""
            file_uuid = text.split("|")[1] if "|" in text else ""
            if file_uuid and file_uuid == sig_uuid:
                self.lock.unlink(missing_ok=True)
        except (FileNotFoundError, OSError):
            pass


def _write_dedup_prediction(cdir: Path, platform: str, draft: Path, card, decision: dict) -> None:
    """把 LLM 去重建议写到冲突区伴生 .pred.json，供人工终审（不自动执行 merge/delete）"""
    try:
        payload = {
            "op": "dedup_prediction",
            "platform": platform,
            "draft": draft.name,
            "decision": decision,
        }
        pred = cdir / f"{platform}_{draft.stem}.pred.json"
        pred.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass  # 决策留痕失败不阻断同步主流程


# 去重判决台账（append-only）：**「去重链退化」当天可见**（2026-11-02 补）
#
# 为何要落账：2026-10-06~10-12（W40–W41）本地模型普遍**漏写 confidence**
# ⇒ 51 张草稿全被判成 review 进冲突区 ⇒ 产出率塌到 21%/17%。
# 当时只修了提示词与模型配置，**没有留下「退化发生过」的痕迹** ⇒
# 同样的退化若再来，只有两个月后回溯周表才看得见（而且指标把 review 混在「重复」里，更看不出）。
#
# ⇒ 现在每次去重判决都记一行（append-only）：判决分布 + 是否**退化**（模型输出坏掉）
#    ⇒ `scripts/dedup_stats.py` 可查，日报/巡检可显示。
DEDUP_STATS_REL = ".sync/state/dedup_stats.jsonl"


def _record_dedup_stat(root: Path, platform: str, slug: str, decision: dict | None) -> None:
    """把一次去重判决写进台账（失败不阻断同步）。"""
    try:
        p = root / DEDUP_STATS_REL
        p.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "ts": datetime.now(CST).isoformat(timespec="seconds"),
            "platform": platform,
            "slug": slug,
            "action": (decision or {}).get("action", "none"),
            "confidence": (decision or {}).get("confidence", 0.0),
            "degraded": bool((decision or {}).get("degraded", False)),
            "degraded_reason": (decision or {}).get("degraded_reason", ""),
        }
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass  # 台账失败不阻断同步主流程


def _ingest_stat_template() -> dict:
    """ingest 的统计骨架（键名是 post_ingest_hook 的接口，勿随意改）。"""
    return {
        "promoted": 0,
        "pending": 0,
        "duplicate": 0,
        # 2026-10-21 体检新增：**真重复**（LLM 明确 skip 且 conf≥0.8）与
        # 「进冲突区待人工」的区分。原先两者都记在 duplicate 里 ⇒ 日报把
        # 「本地 LLM 不可用 ⇒ 决策降级 review ⇒ 4 张不重复的新卡被交人工」
        # 报成「重复进冲突区 4」⇒ 运维误读为真重复（实为环境故障 + 待办）。
        # 键名是 post_ingest_hook 的接口 ⇒ 只**新增**，不改旧键语义。
        "duplicate_confirmed": 0,
        "llm_undecided": 0,
        "invalid": 0,
        "status": "ok",
        "moved_names": [],  # T1 (2026-09-07): 给 post_ingest_hook 精确清单
        "promoted_names": [],
        "lint_errors": [],
    }


def _read_valid_draft(p: Path, stat: dict):
    """读草稿并过合法性门；不合规则计入 invalid 并返回 None。

    两类不合规：① frontmatter 读不出来（`try_read_card` → None）；
    ② 能读但字段非法（`validate_card` 有错）。
    """
    card = try_read_card(p)
    if card is None:
        stat["invalid"] += 1
        return None
    if validate_card(card):
        stat["invalid"] += 1
        return None
    return card


def _move_non_authority_draft(root: Path, p: Path, card, stat: dict) -> None:
    """非权威区类型（note/retro）与归档型 exp 草稿 → **改挪到自有目录**保留，绝不删除。

    用户指令（2026-09-02）：改挪而非删除。同名时加日期后缀，绝不覆盖既有卡。

    2026-10-09 落位修正：此前**一律**挪进 `experience/`，于是 `type: note/retro` 的草稿
    会制造 type↔目录 不一致（lint 的 P0 `type_dir` 实测报红：`pi_draft` 的一张
    `type: note` 卡落到 `experience/`，正是本条路径所致）。现按 `MOVE_DIR` 选自有目录。
    """
    target_dir = root / MOVE_DIR.get(card.type, MOVE_FALLBACK_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)
    dst = target_dir / p.name
    if dst.exists():
        dst = target_dir / f"{p.stem}-{today_iso()}{p.suffix}"
    # 2026-10-29 补：exp 草稿会被挪进 experience/（权威区），若草稿未声明 grade，
    # 挪过去后就是一张「缺 grade」的卡 → audit P0 判红。此处按目标目录补保守默认值。
    target_dir_name = target_dir.name
    if target_dir_name in DEFAULT_GRADE_BY_DIR and not str(card.extra.get("grade") or "").strip():
        card.extra["grade"] = DEFAULT_GRADE_BY_DIR[target_dir_name]
        card.extra.setdefault("evidence", infer_evidence(card.extra, card.body))
        dst.write_text(write_card(card), encoding="utf-8")
        p.unlink()
    else:
        shutil.move(str(p), str(dst))
    stat["moved"] = stat.get("moved", 0) + 1
    stat["moved_names"].append(p.name)
    _append_log(root, "ingest", f"非权威区 type={card.type}，改挪 {dst.parent.name}/ 保留：{dst.name}")
    record_diff(
        root,
        {
            "op": "move",
            "name": p.name,
            "type": card.type,
            "before": str(p.relative_to(root)).replace(os.sep, "/"),
            "after": str(dst.relative_to(root)).replace(os.sep, "/"),
        },
    )


def _put_into_conflicts(
    root: Path,
    platform: str,
    p: Path,
    card,
    *,
    diff_message: str,
    log_message: str | None = None,
    decision: dict | None = None,
    unlink: bool,
) -> None:
    """把草稿复制进 `.sync/conflicts/<platform>_<name>`，并按需留痕/记账/删草稿。

    动作顺序与原实现逐字一致：**复制 → （可选）`.pred.json` 建议 → （可选）日志 → diff → （可选）删草稿**。
    `unlink` 由调用方指定：重复分流路径自己删；低风险同名冲突路径交给循环尾部的统一 `p.unlink()`。
    """
    cdir = root / ".sync" / "conflicts"
    cdir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(p, cdir / f"{platform}_{p.name}")
    if decision:
        _write_dedup_prediction(cdir, platform, p, card, decision)
    if log_message:
        _append_log(root, "ingest", log_message)
    record_diff(
        root,
        {
            "op": "delete",
            "name": p.name,
            "type": card.type,
            "deleted_content": diff_message,
        },
    )
    if unlink:
        p.unlink()  # 内容已保留在冲突区，草稿无保留价值


def _draft_dedupe_selfcheck(p: Path) -> tuple[str | None, str]:
    """读草稿 frontmatter 的**强模型自评**：`dedupe_verdict: new|duplicate` + `dedupe_note`。

    2026-12-15：本地去重裁判是 1.5B 小模型，强模型（GPT/DeepSeek）写的卡被它一遍否掉
    是误判 + 延迟 ⇒ 让产出方（强模型）在草稿里自报「新的 / 重复于某卡 + 理由」，
    小模型降为初筛。返回 (verdict|None, note)；非法值视为未自评（不猜）。
    """
    try:
        text = p.read_text(encoding="utf-8")[:2000]
    except OSError:
        return None, ""
    m = re.match(r"(?s)^---\r?\n(.*?)\r?\n---\r?\n", text)
    if not m:
        return None, ""
    fm = m.group(1)
    vm = re.search(r"^dedupe_verdict:\s*(\S+)", fm, flags=re.MULTILINE)
    nm = re.search(r"^dedupe_note:\s*(.+)$", fm, flags=re.MULTILINE)
    verdict = vm.group(1).strip().strip("'\"").lower() if vm else None
    if verdict not in ("new", "duplicate"):
        verdict = None
    note = nm.group(1).strip().strip("'\"") if nm else ""
    return verdict, note


def _handle_duplicate_draft(root: Path, platform: str, p: Path, card, cands: list, stat: dict, chat_fn) -> None:
    """命中去重候选后的三条出路（小模型初筛 + 强模型自评；`cands` 原样传给 dedup_decide）。

    1. **高置信 skip(≥0.8)** → 判为真重复，草稿移入 `.sync/drafts_rejected/` 留痕
       （2026-12-19 P1-9 修复：原直接 unlink，未提交草稿即永久丢卡；不入冲突区）
       ⚠ 2026-12-15 收紧：仅当**单个候选**（`len(cands) < 2`）且草稿未自评 duplicate 时
          才允许走丢弃通道；否则进冲突区交人工（1.5B 小模型一遍否掉好卡的风险）。
    2. **高置信 create(≥0.8) 且非高风险** → 视作无有效候选：权威区无同名则直接入区，
       有同名则进冲突区（不覆盖）；草稿自评 `dedupe_verdict: new` 也计入此类。
    3. **其余（merge/delete/review/低置信/无决策）** → 进冲突区交人工
    """
    stat["duplicate"] += 1
    self_verdict, self_note = _draft_dedupe_selfcheck(p)
    multi = len(cands) >= 2
    decision = dedup_decide(root, card, cands, chat_fn=chat_fn) if chat_fn else None
    if self_verdict or self_note:
        if decision is None:
            decision = {"action": "review", "confidence": 0.0, "reason": "无 LLM 决策，仅有草稿自评", "target": None}
        decision = {**decision, "selfcheck": {"verdict": self_verdict, "note": self_note}}
    # 2026-11-02：每次判决入台账（append-only）⇒ 「去重链退化」当天可查（见 _record_dedup_stat）
    _record_dedup_stat(root, platform, p.stem, decision)
    # 2026-10-21 体检：区分「真重复」与「决策不可用⇒交人工」，避免日报误报。
    if decision is None:
        stat["llm_undecided"] += 1
    elif decision.get("action") == "review" and decision.get("confidence", 0) == 0.0:
        # 决策降级为 review 且置信 0（本地 LLM 不可用 / 输出无法解析）⇒ **环境故障信号**，
        # 不是「这张卡重复」。单独计数，让巡检/日报能看见「LLM 挂了就卡住一批」。
        stat["llm_undecided"] += 1
    # 高置信重复（LLM 明确 skip 且 ≥0.8）→ 丢弃草稿，不落冲突区
    # 2026-12-15：多候选（≥2）或草稿自评 duplicate ⇒ 不走丢弃通道，交人工
    if (
        decision
        and decision["action"] == "skip"
        and decision["confidence"] >= 0.8
        and not multi
        and self_verdict != "duplicate"
    ):
        stat["duplicate_confirmed"] += 1
        # P1-9 修复（2026-12-19 审查批2）：不再直接 unlink——move 到 .sync/drafts_rejected/ 留痕。
        # 旧实现：record_diff 只存 reason 文本（不含 body），随后 p.unlink()；
        # 草稿若未 git 提交即永久丢卡（.sync/drafts/ 未进 .gitignore，历史也找不回）。
        rej = root / ".sync" / "drafts_rejected"
        rej.mkdir(parents=True, exist_ok=True)
        dst = rej / f"{platform}_{p.name}"
        if dst.exists():
            dst = rej / f"{platform}_{p.stem}-{today_iso()}{p.suffix}"
        rel_after = str(dst.relative_to(root)).replace(os.sep, "/")
        shutil.move(str(p), str(dst))
        _append_log(root, "ingest", f"LLM 判定重复，草稿移入 rejected 区保留：{p.name} → {rel_after}")
        record_diff(
            root,
            {
                "op": "delete",
                "name": p.name,
                "type": card.type,
                "deleted_content": (
                    f"LLM 判定重复(skip conf={decision['confidence']:.2f})，移入 rejected 区：{decision['reason']}"
                ),
                "after": rel_after,
            },
        )
        return
    # 反哺经验(2026-08-21)：LLM 高置信判 create（新卡、与候选主题不同无重复，target=null）
    # → 视作无有效候选，低风险卡型直接自动入区；rule 仍须人工；权威区同名冲突仍交冲突区兜底
    # 2026-09-26 补第二判据：本地小模型常**漏写 confidence 字段**（parse_decision 填 0.0），
    # LLM 明确判 create 却因 0.0 < 0.8 被卡进冲突区（当日 6 张中 3 张中招，全靠人工复核）。
    # 改用确定性相似度兜底：target=null 且无强相似候选（最高 cosine < CREATE_AUTO_MAX_SIM）
    # → 放行；否则仍交人工（误判代价 > 放行代价，且 memory_diff 可回退，lint/audit 可兜底）。
    create_ok = self_verdict == "new" or (
        bool(decision)
        and decision["action"] == "create"
        and (
            decision.get("confidence", 0) >= 0.8
            or (decision.get("target") is None and (not cands or max(s for _, s in cands) < CREATE_AUTO_MAX_SIM))
        )
    )
    if create_ok and card.type not in HIGH_RISK:
        dst_c = root / TYPE_DIR.get(card.type) / p.name
        if dst_c.exists():
            _put_into_conflicts(
                root,
                platform,
                p,
                card,
                # 外层 cands 命中已 duplicate+=1，此处不重复计数
                log_message=f"LLM 判 create 高置信但权威区同名，进冲突区：{p.name}",
                diff_message=f"同名冲突，回收进冲突区（hash={hash(card.body) & 0xFFFF:x}）",
                unlink=False,
            )
        else:
            if card.type != "blueprint":
                card.status = "active"
            dst_c.parent.mkdir(parents=True, exist_ok=True)
            dst_c.write_text(write_card(card), encoding="utf-8")
            stat["promoted"] += 1
            stat["promoted_names"].append(p.name)
            _append_log(root, "ingest", f"LLM 判 create 高置信，自动入区：{p.name}")
            record_diff(
                root,
                {
                    "op": "add",
                    "name": p.name,
                    "type": card.type,
                    "before": None,
                    "after": str(dst_c.relative_to(root)).replace(os.sep, "/"),
                },
            )
        p.unlink()
        return
    _put_into_conflicts(
        root,
        platform,
        p,
        card,
        log_message=(
            f"重复内容进冲突区：{p.name}" + (f"（LLM 建议 {decision['action']}，待人工终审）" if decision else "")
        ),
        diff_message=f"重复，回收进冲突区（hash={hash(card.body) & 0xFFFF:x}）",
        decision=decision,  # 决策留痕：冲突区附 .pred.json 建议，供人工终审
        unlink=True,
    )


def _stage_pending_draft(root: Path, p: Path, card, stat: dict) -> None:
    """高风险类型（rule + methodology）→ 落 `.sync/pending/` 且状态置 `candidate`，等人工确认。"""
    pending = root / ".sync" / "pending"
    pending.mkdir(parents=True, exist_ok=True)
    card.status = "candidate"
    (pending / p.name).write_text(write_card(card), encoding="utf-8")
    stat["pending"] += 1
    _append_log(root, "ingest", f"新规则待确认：{p.name}")
    record_diff(
        root,
        {
            "op": "add",
            "name": p.name,
            "type": card.type,
            "before": None,
            "after": f".sync/pending/{p.name}",
        },
    )


def _promote_or_conflict_draft(root: Path, platform: str, p: Path, card, stat: dict) -> None:
    """低风险内容 → 自动入区；权威区已存在同名（语义去重已在上游处理过）→ 不覆盖，转冲突区。

    状态处理：蓝图保留草稿声明（reference→T1 前 / active→试用后），其余低风险卡置 `active`。
    草稿的删除统一由调用方（循环尾部）负责。
    """
    dst_dir = TYPE_DIR.get(card.type)
    dst = root / dst_dir / p.name
    if dst.exists():
        # 同名不同内容（语义去重已在上方处理过）→ 不覆盖权威区，转冲突区
        _put_into_conflicts(
            root,
            platform,
            p,
            card,
            log_message=f"同名不同内容进冲突区：{p.name}",
            diff_message=f"同名冲突，回收进冲突区（hash={hash(card.body) & 0xFFFF:x}）",
            unlink=False,
        )
        stat["duplicate"] += 1
        return
    # 蓝图卡保留草稿声明的 status（reference→T1 前 / active→试用后），其余低风险卡默认为 active
    if card.type != "blueprint":
        card.status = "active"
    # 2026-10-29 补：草稿通常不声明 grade（MCP 建草稿时只有 source），落权威区后
    # 会被 audit 的 P0「缺 grade」判红，且每天新增卡都让巡检 exit 1。
    # 这里按**最终落盘目录**补保守默认值（DEFAULT_GRADE_BY_DIR）——不覆盖草稿已声明的值。
    if not str(card.extra.get("grade") or "").strip():
        default_grade = DEFAULT_GRADE_BY_DIR.get(dst_dir)
        if default_grade:
            card.extra["grade"] = default_grade
    # 2026-11-02 补（A8 方案 A）：**evidence 轴**（证据强度）。
    # 为何不并进 `grade`：`grade` 是混合轴（强制性×证据强度×体裁），机械改它与人工标注
    # 一致率只有 22%（实测）⇒ 另开一维，**只对新卡填**，不动存量、不改 grade。
    # 判定只看结构标记（T1 小节且节内有实质证据 / 强结果形态）⇒ 抽样目视精度 12/12。
    if not str(card.extra.get("evidence") or "").strip():
        card.extra["evidence"] = infer_evidence(card.extra, card.body)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(write_card(card), encoding="utf-8")
    stat["promoted"] += 1
    stat["promoted_names"].append(p.name)
    _append_log(root, "ingest", f"自动入区：{p.name}")
    record_diff(
        root,
        {
            "op": "add",
            "name": p.name,
            "type": card.type,
            "before": None,
            "after": str(dst.relative_to(root)).replace(os.sep, "/"),
        },
    )


def ingest(root: Path, platform: str, chat_fn=None, strict_lint: bool = False) -> dict:
    """把 .sync/drafts/<platform>_draft/ 下的内容提升到中枢；返回统计。

    chat_fn（可选）：去重 LLM 注入入口（OpenViking 路径 B）。缺省为 None →
    走 legacy 纯向量去重（离线/离线环境 = 冲突区人工，不误删）。传入时对相似
    候选产 LLM 路由建议：高置信 skip 丢弃草稿，其余（merge/delete/review）仍进
    冲突区交人工，绝不自动覆盖权威区。

    strict_lint（T2, 2026-09-07）：True = 草稿 frontmatter 不合规直接 return 阻断；
    False（默认）= 软门禁，只把 errors 写进 stat["lint_errors"], 继续 ingest。

    2026-09-25（审计 SPLIT / P2-b）：本函数由 229 行拆成「门禁 + 遍历派发 + 提交」编排，
    各分支的落盘/日志/diff 行为抽到 `_move_non_authority_draft` / `_handle_duplicate_draft` /
    `_stage_pending_draft` / `_promote_or_conflict_draft` / `_put_into_conflicts`，
    行为逐字保持不变（拆分前先补了 14 例分支级 fixture 测试作网，拆分后同一套测试全绿）。
    """
    from tools.lint import lint_drafts  # lazy import 避免循环依赖

    root = Path(root)
    stat = _ingest_stat_template()
    drafts = root / ".sync" / "drafts" / f"{platform}_draft"
    if not drafts.is_dir():
        return stat
    # T2 (2026-09-07): L1 门禁——只扫本平台草稿，不扫全库
    _lint = lint_drafts(root, platform)
    stat["lint_errors"] = _lint["errors"]
    if strict_lint and _lint["errors"]:
        stat["status"] = "lint_blocked"
        return stat
    # §4 工作区守护（2026-09-19）：先快照"他人现场"，_commit 只 add 本次新变化
    protect = _snapshot_dirty(root)
    try:
        with _WriteLock(root):
            draft_list = sorted(drafts.glob("*.md"))
            for p in draft_list:
                card = _read_valid_draft(p, stat)
                if card is None:
                    continue
                # (2026-09-02) 归档型 type（exp/note/retro）→ 直接改挪自有目录保留（见 MOVE_DIR）
                if card.type not in TYPE_DIR:
                    _move_non_authority_draft(root, p, card, stat)
                    continue
                cands = dedup_candidates(root, card)
                if cands:
                    _handle_duplicate_draft(root, platform, p, card, cands, stat, chat_fn)
                    continue
                if card.type in HIGH_RISK:
                    _stage_pending_draft(root, p, card, stat)
                else:
                    _promote_or_conflict_draft(root, platform, p, card, stat)
                p.unlink()
            # 2026-12-18 §4 守护精化：本操作消费掉的草稿（搬移/暂存/分流后源文件已不
            # 存在）若曾因作者预改脏而进 protect，其删除会被豁免 ⇒ HEAD 仍跟踪旧草稿
            # （切分支复活、下轮重复 ingest）。交回提交域（见 _protect_minus_own）。
            consumed = [p for p in draft_list if not p.exists()]
            if consumed:
                protect = _protect_minus_own(protect, root, consumed)
            # 2026-12-15：复用计数账本（.sync/state/reuse_counts.json）折叠进卡 frontmatter。
            # 检索路径只记账本、不改卡 ⇒ 由 ingest 收尾统一聚合（已在写锁内）。
            try:
                from tools.mcp_handlers import apply_reuse_counts

                _agg = apply_reuse_counts(root, lock=False)
                if _agg.get("applied"):
                    stat["reuse_applied"] = _agg
            except Exception:  # pragma: no cover - 聚合失败不得阻断 ingest
                pass
            # 2026-10-09：INDEX 必须先同步再提交（否则提交被 l0 渲染门禁阻断，见本函数 docstring）
            changed = stat["moved_names"] + stat["promoted_names"]
            if changed:
                _sync_index_before_commit(root, changed)
            _commit(root, f"sync: ingest {platform} draft → hub", protect=protect)
    except RuntimeError as e:
        stat["status"] = str(e)
    return stat


def _find_conflict_source(root: Path, name: str) -> Path:
    """在 `.sync/conflicts/` 里定位一张待人工终审的卡（**唯一命中**才返回）。

    冲突区文件名带平台前缀（`<platform>_<name>`，如 `hermes_foo.md`），而 CLI 传的是
    裸卡名（`foo.md`）⇒ 需按后缀匹配。多个命中 ⇒ 抛错列出候选（不猜，避免提错卡）。
    """
    cdir = root / ".sync" / "conflicts"
    if not cdir.is_dir():
        raise FileNotFoundError(f"冲突区不存在: {cdir}")
    hits = sorted(p for p in cdir.glob(f"*_{name}") if p.is_file())
    if not hits:
        hits = sorted(p for p in cdir.glob(name) if p.is_file())
    if not hits:
        raise FileNotFoundError(f"冲突区没有待终审的卡：{name}")
    if len(hits) > 1:
        raise ValueError(
            "冲突区有多张同名候选，请指定完整文件名（带平台前缀）：\n  " + "\n  ".join(p.name for p in hits)
        )
    return hits[0]


def confirm_rule(root: Path, name: str, from_conflicts: bool = False) -> Path:
    """人工确认后，把待确认卡片提升为 active 并按 card.type 路由入对应权威区。

    from_conflicts=False（默认）：源 = `.sync/pending/<name>`（高风险卡的待确认区）。
    from_conflicts=True：源 = `.sync/conflicts/<platform>_<name>`（去重分流后待人工终审的卡）。

    2026-10-21 体检（实测缺口）：去重分流把**不重复**的新卡送进 `.sync/conflicts/`
    （本地 LLM 不可用 ⇒ 决策降级 review ⇒ 交人工，语义正确），但**此前没有任何提升路径**
    —— `confirm` 只认 `.sync/pending/`，于是冲突区的卡只能靠人手搬文件，
    权威卡 `methodology/memory-hub-card-promotion` 写的「同名不同内容会进 conflicts/，
    不覆盖权威区，**人工处理**」缺了可执行的「人工处理」动作。本参数补上这一步。

    status 语义：草稿态 `candidate` → 转 `active`；**其余保留卡面声明**
    （蓝图卡的 `reference` = T1 前仅参考，权威区 129 张同类卡均如此，不能一律改 active）。
    """
    root = Path(root)
    # 兼容裸卡名：CLI 传 "post-task-recommendations" 时自动补 .md（此前必报 FileNotFoundError）
    if not name.endswith(".md"):
        name = f"{name}.md"
    src = _find_conflict_source(root, name) if from_conflicts else root / ".sync" / "pending" / name
    if not src.exists():
        raise FileNotFoundError(f"待确认文件不存在: {src}")
    protect = _snapshot_dirty(root)  # §4 工作区守护：只提交本次确认产生的改动
    # 2026-12-18 实测缺口：先改卡再确认（如改 frontmatter type/grade）时，src 与伴生
    # pred 已因「预改脏」进 protect ⇒ 其删除被豁免，HEAD 仍跟踪 pending 源文件
    # （切分支复活）。这两个路径由本操作消费（unlink），交回提交域。
    protect = _protect_minus_own(protect, root, [src, src.with_suffix(".pred.json")])
    with _WriteLock(root):
        card = read_card(src)
        if card.status == "candidate":
            card.status = "active"
        card.reuse_count = 0
        # 目标目录跟随卡片类型（复用 ingest 的 TYPE_DIR 映射；此前硬编码 rules/，
        # methodology/exp 等待确认卡无法经 CLI 提升）
        dst = root / TYPE_DIR.get(card.type) / name
        if dst.exists():
            raise FileExistsError(f"权威区已存在同名卡，未覆盖：{dst}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(write_card(card), encoding="utf-8")
        src.unlink()
        # 决策留痕文件：伴生名是 `{platform}_{stem}.pred.json`（**无 .md**，见
        # `_write_dedup_prediction`）⇒ 用 with_suffix 换后缀，勿拼 `.md.pred.json`。
        pred = src.with_suffix(".pred.json")
        if pred.exists():
            pred.unlink()
        _append_log(root, "confirm", f"确认卡片：{name} → {dst.parent.name}/")
        # 卡与 INDEX 必须**同批提交**（否则 l0 渲染门禁会因「卡已暂存、INDEX 未更新」阻断）
        _sync_index_before_commit(root, [name])
        _commit(root, f"sync: confirm {card.type} {name}", protect=protect)
    return dst
