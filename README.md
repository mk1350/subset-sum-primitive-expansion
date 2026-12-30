[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25740987.svg)](https://doi.org/10.5281/zenodo.25740987)
[![Paper](https://img.shields.io/badge/paper-v2.7-blue)](https://doi.org/10.5281/zenodo.25740988)
[![Version](https://img.shields.io/badge/code-V10.4.3-green)]()
[![Code DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25778518.svg)](https://doi.org/10.5281/zenodo.25778518)

# subset-sum-primitive-expansion

Reference implementation for the paper: **子集和问题的原始展开式派生算法：本征态、锚点替换、对偶恒等式与有效规模 N'** (V2.7).

- **Paper (Version DOI)**: [10.5281/zenodo.25740988](https://doi.org/10.5281/zenodo.25740988)
- **Concept DOI**: [10.5281/zenodo.25740987](https://doi.org/10.5281/zenodo.25740987)

## Paper-to-Code Mapping

| 论文位置 | 代码落点 |
|---|---|
| §3.7.2 少数派二维分离（α/β） | `secondary_reconciliation_v10_4_3.py` → `_find_self_decomposition` |
| §5.7.6 PreScan 逆向（双面 AND） | `secondary_reconciliation_v10_4_3.py` → `_prescan_low_branch` |
| §5.7.7 对偶面与选小面 | `secondary_reconciliation_v10_4_3.py` → `_try_prescan_candidates` |
| §5.7.5 NVN 递归降维 | `secondary_reconciliation_v10_4_3.py` → `NVNRecursiveSolver` |
| §5.7.4 锚点替换 | `secondary_reconciliation_v10_4_3.py` → `_search_anchor_replacement` |
| §4 主次对账架构 | `primary_reconciliation_v8_1.py` |

## Quick Start

```bash
pip install pandas openpyxl
python primary_reconciliation_v8_1.py
python secondary_reconciliation_v10_4_3.py
