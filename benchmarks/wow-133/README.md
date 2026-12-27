# WOW 133 · 2026-12-27

Source-only benchmark. 133 local builds and verifiers passed with the SDK source linked below. The historical Desktop and Cloud review passed 130 cases and excluded 3. These snapshots are separate from the contributed iterations and do not change their catalogue statuses.

The three exclusions are 2017-W42 (legacy Excel connector), 2026-W31 and 2026-W35 (Public web authoring or published sources). The reviewed TWBX hashes refer to the archived builds. Generated IDs and timestamps may differ. Two builders (2017-W51 and 2018-W34) use later compatibility edits for captions and map declarations. A local replay does not repeat Desktop, Cloud or browser acceptance.

## Replay one case

Use Python 3.12 and [cwtwb source](https://github.com/aidatacooper/cwtwb/commit/e4328dee326d842ef9b12fc2f1a0f682ad97578f). From the repository root in a fresh virtual environment:

`sh
python -m pip install -r benchmarks/wow-133/requirements.txt
python benchmarks/wow-133/run.py 2017-W03 /path/to/authorized/inputs result.twbx
`

Supply the exact files named in the case input lock, relative to inputs/. Where archive_path is present, extract the indicated member from an authorized copy and use the locked destination name. Some tasks require additional prepared data or media. Source links may have changed. No original workbooks, extracts, licensed assets, private links or screenshots are distributed. See [asset policy](../../THIRD_PARTY_ASSETS.md).

The runner checks SHA-256, builds in a temporary directory and copies the validated output to a new file. CI checks the source manifest and syntax without private inputs. See [index.json](index.json) for fingerprints.

| Case | Challenge | Review |
| --- | --- | --- |
| [2017-W03](cases/2017-W03) | [美国各州失业率差值](https://www.vizwiz.com/2017/01/workout-wednesday-state-of-us-jobs.html) | passed |
| [2017-W06](cases/2017-W06) | [英国人口预测蝴蝶图](https://www.workout-wednesday.com/2017w06tab/) | passed |
| [2017-W07](cases/2017-W07) | [动态分面销售趋势](https://www.vizwiz.com/2017/02/ww7.html) | passed |
| [2017-W08](cases/2017-W08) | [岗位等级与性别比例](https://www.workout-wednesday.com/2017w08tab/) | passed |
| [2017-W09](cases/2017-W09) | [世界大赛第七场逐球回看](https://www.vizwiz.com/2017/03/worldseries.html) | passed |
| [2017-W10](cases/2017-W10) | [英国房价六边形图](https://www.workout-wednesday.com/wow2017-10-uk-home-prices/) | passed |
| [2017-W11](cases/2017-W11) | [道琼斯指数日涨跌热力日历](https://www.vizwiz.com/2017/03/heatmap-calendar.html) | passed |
| [2017-W13](cases/2017-W13) | [各国指标与本福特定律](https://www.vizwiz.com/2017/03/benfords-law.html) | passed |
| [2017-W14](cases/2017-W14) | [英国出口集中度](https://www.workout-wednesday.com/2017w14tab/) | passed |
| [2017-W15](cases/2017-W15) | [英超领跑次数](https://www.vizwiz.com/2017/04/epl-points.html) | passed |
| [2017-W16](cases/2017-W16) | [Tableau 历史收盘价与布林带](https://www.workout-wednesday.com/2017w16tab/) | passed |
| [2017-W17](cases/2017-W17) | [产品覆盖的销售区域](https://www.vizwiz.com/2017/04/product-spread-1.html) | passed |
| [2017-W18](cases/2017-W18) | [销售图表切换](https://www.workout-wednesday.com/2017w18tab/) | passed |
| [2017-W19](cases/2017-W19) | [各地区产品销售分布](https://www.vizwiz.com/2017/05/product-spread-2.html) | passed |
| [2017-W20](cases/2017-W20) | [东西部销量与销售额](https://www.workout-wednesday.com/2017w20tab/) | passed |
| [2017-W21](cases/2017-W21) | [NCAA 总决赛比分](https://www.vizwiz.com/2017/05/ncaa-final.html) | passed |
| [2017-W22](cases/2017-W22) | [红白葡萄酒盲品](https://www.workout-wednesday.com/2017w22tab/) | passed |
| [2017-W23](cases/2017-W23) | [国家公园访客趋势](https://www.vizwiz.com/2017/06/ww23.html) | passed |
| [2017-W24](cases/2017-W24) | [英国高校满意度对比](https://www.workout-wednesday.com/2017w24tab/) | passed |
| [2017-W26](cases/2017-W26) | [英国大选选区得票率](https://www.workout-wednesday.com/2017w26tab/) | passed |
| [2017-W28](cases/2017-W28) | [州销售同比与批注](https://www.workout-wednesday.com/2017w28tab/) | passed |
| [2017-W29](cases/2017-W29) | [学员最常坐哪个座位](https://www.vizwiz.com/2017/07/who-sits-where.html) | passed |
| [2017-W30](cases/2017-W30) | [地区订单频次与畅销商品](https://www.workout-wednesday.com/2017w30tab/) | passed |
| [2017-W31](cases/2017-W31) | [美国出生人数的季节变化](https://www.vizwiz.com/2017/08/ww-baby-making.html) | passed |
| [2017-W32](cases/2017-W32) | [跨年度每日累计销售](https://www.workout-wednesday.com/2017w32tab/) | passed |
| [2017-W33](cases/2017-W33) | [购房以来的房价变化](https://www.vizwiz.com/2017/08/home-prices.html) | passed |
| [2017-W35](cases/2017-W35) | [日食纬度与世纪变化](https://www.vizwiz.com/2017/08/ww35.html) | passed |
| [2017-W36](cases/2017-W36) | [机场车程与直达目的地](https://www.workout-wednesday.com/2017w36tab/) | passed |
| [2017-W36-disney](cases/2017-W36-disney) | [北美电影发行商份额](https://www.workout-wednesday.com/2017w36tab-2/) | passed |
| [2017-W37](cases/2017-W37) | [各地案件认定比例对比](https://www.vizwiz.com/2017/09/ww37.html) | passed |
| [2017-W38](cases/2017-W38) | [按配送方式排序利润率](https://www.workout-wednesday.com/2017w38tab/) | passed |
| [2017-W39](cases/2017-W39) | [领先子类份额相对一月的变化](https://www.vizwiz.com/2017/09/contributions.html) | passed |
| [2017-W40](cases/2017-W40) | [利润率排序与月度趋势联动](https://www.workout-wednesday.com/2017w40tab/) | passed |
| [2017-W41](cases/2017-W41) | [从州下钻到城市的销售与利润](https://www.vizwiz.com/2017/10/drill-down.html) | passed |
| [2017-W42](cases/2017-W42) | [同单购买的商品组合](https://www.workout-wednesday.com/2017w42tab/) | excluded |
| [2017-W43](cases/2017-W43) | [产品线滚动销量](https://www.vizwiz.com/2017/10/seasonality-of-superstore.html) | passed |
| [2017-W45](cases/2017-W45) | [股价在 52 周高低区间的位置](https://www.vizwiz.com/2017/11/stock-portfolio.html) | passed |
| [2017-W46](cases/2017-W46) | [按平均客单价筛选客户](https://www.workout-wednesday.com/2017w46tab/) | passed |
| [2017-W47](cases/2017-W47) | [全球品牌估值前 100 名](https://www.vizwiz.com/2017/11/fun-with-formatting.html) | passed |
| [2017-W48](cases/2017-W48) | [各州与城市的销售和利润](https://www.workout-wednesday.com/2017w48tab/) | passed |
| [2017-W49](cases/2017-W49) | [姓名首字母再次出现的位置](https://www.vizwiz.com/2017/12/letter-position.html) | passed |
| [2017-W50](cases/2017-W50) | [英国在映影片累计票房](https://www.workout-wednesday.com/2017w50tab/) | passed |
| [2017-W51](cases/2017-W51) | [各州季度利润率与月度联动](https://www.vizwiz.com/2017/12/ww51.html) | passed |
| [2017-W52](cases/2017-W52) | [圣诞巧克力偏好](https://www.workout-wednesday.com/2017w52tab/) | passed |
| [2018-W02](cases/2018-W02) | [按财年比较累计销售额](https://www.workout-wednesday.com/workout-wednesday-2018-week-2-year-to-fiscal-date-running-totals/) | passed |
| [2018-W03](cases/2018-W03) | [滚动三个月销售额回顾](https://www.workout-wednesday.com/week3/) | passed |
| [2018-W04](cases/2018-W04) | [连续三年销售增长的客户](https://www.workout-wednesday.com/workoutwednesday-week4/) | passed |
| [2018-W05](cases/2018-W05) | [从指定月开始的两个季度](https://www.workout-wednesday.com/workoutwednesday-2018-week-5/) | passed |
| [2018-W06](cases/2018-W06) | [区域销售极差](https://www.workout-wednesday.com/workoutwednesday-week-6-regional-sales-across-the-product-hierarchy/) | passed |
| [2018-W08](cases/2018-W08) | [美国婴儿名字的流行趋势](https://www.workout-wednesday.com/week-8-is-it-a-trending-baby-name/) | passed |
| [2018-W09](cases/2018-W09) | [美国职棒球员占比](https://www.workout-wednesday.com/week-9-highlighting-all-points-in-the-year/) | passed |
| [2018-W10](cases/2018-W10) | [按客群拆分每周销售](https://www.workout-wednesday.com/week-10/) | passed |
| [2018-W11](cases/2018-W11) | [办公用品销售占比点阵](https://www.workout-wednesday.com/workout-wednesday-week-11/) | passed |
| [2018-W12](cases/2018-W12) | [同期销售变动](https://www.workout-wednesday.com/week-11-sub-category-sales-change-in-the-last-two-periods/) | passed |
| [2018-W14](cases/2018-W14) | [购物篮与订单均价](https://www.workout-wednesday.com/week-14/) | passed |
| [2018-W15](cases/2018-W15) | [产品首次销售年份](https://www.workout-wednesday.com/week-15/) | passed |
| [2018-W16](cases/2018-W16) | [最近完整期间与去年同期](https://www.workout-wednesday.com/week-16/) | passed |
| [2018-W17](cases/2018-W17) | [三种折线切换](https://www.workout-wednesday.com/week-17-step-jump-or-linear/) | passed |
| [2018-W19](cases/2018-W19) | [销售概览与自适应布局](https://www.workout-wednesday.com/week-19-dashboard-presentation/) | passed |
| [2018-W20](cases/2018-W20) | [产品折扣分布](https://www.workout-wednesday.com/week-20-all-about-distribution/) | passed |
| [2018-W21](cases/2018-W21) | [城市销售与利润九宫格](https://www.workout-wednesday.com/week-21/) | passed |
| [2018-W22](cases/2018-W22) | [各州销售领先城市](https://www.workout-wednesday.com/week-22/) | passed |
| [2018-W23](cases/2018-W23) | [等长期间销售对比](https://www.workout-wednesday.com/2018w23/) | passed |
| [2018-W24](cases/2018-W24) | [首次与第二次消费](https://www.workout-wednesday.com/week-24-do-customers-spend-more-on-their-first-or-second-purchase/) | passed |
| [2018-W25](cases/2018-W25) | [客群分组与年度迁移](https://www.workout-wednesday.com/week-25/) | passed |
| [2018-W26](cases/2018-W26) | [单表日期下钻](https://www.workout-wednesday.com/week-26-single-sheet-drilldown/) | passed |
| [2018-W27](cases/2018-W27) | [年度销售额点图](https://www.workout-wednesday.com/week-27-how-do-current-year-sales-compare-to-previous/) | passed |
| [2018-W28](cases/2018-W28) | [利润分布](https://www.workout-wednesday.com/week-28/) | passed |
| [2018-W29](cases/2018-W29) | [悬停追踪品类年度表现](https://www.workout-wednesday.com/week-29-connected-scatter-plot-on-hover/) | passed |
| [2018-W30](cases/2018-W30) | [销售统计信号](https://www.workout-wednesday.com/week-30-statistical-signals-in-superstore-sales/) | passed |
| [2018-W31](cases/2018-W31) | [动态地图图例](https://www.workout-wednesday.com/week-31-dynamic-color-legend/) | passed |
| [2018-W32](cases/2018-W32) | [生态足迹与承载力](https://www.workout-wednesday.com/week-32/) | passed |
| [2018-W33](cases/2018-W33) | [客户销售贡献曲线](https://www.workout-wednesday.com/week-33-what-customers-make-up-xx-of-sales/) | passed |
| [2018-W34](cases/2018-W34) | [刚果（金）事件统计](https://www.workout-wednesday.com/week-34-building-an-interactive-display-to-visualize-violence-in-the-drc/) | passed |
| [2018-W35](cases/2018-W35) | [四类产品分州利润](https://www.workout-wednesday.com/week-35-superstore-small-multiples/) | passed |
| [2018-W36](cases/2018-W36) | [得分榜与场均得分区间](https://www.workout-wednesday.com/week-36-scatter-plot-reference-bands/) | passed |
| [2018-W37](cases/2018-W37) | [支出来源时间图](https://www.workout-wednesday.com/2018-37/) | passed |
| [2018-W38](cases/2018-W38) | [销售利润探索](https://www.workout-wednesday.com/week-38-discovery-dashboard/) | passed |
| [2018-W39](cases/2018-W39) | [月度趋势与纵排指标名](https://www.workout-wednesday.com/week-39-vertical-label-and-3-marks/) | passed |
| [2018-W40](cases/2018-W40) | [销售下滑](https://www.workout-wednesday.com/week-40-where-are-sub-category-sales-down/) | passed |
| [2018-W42](cases/2018-W42) | [城市销售半径](https://www.workout-wednesday.com/week-42-radial-mapping/) | passed |
| [2018-W43](cases/2018-W43) | [各州销售排名与重点城市](https://www.workout-wednesday.com/week-43-where-should-we-focus-our-sales-effort-tc18-edition/) | passed |
| [2018-W44](cases/2018-W44) | [按月下钻商品销售额](https://www.workout-wednesday.com/week-44-ready-set-lets-drill-down-on-sales/) | passed |
| [2018-W45](cases/2018-W45) | [销售交叉表与行列高亮](https://www.workout-wednesday.com/week-45-cross-highlight/) | passed |
| [2018-W46](cases/2018-W46) | [美国年龄结构变化](https://www.workout-wednesday.com/2018-week-46/) | passed |
| [2018-W47](cases/2018-W47) | [四区销量对比](https://www.workout-wednesday.com/week-47/) | passed |
| [2018-W48](cases/2018-W48) | [盈利能力瀑布图](https://www.workout-wednesday.com/week-48-profitability-bridge/) | passed |
| [2018-W49](cases/2018-W49) | [子类别的优势指标](https://www.workout-wednesday.com/week-49-where-do-sub-categories-succeed/) | passed |
| [2018-W50](cases/2018-W50) | [各州销售构成](https://www.workout-wednesday.com/week-50-what-is-the-makeup-of-sales/) | passed |
| [2018-W51](cases/2018-W51) | [高管销售看板与平铺布局](https://www.workout-wednesday.com/week-51-container-fun/) | passed |
| [2018-W52](cases/2018-W52) | [诺贝尔奖得主人生时间线](https://www.workout-wednesday.com/week-52-nobel-laureates-1901-to-present/) | passed |
| [2019-W01](cases/2019-W01) | [可同时展开多个品类的销售表](https://www.workout-wednesday.com/2019-week-1/) | passed |
| [2019-W02](cases/2019-W02) | [日历联动](https://www.workout-wednesday.com/2019-week-2-order-sales-spread-by-region/) | passed |
| [2019-W03](cases/2019-W03) | [橄榄球主客场表现](https://www.workout-wednesday.com/2019-week-3-rugby-league-2018-home-v-away/) | passed |
| [2019-W04](cases/2019-W04) | [每日员工人数](https://www.workout-wednesday.com/2019-week-4-headcount-tracking/) | passed |
| [2019-W05](cases/2019-W05) | [折扣热力图](https://www.workout-wednesday.com/2019w05/) | passed |
| [2019-W06](cases/2019-W06) | [每周订单与商品明细](https://www.workout-wednesday.com/2019-week-6-weekly-orders-sales-by-segment/) | passed |
| [2019-W07](cases/2019-W07) | [情人节礼物雷达与趋势](https://www.workout-wednesday.com/2019-week-7-what-gifts-do-people-plan-on-spending-money-on/) | passed |
| [2019-W08](cases/2019-W08) | [产品销售贡献](https://www.workout-wednesday.com/2019-week-8-what-percentage-of-products-make-up-80-of-sales/) | passed |
| [2019-W09](cases/2019-W09) | [按销售额分页查看城市](https://www.workout-wednesday.com/2019-week-9/) | passed |
| [2019-W10](cases/2019-W10) | [各州利润率年度变化](https://www.workout-wednesday.com/2019-week-10-how-has-our-profit-ratio-changed-nationally/) | passed |
| [2019-W11](cases/2019-W11) | [州与城市利润](https://www.workout-wednesday.com/2019-week-11-profit-where-and-what/) | passed |
| [2019-W12](cases/2019-W12) | [十二周客户复购](https://www.workout-wednesday.com/2019-week-12-customer-retention/) | passed |
| [2019-W13](cases/2019-W13) | [动态日、周、月蜡烛图](https://www.workout-wednesday.com/2019-week-13/) | passed |
| [2019-W14](cases/2019-W14) | [子类趋势对比](https://www.workout-wednesday.com/2019-week-14-can-you-build-a-line-chart-with-dynamic-highlight-and-comparison/) | passed |
| [2019-W15](cases/2019-W15) | [周收盘价与基准周比较](https://www.workout-wednesday.com/2019-week-15-tableau-stock-market-how-does-the-stock-compare-to-the-overall-average-or-a-date-selected-value/) | passed |
| [2019-W16](cases/2019-W16) | [订单繁忙程度](https://www.workout-wednesday.com/2019-week-16-was-it-busy/) | passed |
| [2019-W17](cases/2019-W17) | [消费者销售占比月报](https://www.workout-wednesday.com/2019-w17/) | passed |
| [2019-W19](cases/2019-W19) | [州销售排名](https://www.workout-wednesday.com/2019-week-19-sales-by-state-analysis/) | passed |
| [2019-W22](cases/2019-W22) | [订单与销售额帕累托小多图](https://www.workout-wednesday.com/2019-week-22-x-percent-of-orders-make-up-x-percent-of-sales/) | passed |
| [2019-W23](cases/2019-W23) | [订单进度条](https://www.workout-wednesday.com/2019-week-23-can-you-get-creative-with-bar-charts/) | passed |
| [2019-W24](cases/2019-W24) | [分品类比较家庭办公客群利润率](https://www.workout-wednesday.com/2019-w24/) | passed |
| [2019-W25](cases/2019-W25) | [联动五类 KPI 和历史曲线](https://www.workout-wednesday.com/2019-week-25-tce-live-kpi-selections/) | passed |
| [2019-W26](cases/2019-W26) | [可切换时间、客群与子类的销售指标卡](https://www.workout-wednesday.com/2019-week-26-kpi-card/) | passed |
| [2019-W27](cases/2019-W27) | [动态利润率](https://www.workout-wednesday.com/can-you-build-a-dynamic-kpi-view/) | passed |
| [2019-W28](cases/2019-W28) | [四城月均高温](https://www.workout-wednesday.com/week-28-workout-wednesday-weather/) | passed |
| [2019-W52](cases/2019-W52) | [七百次罚球](https://www.workout-wednesday.com/2019-week-52-can-you-visualize-ones-and-zeros/) | passed |
| [2020-W34](cases/2020-W34) | [伦敦事件距离](https://www.workout-wednesday.com/2020w34/) | passed |
| [2020-W35](cases/2020-W35) | [县级收入与失业率](https://www.workout-wednesday.com/wow2020-35/) | passed |
| [2020-W52](cases/2020-W52) | [圣诞歌曲何时登上榜单](https://www.workout-wednesday.com/2020w52/) | passed |
| [2020-W53](cases/2020-W53) | [分客群季度销售看板](https://www.workout-wednesday.com/2020w53/) | passed |
| [2021-W18](cases/2021-W18) | [医疗服务提供者性能优化](https://www.workout-wednesday.com/2021w18tab/) | passed |
| [2022-W34](cases/2022-W34) | [酒店在住人数的星期分布](https://www.workout-wednesday.com/2022-week-34-what-is-the-average-occupancy-by-weekday/) | passed |
| [2022-W35](cases/2022-W35) | [动态三月报表与增长判断](https://www.workout-wednesday.com/2022w35tab/) | passed |
| [2023-W32](cases/2023-W32) | [客户季度补零](https://www.workout-wednesday.com/2023w32tab/) | passed |
| [2023-W33](cases/2023-W33) | [从州下钻到县](https://www.workout-wednesday.com/2023w33tab/) | passed |
| [2023-W40](cases/2023-W40) | [同比新增商品销售额](https://www.workout-wednesday.com/wow2023-40-lets-analyze-new-product-sales/) | passed |
| [2026-W31](cases/2026-W31) | [销售指标切换](https://www.workout-wednesday.com/2026w31tab/) | excluded |
| [2026-W35](cases/2026-W35) | [热带气旋路径](https://www.workout-wednesday.com/2026w35tab/) | excluded |
| [2026-W43](cases/2026-W43) | [万圣节南瓜灯](https://www.workout-wednesday.com/2026w43tab/) | passed |
| [2026-W45](cases/2026-W45) | [订阅数量同比](https://www.workout-wednesday.com/2026w45tab/) | passed |
| [2026-W47](cases/2026-W47) | [盈亏汇合与净利润](https://www.workout-wednesday.com/2026w47tab/) | passed |
| [2026-W48](cases/2026-W48) | [棒球投球分布](https://www.workout-wednesday.com/2026w48tab/) | passed |
