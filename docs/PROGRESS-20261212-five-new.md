# 五个首次复刻的 Tableau 看板

基线为 `893062d`。比对本机 WOW 案例目录、已有来源 URL 和仓库历史后，新增五个独立案例。分支目录从 153 条增加到 158 条，之前复核的五道 2024 年题不计入本批。其中三篇晚于 2026 年 10 月归档截止日期的文章所对应的题目直接使用 Donna Coles 文章和官方题面，未修改历史抓取时间。

![Tableau Cloud 复刻截图](20261212-five-native.png)

| 题目与复刻说明 | 工作簿 | Cloud API 核对结果 |
|---|---|---|
| [高亮树图](../iterations/2025-07-26-ww30-highlight-a-treemap/analysis.md) | [TWBX](../iterations/2025-07-26-ww30-highlight-a-treemap/outputs/replicated-workbook.twbx) | 17 项销售额一致，Bookcases 和 Phones 两个状态的颜色与金额同步变化。 |
| [超级碗甘特图](../iterations/2026-06-07-ww22-super-bowl-performance-gantt/analysis.md) | [TWBX](../iterations/2026-06-07-ww22-super-bowl-performance-gantt/outputs/replicated-workbook.twbx) | 核对 59 届有总分线的比赛，另保留首届空行。作者文件名为 WW22，官方标题为第 23 周，官方链接含 w32。 |
| [地图分层柱图](../iterations/2026-11-06-ww44-map-layer-bar-chart/analysis.md) | [TWBX](../iterations/2026-11-06-ww44-map-layer-bar-chart/outputs/replicated-workbook.twbx) | 四个地区的金额标签一致。订单与空间表按地区关联，五点路径生成边框与三角面。替换输入后需要重新构建空间形状。 |
| [分组柱线图](../iterations/2026-11-20-ww46-clustered-bar-chart/analysis.md) | [TWBX](../iterations/2026-11-20-ww46-clustered-bar-chart/outputs/replicated-workbook.twbx) | 对照 2026 年 36 根柱、12 个均值，另检查 2025 年。 |
| [圣诞树销售日历](../iterations/2026-12-11-ww49-christmas-tree-farm-scaffold/analysis.md) | [TWBX](../iterations/2026-12-11-ww49-christmas-tree-farm-scaffold/outputs/replicated-workbook.twbx) | 关联销售与星期脚手架两张逻辑表，覆盖 42 天及 16 个树种与高度组合。切换销售额后，日历与总计不变。 |

## 复验

使用 PyPI `cwtwb==0.28.0`。从仓库根目录运行 `python scripts/validate_iteration.py iterations/<案例目录>`。验证器在独立目录重建，检查数据和工作簿结构，再对已发布的原包核验 `evidence/rest.json`、PNG 和 CSV。`python -m unittest discover -s tests` 包含五题来源去重与导出完整性检查。

本轮范围为 Cloud API。五个作者默认视图和八个复刻状态均有截图及数据回执。网页点选、悬停、复位和 Desktop 打开未执行，案例保留 `partial` 与 `pending`。具体差异、数据口径和后续验收动作见各题 `analysis.md`。
