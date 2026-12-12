# 2024-W11 · 按州显示季度销售小多图

官方挑战发布于 2024 年 3 月 12 日，Donna Coles 的文章发布于 3 月 14 日。官方 Progressive Challenge 要求固定 1000×1000 仪表板，并在一张工作表中绘制三列小多图。默认显示最后一个季度越过阈值的州，用户可以查看所有州。每州还需要灰色折线、专属阈值线、越线红点、最新点触发的淡红参考带，以及州、季度、销售额和阈值的悬停提示。

- [Workout Wednesday 官方要求](https://www.workout-wednesday.com/2024w11tab/)
- [Donna Coles 的解题文章](https://donnacoles.home.blog/2024/03/14/can-you-filter-a-small-multiples-chart/)
- [作者 Advanced 默认视图](https://public.tableau.com/views/2024_03_13_WW11_Filter_Small_Multiples/2024_03_13_WW11_Sales_By_State_Trellis_Advanced)

## 口径与默认状态

- 先以美国、州和自然季度聚合订单销售额。季度合计严格小于 5,000 时乘以 10，达到 5,000 则保留原值。
- 每州阈值等于该州**有订单的季度**的调整后销售均值乘以 2。比较使用严格大于。补零发生在阈值、越线次数以及最近有订单季度的紧急性计算之后。
- 用数据观测范围 2020 Q1 至 2023 Q4 补齐每州季度。49 个州共 784 个州季度，598 个有订单，186 个补零。参考带只在最近有订单的季度越线时启用，起止为该季起点的前后一个月。
- 排序按 Urgent 优先、全时段越线季度数降序、州名升序。默认依次显示 Colorado、Minnesota、New Jersey、Maryland、Nebraska、New Mexico、Rhode Island、Louisiana、New York，形成 3×3 网格。All 显示 49 州，Non-Urgent 显示 40 州，均从首个面板开始顺排。

## 实现与来源边界

在隔离 Python 下读取官方 HTML、文章和经过哈希验证的作者 TWBX。分析仅解析作者 XML 的数据源、计算、Advanced 工作表和仪表板语义。`inputs/source-lock.json` 锁定源包和提取的原始 Hyper。构建器只读取该锁和原始输入，计算州季度域并写临时 Hyper，随后从 `TWBEditor('')` 用 cwtwb 公共 API 创建工作簿。Tableau 负责参数、筛选、三列面板定位、同步双轴、原生参考线和参考带、数据标签和悬停。作者通过筛选卡和 Tableau 表计算定位面板，复刻用 `States to show` 参数切换全体、Urgent 和 Non-Urgent，并以两种排名定位面板。复刻使用单组连续季度轴和面板州名标签，标题及说明重新排版。仪表板仍只含一张图表工作表，独立 `State Quarter Audit` 工作表用于导出对账。

锁定原始 Hyper SHA-256 为 `3a9599b231451b0731b67d61f3b883fd71672e02f7dda7355566a46932f607c6`。官方题面 HTML SHA-256 为 `e4f185b1be6de6cb7fdc4979fe1003097498bca3c06bbe857ef5846f484c02d3`。文章及作者包哈希见 `case.yaml`。编制时已有作者默认视图采集回执，其表格为 Beginner，实际导出 1,196 行，包含每个州季度的两条等值记录。已对账 598 个有订单键，最大绝对差约为 3.64×10⁻¹¹。该表验证调整销售额，Advanced 默认视图仍需单独验收。

## 验收状态

`verify_replication.py` 独立以原始订单 Hyper 的 SQL 重算数据，对工作簿内的 Hyper 逐行核对销售、补零、阈值、越线点、排名、状态和参考带日期，并检查参数、网格字段、图层、样式和悬停绑定的工作簿结构。PyPI 0.28.0 的安装记录与发布 wheel 内容核对通过，详见构建回执。

Tableau Desktop 打开、Cloud 默认渲染、复刻侧导出、选择 All/Non-Urgent 再返回 Urgent、越线提示和连续补零的实际显示仍待验收。静态数据和结构证据支持交付为 `partial`，视觉状态为 `not_evaluated`。
