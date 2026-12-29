# WOW · 40 题复核

2026-12-29。原 40 道题中，15 道沿用前次通过版并对账，25 道重新构建。
按官网要求严格通过 39 道。2021 W43 的 Python 版通过了数据和交互检查，
本次跳过 Tableau Public 网页创作，目录仍标记为 partial。未向 Tableau Public 公开发布。

[逐题结论与文件校验值](index.json) · [25 份构建与验证脚本](cases/) · [独立重建工具](replay.py)

## 本地重建

在仓库根目录安装依赖。准备该题的独立数据目录，按
`cases/<题号>/input-hashes.json` 中列出的文件和子目录提供数据。
命令的第二个参数直接指向含这些数据的 inputs 目录。
作者提供的资料链接和提取文件名见各题的 `inputs/source-lock.json`。
2017 W02 还使用三张分类图标，2024 W37 需要 sports 下的项目图标。
公开仓库仅存代码和校验值。数据、作者作品、图片和私有 Cloud 截图在本地保留。

```sh
python -m pip install -r requirements.txt
python benchmarks/strict-40/replay.py 2026-W30 /path/to/inputs result.twbx
```

重建工具先校验脚本与数据，再把所需文件复制到独立目录运行。
只接受新的输出文件名。生成的包可能带有不同内部标识和时间戳。
历史验收绑定到当时的工作簿 SHA256，重新构建后需要重新验收。
本批重放使用 [cwtwb 源码](https://github.com/aidatacooper/cwtwb/commit/0e9050dd309fcbe95b5d87ea5a88b80ed3c87d3d)，
包含原生地图形状、内置形状和 Excel 多表合并功能。

## 验收范围

- 本次重建的 25 题均做了独立构建、业务验证、XSD 校验和 Desktop 2026.3 打开测试。
  对实际工作簿在私有 Cloud 导出 PNG 与 CSV，复取默认图并操作网页。针对关键控件抽查，
  业务脚本覆盖的组合数与浏览器实际操作数分别记录。
- 之前的 15 题保留原核验记录、工作簿指纹与网页截图校验值，未重跑全部交互。
- 原清单编号 2025 W30 对应官网 2017 W12，使用文章 ID 14664。
  2017 W04 的原 Excel 不可直接取得，按同源的两份提取还原 11 张赛季表后交由 Tableau 合并。
  2018 W41 的期末标签在构建时计算。2026 W28 使用复算的 48.5%，原作手注为 48.6%。
- 不改动历史 iteration 的状态。目录自动化合并同一 case 的新验收结果，保留原博客映射，
  仅对完整范围、结构通过、桌面已加载、云端双格式导出和网页证据齐全的记录标记 accepted。

## 逐题结果

| 原清单 | 官网文章 | 核验批次 | 结论 |
| --- | --- | --- | --- |
| 2017-W01 | [同比购买频率](https://www.workout-wednesday.com/wow2017w01tab/) | 复核前次通过版 | 严格通过 |
| 2017-W02 | [选择全部时隐藏](https://www.workout-wednesday.com/wow2017w02tab/) | [本次重建](cases/2017-W02/) | 严格通过 |
| 2017-W04 | [共同基线](https://www.workout-wednesday.com/wow2017-04-common-baseline/) | [本次重建](cases/2017-W04/) | 严格通过 |
| 2017-W05 | [分布与中位数](https://www.workout-wednesday.com/2017w05tab/) | [本次重建](cases/2017-W05/) | 严格通过 |
| 2017-W25 | [前三与前五](https://www.workout-wednesday.com/2017w25tab/) | [本次重建](cases/2017-W25/) | 严格通过 |
| 2017-W27 | [象限图](https://www.workout-wednesday.com/2017w27tab/) | 复核前次通过版 | 严格通过 |
| 2017-W44 | [客户分群](https://www.workout-wednesday.com/2017w44tab/) | 复核前次通过版 | 严格通过 |
| 2018-W01 | [外貌与个性](https://www.workout-wednesday.com/2018w01tab/) | [本次重建](cases/2018-W01/) | 严格通过 |
| 2018-W07 | [月销售极值](https://www.workout-wednesday.com/min-and-max-sales-by-month/) | [本次重建](cases/2018-W07/) | 严格通过 |
| 2018-W13 | [颜色与排序](https://www.workout-wednesday.com/week-13/) | 复核前次通过版 | 严格通过 |
| 2018-W18 | [分群季度留存](https://www.workout-wednesday.com/week-18/) | 复核前次通过版 | 严格通过 |
| 2018-W41 | [最高与最低高亮](https://www.workout-wednesday.com/week-41-top-bottom-highlights/) | [本次重建](cases/2018-W41/) | 严格通过 |
| 2019-W18 | [季度销售比较](https://www.workout-wednesday.com/2019-week-18-lets-compare-quarterly-sales-performance/) | [本次重建](cases/2019-W18/) | 严格通过 |
| 2019-W20 | [州别销售高低排名](https://www.workout-wednesday.com/2019-week-20-can-you-show-the-top-and-bottom-states-for-total-orders/) | 复核前次通过版 | 严格通过 |
| 2019-W21 | [利润率与销售额点图](https://www.workout-wednesday.com/2019-week-21-profitability-sales-dot-plot/) | [本次重建](cases/2019-W21/) | 严格通过 |
| 2021-W41 | [头部子类别贡献](https://www.workout-wednesday.com/2021w41tab/) | [本次重建](cases/2021-W41/) | 严格通过 |
| 2021-W42 | [集合动作联动](https://www.workout-wednesday.com/2021w42tab/) | [本次重建](cases/2021-W42/) | 严格通过 |
| 2021-W43 | [表计算筛选](https://www.workout-wednesday.com/wow2021w43tab/) | [本次重建](cases/2021-W43/) | 功能通过，网页创作豁免 |
| 2021-W44 | [利润最高与最低](https://www.workout-wednesday.com/wow2021w44tab/) | 复核前次通过版 | 严格通过 |
| 2021-W45 | [客户 RFM 分析](https://www.workout-wednesday.com/2021w45tab/) | 复核前次通过版 | 严格通过 |
| 2021-W46 | [差异图](https://www.workout-wednesday.com/2021w46/) | 复核前次通过版 | 严格通过 |
| 2021-W47 | [感恩节 NFL 赛事](https://www.workout-wednesday.com/2021w47tab/) | 复核前次通过版 | 严格通过 |
| 2024-W09 | [KPI 指标卡](https://www.workout-wednesday.com/2024w9tab/) | 复核前次通过版 | 严格通过 |
| 2024-W11 | [小多图筛选](https://www.workout-wednesday.com/2024w11tab/) | [本次重建](cases/2024-W11/) | 严格通过 |
| 2024-W32 | [奥运奖牌选手年龄](https://www.workout-wednesday.com/2024w32tab/) | [本次重建](cases/2024-W32/) | 严格通过 |
| 2024-W35 | [高级参数与集合动作](https://www.workout-wednesday.com/2024w35tab/) | 复核前次通过版 | 严格通过 |
| 2024-W37 | [奥运每日奖牌](https://www.workout-wednesday.com/2024w37tab/) | [本次重建](cases/2024-W37/) | 严格通过 |
| 2025-W30 | [树图高亮](https://www.workout-wednesday.com/2017w12tab/) | [本次重建](cases/2025-W30/) | 严格通过 |
| 2026-W22 | [甘特图](https://www.workout-wednesday.com/2026w32tab/) | 复核前次通过版 | 严格通过 |
| 2026-W25 | [与选定销售额之差](https://www.workout-wednesday.com/2026w25tab/) | [本次重建](cases/2026-W25/) | 严格通过 |
| 2026-W26 | [驾车时间范围](https://www.workout-wednesday.com/2026w26tab/) | [本次重建](cases/2026-W26/) | 严格通过 |
| 2026-W28 | [彩色背景帕累托图](https://www.workout-wednesday.com/2026w28tab/) | [本次重建](cases/2026-W28/) | 严格通过 |
| 2026-W30 | [阶梯图](https://www.workout-wednesday.com/2026w30tab/) | [本次重建](cases/2026-W30/) | 严格通过 |
| 2026-W32 | [集合高亮州与城市](https://www.workout-wednesday.com/2026tabw32/) | [本次重建](cases/2026-W32/) | 严格通过 |
| 2026-W33 | [共同起点比较](https://www.workout-wednesday.com/2026tabw33/) | [本次重建](cases/2026-W33/) | 严格通过 |
| 2026-W36 | [地图图层讲故事](https://www.workout-wednesday.com/2026w36-tab/) | [本次重建](cases/2026-W36/) | 严格通过 |
| 2026-W38 | [分类仪表板门户](https://www.workout-wednesday.com/2026w38tab/) | [本次重建](cases/2026-W38/) | 严格通过 |
| 2026-W44 | [地图图层柱状图](https://www.workout-wednesday.com/2026w44tab/) | 复核前次通过版 | 严格通过 |
| 2026-W46 | [分组柱状图](https://www.workout-wednesday.com/2026w46tab/) | [本次重建](cases/2026-W46/) | 严格通过 |
| 2026-W49 | [圣诞树销售脚手架](https://www.workout-wednesday.com/2026w49tab/) | 复核前次通过版 | 严格通过 |
