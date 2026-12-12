# 2026-W46 分组柱线图

[挑战题面](https://www.workout-wednesday.com/2026w46tab/) · [解题文章](https://donnacoles.home.blog/2026/11/20/can-you-build-a-clustered-bar-chart/) · [作者作品](https://public.tableau.com/views/2026_11_18_WW46_Clustered_Bar_Chart/2026_11_18_WW46_Clustered_Bar_Chart)

使用 2023 至 2026 年 Sample Superstore。

## 构建

在每月 1 日前后各偏移 7 天绘制家具和科技柱，办公用品柱居中。月均值仅放在中心日期，按年月连续编号连接折线；年份使用多选下拉。

## Cloud API 核验

核对 48 个月、144 个类别金额。默认 2026 年 36 根柱与 12 个均值经过对账，切换到 2025 年仍有 12 个均值。

[作者截图](outputs/cloud-author.png) · [复刻截图](outputs/cloud-replica.png) · [哈希与导出记录](evidence/rest.json)

柱间距略大于作者，图例由同色文本组成。

## 待验

多选两个年份，检查跨年连线、悬停和恢复默认。 本轮未执行 Desktop 或网页操作。REST 请求独立渲染，不证明交互动作已经执行。
