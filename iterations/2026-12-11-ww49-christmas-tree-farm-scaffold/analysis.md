# 2026-W49 圣诞树销售日历

[挑战题面](https://www.workout-wednesday.com/2026w49tab/) · [解题文章](https://donnacoles.home.blog/2026/12/11/can-you-scaffold/) · [作者作品](https://public.tableau.com/views/2026_12_09_WW49-Christmas_Tree_Farm_Sales/2026_12_09_WW49_Christmas_Tree_Farm_Sales)

使用原始 81 条销售记录和 7 条星期脚手架记录。

## 构建

在两个 Hyper 逻辑表上用常量键 1 = 1 建立关系。通过星期偏移计算显示日期，只有星期匹配才计入当日收入和销量。参数切换树种堆叠柱的数量与金额。

## Cloud API 核验

六周共 42 个日期，空白交易日由白色圆点表示。16 个树种与高度组合的销量与作者一致。销量 3,350 棵，销售额 £209,699。

[作者截图](outputs/cloud-author.png) · [复刻截图](outputs/cloud-replica.png) · [哈希与导出记录](evidence/rest.json)

收入映射为八档绿色，零值留白。显示精确金额并按销售量降序排列。

## 待验

切换数量和金额并复位，核对零值日、峰值日和树种提示。 本轮未执行 Desktop 或网页操作。REST 请求独立渲染，不证明交互动作已经执行。
