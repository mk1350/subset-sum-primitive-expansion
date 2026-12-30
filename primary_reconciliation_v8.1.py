"""
================================================================================
主对账 V8.1 —— 广度扫荡（能配尽配）+ 4 段递归补漏
================================================================================

【文件定位】
本文件是财务对账系统的「主对账」环节。接收原始双栏数据，
通过「凭证净值配平 → 凭证号内配平 → 跨凭证行配平」三个环节，
把大部分数据配平，残余压到最小，交给次对账做「最小差集归因」。

【与次对账的分工】
主对账（本文件）：广度扫荡，能配尽配。
  1V1 → 1VN → 看整体 → NVN
  目标：把大部分数据配平，残余压到最小。

次对账（secondary_reconciliation.py，对应论文 §4.2–§5）：深度归因，最小差集。
  路径1（1V1 查表）→ 路径2（纯单侧）→ 路径3（少数派外层 + 统计驱动 K 候选 + 4 段补漏）
  目标：在主对账的残余里，找「差集最小」的配平组。

【迭代闭环】
次对账代码中的「整体配平」可以修改为不执行，即只执行差集解。
把次对账输出结果再次作为主对账的输入，从而实现次对账中原本整体配平的数据，
都按主对账的颗粒度重新配平。从「粗粒度整体配平」到「细粒度逐行配平」，
提高配平的可追溯性。

================================================================================
【业务现实】
================================================================================

对账的本质 = 找最小差集。
给定正负记录集合，找子集使和等于差额。配平组是「差集为空」的子集，
未配平是「差集非空」的残余。

核心矛盾：无外键 → 笛卡尔积爆炸。
财务对账的数据没有「预先关联的外键」，正负记录的任意组合都可能金额相等，
搜索空间是 2^N 级别。

业务约束：
  - 凭证号是弱外键：同一凭证号的行，业务上相关。
  - 大组不能显式分组：会计账和物料账的口径不同，跨大组配平合法。

================================================================================
【执行顺序：统一配平器（Reconciler）四步流程】
================================================================================

从精确到模糊，从单侧到多侧的渐进策略；每环节复用同一配平器：

  第1步：1V1 精确配平（O(N) 哈希查表）
  第2步：1VN 配平（LLL 预筛 + 2 段二分 + 4 段补漏）
  第3步：看整体（O(N) 求和判定，最强剪枝）
  第4步：NVN 配平（DFS + 排序转置，最后手段）

================================================================================
【三个环节的流程】
================================================================================

环节1：凭证净值配平（step1_voucher_net）
  按凭证编号 groupby 求净值 → 在净值行上跑 Reconciler（关 LLL，combo2_limit=800）
  → 展开回原始行 → 精校验合计≈0 → 标记配平组。
  为什么关 LLL：净值是 1V1/1V2 为主，LLL 在大池里负收益。

环节2：凭证号内配平（step2_within_voucher）
  按凭证编号 groupby，每凭证内跑 Reconciler（LLL 开，combo2_limit=80）。
  凭证内行数少（4~70 行），LLL 在小子池里是正收益。

环节3：跨凭证行配平（step3_cross_voucher_row）
  全部剩余行跑 Reconciler（LLL 开，combo2_limit=80）。
  这是「最后的广度扫荡」。

================================================================================
【核心算法：数据驱动的搜索姿态自适应（V8.0 三维协同 + V8.1 4 段递归）】
================================================================================

维度1：峰度 g₂ → 池规模 N（线性近似 Hill 饱和）
维度2：偏度 g₁ + 峰度 → 三段预算分配（Neyman 修正）
维度3：偏度 g₁ → i 优先序（Smith 规则）

V8.1 新增：4 段递归 → Q3+Q4 结构打开
  desc-desc / desc-asc / asc-desc / asc-asc 四条通道
  业务主形态「1 端汇总 + N 笔明细」在 2 段劈池下走极端分支，
  4 段劈池降到 (i1=1, i2=0, i3+i4=K-1)，成本从 C(N/2,K-1) 降到 C(N/4,·)²。

================================================================================
【真二分引擎（j 层优化）】
================================================================================
  j=0：need==0 直接返回（O(1)）
  j=1：bisect_left 二分（O(log N)）
  j=2：双指针（O(N)）
  j≥3：combinations 枚举 + s2>need 时 break（消耗预算）

================================================================================
【关键设计决策】
================================================================================
  1. 不显式按大组分组（跨大组配平合法，显式分组会抬高差集）
  2. LLL 节流（连续失败 30 次本地关闭；池>200 时跳过）
  3. 预算放开（BRANCH_SAFE_LIMIT=5×10⁷，池压缩后真实消耗远小于预算）
  4. 分阶段显式调用（不走 max_rounds 循环，避免大池空转）

================================================================================
【复杂度与定位】
================================================================================
上界：NP 完全，没变。
具体实例复杂度：数据驱动的搜索姿态自适应 + 4 段递归，
把「有统计结构」的真实数据的实际运算量从指数级降到可接受范围。

================================================================================
【可特化性】
================================================================================
本范式（分阶段 + 数据驱动 + 拓扑变换 + 4 段递归 + 组合降维）
可迁移到所有「有统计结构的 NP 完全问题」（装箱/调度/资源分配等）。
迁移方式：把业务约束换成目标问题的约束，框架不变。
================================================================================
"""

import pandas as pd
from collections import defaultdict
from itertools import combinations
import time
import warnings
import threading
import bisect
import math

warnings.filterwarnings('ignore')

# ==================== 配置 ====================
# 数据目录结构（相对路径，由调用方或 test_primary.py 提供）
# 输入：本单位 + 对方单位两份 xlsx；配置：凭证前缀规则表
CONFIG_FILE = "data/config.xlsx"
SELF_DATA_FILE = "data/sample_self.xlsx"
OTHER_DATA_FILE = "data/sample_other.xlsx"
output_file = "data/sample_primary_output.xlsx"



ZERO_THRESHOLD = 0.005
MAX_VN_COUNT = 4
MAX_CANDIDATES = 15
PROGRESS_INTERVAL = 30

# LLL 参数
LLL_MAX_DIM = 40
LLL_DELTA = 0.75
LLL_TOP_K = 8
USE_LLL = True
LLL_FAIL_THRESHOLD = 30
LLL_POOL_SKIP_THRESHOLD = 200

# 建表门槛
DEFAULT_COMBO2_LIMIT = 80
DEFAULT_COMBO3_LIMIT = 40
STEP1_COMBO2_LIMIT = 800
STEP1_COMBO3_LIMIT = 15

# 主对账 K 范围
MAIN_K_LIMIT = 4
STEP1_K_LIMIT = 3

# ===== 预算放开 =====
BRANCH_SAFE_LIMIT = 50000000

# ===== 数据驱动 profile 参数 =====
N_BASE = 30
N_MIN = 15
N_MAX = 40
N_KURT_SLOPE = 3.0
SKEW_THRESHOLD = 0.5
KURT_THRESHOLD = 0.0

# DFS 预算控制
DFS_MAX_DEPTH = 8
DFS_BUDGET = 5000000

# 兜底池上限
POOL_LIMIT = 30

# ===== V8.1 新增：4 段递归搜索 =====
ENABLE_4QUARTER_SEARCH = True
# =================================================


# ==================== 纯 Python LLL 归约 ====================
def _dot(u, v):
    return sum(a * b for a, b in zip(u, v))

def _norm_sq(u):
    return sum(a * a for a in u)

def _gram_schmidt(B):
    n = len(B)
    dim = len(B[0])
    B_star = [[0.0] * dim for _ in range(n)]
    mu = [[0.0] * n for _ in range(n)]
    for i in range(n):
        B_star[i] = [float(x) for x in B[i]]
        for j in range(i):
            denom = _norm_sq(B_star[j])
            if denom < 1e-12:
                mu[i][j] = 0.0
                continue
            mu[i][j] = _dot(B[i], B_star[j]) / denom
            for k in range(dim):
                B_star[i][k] -= mu[i][j] * B_star[j][k]
    return B_star, mu

def lll_reduce(B, delta=0.75):
    if not B:
        return []
    B = [[float(x) for x in row] for row in B]
    n = len(B)
    dim = len(B[0])
    B_star, mu = _gram_schmidt(B)
    k = 1
    guard = 0
    max_guard = n * n * 100
    while k < n and guard < max_guard:
        guard += 1
        for j in range(k - 1, -1, -1):
            if abs(mu[k][j]) > 0.5:
                q = round(mu[k][j])
                for c in range(dim):
                    B[k][c] -= q * B[j][c]
                B_star, mu = _gram_schmidt(B)
        left = _norm_sq(B_star[k])
        right = (delta - mu[k][k - 1] ** 2) * _norm_sq(B_star[k - 1])
        if left >= right - 1e-12:
            k += 1
        else:
            B[k], B[k - 1] = B[k - 1], B[k]
            B_star, mu = _gram_schmidt(B)
            k = max(k - 1, 1)
    return B


class LatticeCandidateGenerator:
    def __init__(self, scale=100, max_dim=LLL_MAX_DIM, delta=LLL_DELTA):
        self.scale = scale
        self.max_dim = max_dim
        self.delta = delta

    def _to_int(self, x):
        return int(round(x * self.scale))

    @staticmethod
    def _next_prime(n):
        n = max(2, int(n))
        if n % 2 == 0:
            n += 1
        while True:
            if all(n % d for d in range(3, int(n ** 0.5) + 1, 2)):
                return n
            n += 2

    def _build_basis(self, amounts_int, target_int, M):
        n = len(amounts_int)
        dim = n + 1
        B = []
        for i in range(n):
            row = [0.0] * dim
            row[i] = 1.0
            B.append(row)
        B.append([float(a) for a in amounts_int] + [float(target_int)])
        row = [0.0] * dim
        row[-1] = float(M)
        B.append(row)
        return B

    def generate(self, records, target, top_k=LLL_TOP_K):
        if not records:
            return []
        target_int = self._to_int(abs(target))
        if target_int == 0:
            return []
        scored = []
        for idx, r in enumerate(records):
            a_int = self._to_int(abs(r['amount']))
            if a_int <= target_int:
                scored.append((a_int, idx))
        if not scored:
            return []
        scored.sort(key=lambda t: -t[0])
        scored = scored[: self.max_dim]
        amounts_int = [s[0] for s in scored]
        idx_map = [s[1] for s in scored]
        M = self._next_prime(sum(amounts_int) + target_int + 1)
        B = self._build_basis(amounts_int, target_int, M)
        try:
            B_red = lll_reduce(B, delta=self.delta)
        except Exception:
            return []
        n = len(amounts_int)
        hits = []
        for row in B_red:
            if abs(row[-1]) > 0.5:
                continue
            x = row[:n]
            xr = [int(round(v)) for v in x]
            if all(v in (0, 1) for v in xr) and any(xr):
                s = sum(amounts_int[i] for i, v in enumerate(xr) if v == 1)
                hits.append((abs(s - target_int), xr))
            elif all(v in (0, -1) for v in xr) and any(xr):
                xr = [-v for v in xr]
                s = sum(amounts_int[i] for i, v in enumerate(xr) if v == 1)
                hits.append((abs(s - target_int), xr))
        hits.sort(key=lambda h: h[0])
        seen, candidates = set(), []
        for _, xr in hits:
            key = tuple(i for i, v in enumerate(xr) if v == 1)
            if key and key not in seen:
                seen.add(key)
                candidates.append([idx_map[i] for i in key])
            if len(candidates) >= top_k:
                break
        return candidates


def modular_bucket_candidates(records, target, top_k=LLL_TOP_K, mod_base=97):
    target_int = int(round(abs(target) * 100))
    target_mod = target_int % mod_base
    buckets = defaultdict(list)
    for idx, r in enumerate(records):
        a_int = int(round(abs(r['amount']) * 100))
        if a_int > target_int:
            continue
        buckets[a_int % mod_base].append(idx)
    result = []
    same_bucket = buckets.get(target_mod, [])
    if same_bucket:
        result.append(same_bucket[:6])
    for b, idxs in buckets.items():
        need = (target_mod - b) % mod_base
        if need == b:
            continue
        partner = buckets.get(need, [])
        if partner:
            result.append(idxs[:3] + partner[:3])
        if len(result) >= top_k:
            break
    return result[:top_k]


# ==================== 配置管理器 ====================
class ConfigManager:
    def __init__(self, config_df):
        self.config_df = config_df
        self._build_rules()

    def _build_rules(self):
        self.material_prefixes = []
        self.accounting_prefixes = []
        self.all_prefixes = []

        for _, row in self.config_df.iterrows():
            material_prefixes = str(row.get('物料凭证前缀', '')).split(',')
            for p in material_prefixes:
                p = p.strip()
                if p:
                    self.material_prefixes.append(p)
                    self.all_prefixes.append(p)

            accounting_prefixes = str(row.get('会计凭证前缀', '')).split(',')
            for p in accounting_prefixes:
                p = p.strip()
                if p:
                    self.accounting_prefixes.append(p)
                    self.all_prefixes.append(p)

    def get_voucher_group(self, voucher_no: str) -> str:
        s = str(voucher_no).strip()
        for p in self.material_prefixes:
            if s.startswith(p):
                return 'MATERIAL'
        for p in self.accounting_prefixes:
            if s.startswith(p):
                return 'ACCOUNTING'
        return 'UNKNOWN'

    def get_prefix_group(self, voucher_no: str) -> str:
        s = str(voucher_no).strip()
        for p in self.all_prefixes:
            if s.startswith(p):
                return p
        return 'UNKNOWN'


# ==================== 统一配平器 ====================
class Reconciler:
    def __init__(self, data, id_field='行ID', amount_field='金额',
                 use_lll=True, combo2_limit=DEFAULT_COMBO2_LIMIT,
                 combo3_limit=DEFAULT_COMBO3_LIMIT,
                 k_limit=MAIN_K_LIMIT):
        self.data = data.copy()
        self.id_field = id_field
        self.amount_field = amount_field

        self._use_lll = use_lll and USE_LLL
        self._combo2_limit = combo2_limit
        self._combo3_limit = combo3_limit
        self._k_limit = k_limit

        self._matched_ids = set()
        self.match_groups = []

        self._progress_callback = None
        self._total_targets = 0
        self._processed_targets = 0
        self._last_progress_time = 0
        self._start_time = 0

        self._id_to_row = {row[self.id_field]: row for _, row in self.data.iterrows()}

        self._lll_gen = LatticeCandidateGenerator(
            scale=100, max_dim=LLL_MAX_DIM, delta=LLL_DELTA
        ) if self._use_lll else None
        self._lll_consecutive_fail = 0
        self._lll_disabled_local = False
        self._combo_budget = [BRANCH_SAFE_LIMIT]

        self.profile_stats = defaultdict(int)
        self.quarter_stats = defaultdict(int)

        self._build_lookup_tables()
        self._refresh_data()

        self.total_ops = 0

    def _build_lookup_tables(self):
        pos_data = self.data[self.data[self.amount_field] > 0]
        neg_data = self.data[self.data[self.amount_field] < 0]

        pos_list = pos_data.to_dict('records')
        neg_list = neg_data.to_dict('records')

        pos_list.sort(key=lambda x: abs(x[self.amount_field]), reverse=True)
        neg_list.sort(key=lambda x: abs(x[self.amount_field]), reverse=True)

        self.pos_single = defaultdict(list)
        self.neg_single = defaultdict(list)
        for r in pos_list:
            self.pos_single[round(r[self.amount_field], 2)].append(r)
        for r in neg_list:
            self.neg_single[round(r[self.amount_field], 2)].append(r)

        self.pos_combo_2 = {}
        self.neg_combo_2 = {}
        if len(pos_list) <= self._combo2_limit:
            for i in range(len(pos_list)):
                for j in range(i + 1, len(pos_list)):
                    key = round(abs(pos_list[i][self.amount_field]) + abs(pos_list[j][self.amount_field]), 2)
                    self.pos_combo_2[key] = [pos_list[i], pos_list[j]]
        if len(neg_list) <= self._combo2_limit:
            for i in range(len(neg_list)):
                for j in range(i + 1, len(neg_list)):
                    key = round(abs(neg_list[i][self.amount_field]) + abs(neg_list[j][self.amount_field]), 2)
                    self.neg_combo_2[key] = [neg_list[i], neg_list[j]]

        self.pos_combo_3 = {}
        self.neg_combo_3 = {}
        if len(pos_list) <= self._combo3_limit:
            for i in range(len(pos_list)):
                for j in range(i + 1, len(pos_list)):
                    for k in range(j + 1, len(pos_list)):
                        key = round(
                            abs(pos_list[i][self.amount_field]) +
                            abs(pos_list[j][self.amount_field]) +
                            abs(pos_list[k][self.amount_field]), 2
                        )
                        self.pos_combo_3[key] = [pos_list[i], pos_list[j], pos_list[k]]
        if len(neg_list) <= self._combo3_limit:
            for i in range(len(neg_list)):
                for j in range(i + 1, len(neg_list)):
                    for k in range(j + 1, len(neg_list)):
                        key = round(
                            abs(neg_list[i][self.amount_field]) +
                            abs(neg_list[j][self.amount_field]) +
                            abs(neg_list[k][self.amount_field]), 2
                        )
                        self.neg_combo_3[key] = [neg_list[i], neg_list[j], neg_list[k]]

    def set_progress_callback(self, callback, total_targets):
        self._progress_callback = callback
        self._total_targets = total_targets
        self._processed_targets = 0
        self._last_progress_time = time.time()
        self._start_time = time.time()

    def _update_progress(self, force=False):
        if self._progress_callback:
            current_time = time.time()
            if force or (current_time - self._last_progress_time >= PROGRESS_INTERVAL):
                self._progress_callback(
                    self._processed_targets,
                    self._total_targets,
                    len(self.match_groups),
                    current_time - self._start_time
                )
                self._last_progress_time = current_time

    def _refresh_data(self):
        unmatched = self.data[~self.data[self.id_field].isin(self._matched_ids)]
        self.pos = unmatched[unmatched[self.amount_field] > 0].copy()
        self.neg = unmatched[unmatched[self.amount_field] < 0].copy()
        self.pos_list = self.pos.to_dict('records')
        self.neg_list = self.neg.to_dict('records')
        self.pos_list.sort(key=lambda x: abs(x[self.amount_field]), reverse=True)
        self.neg_list.sort(key=lambda x: abs(x[self.amount_field]), reverse=True)

    def _add_match(self, target_ids, target_amounts, match_type):
        self.match_groups.append({
            '类型': match_type,
            '行ID列表': target_ids,
            '金额列表': target_amounts,
            '合计': sum(target_amounts)
        })
        for i in target_ids:
            self._matched_ids.add(i)

    # ==================== 统计矩 ====================
    def _moments(self, amounts):
        n = len(amounts)
        if n < 4:
            return 0.0, 0.0
        mean = sum(amounts) / n
        var = sum((a - mean) ** 2 for a in amounts) / n
        std = var ** 0.5
        if std < 1e-9:
            return 0.0, 0.0
        m3 = sum((a - mean) ** 3 for a in amounts) / n
        m4 = sum((a - mean) ** 4 for a in amounts) / n
        return m3 / (std ** 3), m4 / (std ** 4) - 3.0

    # ==================== 数据驱动 profile ====================
    def _profile(self, available, target):
        target_abs = abs(target)
        amounts = [abs(r[self.amount_field]) for r in available
                   if abs(r[self.amount_field]) <= target_abs + ZERO_THRESHOLD]
        n = len(amounts)

        if n < 8:
            self.profile_stats['fallback_small'] += 1
            return N_BASE, 'none', (1 / 3, 1 / 3, 1 / 3)

        skew, kurt = self._moments(amounts)

        N_raw = N_BASE - N_KURT_SLOPE * kurt
        N = int(max(N_MIN, min(N_MAX, round(N_raw))))

        if kurt > KURT_THRESHOLD and abs(skew) <= SKEW_THRESHOLD:
            mode = 'sym'
            seg = (0.20, 0.60, 0.20)
            self.profile_stats['sym'] += 1
        elif kurt > KURT_THRESHOLD and skew > SKEW_THRESHOLD:
            mode = 'desc'
            seg = (0.40, 0.40, 0.20)
            self.profile_stats['desc'] += 1
        elif kurt > KURT_THRESHOLD and skew < -SKEW_THRESHOLD:
            mode = 'asc'
            seg = (0.20, 0.40, 0.40)
            self.profile_stats['asc'] += 1
        else:
            mode = 'none'
            seg = (1 / 3, 1 / 3, 1 / 3)
            self.profile_stats['none'] += 1

        return N, mode, seg

    def _i_order_for_k(self, mode, K):
        all_i = list(range(K + 1))
        if mode == 'sym':
            mid = K / 2
            return sorted(all_i, key=lambda i: abs(i - mid))
        elif mode == 'desc':
            return sorted(all_i, key=lambda i: -i)
        elif mode == 'asc':
            return all_i
        else:
            return all_i

    # ==================== 池压缩器 ====================
    def _build_search_pool(self, available, target, lll_cands=None, records=None,
                           pool_limit=POOL_LIMIT, seg_ratio=(1 / 3, 1 / 3, 1 / 3)):
        target_abs = abs(target)
        pool, seen = [], set()

        if lll_cands and records:
            freq = defaultdict(int)
            for idx_set in lll_cands:
                for i in idx_set:
                    freq[i] += 1
            max_from_lll = max(2, pool_limit // 3)
            for i, _ in sorted(freq.items(), key=lambda x: -x[1]):
                if i < 0 or i >= len(records):
                    continue
                r = records[i]['row']
                rid = r[self.id_field]
                if rid in seen:
                    continue
                if abs(r[self.amount_field]) > target_abs + ZERO_THRESHOLD:
                    continue
                seen.add(rid)
                pool.append(r)
                if len(pool) >= max_from_lll:
                    break

        filtered = [
            r for r in available
            if r[self.id_field] not in seen
            and abs(r[self.amount_field]) <= target_abs + ZERO_THRESHOLD
        ]
        if not filtered:
            return pool[:pool_limit]

        ordered = sorted(filtered, key=lambda c: abs(c[self.amount_field]))
        n = len(ordered)
        if n == 0:
            return pool[:pool_limit]

        remain = pool_limit - len(pool)
        if remain <= 0:
            return pool[:pool_limit]

        lo_end = n // 3
        mid_end = 2 * n // 3
        segments = [ordered[:lo_end], ordered[lo_end:mid_end], ordered[mid_end:]]

        r_lo, r_mid, r_hi = seg_ratio
        budgets = [
            max(1, int(round(remain * r_lo))),
            max(1, int(round(remain * r_mid))),
            max(1, int(round(remain * r_hi))),
        ]
        delta = remain - sum(budgets)
        budgets[1] = max(1, budgets[1] + delta)

        for seg, budget in zip(segments, budgets):
            if not seg or budget <= 0:
                continue
            self._fill_segment(pool, seen, seg, budget, target_abs)

        return pool[:pool_limit]

    def _fill_segment(self, pool, seen, seg, budget, target_abs):
        if len(seg) <= budget:
            for r in seg:
                rid = r[self.id_field]
                if rid not in seen:
                    seen.add(rid)
                    pool.append(r)
            return
        step = len(seg) / budget
        for k in range(budget):
            idx = int(k * step)
            if idx >= len(seg):
                idx = len(seg) - 1
            r = seg[idx]
            rid = r[self.id_field]
            if rid in seen:
                continue
            seen.add(rid)
            pool.append(r)

    # ==================== 2 段二分引擎 ====================
    def _search_binary_k(self, candidates, target, K, order, i_order, use_hard_constraint):
        target_abs = round(abs(target), 2)
        if target_abs < ZERO_THRESHOLD:
            return [], True

        if use_hard_constraint:
            filtered = [c for c in candidates if abs(c[self.amount_field]) <= target_abs + ZERO_THRESHOLD]
        else:
            filtered = [c for c in candidates if abs(c[self.amount_field]) > ZERO_THRESHOLD]

        if not filtered or K > len(filtered):
            return None, True

        target_int = int(round(target_abs * 100))

        if order == 'desc':
            ordered = sorted(filtered, key=lambda c: -abs(c[self.amount_field]))
        else:
            ordered = sorted(filtered, key=lambda c: abs(c[self.amount_field]))

        n1 = int(round(len(ordered) / 2))
        pool1 = sorted(ordered[:n1], key=lambda c: abs(c[self.amount_field]))
        pool2 = sorted(ordered[n1:], key=lambda c: abs(c[self.amount_field]))

        a1 = [int(round(abs(c[self.amount_field]) * 100)) for c in pool1]
        a2 = [int(round(abs(c[self.amount_field]) * 100)) for c in pool2]
        n1, n2 = len(a1), len(a2)

        for i in i_order:
            if i < 0 or i > K:
                continue
            j = K - i
            if i > n1 or j > n2:
                continue

            for idx1 in combinations(range(n1), i):
                s1 = sum(a1[k] for k in idx1)
                need = target_int - s1

                if need < 0:
                    break

                if j == 0:
                    if need == 0:
                        return [pool1[k] for k in idx1], True

                elif j == 1:
                    pos = bisect.bisect_left(a2, need)
                    if pos < n2 and a2[pos] == need:
                        return [pool1[k] for k in idx1] + [pool2[pos]], True

                elif j == 2:
                    lo, hi = 0, n2 - 1
                    while lo < hi:
                        s = a2[lo] + a2[hi]
                        if s == need:
                            return [pool1[k] for k in idx1] + [pool2[lo], pool2[hi]], True
                        elif s < need:
                            lo += 1
                        else:
                            hi -= 1

                else:
                    for idx2 in combinations(range(n2), j):
                        self._combo_budget[0] -= 1
                        self.total_ops += 1
                        if self._combo_budget[0] <= 0:
                            return None, False
                        s2 = sum(a2[k] for k in idx2)
                        if s2 > need:
                            break
                        if s1 + s2 == target_int:
                            return [pool1[k] for k in idx1] + [pool2[k] for k in idx2], True

        return None, True

    # ==================== V8.1: 4 段递归引擎 ====================
    def _build_quarters(self, candidates):
        if not candidates or len(candidates) < 4:
            return []
        desc = sorted(candidates, key=lambda c: -abs(c[self.amount_field]))
        n = len(desc)
        q_size = n // 4
        quarters = []
        for k in range(4):
            start = k * q_size
            end = n if k == 3 else (k + 1) * q_size
            seg = desc[start:end]
            seg = sorted(seg, key=lambda c: abs(c[self.amount_field]))
            quarters.append(seg)
        return quarters

    def _quarter_i_orders(self, K, n_sizes):
        orders = []
        for i1 in range(min(K, n_sizes[0]) + 1):
            for i2 in range(min(K - i1, n_sizes[1]) + 1):
                for i3 in range(min(K - i1 - i2, n_sizes[2]) + 1):
                    i4 = K - i1 - i2 - i3
                    if i4 < 0 or i4 > n_sizes[3]:
                        continue
                    orders.append((i1, i2, i3, i4))
        if not orders:
            return []

        n0, n1, n2, n3 = n_sizes

        def cost_est(o):
            i1, i2, i3, i4 = o
            c1 = math.comb(n0, i1) if i1 <= n0 else 0
            c2 = math.comb(n1, i2) if i2 <= n1 else 0
            c3 = math.comb(n2, i3) if i3 <= n2 else 0
            if i4 == 0:
                jc = 1
            elif i4 == 1:
                jc = max(1, int(math.log2(n3))) if n3 > 0 else 1
            elif i4 == 2:
                jc = n3
            else:
                jc = math.comb(n3, i4) if i4 <= n3 else 0
            return c1 * c2 * c3 * jc

        orders.sort(key=cost_est)
        return orders

    def _collect_quarters(self, quarters, idx1, idx2, idx3, idx4):
        result = []
        for k in idx1:
            result.append(quarters[0][k])
        for k in idx2:
            result.append(quarters[1][k])
        for k in idx3:
            result.append(quarters[2][k])
        for k in idx4:
            result.append(quarters[3][k])
        return result

    def _search_binary_k2(self, quarters, target, K, use_hard_constraint):
        target_abs = round(abs(target), 2)
        if target_abs < ZERO_THRESHOLD:
            return [], True

        target_int = int(round(target_abs * 100))

        if use_hard_constraint:
            quarters = [
                [c for c in q if abs(c[self.amount_field]) <= target_abs + ZERO_THRESHOLD]
                for q in quarters
            ]

        n = [len(q) for q in quarters]
        if sum(n) < K or K < 2 or any(nk < 1 for nk in n):
            return None, True
        if K > sum(n):
            return None, True

        a = [[int(round(abs(c[self.amount_field]) * 100)) for c in q] for q in quarters]
        i_orders = self._quarter_i_orders(K, n)

        for i1, i2, i3, i4 in i_orders:
            if i1 > n[0] or i2 > n[1] or i3 > n[2] or i4 > n[3]:
                continue
            for idx1 in combinations(range(n[0]), i1):
                s1 = sum(a[0][k] for k in idx1)
                if s1 > target_int:
                    break
                for idx2 in combinations(range(n[1]), i2):
                    s2 = s1 + sum(a[1][k] for k in idx2)
                    if s2 > target_int:
                        break
                    for idx3 in combinations(range(n[2]), i3):
                        s3 = s2 + sum(a[2][k] for k in idx3)
                        if s3 > target_int:
                            break
                        need = target_int - s3

                        if i4 == 0:
                            if need == 0:
                                return self._collect_quarters(quarters, idx1, idx2, idx3, ()), True

                        elif i4 == 1:
                            pos = bisect.bisect_left(a[3], need)
                            if pos < n[3] and a[3][pos] == need:
                                return self._collect_quarters(quarters, idx1, idx2, idx3, (pos,)), True

                        elif i4 == 2:
                            lo, hi = 0, n[3] - 1
                            while lo < hi:
                                s = a[3][lo] + a[3][hi]
                                if s == need:
                                    return self._collect_quarters(quarters, idx1, idx2, idx3, (lo, hi)), True
                                elif s < need:
                                    lo += 1
                                else:
                                    hi -= 1

                        else:
                            for idx4 in combinations(range(n[3]), i4):
                                self._combo_budget[0] -= 1
                                self.total_ops += 1
                                if self._combo_budget[0] <= 0:
                                    return None, False
                                s4 = sum(a[3][k] for k in idx4)
                                if s4 > need:
                                    break
                                if s3 + s4 == target_int:
                                    return self._collect_quarters(quarters, idx1, idx2, idx3, idx4), True

        return None, True

    # ==================== DFS 引擎（NVN） ====================
    def _search_dfs(self, target, candidates, depth=0, budget=None):
        if budget is None:
            budget = [DFS_BUDGET]
        if budget[0] <= 0 or depth >= DFS_MAX_DEPTH:
            return None

        target_abs = round(abs(target), 2)
        if target_abs < ZERO_THRESHOLD:
            return []

        desc_top = sorted(candidates, key=lambda c: -abs(c[self.amount_field]))[:15]
        asc_top = sorted(candidates, key=lambda c: abs(c[self.amount_field]))[:15]
        seen_ids = set()
        pool = []
        for r in desc_top + asc_top:
            rid = r[self.id_field]
            if rid not in seen_ids and rid not in self._matched_ids:
                seen_ids.add(rid)
                pool.append(r)

        for i, r in enumerate(pool):
            budget[0] -= 1
            self.total_ops += 1
            if budget[0] <= 0:
                return None
            remain = round(target_abs - abs(r[self.amount_field]), 2)
            if abs(remain) < ZERO_THRESHOLD:
                return [r]
            if remain > 0:
                sub = self._search_dfs(remain, pool[i + 1:], depth + 1, budget)
                if sub is not None:
                    return [r] + sub
        return None

    # ==================== 1VN 主入口（2 段 + 4 段） ====================
    def _find_exact_combo(self, target, candidates, max_count=MAX_VN_COUNT, use_lll=None):
        if use_lll is None:
            use_lll = self._use_lll

        target = round(abs(target), 2)
        if abs(target) < ZERO_THRESHOLD:
            return []

        available = [r for r in candidates if r[self.id_field] not in self._matched_ids]
        if not available:
            return None
        if len(available) < 2:
            return None

        is_pos = available[0][self.amount_field] > 0
        combo2_table = self.pos_combo_2 if is_pos else self.neg_combo_2
        combo3_table = self.pos_combo_3 if is_pos else self.neg_combo_3

        if target in combo2_table:
            combo = combo2_table[target]
            if all(r[self.id_field] not in self._matched_ids for r in combo):
                if all((r[self.amount_field] > 0) == is_pos for r in combo):
                    return combo
        if target in combo3_table:
            combo = combo3_table[target]
            if all(r[self.id_field] not in self._matched_ids for r in combo):
                if all((r[self.amount_field] > 0) == is_pos for r in combo):
                    return combo

        N, mode, seg_ratio = self._profile(available, target)

        lll_cands = []
        records = None
        if (use_lll
                and not self._lll_disabled_local
                and self._lll_gen is not None
                and len(available) <= LLL_POOL_SKIP_THRESHOLD):
            records = [{'id': r[self.id_field], 'amount': r[self.amount_field], 'row': r}
                       for r in available]
            lll_cands = self._lll_gen.generate(records, target, top_k=LLL_TOP_K)
            if not lll_cands:
                lll_cands = modular_bucket_candidates(records, target, top_k=LLL_TOP_K)

            for idx_set in lll_cands:
                if not idx_set or len(idx_set) > max_count:
                    continue
                combo = [records[i]['row'] for i in idx_set]
                if not all((r[self.amount_field] > 0) == is_pos for r in combo):
                    continue
                s = sum(abs(r[self.amount_field]) for r in combo)
                if abs(round(s * 100) - round(target * 100)) < 0.5:
                    self._lll_consecutive_fail = 0
                    return combo

            self._lll_consecutive_fail += 1
            if self._lll_consecutive_fail >= LLL_FAIL_THRESHOLD:
                self._lll_disabled_local = True
                print(f"      ⚠️ LLL 连续失败 {LLL_FAIL_THRESHOLD} 次，本地关闭 LLL")

        search_pool = self._build_search_pool(
            available, target, lll_cands, records,
            pool_limit=N, seg_ratio=seg_ratio
        )
        if not search_pool or len(search_pool) < 2:
            return None

        # ===== 2 段快速通道 =====
        self._combo_budget = [BRANCH_SAFE_LIMIT]
        budget_exhausted = False

        for K in range(2, min(self._k_limit, max_count) + 1):
            if K > len(search_pool):
                break
            i_order = self._i_order_for_k(mode, K)
            for order in ('desc', 'asc'):
                combo, exhausted = self._search_binary_k(
                    search_pool, target, K, order, i_order, use_hard_constraint=True
                )
                if combo:
                    if all((r[self.amount_field] > 0) == is_pos for r in combo):
                        self.quarter_stats['2seg_hit'] += 1
                        return combo
                if not exhausted:
                    budget_exhausted = True
                    break
            if budget_exhausted:
                break

        # ===== 4 段补漏通道 =====
        if (ENABLE_4QUARTER_SEARCH
                and self._combo_budget[0] > 0
                and len(search_pool) >= 4):
            quarters = self._build_quarters(search_pool)
            if len(quarters) == 4 and all(len(q) >= 1 for q in quarters):
                for K in range(2, min(self._k_limit, max_count) + 1):
                    if K > len(search_pool):
                        break
                    combo, exhausted = self._search_binary_k2(
                        quarters, target, K, use_hard_constraint=True
                    )
                    if combo:
                        if all((r[self.amount_field] > 0) == is_pos for r in combo):
                            self.quarter_stats['4seg_hit'] += 1
                            return combo
                    if not exhausted:
                        self.quarter_stats['4seg_exhausted'] += 1
                        break

        return None

    # ==================== 第1步：1V1 ====================
    def _step1_1v1(self):
        t_start = time.time()
        ops_start = self.total_ops
        self._refresh_data()
        matched = 0
        total_targets = self._total_targets
        processed = 0

        pos_index = defaultdict(list)
        for r in self.pos_list:
            pos_index[round(r[self.amount_field], 2)].append(r)

        neg_index = defaultdict(list)
        for r in self.neg_list:
            neg_index[round(r[self.amount_field], 2)].append(r)

        for p_amt in list(pos_index.keys()):
            if p_amt not in pos_index:
                continue
            target = -p_amt

            while p_amt in pos_index and target in neg_index:
                if not pos_index.get(p_amt):
                    pos_index.pop(p_amt, None)
                    break
                if not neg_index.get(target):
                    neg_index.pop(target, None)
                    break

                p_row = pos_index[p_amt][0]
                n_row = neg_index[target][0]

                if p_row[self.id_field] in self._matched_ids:
                    pos_index[p_amt].pop(0)
                    continue
                if n_row[self.id_field] in self._matched_ids:
                    neg_index[target].pop(0)
                    continue

                ids = [p_row[self.id_field], n_row[self.id_field]]
                amounts = [p_row[self.amount_field], n_row[self.amount_field]]
                self._add_match(ids, amounts, '1V1')
                matched += 1

                pos_index[p_amt].pop(0)
                if not pos_index[p_amt]:
                    pos_index.pop(p_amt, None)
                neg_index[target].pop(0)
                if not neg_index[target]:
                    neg_index.pop(target, None)

            processed += 1
            if processed % 5 == 0 or processed >= total_targets:
                self._processed_targets = processed
                self._update_progress()

        self._processed_targets = total_targets
        self._update_progress(force=True)
        elapsed = time.time() - t_start
        ops = self.total_ops - ops_start
        print(f"    📊 [1V1] 耗时 {elapsed:.2f}s, 运算 {ops} 次, 配平 {matched} 组")
        return matched

    # ==================== 第2步：1VN ====================
    def _step2_1vn(self):
        t_start = time.time()
        ops_start = self.total_ops
        self._refresh_data()
        matched = 0
        total_targets = self._total_targets
        processed = 0

        if len(self.neg_list) >= 2:
            for p in self.pos_list:
                processed += 1
                if p[self.id_field] in self._matched_ids:
                    continue
                target = abs(p[self.amount_field])
                combo = self._find_exact_combo(target, self.neg_list, use_lll=self._use_lll)
                if combo is not None:
                    ids = [p[self.id_field]] + [r[self.id_field] for r in combo]
                    amounts = [p[self.amount_field]] + [r[self.amount_field] for r in combo]
                    self._add_match(ids, amounts, '1VN')
                    matched += 1
                    print(f"      ✅ 1VN 命中: {len(ids)} 行, 金额 {[round(a, 2) for a in amounts]}")
                if processed % 5 == 0 or processed >= total_targets:
                    self._processed_targets = processed
                    self._update_progress()

        self._refresh_data()

        if len(self.pos_list) >= 2:
            for n in self.neg_list:
                processed += 1
                if n[self.id_field] in self._matched_ids:
                    continue
                target = abs(n[self.amount_field])
                combo = self._find_exact_combo(target, self.pos_list, use_lll=self._use_lll)
                if combo is not None:
                    ids = [n[self.id_field]] + [r[self.id_field] for r in combo]
                    amounts = [n[self.amount_field]] + [r[self.amount_field] for r in combo]
                    self._add_match(ids, amounts, '1VN')
                    matched += 1
                    print(f"      ✅ 1VN 命中: {len(ids)} 行, 金额 {[round(a, 2) for a in amounts]}")
                if processed % 5 == 0 or processed >= total_targets:
                    self._processed_targets = processed
                    self._update_progress()

        self._processed_targets = total_targets
        self._update_progress(force=True)
        elapsed = time.time() - t_start
        ops = self.total_ops - ops_start
        print(f"    📊 [1VN] 耗时 {elapsed:.2f}s, 运算 {ops} 次, 配平 {matched} 组")
        return matched

    # ==================== 第3步：看整体 ====================
    def _step3_check_total(self):
        t_start = time.time()
        self._refresh_data()
        if len(self.pos_list) == 0 or len(self.neg_list) == 0:
            return 0
        pos_sum = sum(r[self.amount_field] for r in self.pos_list)
        neg_sum = sum(r[self.amount_field] for r in self.neg_list)
        if abs(round((pos_sum + neg_sum) * 100)) < 0.5:
            all_ids = [r[self.id_field] for r in self.pos_list] + [r[self.id_field] for r in self.neg_list]
            all_amounts = [r[self.amount_field] for r in self.pos_list] + [r[self.amount_field] for r in self.neg_list]
            self._add_match(all_ids, all_amounts, '整体配平')
            print(f"    📊 [看整体] 命中，耗时 {time.time()-t_start:.2f}s，全部配平")
            return 1
        print(f"    📊 [看整体] 未命中，耗时 {time.time()-t_start:.2f}s")
        return 0

    # ==================== 第4步：NVN（DFS + 排序转置） ====================
    def _step4_nvn(self):
        t_start = time.time()
        ops_start = self.total_ops
        self._refresh_data()
        if len(self.pos_list) < 2 or len(self.neg_list) < 2:
            return 0

        pos_available = [r for r in self.pos_list if r[self.id_field] not in self._matched_ids]
        neg_available = [r for r in self.neg_list if r[self.id_field] not in self._matched_ids]

        if len(pos_available) < 2 or len(neg_available) < 2:
            return 0

        if len(pos_available) > 15:
            pos_available = pos_available[:15]
        if len(neg_available) > 15:
            neg_available = neg_available[:15]

        matched = 0
        total_targets = self._total_targets
        processed = 0

        for p_combo in combinations(pos_available, 2):
            processed += 1
            if any(r[self.id_field] in self._matched_ids for r in p_combo):
                continue
            p_sum = sum(abs(r[self.amount_field]) for r in p_combo)
            n_combo = self._search_dfs(p_sum, neg_available)
            if n_combo is not None:
                ids = [r[self.id_field] for r in p_combo] + [r[self.id_field] for r in n_combo]
                amounts = [r[self.amount_field] for r in p_combo] + [r[self.amount_field] for r in n_combo]
                self._add_match(ids, amounts, 'NVN')
                matched += 1
                print(f"      ✅ NVN 命中: {len(ids)} 行, 金额 {[round(a, 2) for a in amounts]}")
                self._processed_targets = min(processed, total_targets)
                self._update_progress()
                break

        if matched == 0:
            self._refresh_data()
            pos_available = [r for r in self.pos_list if r[self.id_field] not in self._matched_ids]
            neg_available = [r for r in self.neg_list if r[self.id_field] not in self._matched_ids]
            if len(pos_available) < 2 or len(neg_available) < 2:
                elapsed = time.time() - t_start
                ops = self.total_ops - ops_start
                print(f"    📊 [NVN] 耗时 {elapsed:.2f}s, 运算 {ops} 次, 配平 {matched} 组")
                return matched
            if len(pos_available) > 15:
                pos_available = pos_available[:15]
            if len(neg_available) > 15:
                neg_available = neg_available[:15]

            for n_combo in combinations(neg_available, 2):
                processed += 1
                if any(r[self.id_field] in self._matched_ids for r in n_combo):
                    continue
                n_sum = sum(abs(r[self.amount_field]) for r in n_combo)
                p_combo = self._search_dfs(n_sum, pos_available)
                if p_combo is not None:
                    ids = [r[self.id_field] for r in p_combo] + [r[self.id_field] for r in n_combo]
                    amounts = [r[self.amount_field] for r in p_combo] + [r[self.amount_field] for r in n_combo]
                    self._add_match(ids, amounts, 'NVN')
                    matched += 1
                    print(f"      ✅ NVN 命中: {len(ids)} 行, 金额 {[round(a, 2) for a in amounts]}")
                    self._processed_targets = min(processed, total_targets)
                    self._update_progress()
                    break

        self._processed_targets = total_targets
        self._update_progress(force=True)
        elapsed = time.time() - t_start
        ops = self.total_ops - ops_start
        print(f"    📊 [NVN] 耗时 {elapsed:.2f}s, 运算 {ops} 次, 配平 {matched} 组")
        return matched

    def run_staged(self):
        self._update_progress(force=True)
        total_matched = 0

        self._refresh_data()
        if len(self.pos_list) == 0 or len(self.neg_list) == 0:
            return total_matched, self.match_groups, self._matched_ids

        print(f"    🔍 阶段开始: 输入 {len(self.data)} 行, 正 {len(self.pos_list)}, 负 {len(self.neg_list)}")

        pos_keys = set(round(r[self.amount_field], 2) for r in self.pos_list)
        neg_keys = set(round(r[self.amount_field], 2) for r in self.neg_list)
        self._total_targets = len(pos_keys) + len(neg_keys)
        self._processed_targets = 0
        self._update_progress(force=True)
        c1 = self._step1_1v1()
        total_matched += c1

        self._refresh_data()
        self._total_targets = len(self.pos_list) + len(self.neg_list)
        self._processed_targets = 0
        self._update_progress(force=True)
        c2 = self._step2_1vn()
        total_matched += c2

        c3 = self._step3_check_total()
        total_matched += c3

        if c3 == 0:
            self._refresh_data()
            pos_available = [r for r in self.pos_list if r[self.id_field] not in self._matched_ids]
            neg_available = [r for r in self.neg_list if r[self.id_field] not in self._matched_ids]
            if len(pos_available) >= 2 and len(neg_available) >= 2:
                total_pairs = min(len(pos_available) * len(neg_available), 100)
                self._total_targets = total_pairs if total_pairs > 0 else 1
                self._processed_targets = 0
                self._update_progress(force=True)
                c4 = self._step4_nvn()
                total_matched += c4

        self._update_progress(force=True)
        print(f"    📊 阶段结束: 共配平 {total_matched} 组, 剩余 {len(self.data) - len(self._matched_ids)} 行")
        if self.profile_stats:
            print(f"    🧬 profile 分布: {dict(self.profile_stats)}")
        if self.quarter_stats:
            print(f"    🧬 4段分布: {dict(self.quarter_stats)}")
        return total_matched, self.match_groups, self._matched_ids

    def get_unmatched_data(self):
        return self.data[~self.data[self.id_field].isin(self._matched_ids)]


# ==================== 主引擎 ====================
class ReconciliationEngine:
    def __init__(self, self_df, other_df, config_manager):
        self.self_df = self_df.copy()
        self.other_df = other_df.copy()
        self.config_manager = config_manager

        self.merged_df = None
        self.all_match_groups = []
        self.group_counter = 0

        self.self_code = str(self_df['单位编码'].iloc[0]) if '单位编码' in self_df.columns else 'SELF'
        self.other_code = str(other_df['单位编码'].iloc[0]) if '单位编码' in other_df.columns else 'OTHER'

        self._build_row_index()

        self._heartbeat_stop_event = None
        self._heartbeat_thread = None

        self._prepare_data()

    def _build_row_index(self):
        self.row_index = {}
        self.self_index = {}
        self.other_index = {}

        for idx, row in self.self_df.iterrows():
            key = f"{row['单位编码']}-{row['序号']}"
            self.row_index[key] = ('self', idx)
            self.self_index[key] = idx

        for idx, row in self.other_df.iterrows():
            key = f"{row['单位编码']}-{row['序号']}"
            self.row_index[key] = ('other', idx)
            self.other_index[key] = idx

    def _prepare_data(self):
        self.self_df['凭证编号'] = self.self_df['凭证编号'].astype(str).str.strip()
        self.other_df['凭证编号'] = self.other_df['凭证编号'].astype(str).str.strip()

        self.self_df['配平组号'] = ''
        self.self_df['配平类型'] = ''
        self.self_df['大组'] = self.self_df['凭证编号'].apply(
            self.config_manager.get_voucher_group
        )
        self.self_df['前缀组'] = self.self_df['凭证编号'].apply(
            self.config_manager.get_prefix_group
        )

        self.other_df['配平组号'] = ''
        self.other_df['配平类型'] = ''
        self.other_df['大组'] = self.other_df['凭证编号'].apply(
            self.config_manager.get_voucher_group
        )
        self.other_df['前缀组'] = self.other_df['凭证编号'].apply(
            self.config_manager.get_prefix_group
        )

        self._rebuild_merged_table()

    def _rebuild_merged_table(self):
        self_rows = self.self_df[self.self_df['配平组号'] == ''].copy()
        other_rows = self.other_df[self.other_df['配平组号'] == ''].copy()

        self_rows['行ID'] = self_rows['单位编码'].astype(str) + '-' + self_rows['序号'].astype(str)
        other_rows['行ID'] = other_rows['单位编码'].astype(str) + '-' + other_rows['序号'].astype(str)

        self_rows['凭证编号'] = self_rows['凭证编号'].astype(str).str.strip()
        other_rows['凭证编号'] = other_rows['凭证编号'].astype(str).str.strip()

        self.merged_df = pd.concat([self_rows, other_rows], ignore_index=True)
        return self.merged_df

    def _mark_matched_fast(self, row_ids, match_group_id, match_type):
        for rid in row_ids:
            if rid in self.row_index:
                table_type, idx = self.row_index[rid]
                if table_type == 'self':
                    self.self_df.at[idx, '配平组号'] = match_group_id
                    self.self_df.at[idx, '配平类型'] = match_type
                else:
                    self.other_df.at[idx, '配平组号'] = match_group_id
                    self.other_df.at[idx, '配平类型'] = match_type

    def _add_match_group(self, match_type, row_ids, amounts):
        self.group_counter += 1
        gid = f'M{self.group_counter:04d}'

        self.all_match_groups.append({
            '组号': gid,
            '类型': match_type,
            '行ID列表': row_ids,
            '金额列表': amounts,
            '合计': sum(amounts)
        })

        self._mark_matched_fast(row_ids, gid, match_type)

    def _process_reconciler_result(self, match_groups, match_type_prefix=''):
        for g in match_groups:
            row_ids = g['行ID列表']
            amounts = g['金额列表']
            match_type = g['类型']

            type_map = {
                '1V1': '1V1配平',
                '1VN': '1VN配平',
                '整体配平': '整体配平',
                'NVN': 'NVN配平'
            }
            type_name = type_map.get(match_type, match_type_prefix if match_type_prefix else match_type)
            self._add_match_group(type_name, row_ids, amounts)

    def _count_unmatched(self):
        return len(self.merged_df)

    def _log(self, msg):
        print(msg)

    def _log_progress(self, step_name, matched_count):
        self._log(f"  {step_name}: {matched_count}组")
        self._log(f"  剩余未配平行数: {self._count_unmatched()}")

    def _start_heartbeat(self, step_name):
        stop_event = threading.Event()
        self._heartbeat_stop_event = stop_event
        self._heartbeat_thread = None

        def heartbeat():
            count = 0
            while not stop_event.wait(60):
                count += 1
                if not stop_event.is_set():
                    self._log(f"  💓 {step_name} 仍在执行中... 已等待 {count*60} 秒")

        self._heartbeat_thread = threading.Thread(target=heartbeat, daemon=True)
        self._heartbeat_thread.start()

    def _stop_heartbeat(self):
        if self._heartbeat_stop_event:
            self._heartbeat_stop_event.set()

    def step1_voucher_net(self):
        self._log("\n" + "=" * 60)
        self._log("【环节1】凭证净值配平")
        self._log("=" * 60)

        self._start_heartbeat("凭证净值配平")
        start_time = time.time()

        try:
            self._rebuild_merged_table()

            if len(self.merged_df) < 2:
                self._log("  没有足够数据")
                return 0

            self._log("  📊 正在计算凭证净值...")
            voucher_net = self.merged_df.groupby('凭证编号')['金额'].sum().reset_index()
            voucher_net.columns = ['凭证编号', '净值']
            voucher_net['行ID'] = voucher_net['凭证编号'].astype(str) + '_V'
            voucher_net['金额'] = voucher_net['净值']

            voucher_net = voucher_net[~(abs(voucher_net['净值']) < ZERO_THRESHOLD)]

            if len(voucher_net) < 2:
                self._log("  没有足够凭证进行净值配平")
                return 0

            total_vouchers = len(voucher_net)
            self._log(f"  参与配平的凭证数: {total_vouchers}")
            self._log(f"  ⏳ 开始配平，请关注进度反馈...")

            reconciler = Reconciler(
                voucher_net, id_field='行ID', amount_field='金额',
                use_lll=False,
                combo2_limit=STEP1_COMBO2_LIMIT,
                combo3_limit=STEP1_COMBO3_LIMIT,
                k_limit=STEP1_K_LIMIT,
            )

            def progress_callback(processed, total, matched, elapsed):
                pct = processed / total * 100 if total > 0 else 0
                self._log(f"    ⏳ 进度: {processed}/{total} 凭证 ({pct:.1f}%), 已配平 {matched} 组, 耗时 {elapsed:.1f}s")

            reconciler.set_progress_callback(progress_callback, total_vouchers)
            matched_count, match_groups, _ = reconciler.run_staged()

            elapsed = time.time() - start_time
            self._log(f"  ✅ 配平完成，耗时 {elapsed:.1f}秒")

            self._log(f"  📝 正在标记配平结果...")
            for g in match_groups:
                row_ids = g['行ID列表']
                match_type = g['类型']

                all_original_ids = []
                for rid in row_ids:
                    if rid.endswith('_V'):
                        voucher_no = rid[:-2]
                        voucher_rows = self.merged_df[self.merged_df['凭证编号'] == voucher_no]
                        for _, row in voucher_rows.iterrows():
                            if row['行ID'] not in all_original_ids:
                                all_original_ids.append(row['行ID'])

                if all_original_ids:
                    amt_list = self.merged_df[
                        self.merged_df['行ID'].isin(all_original_ids)
                    ]['金额'].tolist()

                    total = sum(amt_list)
                    if abs(round(total * 100)) >= 1:
                        self._log(
                            f"  ⚠️ 跳过展开不平组 [{match_type}] "
                            f"净值行={row_ids} 展开行数={len(all_original_ids)} "
                            f"展开合计={total:.2f} → 交由 step2 处理"
                        )
                        continue

                    type_name = f'净值{match_type}' if match_type != '整体配平' else '净值整体配平'
                    self._add_match_group(type_name, all_original_ids, amt_list)

            self._rebuild_merged_table()

            self._log(f"  配平组数: {len(match_groups)}")
            self._log_progress("净值配平", matched_count)

            return matched_count

        finally:
            self._stop_heartbeat()

    def step2_within_voucher(self):
        self._log("\n" + "=" * 60)
        self._log("【环节2】凭证号内配平")
        self._log("=" * 60)

        self._start_heartbeat("凭证号内配平")
        start_time = time.time()

        try:
            self._rebuild_merged_table()

            if len(self.merged_df) < 2:
                self._log("  没有足够数据")
                return 0

            self._log(f"  参与配平的行数: {len(self.merged_df)}")

            voucher_groups = self.merged_df.groupby('凭证编号')
            total_vouchers = len(voucher_groups)
            total_matched = 0
            processed = 0

            self._log(f"  涉及凭证数: {total_vouchers}")
            self._log(f"  ⏳ 开始处理，每500个凭证输出一次进度...")

            for voucher, rows in voucher_groups:
                processed += 1

                if processed % 500 == 0:
                    elapsed = time.time() - start_time
                    self._log(f"    ⏳ 进度: {processed}/{total_vouchers} 凭证, 已配平 {total_matched} 组, 耗时 {elapsed:.1f}s")

                pos_check = rows[rows['金额'] > 0]
                neg_check = rows[rows['金额'] < 0]

                if len(pos_check) == 0 or len(neg_check) == 0:
                    continue

                reconciler = Reconciler(
                    rows, id_field='行ID', amount_field='金额',
                    use_lll=True,
                    combo2_limit=DEFAULT_COMBO2_LIMIT,
                    combo3_limit=DEFAULT_COMBO3_LIMIT,
                    k_limit=MAIN_K_LIMIT,
                )
                matched_count, match_groups, _ = reconciler.run_staged()

                if matched_count > 0:
                    self._process_reconciler_result(match_groups)
                    total_matched += matched_count

            self._rebuild_merged_table()

            elapsed = time.time() - start_time
            self._log(f"  ✅ 完成: {total_vouchers}个凭证, 耗时 {elapsed:.1f}秒")
            self._log_progress("凭证内配平", total_matched)

            return total_matched

        finally:
            self._stop_heartbeat()

    def step3_cross_voucher_row(self):
        self._log("\n" + "=" * 60)
        self._log("【环节3】跨凭证行配平")
        self._log("=" * 60)

        self._start_heartbeat("跨凭证行配平")
        start_time = time.time()

        try:
            self._rebuild_merged_table()

            if len(self.merged_df) < 2:
                self._log("  没有足够数据")
                return 0

            self._log(f"  参与配平的行数: {len(self.merged_df)}")

            pos_check = self.merged_df[self.merged_df['金额'] > 0]
            neg_check = self.merged_df[self.merged_df['金额'] < 0]

            if len(pos_check) == 0 or len(neg_check) == 0:
                self._log("  剩余数据全是同符号，无法配平")
                return 0

            reconciler = Reconciler(
                self.merged_df, id_field='行ID', amount_field='金额',
                use_lll=True,
                combo2_limit=DEFAULT_COMBO2_LIMIT,
                combo3_limit=DEFAULT_COMBO3_LIMIT,
                k_limit=MAIN_K_LIMIT,
            )

            total_rows = len(self.merged_df)

            def progress_callback(processed, total, matched, elapsed):
                pct = processed / total * 100 if total > 0 else 0
                self._log(f"    ⏳ 进度: {processed}/{total} 行 ({pct:.1f}%), 已配平 {matched} 组, 耗时 {elapsed:.1f}s")

            reconciler.set_progress_callback(progress_callback, total_rows)
            matched_count, match_groups, _ = reconciler.run_staged()

            self._process_reconciler_result(match_groups)

            self._rebuild_merged_table()

            elapsed = time.time() - start_time
            self._log(f"  ✅ 配平完成，耗时 {elapsed:.1f}秒")
            self._log(f"  配平组数: {len(match_groups)}")
            self._log_progress("跨行配平", matched_count)

            return matched_count

        finally:
            self._stop_heartbeat()

    def run(self):
        self._log("=" * 80)
        self._log("【财务对账系统 V8.1 - 三维协同 + 4 段递归 + 预算放开】")
        self._log("=" * 80)
        self._log(f"  LLL 预筛: {'开启' if USE_LLL else '关闭'}")
        self._log(f"    - step1: LLL 关闭, K≤{STEP1_K_LIMIT}, combo2_limit={STEP1_COMBO2_LIMIT}")
        self._log(f"    - step2/step3: LLL 开启, K≤{MAIN_K_LIMIT}, combo2_limit={DEFAULT_COMBO2_LIMIT}")
        self._log(f"  V8.0 三维协同: 峰度→N / 偏度→i_order / Neyman→seg_ratio")
        self._log(f"    池规模 N ∈ [{N_MIN}, {N_MAX}]，基准 N_BASE={N_BASE}，kurt 斜率={N_KURT_SLOPE}")
        self._log(f"  V8.1 4 段递归: {'开启' if ENABLE_4QUARTER_SEARCH else '关闭'}")
        self._log(f"    业务主形态 Q3+Q4（desc-desc/desc-asc/asc-desc/asc-asc）")
        self._log(f"  预算 BRANCH_SAFE_LIMIT = {BRANCH_SAFE_LIMIT:,}")
        self._log(f"  DFS 预算: max_depth={DFS_MAX_DEPTH}, budget={DFS_BUDGET:,}")
        self._log(f"  本单位: {len(self.self_df)}行")
        self._log(f"  对方单位: {len(self.other_df)}行")

        overall_start = time.time()

        self._rebuild_merged_table()
        self._log(f"\n  初始未配平行数: {len(self.merged_df)}")

        t0 = time.time()
        self.step1_voucher_net()
        t1 = time.time()
        self._log(f"  ⏱️ step1 耗时: {t1-t0:.1f}s")

        self.step2_within_voucher()
        t2 = time.time()
        self._log(f"  ⏱️ step2 耗时: {t2-t1:.1f}s")

        self.step3_cross_voucher_row()
        t3 = time.time()
        self._log(f"  ⏱️ step3 耗时: {t3-t2:.1f}s")

        self._log("\n" + "=" * 80)
        self._log("【最终结果】")
        self._log("=" * 80)

        self._rebuild_merged_table()

        matched_self = len(self.self_df[self.self_df['配平组号'] != ''])
        matched_other = len(self.other_df[self.other_df['配平组号'] != ''])

        self._log(f"  总行数: {len(self.self_df) + len(self.other_df)}")
        self._log(f"  已配平行数: {matched_self + matched_other}")
        self._log(f"  未配平行数: {len(self.merged_df)}")
        self._log(f"  配平组数: {len(self.all_match_groups)}")

        if len(self.merged_df) > 0:
            self._log(f"  未配平金额合计: {self.merged_df['金额'].sum():,.2f}")

        self._log(f"  总耗时: {time.time() - overall_start:.2f}秒")

    def export(self, output_file):
        self._log(f"\n导出结果到: {output_file}")

        self_rows_all = self.self_df.copy()
        self_rows_all['行ID'] = self_rows_all['单位编码'].astype(str) + '-' + self_rows_all['序号'].astype(str)

        other_rows_all = self.other_df.copy()
        other_rows_all['行ID'] = other_rows_all['单位编码'].astype(str) + '-' + other_rows_all['序号'].astype(str)

        final_merged = pd.concat([self_rows_all, other_rows_all], ignore_index=True)
        final_merged = final_merged.sort_values('行ID').reset_index(drop=True)

        output_columns = [
            '行ID', '单位编码', '序号', '凭证编号', '金额',
            '配平组号', '配平类型', '大组', '前缀组'
        ]

        all_columns = final_merged.columns.tolist()
        for col in all_columns:
            if col not in output_columns and col not in ['配平组号', '配平类型', '大组', '前缀组']:
                output_columns.append(col)

        final_merged[output_columns].to_excel(output_file, index=False)
        self._log("  导出完成!")


# ==================== 主函数 ====================
def main():
    print("=" * 80)
    print("【财务对账系统 V8.1 - 三维协同 + 4 段递归 + 预算放开】")
    print("=" * 80)

    print("\n读取数据...")

    try:
        config_df = pd.read_excel(CONFIG_FILE, dtype={'单位编码': str})
        print(f"  ✓ 配置表: {len(config_df)}行")
    except Exception as e:
        print(f"  ✗ 配置表读取失败: {e}")
        return

    config_manager = ConfigManager(config_df)
    print(f"\n  物料凭证前缀: {config_manager.material_prefixes}")
    print(f"  会计凭证前缀: {config_manager.accounting_prefixes}")

    try:
        self_df = pd.read_excel(SELF_DATA_FILE, dtype={'凭证编号': str})
        print(f"\n  ✓ 本单位: {len(self_df)}行")
    except Exception as e:
        print(f"  ✗ 本单位数据读取失败: {e}")
        return

    try:
        other_df = pd.read_excel(OTHER_DATA_FILE, dtype={'凭证编号': str})
        print(f"  ✓ 对方单位: {len(other_df)}行")
    except Exception as e:
        print(f"  ✗ 对方单位数据读取失败: {e}")
        return

    engine = ReconciliationEngine(self_df, other_df, config_manager)
    engine.run()
    engine.export(output_file)

    print("\n对账完成!")


if __name__ == "__main__":
    main()