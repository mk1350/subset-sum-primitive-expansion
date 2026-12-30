"""
=============================================================================
 次对账 V10.4.3 —— 数据驱动对账 / 全域子集和派生算法
 = 原始展开式 → 本征态（每乘数对取 1）→ 六侧面 → 派生算法的「次对账」落点
 = V10.4.2（PreScan 只记录；已有算法优先；无解才按序执行；惰性产出）
 + 对偶面窗口 s_null；双面 AND；选小面搜 min(R, s_null)

 一句话：ΣS=diff ⇔ Σ(D∖S)=0 ——「要么差集，要么配平」。
         把完备性落到恒等式层；剩下只是工程剪枝，不再动数学。

 对应论文：§4.2–§5（次对账 / 本征态 / 六侧面 / 对偶恒等式）
 论文 DOI：10.5281/zenodo.25740988（Zenodo）
=============================================================================

-----------------------------------------------------------------------------
0. 怎么读这一版（阅读顺序）
-----------------------------------------------------------------------------
  引擎（值域搜索）：
    dynamic_slices_alternating()    分片（降/升/降/升 交替）
    _build_shape_guided_ms()        MS 形态感知 guided
    shape_search_v104()             V10.4 形内引擎：ms 片多重集 + 每乘数对取 1
                                    + 下游可行区间 I_k + 二分定位
  独立类：
    NVNRecursiveSolver              V10.4.1：τ 三判据先算死 → 断崖分带
                                    → 先试后扩 → 叶子 oracle
  主类：
    ForceReconciler
      _prescan_low_branch()         V10.4.3 双面 AND（β 维独立于 α 维）
      _face_sound_check()           可证必要条件（越界/0<target<min/τ 三判据）
      _try_prescan_candidates()     V10.4.3 选小面搜（dual / primal）
      _search_extreme_squeeze()     夹逼入口：below_min → 锚点替换 → NVN 递归
      _search_anchor_replacement()  V10.4.1 锚点替换（U 惰性边界优先）
      _find_self_decomposition()    路径1 → 路径2 → PreScan记录 → 路径3 → PreScan兜底
      run()                         主循环 + 最后整体配平 + 全日志/统计

-----------------------------------------------------------------------------
1. 版本谱系
-----------------------------------------------------------------------------
  V10.4      形内定型：ms 片多重集；每乘数对取 1；下游可行区间 I_k；
             MS 层形态感知 guided；无 t 语义/带宽/吃满裁剪/ADGO 错层。
  V10.4.1    锚点替换 + NVN 递归：把「前缀锚全取」显式化为假设；
             必要门 m≤δ'≤sum(rest∖T1)、τ 三判据、断崖（Tukey/分位）、崖内/崖边；
             锚点替换（U,T1 替换）；NVNRecursiveSolver（断崖分带 + 先试后扩 + 叶子 oracle）。
  V10.4.2    PreScan 逆向 + 惰性产出：枚举 O⊆少数派（2^15）；只记录不打断
             已有算法；无解才按记录序执行；U 枚举改惰性边界优先
             combinations(range(k0−1,−1,−1),u)（防 k0=683 类 OOM）。
  V10.4.3    对偶面 + 选小面：s_null=SN−s_O；双面 AND；选小面搜 min(R,s_null)；
             候选排序 key=(min(R,s_null), |O|)；日志加 dual_state/δ₂。
             ★ 少数派二维分离：β 维（负号侧作 minority，R_max=SP）独立于
               α 维（行数少侧作 outer）；二者不共用变量（修复 PreScan 死锁）。

-----------------------------------------------------------------------------
2. 数学结论（已定论；引用时照抄）
-----------------------------------------------------------------------------
【两域纪律】值域用加（S_n、T）；计数域用乘（∏C、C(N,K)）；「乘数对」是角色名。
【对偶恒等式】ΣS=diff ⇔ Σ(D∖S)=0
               —— 差集解 S 的另一面就是零和组（整体配平 C=D∖S）；
                 对合 S↔D∖S 是双射（只有 C=∅⇔S=D 这个平凡端）。
【三恒等式】设 P=多数派(SP), N=少数派(SN), diff=SP−SN, O⊆N, sO=Σ|O|：
              s_null = SN − sO
              R      = diff + sO = SP − s_null
              R + s_null = SP            …… ①
              |S| + |C|  = n             …… ②
              |C| ≥ |N∖O|               …… ③
【主对账清场只清跨符号零和组；锚点替换是「同号内部」，主对账不管。】
【锚点】k0=N_anchor=max{k:S_k≤R}；δ=R−S_{k0}∈[0,p_{k0+1})
【替换】U⊆anchor(u,ΣU), T1⊆rest(t,ΣT1)：δ'=δ+ΣU−ΣT1, A=δ+ΣU, B=A−m,
        m=min(rest), M=p_{k0+1}
【必要门】m ≤ δ' ≤ sum(rest∖T1) ⇔ δ+ΣU ≤ sum_rest
【端点】δ'=m → 直中{m}；δ'=sum → 退化；δ'>sum → 剪
【数量界】t_min=⌈B/M⌉, t_max=max{t:s_min(t)≤B}（二分）；等量支 t_min≤u≤t_max；
          增量支 t_max≥u+1；u>t_max 剪；δ+α_min(u)≤sum_rest；u≤k0, t≤n−k0
【τ引理】|T| ≥ τ = ⌈(δ+p_{k0})/p_{k0+1}⌉
          C1 τ>n−k0 | C2 δ+p_{k0}>sum_rest | C3 s_min(τ)>δ+S_{k0}
          —— C1∨C2∨C3 可证剪；否则不得剪。
【δ>0 ⇒ |T|>|U|】；「最终行数=k0 的等量替换」不存在
【断崖】g_i=(p_i−p_{i+1})/p_{i+1}；ρ_b=p_{k0}/p_{k0+1}=1+g
         崖内 ρ≈1（近等量）；崖边 ρ≥1+θ ⇒ t≥u·ρ_b（增量/NVN）
         θ_eff=max(θ_min, Q3+1.5·IQR)（Tukey）；θ_min=1.0
【完备性】必要性剪枝可证 + 降维保留（先试后扩，不得硬剪跨片）+ 叶子枚举兜底；
         max_u/leaf_cap/budget/depth 属于「有界完备」——措辞只能是「在求解器界内」。
【最坏】最坏=输入集合的直径（sup_{D∈𝒟_all} T(D)），不是算法的能力；
        上界应写 sup_{D∈G} T(D) 或 T(D)≤2^{O(N′(D))}。
【N/N′】N 只指原始规模；N′=N−ΔN 是实例函数、可复算；ΔN=0 是「该算法未能减小 N」。
        禁用「无结构」这种说法。两域不混。

-----------------------------------------------------------------------------
3. 关键公式速查
-----------------------------------------------------------------------------
  I_k        = [δ_k − suf_max[k+1], δ_k − suf_min[k+1]]  （下游可行区间）
  必要门     : δ+ΣU ≤ sum_rest
  直中       : _k_subset_exact(rest∖{m}, t, B) 命中 → anchor∖U ∪ T1 ∪ {m}
  候选排序   : key = (min(R, s_null), len(O))
  _face_sound_check(vals,S,target) → 'zero'|'low'(δ<m)|'legal'|'no_anchor'|'below_min'|'out_of_range'
                （可证剪枝：越界/below_min/τ C1∨C2∨C3）
  选小面     : use_dual = (s_null < R)
                dual  → 找 T′⊆P, ΣT′=s_null; T=P∖T′; 解=O∪T
                primal→ 找 T⊆P,  ΣT=R;      T′=P∖T; 终审 C 零和

-----------------------------------------------------------------------------
4. 配置表（V10.4.3 默认值；改这里等于改算法边界）
-----------------------------------------------------------------------------
  BRANCH_SAFE_LIMIT       = 100_000_000
  ZERO_THRESHOLD          = 0.005
  N_MIN                   = 20
  N_HARD_CAP              = 80
  K_HARD_CAP              = 100
  K_EXTRA_STEPS           = 2
  SINGLE_SIDE_ENTRY_MAX   = 600
  SOLUTION_MODE           = 'global'         （global / per_outer）
  MAX_TOTAL_SOLUTIONS     = 1
  ALPHA_CV / BETA_KURT / GAMMA_SKEW / K_RANGE_SLACK = 30 / 8 / 2 / 1
  INNER_POOL_MIN          = 8
  MS_SHAPE_MODE           = 'guided'         （guided / off）
  EXECUTION_STRATEGY      = 'full'           （full / sample / cascade）
  NVN_THETA_MIN / NVN_CLIFF_MODE / NVN_LEAF_CAP = 1.0 / 'tukey' / 24
  NVN_MAX_DEPTH / NVN_MAX_U / NVN_BUDGET        = 8 / 4 / 200000
  PRESCAN_MAX_K           = 20               （负号侧超过此值跳过 PreScan）
  PRESCAN_DUAL_MODE       = 'sound'          （sound / and / off）

-----------------------------------------------------------------------------
5. 踩坑/注意
-----------------------------------------------------------------------------
  (1) 主对账清场（1V1/1V2/1VN/2VN/整体/凭证净值）清的是「跨符号零和组」；
      锚点替换是「同号内部」，主对账不管。
  (2) 诊断时别直接调 _search_extreme_squeeze 走大 k0：锚点替换里 U 枚举若物化会
      C(683,4)≈9e9 → OOM。已改惰性边界优先；也优先用 NVNRecursiveSolver 单测。
  (3) 「在求解器界内无替换解」的措辞要严谨（max_u=4/leaf_cap=24/budget=2e5/depth=8 有界）。
  (4) 先跑已有算法，PreScan 只记录；无解才按记录序执行——别把假警报当解。
  (5) 日志全部保留（允许用户不开 XLSX 也能复核）：
      ✅ 自分解成功 / ✅ [closest] K_solution_rows / 🛑 [global]
      F0001: … 逐组 / ✅ 配平组数 / 耗时 / 🧬 各分布统计。
  (6) 惰性纪律：能惰性产出的，绝不预计算（不退回 DP 式预表/预物化）。
  (7) 「乘数对」是角色名；两域（值域加/计数域乘）绝不能写串。
  (8) 论文主线不动：原始展开式 → 本征态 → 六侧面 → 派生算法。

-----------------------------------------------------------------------------
6. 实测/回归数据
-----------------------------------------------------------------------------
  A 套（11 行，8 正 3 负，diff −13,705.87）：
      自分解_MCS_5行 + 配平_X4_Y2(6 行)；ms_at_hit=(0,0,1,2)；tries=11；
      switch_slice=38；0.06–0.10 s
  B 套（22 行，20 正 2 负，diff −5,000）：
      自分解_MCS_5行 + 整体配平(17 行)；ms_at_hit=(0,0,0,3)；tries=25；0.11 s
  C 套（128 行：12001 + 125×100；−50000、−12001；diff −37,500）：
      rho_b=1.00 → 锚点替换入口 δ=99<100 → 直中 |U|=1 ΣU=12001 t=120 → δ'=100=min
      → 自分解_MCS_126行 + 整体配平(2 行)；夹逼统计 {below_min:1, anchor_replace_hit:1}
      对偶：s_null=12001、S_1=12001 ⇒ δ₂=0（直中 T′={12001}）；选小面一眼出
  6 月真实（1123 正 / 15 负；diff 21,591,394.78）：
      PreScan 25 候选；逐个强制低支 25/25 hit=False（低支假警报，双面 AND 后可剪至 0）
      已有算法一次夹逼命中：N_anchor=61, topN=26,593,361.92, δ=113,803.91, K=4, ops=1, 8.40 s
      rho_b=159600/158143.74=1.01
  7 月真实（615 正 / 7 负；diff −13,705.87）：
      PreScan 0 候选；closest K=4 ops=1 命中；3.43 s
  测试 D（10 正 / 10 负，diff −3066）：
      β 维修复后 100 候选；NVN 强制低支 26/100 hit=True（去重后 26，全部通过终审）
      最小解 4 行（O={N0001,N0004}，T={P0002,P0010}，ΣS=−3066）
      三层行数对照：路径 3 首解 6 行 / 下界提示 5 行 / 全遍历 4 行
  NVN 递归单测：
      anchor=[400,365,365,365,310] + rest=[300×8, 20×51, 10]；R=1810，anchor_k=5
      （δ=5<10，tukey 切两崖）→ hit=True, len=9, sum=1810
  硬件：Phenom II X3 720 DDR3 16GB（老式）/ i5-10500 DDR4 16GB（新式）
        硬件倍率 2.55–2.78×；主对账预算 5×10⁷，次对账 10⁸

-----------------------------------------------------------------------------
7. K 语义分离（别混）
-----------------------------------------------------------------------------
  K_HARD_CAP / K_layer_target / K_layer_max / K_layer_candidates / K_layer /
  N_anchor / K_gap_layer / K_solution_rows / K_breadth_depth_cap / K_slice_count
  K_slice_count = min(K, N−K)（对偶说明；当前取 K_layer，IKN 给的 K 通常 <<N/2）

-----------------------------------------------------------------------------
8. 待办（不承诺、不排期）
-----------------------------------------------------------------------------
  [ ] _face_sound_check 的 'legal' 分支语义（当前 sound 模式不硬剪 legal）
  [ ] ms_all（_build_shape_guided_ms 里 all_ms）尚未惰性化，必要时再改
  [ ] max_u / budget / leaf_cap 做成可配
  [ ] 凑一个「必须递归」的全链用例（单测已过，全链还没凑到）
  [ ] SOLUTION_MODE='min_rows' 实现（遍历 better 全部候选取最小）
=============================================================================
"""
import pandas as pd
from itertools import combinations, combinations_with_replacement
import time, math, bisect
from collections import defaultdict

# ==================== 数据路径 ====================
# 输入：主对账输出（默认吃 sample_primary_output.xlsx）；
# 若单独测试次对账，可改指向 data/test_D.xlsx
INPUT_FILE = "data/sample_primary_output.xlsx"
OUTPUT_FILE = "output_secondary.xlsx"

# 或者跑测试 D（26 解反例）：
# INPUT_FILE = "data/test_D.xlsx"
# OUTPUT_FILE = "output_test_D.xlsx"

ZERO_THRESHOLD = 0.005
BRANCH_SAFE_LIMIT = 100000000
N_MIN = 20
N_HARD_CAP = 100
N_CALC_BUDGET = BRANCH_SAFE_LIMIT // 2
K_HARD_CAP = 100
K_EXTRA_STEPS = 5
SINGLE_SIDE_ENTRY_MAX = 600
SOLUTION_MODE = 'global'
SOLUTIONS_PER_K = 1
MAX_TOTAL_SOLUTIONS = 2
ALPHA_CV = 30.0
BETA_KURT = 8.0
GAMMA_SKEW = 2.0
K_RANGE_SLACK = 1.0
INNER_POOL_MIN = 8
ENABLE_SQUEEZE_SPLIT = True
ENABLE_DYNAMIC_MULTIPLIER_PAIR = True
ENABLE_V102_FALLBACK = False
MS_SHAPE_MODE = 'guided'
MS_SHAPE_MAX_STEPS = 8
EXECUTION_STRATEGY = 'full'
NVN_THETA_MIN = 1.0
NVN_CLIFF_MODE = 'tukey'
NVN_LEAF_CAP = 24
NVN_MAX_DEPTH = 8
NVN_MAX_U = 4
NVN_BUDGET = 200000
PRESCAN_MAX_K = 20
PRESCAN_DUAL_MODE = 'sound'   # 'sound'=可证剪枝+选面（默认，数学可靠）| 'and'=旧启发式硬剪 | 'off'

def _k_max_allowed(budget, n_max):
    k = 1
    while k < n_max and math.comb(n_max, k) <= budget:
        k += 1
    return k - 1


def _n_max_from_K(K_layer, budget):
    if K_layer <= 4:
        return N_HARD_CAP
    k_half = K_layer // 2
    tc = int(math.sqrt(budget))
    n = k_half
    while n < 1000:
        if math.comb(n, min(k_half, n)) > tc:
            break
        n += 1
    return min(N_HARD_CAP, 2 * (n - 1))


K_breadth_depth_cap = _k_max_allowed(BRANCH_SAFE_LIMIT, N_HARD_CAP)


def dynamic_slices_alternating(desc_pool, K_slice_count):
    n = len(desc_pool)
    if K_slice_count <= 0 or n == 0:
        return [], []
    base = sorted(desc_pool, key=lambda c: -abs(c['金额']))
    q = max(1, n // K_slice_count)
    slices, dir_sign = [], []
    for i in range(K_slice_count):
        start = i * q
        end = n if i == K_slice_count - 1 else (i + 1) * q
        seg = base[start:end]
        seg = sorted(seg, key=lambda c: -abs(c['金额'])) if i % 2 == 0 else sorted(seg, key=lambda c: abs(c['金额']))
        dir_sign.append(+1 if i % 2 == 0 else -1)
        if seg:
            slices.append(seg)
    return slices, dir_sign


def _build_shape_guided_ms(vals_sorted, K, target_abs):
    m = len(vals_sorted)
    all_ms = list(combinations_with_replacement(range(m), K))
    if m != K or K < 3:
        return all_ms
    D_min = K - 1
    vmin = vals_sorted[D_min]
    lo_w = target_abs - vmin[-1]
    hi_w = target_abs - vmin[0]

    def _U(c):
        return sum(sum(vals_sorted[i][-c[i]:]) for i in range(m) if c[i] > 0)

    def _L(c):
        return sum(sum(vals_sorted[i][:c[i]]) for i in range(m) if c[i] > 0)

    def _mk(c):
        return tuple(i for i in range(m) for _ in range(c[i]))

    order, seen = [], set()

    def _push(ms):
        if ms not in seen:
            seen.add(ms)
            order.append(ms)

    c0 = [1] * K
    U0, L0 = _U(c0), _L(c0)
    if L0 - ZERO_THRESHOLD <= target_abs <= U0 + ZERO_THRESHOLD:
        _push(_mk(c0))
    elif U0 < target_abs:
        mid = K // 2
        if mid >= D_min:
            mid = D_min - 1
        mid = max(mid, 0)
        w = c0[:]
        w[D_min] = 0
        w[mid] = 0
        r = target_abs - _U(w)
        neigh = [i for i in (mid - 1, mid + 1) if 0 <= i < D_min]
        pool_i = neigh if neigh else list(range(D_min))
        cand = []
        for i in pool_i:
            if w[i] < len(vals_sorted[i]):
                cand.append((abs(vals_sorted[i][-(w[i] + 1)] - r), abs(i - mid), i))
        if cand:
            cand.sort()
            w[cand[0][2]] += 1
            for _ in range(MS_SHAPE_MAX_STEPS):
                Uw = _U(w)
                if lo_w - ZERO_THRESHOLD <= Uw <= hi_w + ZERO_THRESHOLD:
                    f = w[:]
                    f[D_min] = 1
                    _push(_mk(f))
                    break
                best = None
                for i in range(D_min):
                    if w[i] >= len(vals_sorted[i]):
                        continue
                    inc = vals_sorted[i][-(w[i] + 1)]
                    for j in range(D_min):
                        if j == i or w[j] <= 0:
                            continue
                        U2 = Uw + inc - vals_sorted[j][-w[j]]
                        d = 0.0 if (lo_w - ZERO_THRESHOLD <= U2 <= hi_w + ZERO_THRESHOLD) \
                            else min(abs(U2 - lo_w), abs(U2 - hi_w))
                        key = (d, abs(i - mid))
                        if best is None or key < best[0]:
                            best = (key, i, j)
                if best is None:
                    break
                w[best[1]] += 1
                w[best[2]] -= 1
    for ms in all_ms:
        if ms not in seen:
            seen.add(ms)
            order.append(ms)
    return order


def shape_search_v104(reconciler, pool, target, K_slice_count, budget):
    target_abs = round(abs(target), 2)
    if target_abs < ZERO_THRESHOLD:
        return [], True, 0
    if not pool or len(pool) < 2:
        return None, False, 0
    K = min(K_slice_count, len(pool))
    slices, _ = dynamic_slices_alternating(pool, K)
    m = len(slices)
    if m == 0:
        return None, False, 0
    vals_canon, vals_sorted, canon_sorted = [], [], []
    for i, s in enumerate(slices):
        vc = [abs(e['金额']) for e in s]
        vals_canon.append(vc)
        pairs = sorted((vc[k], k) for k in range(len(vc)))
        vals_sorted.append([p[0] for p in pairs])
        canon_sorted.append([p[1] for p in pairs])
    reconciler._log(f"        📊 [v104] K(乘数对)={K} 切片数={m} | MS形态感知={MS_SHAPE_MODE} | 预算={budget:,}")
    ms_order = list(combinations_with_replacement(range(m), K)) if MS_SHAPE_MODE == 'off' \
        else _build_shape_guided_ms(vals_sorted, K, target_abs)
    reconciler.dmp_stats['v104_ms_total'] = len(ms_order)
    reconciler.dmp_stats['v104_ms_first'] = ms_order[0] if ms_order else ()
    ops, result = [0], [None]

    for ms_idx, ms in enumerate(ms_order):
        if ops[0] >= budget:
            break
        cnt = {}
        for i in ms:
            cnt[i] = cnt.get(i, 0) + 1
        if any(c > len(vals_sorted[i]) for i, c in cnt.items()):
            continue
        tmn = sum(sum(vals_sorted[i][:c]) for i, c in cnt.items())
        tmx = sum(sum(vals_sorted[i][-c:]) for i, c in cnt.items())
        if tmn > target_abs + ZERO_THRESHOLD or tmx < target_abs - ZERO_THRESHOLD:
            reconciler.dmp_stats['switch_slice'] += 1
            continue
        suf_min, suf_max = [0.0] * (K + 1), [0.0] * (K + 1)
        for k in range(K - 1, -1, -1):
            c = {}
            for j in range(k, K):
                c[ms[j]] = c.get(ms[j], 0) + 1
            suf_min[k] = sum(sum(vals_sorted[i][:v]) for i, v in c.items())
            suf_max[k] = sum(sum(vals_sorted[i][-v:]) for i, v in c.items())
        rem_same = [0] * K
        for k in range(K - 1, -1, -1):
            if k + 1 < K and ms[k + 1] == ms[k]:
                rem_same[k] = rem_same[k + 1] + 1
        picked = []

        def rec(k, sso):
            if ops[0] >= budget:
                return False
            if k == K:
                ops[0] += 1
                if abs(sso - target_abs) < ZERO_THRESHOLD:
                    result[0] = [slices[i][idx] for (i, idx) in picked]
                    return True
                return False
            dk = target_abs - sso
            if dk < suf_min[k] - ZERO_THRESHOLD or dk > suf_max[k] + ZERO_THRESHOLD:
                reconciler.dmp_stats['switch_slice'] += 1
                return False
            i = ms[k]
            sv, sc = vals_sorted[i], canon_sorted[i]
            lo, hi = dk - suf_max[k + 1], dk - suf_min[k + 1]
            s_i = picked[-1][1] + 1 if (k > 0 and ms[k] == ms[k - 1]) else 0
            e_i = len(sv) - 1 - rem_same[k]
            if s_i > e_i:
                return False
            a = bisect.bisect_left(sv, lo - ZERO_THRESHOLD)
            b = bisect.bisect_right(sv, hi + ZERO_THRESHOLD) - 1
            if a > b:
                return False
            cand_idx = sorted(sc[p] for p in range(a, b + 1) if s_i <= sc[p] <= e_i)
            if not cand_idx:
                return False
            for ci in cand_idx:
                if ops[0] >= budget:
                    return False
                reconciler.dmp_stats['v104_tries'] += 1
                picked.append((i, ci))
                if rec(k + 1, sso + vals_canon[i][ci]):
                    return True
                picked.pop()
            return False

        if rec(0, 0.0):
            reconciler.dmp_stats['v104_engine_hit'] += 1
            reconciler.dmp_stats['v104_ms_index_at_hit'] = ms_idx
            reconciler.dmp_stats['v104_ms_at_hit'] = ms
            return result[0], True, ops[0]
    return None, False, ops[0]


# ==================== 独立 NVN 递归求解器 ====================
class NVNRecursiveSolver:
    def __init__(self, theta_min=1.0, cliff_mode='tukey', leaf_cap=24,
                 max_depth=8, max_u=4, budget=200000, val_of=None):
        self.theta_min, self.cliff_mode = theta_min, cliff_mode
        self.leaf_cap, self.max_depth, self.max_u = leaf_cap, max_depth, max_u
        self.budget = budget
        self.val_of = val_of if val_of is not None else (lambda c: abs(float(c['金额'])))
        self.last_theta = theta_min
        self._used = 0

    def _prefix(self, vals):
        S, s = [], 0.0
        for v in vals:
            s += v
            S.append(s)
        return S

    def _smin(self, asc):
        out, s = [0.0], 0.0
        for v in asc:
            s += v
            out.append(s)
        return out

    def _anchor_index(self, S, target):
        if not S or S[-1] < target - 1e-9 or S[0] > target + 1e-9:
            return 0
        lo, hi = 0, len(S) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if S[mid] <= target:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    def _cliff_threshold(self, vals):
        n = len(vals)
        if n < 2:
            return self.theta_min
        gs = sorted((vals[i] - vals[i + 1]) / max(vals[i + 1], 1e-9) for i in range(n - 1))

        def Q(p):
            k = (len(gs) - 1) * p
            f = int(k)
            c = min(f + 1, len(gs) - 1)
            return gs[f] + (gs[c] - gs[f]) * (k - f)

        if self.cliff_mode == 'tukey':
            q1, q3 = Q(0.25), Q(0.75)
            thr = q3 + 1.5 * (q3 - q1)
        elif self.cliff_mode == 'p90':
            thr = Q(0.90)
        else:
            thr = self.theta_min
        self.last_theta = max(self.theta_min, thr)
        return self.last_theta

    def _build_bands(self, vals):
        n = len(vals)
        if n == 0:
            return []
        th = self._cliff_threshold(vals)
        bands, start = [], 0
        for i in range(n - 1):
            if (vals[i] - vals[i + 1]) / max(vals[i + 1], 1e-9) >= th:
                bands.append((start, i))
                start = i + 1
        bands.append((start, n - 1))
        return [dict(L=L, R=R, n=R - L + 1, H=vals[L], Lv=vals[R], S=sum(vals[L:R + 1]))
                for (L, R) in bands]

    @staticmethod
    def _band_of(bands, k):
        for j, b in enumerate(bands):
            if b['L'] <= k <= b['R']:
                return j
        return -1

    def _subset_sum(self, items, target, budget=20000):
        vals = [self.val_of(c) for c in items]
        n = len(vals)
        res, used = [None], [0]

        def dfs(i, need, acc):
            if res[0] is not None or used[0] > budget:
                return
            used[0] += 1
            if abs(need) < 1e-9:
                res[0] = list(acc)
                return
            if i >= n or need < -1e-9:
                return
            if sum(vals[i:]) < need - 1e-9:
                return
            if vals[i] <= need + 1e-9:
                acc.append(items[i])
                dfs(i + 1, need - vals[i], acc)
                acc.pop()
            dfs(i + 1, need, acc)

        dfs(0, target, [])
        return res[0]

    def solve(self, items, target, anchor_k=None, prefix_sums=None, bands=None):
        self._used = 0
        return self._rec([], items, abs(target), 0, anchor_k, prefix_sums, bands)

    def _rec(self, committed, items, target, depth, anchor_k=None, prefix_sums=None, bands=None):
        if target < 1e-9:
            return list(committed), True
        items = sorted(items, key=lambda c: -self.val_of(c))
        n = len(items)
        if n < 2 or depth > self.max_depth or self._used > self.budget:
            return None, False
        if n <= self.leaf_cap:
            sol = self._subset_sum(items, target, budget=200000)
            return (list(committed) + sol, True) if sol is not None else (None, False)
        vals = [self.val_of(c) for c in items]
        use_in = (depth == 0)
        S = prefix_sums if (use_in and prefix_sums is not None and len(prefix_sums) == n) else self._prefix(vals)
        k0 = anchor_k if (use_in and anchor_k is not None) else self._anchor_index(S, target)
        if k0 <= 0 or k0 >= n:
            sol = self._subset_sum(items, target)
            return (list(committed) + sol, True) if sol is not None else (None, False)
        top, rest = items[:k0], items[k0:]
        delta = target - S[k0 - 1]
        if abs(delta) < 1e-9:
            return list(committed) + top, True
        m = min(vals[k0:])
        if delta >= m - 1e-9:
            sol = self._subset_sum(rest, delta)
            return (list(committed) + top + sol, True) if sol is not None else (None, False)
        pk0, pk1 = vals[k0 - 1], vals[k0]
        sum_rest = sum(vals[k0:])
        Sk0 = S[k0 - 1]
        smin_arr = self._smin(sorted(vals[k0:]))
        tau = int(math.ceil((delta + pk0) / max(pk1, 1e-9) - 1e-12))
        if (tau > (n - k0)) or (delta + pk0 > sum_rest + 1e-9) or \
           (tau <= len(smin_arr) - 1 and smin_arr[tau] > delta + Sk0 + 1e-9):
            return None, False
        bd = bands if (use_in and bands is not None) else self._build_bands(vals)
        j = self._band_of(bd, k0 - 1)
        u_cases = []
        for u_size in range(1, min(self.max_u, k0) + 1):
            for idxs in combinations(range(k0 - 1, -1, -1), u_size):
                self._used += 1
                if self._used > self.budget:
                    return None, False
                su = sum(vals[i] for i in idxs)
                base = delta + su
                if base > sum_rest + 1e-9 or base < m - 1e-9:
                    continue
                left = [top[i] for i in range(k0) if i not in set(idxs)]
                u_cases.append((base, left))
        if not u_cases:
            return None, False
        if j < 0:
            Q, nxt = list(rest), len(bd)
        else:
            Q, nxt = list(items[k0: bd[j]['R'] + 1]), j + 1
        while True:
            if Q:
                SQ = sum(self.val_of(c) for c in Q)
                for base, left in u_cases:
                    if base > SQ + 1e-9:
                        continue
                    res, ok = self._rec(list(committed) + left, Q, base, depth + 1)
                    if ok:
                        return res, True
            if nxt >= len(bd):
                break
            Q += items[bd[nxt]['L']: bd[nxt]['R'] + 1]
            nxt += 1
        return None, False


# ==================== 主类 ====================
class ForceReconciler:
    def __init__(self, df):
        self.df = df.copy()
        self.matched_ids = set()
        self.match_groups = []
        self.group_counter = 0
        self.total_attempts = 0
        self.start_time = 0
        self.solutions_by_k = defaultdict(list)
        self.global_stop = False
        self.profile_stats = defaultdict(int)
        self.squeeze_stats = defaultdict(int)
        self.dmp_stats = defaultdict(int)
        self.prescan_stats = defaultdict(int)
        self.anchor_consumed_ids = set()
        self._init_data()

    def _log(self, msg):
        print(msg)

    def _init_data(self):
        mask = (self.df['配平组号'].isna()) | (self.df['配平组号'] == '') | \
               (self.df['配平类型'].isna()) | (self.df['配平类型'] == '')
        self.unmatched = self.df[mask].copy()
        self.pos_list, self.neg_list = [], []
        for _, row in self.unmatched.iterrows():
            a = row['金额']
            if a > ZERO_THRESHOLD:
                self.pos_list.append(row.to_dict())
            elif a < -ZERO_THRESHOLD:
                self.neg_list.append(row.to_dict())
        self.row_index = {r['行ID']: r.to_dict() for _, r in self.unmatched.iterrows()}
        self.neg_abs_dict = defaultdict(list)
        for nn in self.neg_list:
            self.neg_abs_dict[round(abs(nn['金额']), 2)].append(nn)
        self._log(f"  📊 正数: {len(self.pos_list)} 条, 负数: {len(self.neg_list)} 条")
        self._log(f"  📊 正数总额: {sum(p['金额'] for p in self.pos_list):.2f}")
        self._log(f"  📊 负数总额: {sum(n['金额'] for n in self.neg_list):.2f}")
        self._log(f"  🎯 业务模式: {SOLUTION_MODE} | MS形态感知={MS_SHAPE_MODE} | 执行策略={EXECUTION_STRATEGY}")
        self._log(f"  🎯 预算: {BRANCH_SAFE_LIMIT:,} | K_HARD_CAP={K_HARD_CAP} | N_HARD_CAP={N_HARD_CAP}")
        self._log(f"  🎯 PreScan: MaxK={PRESCAN_MAX_K} | NVN: theta_min={NVN_THETA_MIN} "
                  f"mode={NVN_CLIFF_MODE} leaf_cap={NVN_LEAF_CAP}")

    def _is_matched(self, row_id):
        return row_id in self.matched_ids

    def _mark_matched(self, ids):
        self.matched_ids.update(ids)

    def _add_match_group(self, row_ids, amounts, match_type):
        self.group_counter += 1
        gid = f'F{self.group_counter:04d}'
        self.match_groups.append({'组号': gid, '类型': match_type,
                                  '行ID列表': row_ids, '金额列表': amounts, '合计': sum(amounts)})
        self._mark_matched(row_ids)
        for rid in row_ids:
            m = self.df['行ID'] == rid
            self.df.loc[m, '配平组号'] = gid
            self.df.loc[m, '配平类型'] = match_type

    def _get_available_pos(self):
        return [p for p in self.pos_list if not self._is_matched(p['行ID'])]

    def _get_available_neg(self):
        return [n for n in self.neg_list if not self._is_matched(n['行ID'])]

    def _moments(self, xs):
        n = len(xs)
        if n < 4:
            return 0.0, 0.0, 0.0, 0.0, 0.0
        m = sum(xs) / n
        v = sum((a - m) ** 2 for a in xs) / n
        s = v ** 0.5
        if s < 1e-9:
            return m, s, 0.0, 0.0, 0.0
        m3 = sum((a - m) ** 3 for a in xs) / n
        m4 = sum((a - m) ** 4 for a in xs) / n
        return m, s, s / m if m > 0 else 0.0, m3 / s ** 3, m4 / s ** 4 - 3.0

    def _infer_IKN(self, inner_amounts, remain_abs):
        n = len(inner_amounts)
        if n < INNER_POOL_MIN:
            self.profile_stats['fallback_small'] += 1
            return 2, 4, min(n, 30), min(n, 30), 'none'
        mu, sg, cv, skew, kurt = self._moments(inner_amounts)
        K_stat = int(BETA_KURT / (1 + max(0, kurt)))
        sa = sorted(inner_amounts)
        p90 = sa[min(int(0.9 * len(sa)), len(sa) - 1)] if sa else 0
        Kr = math.ceil(remain_abs / p90 * K_RANGE_SLACK) if p90 > 0 else K_HARD_CAP
        Kt = min(K_HARD_CAP, max(4, K_stat, Kr))
        Km = min(K_HARD_CAP, Kt + K_EXTRA_STEPS)
        Nd = _n_max_from_K(Kt, N_CALC_BUDGET)
        Ncv = min(N_HARD_CAP, max(int(ALPHA_CV / (cv + 0.1)), int(0.5 * n)))
        Nt = max(N_MIN, min(min(Nd, Ncv), N_HARD_CAP, n))
        I = max(0, min(Kt, Kt // 2 + int(GAMMA_SKEW * skew)))
        mode = 'sym' if (kurt > 0 and abs(skew) <= 0.5) else \
            ('desc' if (kurt > 0 and skew > 0.5) else ('asc' if (kurt > 0 and skew < -0.5) else 'none'))
        self.profile_stats[f'mode_{mode}'] += 1
        self.profile_stats[f'K_layer_target_{Kt}'] += 1
        self.profile_stats[f'dynamic_N_K{Kt}'] = Nt
        return I, Kt, Km, Nt, mode

    def _build_pool_with_N(self, valid, Nt):
        n = len(valid)
        if n <= Nt:
            return list(valid)
        step = n / Nt
        return [valid[min(int(k * step), n - 1)] for k in range(Nt)]

    def _build_K_candidates(self, t, mx):
        c = list(range(2, mx + 1))
        c.sort(key=lambda k: (abs(k - t), k))
        return c

    def _search_pure_single_side(self, candidates, target):
        ta = round(abs(target), 2)
        if ta < ZERO_THRESHOLD:
            return []
        filtered = [c for c in candidates if abs(c['金额']) <= ta + ZERO_THRESHOLD]
        if not filtered:
            return None
        if len(filtered) > SINGLE_SIDE_ENTRY_MAX:
            self._log(f"     ⚠️ 路径2 入口守卫触发: filtered={len(filtered)} > {SINGLE_SIDE_ENTRY_MAX}，交路径3")
            return None
        combo, hit = self._reconcile_pool(filtered, target, outer_idx=0, tag='path2-single-side')
        return combo if (hit and combo) else None

    def _reconcile_pool(self, pool, target, outer_idx=0, tag='pool'):
        ta = round(abs(target), 2)
        if ta < ZERO_THRESHOLD:
            return [], True
        if not pool or len(pool) < 2:
            return None, False
        sign = 1 if pool[0]['金额'] > 0 else -1
        if sign * target < 0 or not ENABLE_DYNAMIC_MULTIPLIER_PAIR:
            return None, False
        inner = [abs(c['金额']) for c in pool]
        It, Kt, Km, Nt, mode = self._infer_IKN(inner, ta)
        Kc = self._build_K_candidates(Kt, Km)
        inner_pool = self._build_pool_with_N(pool, Nt) if EXECUTION_STRATEGY == 'sample' else list(pool)
        if len(inner_pool) < 2:
            return None, False
        self._log(f"        📊 [v104 {tag}] target={target:.2f} | K_layer_target={Kt} K_layer_max={Km} | 池={len(inner_pool)}")
        for K_layer in Kc:
            if self.global_stop:
                break
            if K_layer > len(inner_pool):
                continue
            combo, hit, ops = shape_search_v104(self, inner_pool, target, K_layer, BRANCH_SAFE_LIMIT)
            self._log(f"        📊 [v104] K(乘数对)={K_layer} | ops={ops:,} | hit={hit}")
            if hit and combo:
                self.dmp_stats['v104_hit'] += 1
                return combo, True
        self.dmp_stats['v104_miss'] += 1
        return None, False

    def _squeeze_n_min(self, desc_pool, remain_abs):
        if not desc_pool:
            return 0
        S, s = [], 0.0
        for c in desc_pool:
            s += abs(c['金额'])
            S.append(s)
        if S[-1] < remain_abs - ZERO_THRESHOLD or S[0] > remain_abs + ZERO_THRESHOLD:
            return 0
        lo, hi = 0, len(S) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if S[mid] <= remain_abs:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    # ---- V10.4.3 单面窗口（同一把尺，两面对称） ----
    @staticmethod
    def _face_window(S, m, target):
        k = bisect.bisect_right(S, target)
        if k <= 0:
            return 'no_anchor', 0, None
        d = target - S[k - 1]
        if abs(d) < ZERO_THRESHOLD:
            return 'zero', k, d
        return ('low' if d < m - ZERO_THRESHOLD else 'legal'), k, d

    def _face_sound_check(self, vals, S, target):
        """
        可证必要条件检查（只做数学站得住的剪枝）。
        返回 (passes, state, k0, delta, tau)：
          passes=False ⇒ 可证 P 中无子集和为 target（可剪）
          state ∈ {'zero','low','legal','no_anchor','below_min','out_of_range'}
        依据仅三条：①越界 ②0<target<min(P) ③τ 三判据（可证）。
        """
        n = len(vals)
        if n == 0:
            return False, 'out_of_range', 0, None, 0
        SP = S[-1]
        m = vals[-1]
        if target < -ZERO_THRESHOLD or target > SP + ZERO_THRESHOLD:
            return False, 'out_of_range', 0, None, 0
        if abs(target) < ZERO_THRESHOLD:
            return True, 'zero', 0, 0.0, 0
        if target < m - ZERO_THRESHOLD:                     # 可证
            return False, 'below_min', 0, target, 0
        k0 = bisect.bisect_right(S, target)
        if k0 <= 0:
            return True, 'no_anchor', 0, None, 0            # 不能证否 → 保留
        d = target - S[k0 - 1]
        if abs(d) < ZERO_THRESHOLD:
            return True, 'zero', k0, d, 0
        state = 'low' if d < m - ZERO_THRESHOLD else 'legal'
        if k0 >= n:
            return True, state, k0, d, 0
        pk0, pk1 = vals[k0 - 1], vals[k0]
        sum_rest = SP - S[k0 - 1]
        tau = int(math.ceil((d + pk0) / max(pk1, 1e-9) - 1e-12))
        if tau > n - k0:                                   # C1（先判，τ≤n−k0 才谈 C3）
            return False, state, k0, d, tau
        if d + pk0 > sum_rest + ZERO_THRESHOLD:            # C2
            return False, state, k0, d, tau
        s_min_tau = sum(vals[n - tau:]) if tau > 0 else 0.0   # ★ 等价于 smin[tau]，免排序
        if s_min_tau > d + S[k0 - 1] + ZERO_THRESHOLD:     # C3
            return False, state, k0, d, tau
        return True, state, k0, d, tau
        # pk0, pk1 = vals[k0 - 1], vals[k0]
        # sum_rest = SP - S[k0 - 1]
        # tau = int(math.ceil((d + pk0) / max(pk1, 1e-9) - 1e-12))
        # asc = sorted(vals[k0:])       
        # smin = [0.0]
        # for v in asc:
        #     smin.append(smin[-1] + v)
        # if tau > n - k0:                                    # C1
        #     return False, state, k0, d, tau
        # if d + pk0 > sum_rest + ZERO_THRESHOLD:             # C2
        #     return False, state, k0, d, tau
        # if tau <= len(smin) - 1 and smin[tau] > d + S[k0 - 1] + ZERO_THRESHOLD:   # C3
        #     return False, state, k0, d, tau
        # return True, state, k0, d, tau
        
    # ---- PreScan（记录；双面 AND） ----
    def _prescan_low_branch(self, majority, minority, diff):
        desc = sorted(majority, key=lambda c: -abs(c['金额']))
        vals = [abs(c['金额']) for c in desc]
        n = len(vals)
        if n < 2:
            return []
        S, s = [], 0.0
        for v in vals:
            s += v
            S.append(s)
        m = vals[-1]                                    # ★ 补回
        SN = sum(abs(c['金额']) for c in minority)
        K = len(minority)
        if K <= 0 or K > PRESCAN_MAX_K:
            self.prescan_stats['skip_k'] += 1
            return []
        cand = []
        for r in range(1, K + 1):
            for comb in combinations(range(K), r):
                sO = sum(abs(minority[i]['金额']) for i in comb)
                R = diff + sO
                s_null = SN - sO
                if R <= ZERO_THRESHOLD or s_null < -ZERO_THRESHOLD:
                    continue
                # ★ 便宜门先做：原面低支 0<δ<m（把 32768 砍到 ~25）
                k0 = bisect.bisect_right(S, R)
                if k0 <= 0 or k0 >= n:
                    continue
                d1 = R - S[k0 - 1]
                if not (d1 > ZERO_THRESHOLD and d1 < m - ZERO_THRESHOLD):
                    continue
                ok1, st1, k0b, d1b, tau1 = self._face_sound_check(vals, S, R)
                if not ok1:
                    self.prescan_stats['primal_cut_sound'] += 1
                    continue
                # 只扫低支（legal/zero 由已有算法负责）
                # if st1 != 'low':          
                #     continue
                
                ok2, st2, k2, d2, tau2 = self._face_sound_check(vals, S, s_null)
                if not ok2:
                    self.prescan_stats['dual_cut_sound'] += 1
                    self.prescan_stats[f'dual_cut_sound_{st2}'] += 1
                    continue
                if PRESCAN_DUAL_MODE == 'and' and st2 not in ('zero', 'low'):
                    self.prescan_stats['dual_cut_heuristic'] += 1
                    self.prescan_stats[f'dual_cut_{st2}'] += 1
                    continue
                cand.append(dict(O=[minority[i] for i in comb], sO=sO, R=R, sNull=s_null,
                                 k0=k0, delta=d1, tau=tau1,
                                 g=(vals[k0 - 1] - vals[k0]) / max(vals[k0], 1e-9),
                                 dual_state=st2, dual_delta=d2, dual_tau=tau2))
        cand.sort(key=lambda d: (min(d['R'], d['sNull']), len(d['O'])))
        return cand

    def _solve_inner_subset(self, pool, target, tag='inner-subset'):
        ta = round(abs(target), 2)
        if ta < ZERO_THRESHOLD:
            return []
        desc = sorted(pool, key=lambda c: -abs(c['金额']))
        topK = sum(abs(x['金额']) for x in desc[:K_breadth_depth_cap])
        is_ext = ENABLE_SQUEEZE_SPLIT and (topK < ta - ZERO_THRESHOLD)
        if is_ext:
            fc, hit = self._search_extreme_squeeze(pool, ta, [])
            return list(fc) if (hit and fc) else None
        combo, hit = self._reconcile_pool(pool, ta, outer_idx=-1, tag=tag)
        return list(combo) if (hit and combo) else None

    def _verify_final_judgment(self, got):
        """终审：ΣS=diff ⇔ Σ(D∖S)=0。返回 (ok, sumS, sumC)。"""
        avail = self._get_available_pos() + self._get_available_neg()
        ids = {r['行ID'] for r in got}
        sumS = sum(r['金额'] for r in avail if r['行ID'] in ids)
        sumC = sum(r['金额'] for r in avail if r['行ID'] not in ids)
        diff = sum(r['金额'] for r in avail)
        ok = abs(sumS - diff) < ZERO_THRESHOLD and abs(sumC) < ZERO_THRESHOLD
        return ok, sumS, sumC

    def _try_prescan_candidates(self, pres, inner_list, seen):
        """遍历全部候选，收集至 MAX_TOTAL_SOLUTIONS 或候选耗尽。"""
        for c in pres:
            total = sum(len(v) for v in self.solutions_by_k.values())
            if total >= MAX_TOTAL_SOLUTIONS:
                self.global_stop = True
                break
            R, s_null, O = c['R'], c['sNull'], c['O']
            use_dual = (s_null < R)
            if use_dual:
                Tp = self._solve_inner_subset(inner_list, s_null, tag=f'prescan-dual-|O|{len(O)}')
                if Tp is None:
                    continue
                ids = {r['行ID'] for r in Tp}
                T = [x for x in inner_list if x['行ID'] not in ids]
                got = list(O) + list(T)
            else:
                T = self._solve_inner_subset(inner_list, R, tag=f'prescan-|O|{len(O)}')
                if T is None:
                    continue
                got = list(O) + list(T)
            ok, sS, sC = self._verify_final_judgment(got)
            if not ok:
                self.prescan_stats['verify_fail'] += 1
                self._log(f"        ⚠️ [终审失败] ΣS={sS:.2f} ΣC={sC:.2f} → 丢弃")
                continue
            self._log(f"        ✅ [终审通过] ΣS=diff、Σ(D∖S)=0（补集零和）")
            k = frozenset(r['行ID'] for r in got)
            if k not in seen:
                seen.add(k)
                self.solutions_by_k[len(got)].append(got)
                self.prescan_stats['hit'] += 1
                self.prescan_stats['dual_used' if use_dual else 'primal_used'] += 1
                self._log(f"        ✅ [PreScan·兜底命中] |O|={len(O)} "
                          f"{'对偶面' if use_dual else '原面'} K_solution_rows={len(got)}")
        return bool(self.solutions_by_k)
    
    # def _try_prescan_candidates(self, pres, inner_list, seen):
    #     for c in pres:
    #         if self.global_stop:
    #             break
    #         R, s_null, O = c['R'], c['sNull'], c['O']
    #         use_dual = (s_null < R)                     # ★ 选小面搜（恒等式级，可靠）
    #         if use_dual:
    #             Tp = self._solve_inner_subset(inner_list, s_null, tag=f'prescan-dual-|O|{len(O)}')
    #             if Tp is None:
    #                 continue
    #             ids = {r['行ID'] for r in Tp}
    #             T = [x for x in inner_list if x['行ID'] not in ids]
    #             got = list(O) + list(T)
    #         else:
    #             T = self._solve_inner_subset(inner_list, R, tag=f'prescan-|O|{len(O)}')
    #             if T is None:
    #                 continue
    #             got = list(O) + list(T)
    #         # ── 终审：精确解 + 补集零和（一票否决）──
    #         ok, sS, sC = self._verify_final_judgment(got)
    #         if not ok:
    #             self.prescan_stats['verify_fail'] += 1
    #             self._log(f"        ⚠️ [终审失败] ΣS={sS:.2f} ΣC={sC:.2f} → 丢弃")
    #             continue
    #         self._log(f"        ✅ [终审通过] ΣS=diff、Σ(D∖S)=0（补集零和）")
    #         k = frozenset(r['行ID'] for r in got)
    #         if k not in seen:
    #             seen.add(k)
    #             self.solutions_by_k[len(got)].append(got)
    #             self.prescan_stats['hit'] += 1
    #             self.prescan_stats['dual_used' if use_dual else 'primal_used'] += 1
    #             self._log(f"        ✅ [PreScan·兜底命中] |O|={len(O)} "
    #                       f"{'对偶面' if use_dual else '原面'} K_solution_rows={len(got)}")
    #             if SOLUTION_MODE == 'global':
    #                 self.global_stop = True
    #         return True
    #     return False

    def _search_extreme_squeeze(self, inner_list, remain, outer_rows):
        if not isinstance(outer_rows, list):
            outer_rows = [outer_rows]
        if not ENABLE_SQUEEZE_SPLIT:
            return None, False
        remain_abs = abs(remain)
        desc = sorted(inner_list, key=lambda c: -abs(c['金额']))
        if len(desc) < 4:
            return None, False
        N_anchor = self._squeeze_n_min(desc, remain_abs)
        if N_anchor <= 0 or N_anchor >= len(desc):
            self.squeeze_stats['n_zero' if N_anchor <= 0 else 'n_full'] += 1
            return None, False
        top, rest = desc[:N_anchor], desc[N_anchor:]
        top_sum = sum(abs(c['金额']) for c in top)
        delta_abs = remain_abs - top_sum
        delta_signed = delta_abs if remain >= 0 else -delta_abs
        _pk0, _pk1 = abs(top[-1]['金额']), abs(rest[0]['金额'])
        self.squeeze_stats[f'rho_b_bin_{round(_pk0 / max(_pk1, 1e-9), 1)}'] += 1
        self._log(f"        🎯 [夹逼] N_anchor={N_anchor} topN_sum={top_sum:.2f} remain_abs={remain_abs:.2f} "
                  f"→ second_remain={delta_signed:.2f} | rest_pool={len(rest)}")
        self._log(f"        🧪 rho_b = {_pk0:.2f}/{_pk1:.2f} = {_pk0 / max(_pk1, 1e-9):.2f}")
        rest_sum = sum(abs(c['金额']) for c in rest)
        if delta_abs > rest_sum + ZERO_THRESHOLD:
            self.squeeze_stats['rest_insufficient'] += 1
            return None, False
        if delta_abs < ZERO_THRESHOLD:
            self.squeeze_stats['exact_top'] += 1
            return list(outer_rows) + top, True
        rest_min = min(abs(c['金额']) for c in rest)
        if delta_abs < rest_min - ZERO_THRESHOLD:
            self.squeeze_stats['below_min'] += 1
            self._log(f"        🧩 [锚点替换入口] δ={delta_abs:.2f} < min(rest)={rest_min:.2f}")
            rep, hit = self._search_anchor_replacement(top, rest, delta_abs)
            if hit and rep:
                self.squeeze_stats['anchor_replace_hit'] += 1
                return list(outer_rows) + list(rep), True
            self.squeeze_stats['anchor_replace_miss'] += 1
            try:
                _S, _acc = [], 0.0
                for _c in desc:
                    _acc += abs(_c['金额'])
                    _S.append(_acc)
                _solver = NVNRecursiveSolver(theta_min=NVN_THETA_MIN, cliff_mode=NVN_CLIFF_MODE,
                                             leaf_cap=NVN_LEAF_CAP, max_depth=NVN_MAX_DEPTH,
                                             max_u=NVN_MAX_U, budget=NVN_BUDGET)
                _rec, _ok = _solver.solve(desc, remain_abs, anchor_k=N_anchor, prefix_sums=_S, bands=None)
                if _ok:
                    self.squeeze_stats['nvn_recursive_hit'] += 1
                    return list(outer_rows) + list(_rec), True
                self.squeeze_stats['nvn_recursive_miss'] += 1
            except Exception as e:
                self._log(f"        ⚠️ [NVN 递归] 异常: {e}")
            return None, False
        combo, hit = self._reconcile_pool(rest, delta_signed, outer_idx=0, tag='squeeze-rest')
        if hit:
            K_gap = len(combo)
            K_rows = 1 + N_anchor + K_gap
            self.squeeze_stats['hit'] += 1
            self._log(f"        ✅ [夹逼] K_solution_rows={K_rows}（外1 + N_anchor={N_anchor} + K_gap_layer={K_gap}）")
            return list(outer_rows) + top + list(combo), True
        self.squeeze_stats['miss'] += 1
        return None, False

    def _search_anchor_replacement(self, top_anchored, rest_pool, delta_abs, max_u=4, budget=20000):
        if not top_anchored or not rest_pool:
            return None, False
        rest_abs = [abs(c['金额']) for c in rest_pool]
        m, p_max, sum_rest = min(rest_abs), max(rest_abs), sum(rest_abs)
        if delta_abs >= m - ZERO_THRESHOLD:
            return None, False
        nA, nR = len(top_anchored), len(rest_pool)
        asc = sorted(rest_abs)
        smin = [0.0]
        for v in asc:
            smin.append(smin[-1] + v)

        def t_max_of(B):
            lo, hi = 0, nR
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if smin[mid] <= B + ZERO_THRESHOLD:
                    lo = mid
                else:
                    hi = mid - 1
            return lo

        a_asc = sorted(abs(c['金额']) for c in top_anchored)
        alpha_min = [0.0]
        for v in a_asc:
            alpha_min.append(alpha_min[-1] + v)
        mi = rest_abs.index(m)
        rest_wo_min = [rest_pool[j] for j in range(nR) if j != mi]
        used = 0
        for u_size in range(1, min(max_u, nA) + 1):
            if delta_abs + alpha_min[u_size] > sum_rest + ZERO_THRESHOLD:
                break
            for idxs in combinations(range(nA - 1, -1, -1), u_size):    # 惰性 + 边界优先
                if used > budget:
                    return None, False
                used += 1
                su = sum(abs(top_anchored[i]['金额']) for i in idxs)
                A = delta_abs + su
                if A > sum_rest + ZERO_THRESHOLD:
                    continue
                B = A - m
                tmax = t_max_of(B)
                if u_size > tmax:
                    continue
                tmin = int(math.ceil(B / p_max - 1e-12)) if p_max > 0 else 0
                self.squeeze_stats[f'tmin_{min(tmin, 9)}'] += 1
                eq = (tmin <= u_size <= tmax)
                inc = (tmax >= u_size + 1)
                if not (eq or inc):
                    continue
                left = [top_anchored[i] for i in range(nA) if i not in set(idxs)]
                tc = ([u_size] if eq else []) + list(range(max(u_size + 1, tmin, 1), tmax + 1))
                for t in tc:
                    used += 1
                    if used > budget:
                        return None, False
                    T1 = self._k_subset_exact(rest_wo_min, t, B, budget=2000)
                    if T1 is not None:
                        self._log(f"        🧩 [锚点替换·直中] |U|={u_size} ΣU={su:.2f} t={t} "
                                  f"(t_min={tmin},t_max={tmax}) → δ'={m:.2f}=min")
                        return left + T1 + [rest_pool[mi]], True
                if A < sum_rest - ZERO_THRESHOLD:
                    used += 1
                    c2, h2 = self._reconcile_pool(rest_pool, A * (1 if rest_pool[0]['金额'] > 0 else -1),
                                                  outer_idx=-1, tag='anchor-replace')
                    if h2 and c2:
                        return left + list(c2), True
        return None, False

    def _k_subset_exact(self, pool, k, target, budget=2000):
        if k <= 0 or k > len(pool):
            return None
        vals = [abs(c['金额']) for c in pool]
        n, used, res = len(vals), [0], [None]

        def dfs(i, nk, ns, acc):
            if res[0] is not None or used[0] > budget:
                return
            used[0] += 1
            if nk == 0:
                if abs(ns) < ZERO_THRESHOLD:
                    res[0] = list(acc)
                return
            if i >= n or n - i < nk or ns < -ZERO_THRESHOLD:
                return
            if sum(vals[i:i + nk]) < ns - ZERO_THRESHOLD or sum(vals[n - nk:]) > ns + ZERO_THRESHOLD:
                return
            if vals[i] <= ns + ZERO_THRESHOLD:
                acc.append(pool[i])
                dfs(i + 1, nk - 1, ns - vals[i], acc)
                acc.pop()
            dfs(i + 1, nk, ns, acc)

        dfs(0, k, target, [])
        return res[0]

    # ==================== 主入口 ====================
    def _find_self_decomposition(self):
        available_pos = self._get_available_pos()
        available_neg = self._get_available_neg()
        if not available_pos or not available_neg:
            return None
        diff = sum(p['金额'] for p in available_pos) + sum(n['金额'] for n in available_neg)
        if abs(diff) < ZERO_THRESHOLD:
            return None
        self._log(f"\n  🔍 自分解: 总差额 = {diff:.2f}")
        target = diff
        seen = set()

        self._log("     🔍 路径1: 1正 + 1负 查表...")
        for p in available_pos:
            needed = round(target - p['金额'], 2)
            if needed > 0 and needed in self.neg_abs_dict:
                for nn in self.neg_abs_dict[needed]:
                    if not self._is_matched(nn['行ID']):
                        sol = [p, nn]
                        k = frozenset(r['行ID'] for r in sol)
                        if k not in seen:
                            seen.add(k)
                            self.solutions_by_k[2].append(sol)
        if self.solutions_by_k.get(2):
            self._log("     ✅ 路径1 命中，进入下一阶段")
            return self._finish_solutions()

        self._log(f"     🔍 路径2: 纯单侧（入口守卫={SINGLE_SIDE_ENTRY_MAX}，复用内层引擎）...")
        pool2 = available_neg if diff < 0 else available_pos
        combo = self._search_pure_single_side(pool2, diff)
        if combo:
            k = frozenset(r['行ID'] for r in combo)
            if k not in seen:
                seen.add(k)
                self.solutions_by_k[len(combo)].append(combo)

        # ══ 维度 α（行数 / 级联效率）：outer 取行数少的一侧 ══
        if len(available_pos) <= len(available_neg):
            outer_list, inner_list = available_pos, available_neg
        else:
            outer_list, inner_list = available_neg, available_pos
        self._log(f"     🎯 级联 α维: outer="
                  f"{'pos' if outer_list is available_pos else 'neg'} "
                  f"(|M|={len(outer_list)} ≤ {len(inner_list)})")

        # ══ 维度 β（数值 / PreScan 可达性）：minority 必须落负号侧 ══
        #   ≥ 条件：N⊆D_- ⇒ R_max = diff + SN = SP ≥ max(P) ⇒ β ≥ 1 恒成立
        #   反例：N⊆D_+ ⇒ R_max = 2SP−SN 可 < max(D_-) ⇒ 全部 O 在 k0=0 被剪（死锁）
        if len(available_neg) <= PRESCAN_MAX_K:
            prescan_majority, prescan_minority = available_pos, available_neg
            self._log(f"     🎯 PreScan β维: neg 作 minority "
                      f"(|neg|={len(available_neg)} ≤ {PRESCAN_MAX_K})")
        else:
            prescan_majority, prescan_minority = None, None
            self.prescan_stats['prescan_skip_neg_too_large'] += 1
            self._log(f"     ⚠️ PreScan 跳过: |neg|={len(available_neg)} > "
                      f"PRESCAN_MAX_K={PRESCAN_MAX_K}（β维失效，硬开会符号错配）")

        if prescan_minority is not None:
            pres = self._prescan_low_branch(prescan_majority, prescan_minority, diff)
        else:
            pres = []
        self.prescan_stats['n_cand'] = len(pres)
        self._log(f"     🔎 PreScan(记录·双面AND): {len(pres)} 个候选"
                  + ("" if pres else " → 无低支候选"))
        for jj, c in enumerate(pres[:20]):
        #for jj, c in enumerate(pres):
            self._log(f"        ·[{jj}] |O|={len(c['O'])} R={c['R']:.2f} "
                      f"s_null={c['sNull']:.2f} k0={c['k0']} δ={c['delta']:.2f} "
                      f"τ={c['tau']} g={c['g']:.3f} "
                      f"dual={c['dual_state']}(δ₂={c['dual_delta']})")

        self._log("     🔍 路径3: 路由分桶 + 统计 K 候选 + 4 段补漏...")
        self._log(f"     📊 行数对比: 正数={len(available_pos)}, 负数={len(available_neg)}")
        _tot = sum(abs(c['金额']) for c in inner_list)
        _desc = sorted((abs(c['金额']) for c in inner_list), reverse=True)
        _topK = sum(_desc[:K_breadth_depth_cap])
        _asc = sorted(abs(c['金额']) for c in inner_list)
        _p90 = _asc[min(int(0.9 * len(_asc)), len(_asc) - 1)] if _asc else 0

        def _route(c):
            ra = abs(target - c['金额'])
            Ke = math.ceil(ra / _p90) if _p90 > 0 else K_HARD_CAP * 10
            if ra > _tot:
                return (3, ra)
            if Ke <= K_HARD_CAP:
                Nd = _n_max_from_K(Ke, N_CALC_BUDGET)
                if Nd >= N_MIN and _tot * min(1.0, Nd / max(1, len(inner_list))) >= ra:
                    return (0, Ke)
            return (1, -ra) if ra > _topK else (2, -ra)

        outer_routed = sorted(outer_list, key=_route)
        bcnt = defaultdict(int)
        for c in outer_routed:
            bcnt[_route(c)[0]] += 1
        self._log(f"     🎯 路由分桶: {dict(bcnt)}（0=常规/1=夹逼/2=危险/3=无解）")
        self._log(f"     🎯 前 3 个外层: {[round(abs(c['金额']), 2) for c in outer_routed[:3]]}")

        for idx, outer_row in enumerate(outer_routed):
            if self.global_stop:
                break
            self.anchor_consumed_ids = set()
            remain = round(target - outer_row['金额'], 2)
            if abs(remain) < ZERO_THRESHOLD:
                k = frozenset([outer_row['行ID']])
                if k not in seen:
                    seen.add(k)
                    self.solutions_by_k[1].append([outer_row])
                continue
            ra = abs(remain)
            inner_filtered = [c for c in inner_list if ZERO_THRESHOLD < abs(c['金额']) <= ra + ZERO_THRESHOLD]
            if len(inner_filtered) < 2:
                continue
            desc_inner = sorted(inner_filtered, key=lambda c: -abs(c['金额']))
            topKsum = sum(abs(c['金额']) for c in desc_inner[:K_breadth_depth_cap])
            S_inner = sum(abs(c['金额']) for c in desc_inner)
            is_extreme = (ENABLE_SQUEEZE_SPLIT and len(inner_filtered) == len(inner_list)
                          and topKsum < ra - ZERO_THRESHOLD)
            if is_extreme:
                if abs(S_inner - ra) < ZERO_THRESHOLD:
                    self._log(f"        ✅ [外层{idx}] 全选命中")
                    full = [outer_row] + inner_filtered
                    k = frozenset(r['行ID'] for r in full)
                    if k not in seen:
                        seen.add(k)
                        self.solutions_by_k[len(full)].append(full)
                        if SOLUTION_MODE == 'global' and \
                           sum(len(v) for v in self.solutions_by_k.values()) >= MAX_TOTAL_SOLUTIONS:
                            self.global_stop = True
                            self._log(f"        🛑 [global] 已达 MAX_TOTAL_SOLUTIONS={MAX_TOTAL_SOLUTIONS}，全局停机")
                    continue
                if S_inner < ra - ZERO_THRESHOLD:
                    self._log(f"        ⚠️ [外层{idx}] 池不够，跳过")
                    self.squeeze_stats['pool_insufficient'] += 1
                    continue
                N_est = self._squeeze_n_min(desc_inner, ra)
                if N_est >= len(desc_inner):
                    self._log(f"        ⚠️ [外层{idx}] 夹逼不适用，交常规")
                else:
                    full, hit = self._search_extreme_squeeze(inner_filtered, remain, outer_row)
                    if hit:
                        k = frozenset(r['行ID'] for r in full)
                        if k not in seen:
                            seen.add(k)
                            self.solutions_by_k[len(full)].append(full)
                            if SOLUTION_MODE == 'global' and \
                               sum(len(v) for v in self.solutions_by_k.values()) >= MAX_TOTAL_SOLUTIONS:
                                self.global_stop = True
                    else:
                        self.squeeze_stats['miss'] += 1
                        continue
                    continue
            inner_combo, hit = self._reconcile_pool(inner_filtered, remain, outer_idx=idx,
                                                    tag=f'closest-外层{idx}')
            if hit and inner_combo:
                full = [outer_row] + inner_combo
                K_rows = len(full)

                # ── 下界提示：优先试 PreScan 里下界 < K_rows 的候选 ──
                better = [c for c in pres if len(c['O']) + 1 < K_rows]
                if better:
                    self._log(f"        🔎 下界提示: {len(better)} 个 PreScan 候选 "
                              f"下界 < {K_rows} 行，优先尝试")
                    self._try_prescan_candidates(better, prescan_majority, seen)

                # ── 路径3 首解也加入（只要未达 MAX_TOTAL_SOLUTIONS）──
                k = frozenset(r['行ID'] for r in full)
                total_now = sum(len(v) for v in self.solutions_by_k.values())
                if k not in seen and total_now < MAX_TOTAL_SOLUTIONS:
                    seen.add(k)
                    self.solutions_by_k[K_rows].append(full)
                    self._log(f"        ✅ [closest] K_solution_rows={K_rows}"
                              f"（外1 + K_layer={K_rows - 1}）")

                # ── 达到 MAX_TOTAL_SOLUTIONS → 全局停机 ──
                if SOLUTION_MODE == 'per_outer':
                    continue
                if sum(len(v) for v in self.solutions_by_k.values()) >= MAX_TOTAL_SOLUTIONS:
                    self.global_stop = True
                    self._log(f"        🛑 [global] 已达 MAX_TOTAL_SOLUTIONS="
                              f"{MAX_TOTAL_SOLUTIONS}，全局停机")

        # if not self.solutions_by_k and pres:
        #     self.prescan_stats['fallback_used'] += 1
        #     self._log("     ⚠️ 已有算法未给出解 → 启用 PreScan 候选（按需：选小面）")
        #     self._try_prescan_candidates(pres, inner_list, seen)

        total_now = sum(len(v) for v in self.solutions_by_k.values())
        if total_now < MAX_TOTAL_SOLUTIONS and pres and prescan_majority is not None:
            self.prescan_stats['fallback_used'] += 1
            if total_now == 0:
                self._log("     ⚠️ 已有算法未给出解 → 启用 PreScan 候选（按需：选小面）")
            else:
                self._log(f"     ⚠️ 已收集 {total_now} 个解 < "
                          f"MAX_TOTAL_SOLUTIONS={MAX_TOTAL_SOLUTIONS} → 继续 PreScan 收集")
            self._try_prescan_candidates(pres, prescan_majority, seen)

        if self.solutions_by_k:
            return self._finish_solutions()
        self._log("     ⚠️ 矩阵内未找到自分解组合")
        return None

    def _finish_solutions(self):
        best, bk = None, None
        for k, sols in self.solutions_by_k.items():
            for s in sols:
                if best is None or len(s) < len(best):
                    best, bk = s, k
        return ([r['行ID'] for r in best], f'自分解_MCS_{bk}行') if best else None

    def _try_find_match(self):
        ap, an = self._get_available_pos(), self._get_available_neg()
        if len(ap) < 2 or len(an) < 2:
            return False, None, None, None
        for x in range(2, min(256, len(ap)) + 1):
            for i in range(len(ap) - x + 1):
                pc = ap[i:i + x]
                ps = sum(p['金额'] for p in pc)
                self.total_attempts += 1
                if self.total_attempts % 10000 == 0:
                    self._log(f"    ⏳ 已尝试 {self.total_attempts} 个正数窗口")
                if ps > 500000:
                    continue
                nc = [n for n in an if abs(n['金额']) <= ps + ZERO_THRESHOLD]
                if len(nc) < 2:
                    continue
                for y in range(2, min(256, len(nc)) + 1):
                    for j in range(len(nc) - y + 1):
                        ncc = nc[j:j + y]
                        if abs(sum(n['金额'] for n in ncc) + ps) <= ZERO_THRESHOLD:
                            self._log(f"    ✅ 找到配平: X={x}, Y={y}")
                            return (True, [p['行ID'] for p in pc] + [n['行ID'] for n in ncc],
                                    [p['金额'] for p in pc] + [n['金额'] for n in ncc],
                                    f'配平_X{x}_Y{y}')
        return False, None, None, None

    def run(self):
        self._log("\n" + "=" * 60)
        self._log(f"【开始配平（V10.4.3，业务模式: {SOLUTION_MODE}，MS形态感知: {MS_SHAPE_MODE}，"
                  f"执行策略: {EXECUTION_STRATEGY}）】")
        self._log("=" * 60)
        self.start_time = time.time()
        total_matched = 0
        self._log("\n🔄 第 0 轮: 寻找自分解")
        dr = self._find_self_decomposition()
        if dr:
            rid, mt = dr
            self._add_match_group(rid, [self.row_index[r]['金额'] for r in rid], mt)
            total_matched += 1
            self._log(f"   ✅ 自分解成功！剔除 {len(rid)} 行")
        rnum = 1
        while True:
            ap, an = self._get_available_pos(), self._get_available_neg()
            self._log(f"\n🔄 第 {rnum} 轮:")
            if len(ap) < 2 or len(an) < 2:
                self._log("   ⚠️ 剩余数据不足，无法继续配平")
                break
            f, rid, ams, mt = self._try_find_match()
            if f:
                self._add_match_group(rid, ams, mt)
                total_matched += 1
                self._log(f"   ✅ 第 {rnum} 轮配平成功！累计配平 {total_matched} 组")
                rnum += 1
            else:
                self._log(f"   ⚠️ 第 {rnum} 轮未找到配平，终止")
                break
        ap, an = self._get_available_pos(), self._get_available_neg()
        if ap and an:
            td = sum(p['金额'] for p in ap) + sum(n['金额'] for n in an)
            if abs(round(td * 100)) < 0.5:
                rid = [p['行ID'] for p in ap] + [n['行ID'] for n in an]
                ams = [p['金额'] for p in ap] + [n['金额'] for n in an]
                self._add_match_group(rid, ams, '整体配平')
                total_matched += 1
                self._log(f"   ✅ 整体配平成功！剔除 {len(rid)} 行")
        el = time.time() - self.start_time
        self._log("\n" + "=" * 60)
        self._log("【配平完成】")
        self._log("=" * 60)
        self._log(f"  ✅ 配平组数: {total_matched}")
        for g in self.match_groups:
            self._log(f"     {g['组号']}: {g['类型']} ({len(g['行ID列表'])} 行, 合计={g['合计']:.2f})")
        self._log(f"  ✅ 耗时: {el:.2f} 秒")
        if self.profile_stats:
            self._log(f"  🧬 IKN 分布: {dict(self.profile_stats)}")
        if self.prescan_stats:
            self._log(f"  🧬 PreScan统计: {dict(self.prescan_stats)}")
        if self.squeeze_stats:
            self._log(f"  🧬 夹逼统计: {dict(self.squeeze_stats)}")
        if self.dmp_stats:
            self._log(f"  🧬 动态乘数对统计: {dict(self.dmp_stats)}")
        if self.solutions_by_k:
            total = sum(len(v) for v in self.solutions_by_k.values())
            dist = {k: len(v) for k, v in sorted(self.solutions_by_k.items())}
            self._log(f"  🧬 解集: 共 {total} 个（上限 MAX_TOTAL_SOLUTIONS={MAX_TOTAL_SOLUTIONS}）"
                      f" | 行数分布 {dist}")
        return total_matched

    def export_multi_sheets(self, output_file):
        try:
            with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
                self.df.to_excel(writer, sheet_name='最终结果', index=False)
                n_sheets = 1
                for k in sorted(self.solutions_by_k.keys()):
                    uniq, seen_ids = [], set()
                    for sol in self.solutions_by_k[k]:
                        fid = frozenset(r['行ID'] for r in sol)
                        if fid in seen_ids:
                            continue
                        seen_ids.add(fid)
                        uniq.append(sol)
                    for idx, sol in enumerate(uniq, 1):
                        name = (f'解_{k}行' if idx == 1 else f'解_{k}行-{idx}')[:31]
                        # ★ 从 sol 直接构建（原始行，无最终配平状态）
                        df_sol = pd.DataFrame(sol)
                        # 保持与主表一致的列顺序（只保留 sol 里有的列）
                        cols = [c for c in self.df.columns if c in df_sol.columns]
                        df_sol = df_sol[cols].copy()
                        # 清空最终配平字段（候选解不是配平）
                        for col in ('配平组号', '配平类型'):
                            if col in df_sol.columns:
                                df_sol[col] = ''
                        df_sol.to_excel(writer, sheet_name=name, index=False)
                        n_sheets += 1
                        self._log(f"     📄 sheet[{name}]: {len(df_sol)} 行, "
                                  f"合计={df_sol['金额'].sum():.2f}")
            self._log(f"  ✅ 多 Sheet 导出成功！（共 {n_sheets} 个 sheet）")
        except Exception as e:
            self._log(f"  ❌ 多 Sheet 导出失败: {e}")

    def get_result_df(self):
        return self.df


def main():
    print("=" * 80)
    print(f"【配平脚本 - V10.4.3（{SOLUTION_MODE}），预算: {BRANCH_SAFE_LIMIT:,}】")
    print("=" * 80)
    df = pd.read_excel(INPUT_FILE, dtype={'凭证编号': str})
    print(f"  ✅ 总行数: {len(df)}")
    mask = (df['配平组号'].isna()) | (df['配平组号'] == '') | \
           (df['配平类型'].isna()) | (df['配平类型'] == '')
    if mask.sum() == 0:
        print("\n✅ 所有数据已配平，无需配平！")
        return
    reconciler = ForceReconciler(df)
    reconciler.run()
    reconciler.export_multi_sheets(OUTPUT_FILE)


if __name__ == "__main__":
    main()