# 2026-W44 地图分层柱图

[挑战题面](https://www.workout-wednesday.com/2026w44tab/) · [解题文章](https://donnacoles.home.blog/2026/11/06/can-you-use-map-layers-to-build-this-bar-chart/) · [作者作品](https://public.tableau.com/views/2026_11_04_WW44_Map_Layer_Bar_Chart/2026_11_04_WW44_Map_Layer_Bar_Chart)

使用官方 2026 年第 44 周题面和作者两表 Hyper。

## 构建

按地区汇总并降序排列，用五点路径生成两个三角面和一个细边框多边形。用独立点图层定位销售额标签，两层均关闭选择，禁用提示。

## Cloud API 核验

四个地区均有三块多边形和一个锚点。West $740K、East $692K、Central $503K、South $392K 与作者一致。

[作者截图](outputs/cloud-author.png) · [复刻截图](outputs/cloud-replica.png) · [哈希与导出记录](evidence/rest.json)

在构建期用 Hyper 生成空间字段，使用空空间数据源模板保留字段类型。工作簿按地区关联 Orders 原始明细与 Points 空间表，标签由订单金额动态汇总。五点路径在构建时生成面，变更输入后需重建形状。

## 待验

点击、悬停各层，确认无选择高亮与提示。 本轮未执行 Desktop 或网页操作。REST 请求独立渲染，不证明交互动作已经执行。
