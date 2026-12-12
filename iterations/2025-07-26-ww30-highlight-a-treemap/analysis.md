# 2025-W30 高亮树图

[挑战题面](https://www.workout-wednesday.com/2017w12tab/) · [解题文章](https://donnacoles.home.blog/2025/07/26/can-you-highlight-a-treemap/) · [作者作品](https://public.tableau.com/views/2025_07_23_WW30_Highlight_TreeMap/2025_07_23_WW30_Highlight_Treemap)

沿用作者 2025 年第 30 周工作簿编号。作者回访的是 2017 年第 12 周题目，没有用旧题日期代替本次发布日期。

## 构建

对 10,194 条明细按类别和子类别汇总。按三个类别的总额划分三个树图区，区内按销售额分配面积；三个参数动作共享 pSubCat，选择后切换颜色和金额。

## Cloud API 核验

17 个子类别与作者 CSV 的美元整数一致。Bookcases 为 $115,361，Phones 为 $331,843。

[作者截图](outputs/cloud-author.png) · [复刻截图](outputs/cloud-replica.png) · [哈希与导出记录](evidence/rest.json)

使用三个分区固定类别位置，标题区增加显式参数控件。

## 待验

在三个分区点选并清除，检查高亮、金额、提示与选区。 本轮未执行 Desktop 或网页操作。REST 请求独立渲染，不证明交互动作已经执行。
