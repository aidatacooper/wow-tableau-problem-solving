# 未解决的 post（解题 backlog）

由本地 `index.json`、`usage/case-index.json` 与 `public_links_map.json` 生成。
只将 `functional_status: replicated` 且验收为 `verified` / `historical` 的案例计为已解决；优先按文章 URL 匹配，兼容仅有文章路径的历史记录。
重新生成：`python scripts/refresh_unsolved_posts.py`。

- 文章归档时间：2026-10-09T03:11:52.229499+00:00
- 目录文章总数：349
- 归档中已解决的文章：132
- 已排除的扩展题：5
- 尚未解决的文章：212
- 其中带 Tableau Public 链接：208
- 其中没有工作簿链接：4

有链接不保证工作簿仍可下载；没有链接也不代表文章一定不是挑战。以上为本地归档口径，未检查新发布文章。

## 扩展题排除清单

按 `usage/extension-exclusions.json` 中的文章地址排除，保留原工作簿和历史验收记录。
2025-W13 只推荐使用扩展，允许原生实现，仍按实际验收状态统计。

- [2024-W39](https://www.workout-wednesday.com/2024w39tab/) — Tableau Sankey
- [2024-W42](https://www.workout-wednesday.com/2024w42tab/) — Tableau Table
- [2026-W03](https://www.workout-wednesday.com/2026w03tab/) — LaDataViz KPI Card + Drill-Down Filter
- [2026-W12](https://www.workout-wednesday.com/2026w12tab/) — Tableau Radial
- [2026-W17](https://www.workout-wednesday.com/2026w17tab/) — Radar Viz Extension

## 2026（19）

- 2026-09-26 — [Can you create an embedded / categorised dashboard portal?](https://donnacoles.home.blog/2026/09/26/can-you-create-an-embedded-categorised-dashboard-portal/)
- 2026-09-11 — [Let’s tell a story with map layers!](https://donnacoles.home.blog/2026/09/11/lets-tell-a-story-with-map-layers/)
- 2026-09-04 — [Can you use a published data source and web edit to create a Cyclone Path Map?](https://donnacoles.home.blog/2026/09/04/can-you-use-a-published-data-source-and-web-edit-to-create-a-cyclone-path-map/)
- 2026-08-21 — [Can you visualise a common starting point?](https://donnacoles.home.blog/2026/08/21/can-you-visualise-a-common-starting-point/)
- 2026-08-14 — [Can you use Sets to highlight top and bottom performing States & Cities?](https://donnacoles.home.blog/2026/08/14/can-you-use-sets-to-highlight-top-and-bottom-performing-states-cities/)
- 2026-08-01 — [Can you build a ladder chart?](https://donnacoles.home.blog/2026/08/01/can-you-build-a-ladder-chart/)
- 2026-07-18 — [Can you build a Pareto chart with coloured backgrounds?](https://donnacoles.home.blog/2026/07/18/can-you-build-a-pareto-chart-with-coloured-backgrounds/)
- 2026-07-13 — [Let’s try the Drive Time Area](https://donnacoles.home.blog/2026/07/13/lets-try-the-drive-time-area/)
- 2026-06-30 — [Can you show the difference from selected sales?](https://donnacoles.home.blog/2026/06/30/can-you-show-the-difference-from-selected-sales/)
- 2026-06-22 — [Can you visualise and measure distance travelled?](https://donnacoles.home.blog/2026/06/22/can-you-visualise-and-measure-distance-travelled/)
- 2026-06-14 — [Can you create a double-sided multi-row Stem-and-Leaf Plot?](https://donnacoles.home.blog/2026/06/14/can-you-create-a-double-sided-multi-row-stem-and-leaf-plot/)
- 2026-06-07 — [Fun with Gantt Charts](https://donnacoles.home.blog/2026/06/07/fun-with-gantt-charts/)
- 2026-05-16 — [Can you visualise customer spend insights?](https://donnacoles.home.blog/2026/05/16/can-you-visualise-customer-spend-insights/)
- 2026-05-11 — [Let’s Visualise TC25! (#TC26 Live Edition)](https://donnacoles.home.blog/2026/05/11/lets-visualise-tc25-tc26-live-edition/)
- 2026-04-27 — [Can you build a radar chart with map layers?](https://donnacoles.home.blog/2026/04/27/can-you-build-a-radar-chart-with-map-layers/)
- 2026-04-20 — [Mekko charts & Offset Labels](https://donnacoles.home.blog/2026/04/20/mekko-charts-offset-labels/)
- 2026-04-04 — [Let’s Viz Tsukurima Show!](https://donnacoles.home.blog/2026/04/04/lets-viz-tsukurima-show/)
- 2026-01-16 — [Can you create a fake Viz in Tooltip?](https://donnacoles.home.blog/2026/01/16/can-you-create-a-fake-viz-in-tooltip/)
- 2026-01-14 — [Can you create breadcrumbs for filters?](https://donnacoles.home.blog/2026/01/14/can-you-create-breadcrumbs-for-filters/)

## 2025（45）

- 2025-11-24 — [Can you make a bar chart race?](https://donnacoles.home.blog/2025/11/24/can-you-make-a-bar-chart-race/)
- 2025-11-17 — [Can you create a dynamically zooming map?](https://donnacoles.home.blog/2025/11/17/can-you-create-a-dynamically-zooming-map/)
- 2025-11-03 — [Can you build a satellite chart to represent values exceeding 100%](https://donnacoles.home.blog/2025/11/03/can-you-build-a-satellite-chart-to-represent-values-exceeding-100/)
- 2025-10-25 — [Can you build a ranked heatmap tile?](https://donnacoles.home.blog/2025/10/25/can-you-build-a-ranked-heatmap-tile/)
- 2025-10-17 — [Dynamic Dimension Colouring](https://donnacoles.home.blog/2025/10/17/dynamic-dimension-colouring/)
- 2025-10-10 — [Let’s make a Tableau Pulse-Inspired Dashboard!](https://donnacoles.home.blog/2025/10/10/lets-make-a-tableau-pulse-inspired-dashboard/)
- 2025-10-04 — [Can you create this ‘zoom and reset’ scatter plot?](https://donnacoles.home.blog/2025/10/04/can-you-create-this-zoom-and-reset-scatter-plot/)
- 2025-09-29 — [Can you create a drill-down](https://donnacoles.home.blog/2025/09/29/can-you-create-a-drill-down/)
- 2025-09-19 — [Can you build an L-Shaped bar chart?](https://donnacoles.home.blog/2025/09/19/can-you-build-an-l-shaped-bar-chart/)
- 2025-09-13 — [Let’s practice Table Calcs!](https://donnacoles.home.blog/2025/09/13/lets-practice-table-calcs/)
- 2025-09-05 — [Can you build a colour-coded filter?](https://donnacoles.home.blog/2025/09/05/can-you-build-a-colour-coded-filter/)
- 2025-08-30 — [Can you visualise yearly rank change in Sub-Category sales?](https://donnacoles.home.blog/2025/08/30/can-you-visualise-yearly-rank-change-in-sub-category-sales/)
- 2025-08-22 — [Can you break down YoY Profit into its drivers?](https://donnacoles.home.blog/2025/08/22/can-you-break-down-yoy-profit-into-its-drivers/)
- 2025-08-16 — [Can you recreate this marginal histogram?](https://donnacoles.home.blog/2025/08/16/can-you-recreate-this-marginal-histogram/)
- 2025-08-13 — [Can you use dynamic spatial parameters?](https://donnacoles.home.blog/2025/08/13/can-you-use-dynamic-spatial-parameters/)
- 2025-08-01 — [Can you build an alternative to a stacked bar chart?](https://donnacoles.home.blog/2025/08/01/can-you-build-an-alternative-to-a-stacked-bar-chart/)
- 2025-07-26 — [Can you highlight a treemap?](https://donnacoles.home.blog/2025/07/26/can-you-highlight-a-treemap/)
- 2025-07-20 — [Competitor Comparison](https://donnacoles.home.blog/2025/07/20/competitor-comparison/)
- 2025-07-11 — [Can you use Dynamic Colour Ranges?](https://donnacoles.home.blog/2025/07/11/can-you-use-dynamic-colour-ranges/)
- 2025-07-05 — [Let’s Practice RegEx in Tableau with Generative AI](https://donnacoles.home.blog/2025/07/05/lets-practice-regex-in-tableau-with-generative-ai/)
- 2025-06-27 — [Can you create this seemingly simple line chart?](https://donnacoles.home.blog/2025/06/27/can-you-create-this-seemingly-simple-line-chart/)
- 2025-06-21 — [Can you make a dynamically highlighting tooltip?](https://donnacoles.home.blog/2025/06/21/can-you-make-a-dynamically-highlighting-tooltip/)
- 2025-06-13 — [Can you Iron Viz?](https://donnacoles.home.blog/2025/06/13/can-you-iron-viz/)
- 2025-06-09 — [Can you create a control chart?](https://donnacoles.home.blog/2025/06/09/can-you-create-a-control-chart/)
- 2025-06-02 — [Data Normalisation Methods](https://donnacoles.home.blog/2025/06/02/data-normalisation-methods/)
- 2025-05-24 — [Can you make a drill down chart?](https://donnacoles.home.blog/2025/05/24/can-you-make-a-drill-down-chart/)
- 2025-05-19 — [Let’s practice using the multi-fact relationship model](https://donnacoles.home.blog/2025/05/19/lets-practice-using-the-multi-fact-relationship-model/)
- 2025-05-09 — [Can you create Stars & Reference lines?](https://donnacoles.home.blog/2025/05/09/can-you-create-stars-reference-lines/)
- 2025-05-02 — [Can you filter or drill to details?](https://donnacoles.home.blog/2025/05/02/can-you-filter-or-drill-to-details/)
- 2025-04-27 — [Can you swap measures?](https://donnacoles.home.blog/2025/04/27/can-you-swap-measures/)
- 2025-04-21 — [Can you use containers and dynamic zone visibility?](https://donnacoles.home.blog/2025/04/21/can-you-use-containers-and-dynamic-zone-visibility/)
- 2025-04-11 — [Visualising population by age and gender in a population pyramid](https://donnacoles.home.blog/2025/04/11/visualising-population-by-age-and-gender-in-a-population-pyramid/)
- 2025-04-04 — [Which products have low profit ratio?](https://donnacoles.home.blog/2025/04/04/which-products-have-low-profit-ratio/)
- 2025-03-28 — [Data Storytelling with Dynamic Zone Visibility](https://donnacoles.home.blog/2025/03/28/data-storytelling-with-dynamic-zone-visibility/)
- 2025-03-23 — [Can you show the top X customers in EACH of the last 3 years and their contributions to Sales?](https://donnacoles.home.blog/2025/03/23/can-you-show-the-top-x-customers-in-each-of-the-last-3-years-and-their-contributions-to-sales/)
- 2025-03-14 — [Can you find sales per customer per first purchase cohort?](https://donnacoles.home.blog/2025/03/14/can-you-find-sales-per-customer-per-first-purchase-cohort/)
- 2025-03-07 — [Can you rank by multiple measures?](https://donnacoles.home.blog/2025/03/07/can-you-rank-by-multiple-measures/)
- 2025-02-28 — [Binary Parameters](https://donnacoles.home.blog/2025/02/28/binary-parameters/)
- 2025-02-21 — [Can you display a ratio and volume on the same chart?](https://donnacoles.home.blog/2025/02/21/can-you-display-a-ratio-and-volume-on-the-same-chart/)
- 2025-02-14 — [Can you manually colour a highlight table?](https://donnacoles.home.blog/2025/02/14/can-you-manually-colour-a-highlight-table/)
- 2025-02-07 — [Can You Adjust the Dashboard Design by Filter?](https://donnacoles.home.blog/2025/02/07/can-you-adjust-the-dashboard-design-by-filter/)
- 2025-01-31 — [Can you use spatial parameters?](https://donnacoles.home.blog/2025/01/31/can-you-use-spatial-parameters/)
- 2025-01-24 — [Can you compare to a selected months value?](https://donnacoles.home.blog/2025/01/24/can-you-compare-to-a-selected-months-value/)
- 2025-01-17 — [How are EPL Football Teams performing this season compared to previous seasons?](https://donnacoles.home.blog/2025/01/17/how-are-epl-football-teams-performing-this-season-compared-to-previous-seasons/)
- 2025-01-03 — [Can you replicate quick table calcs?](https://donnacoles.home.blog/2025/01/03/can-you-replicate-quick-table-calcs/)

## 2024（44）

- 2024-12-19 — [Filter for One Value OR All Others](https://donnacoles.home.blog/2024/12/19/filter-for-one-value-or-all-others/)
- 2024-12-12 — [Can you build a Christmas Tree?](https://donnacoles.home.blog/2024/12/12/can-you-build-a-christmas-tree/)
- 2024-12-07 — [Can you create a scatter plot investigation?](https://donnacoles.home.blog/2024/12/07/can-you-create-a-scatter-plot-investigation/)
- 2024-11-28 — [Can you make a candle line chart?](https://donnacoles.home.blog/2024/11/28/can-you-make-a-candle-line-chart/)
- 2024-11-25 — [Top 5 Product Sales vs Other Products](https://donnacoles.home.blog/2024/11/25/top-5-product-sales-vs-other-products/)
- 2024-11-15 — [Datafam Europe Live: London’s Top Attractions](https://donnacoles.home.blog/2024/11/15/datafam-europe-live-londons-top-attractions/)
- 2024-11-08 — [Can you switch a dashboard theme?](https://donnacoles.home.blog/2024/11/08/can-you-switch-a-dashboard-theme/)
- 2024-11-04 — [Can you join two spatial files to find the intersection?](https://donnacoles.home.blog/2024/11/04/can-you-join-two-spatial-files-to-find-the-intersection/)
- 2024-10-27 — [Can you show total sales and filtered sales in the same view?](https://donnacoles.home.blog/2024/10/27/can-you-show-total-sales-and-filtered-sales-in-the-same-view/)
- 2024-10-12 — [People Resource Planning](https://donnacoles.home.blog/2024/10/12/people-resource-planning/)
- 2024-10-07 — [Can you create a brush filter?](https://donnacoles.home.blog/2024/10/07/can-you-create-a-brush-filter/)
- 2024-09-20 — [Can you create multi-select parameters?](https://donnacoles.home.blog/2024/09/20/can-you-create-multi-select-parameters/)
- 2024-09-14 — [Paris Olympics 2024 – What medals did each country win each day?](https://donnacoles.home.blog/2024/09/14/paris-olympics-2024-what-medals-did-each-country-win-each-day/)
- 2024-09-08 — [Can you build a Measure Names Waterfall?](https://donnacoles.home.blog/2024/09/08/can-you-build-a-measure-names-waterfall/)
- 2024-08-09 — [Can you compare an Olympic medallist’s age to a user’s age?](https://donnacoles.home.blog/2024/08/09/can-you-compare-an-olympic-medallists-age-to-a-users-age/)
- 2024-08-02 — [How do you compare against the world’s best 100m runners?](https://donnacoles.home.blog/2024/08/02/how-do-you-compare-against-the-worlds-best-100m-runners/)
- 2024-07-25 — [Connected Scatterplots](https://donnacoles.home.blog/2024/07/25/connected-scatterplots/)
- 2024-07-19 — [Formatting & Intermediate Tableau Charts](https://donnacoles.home.blog/2024/07/19/formatting-intermediate-tableau-charts/)
- 2024-07-12 — [Can you design a multi-dimensional Panel Chart for detailed analysis?](https://donnacoles.home.blog/2024/07/12/can-you-design-a-multi-dimensional-panel-chart-for-detailed-analysis/)
- 2024-07-05 — [Can you show YTD and PYTD, whilst also being able to change the date range and switch between Month & Week?](https://donnacoles.home.blog/2024/07/05/can-you-show-ytd-and-pytd-whilst-also-being-able-to-change-the-date-range-and-switch-between-month-week/)
- 2024-07-02 — [Can you filter a donut without highlighting the pie?](https://donnacoles.home.blog/2024/07/02/can-you-filter-a-donut-without-highlighting-the-pie/)
- 2024-06-21 — [Can you combine part-to-whole and comparison?](https://donnacoles.home.blog/2024/06/21/can-you-combine-part-to-whole-and-comparison/)
- 2024-06-14 — [Can you visualise headcount distribution in multiple ways on a single sheet?](https://donnacoles.home.blog/2024/06/14/can-you-visualise-headcount-distribution-in-multiple-ways-on-a-single-sheet/)
- 2024-06-07 — [Can you manually overwrite a value in a table?](https://donnacoles.home.blog/2024/06/07/can-you-manually-overwrite-a-value-in-a-table/)
- 2024-05-31 — [Can you make a page navigator?](https://donnacoles.home.blog/2024/05/31/can-you-make-a-page-navigator/)
- 2024-05-24 — [Can you rebuild this Tube Map?](https://donnacoles.home.blog/2024/05/24/can-you-rebuild-this-tube-map/)
- 2024-05-17 — [Can you combine categorical & sequential colours in the same chart?](https://donnacoles.home.blog/2024/05/17/can-you-combine-categorical-sequential-colours-in-the-same-chart/)
- 2024-05-10 — [Can you expand this segmented bar chart?](https://donnacoles.home.blog/2024/05/10/can-you-expand-this-segmented-bar-chart/)
- 2024-05-03 — [Sleep Survey Marimekko](https://donnacoles.home.blog/2024/05/03/sleep-survey-marimekko/)
- 2024-04-25 — [How far would total steps from TC23 respondents take you?](https://donnacoles.home.blog/2024/04/25/how-far-would-total-steps-from-tc23-respondents-take-you/)
- 2024-04-19 — [Can you create a sales dashboard by effectively utilising headers?](https://donnacoles.home.blog/2024/04/19/can-you-create-a-sales-dashboard-by-effectively-utilising-headers/)
- 2024-04-04 — [Can you build a trellis of Profit Ratio Gauges?](https://donnacoles.home.blog/2024/04/04/can-you-build-a-trellis-of-profit-ratio-gauges/)
- 2024-03-21 — [Playing with Stacks](https://donnacoles.home.blog/2024/03/21/playing-with-stacks/)
- 2024-03-14 — [Can you filter a small multiples chart?](https://donnacoles.home.blog/2024/03/14/can-you-filter-a-small-multiples-chart/)
- 2024-03-07 — [Can you visualise when it gets busy?](https://donnacoles.home.blog/2024/03/07/can-you-visualise-when-it-gets-busy/)
- 2024-02-29 — [Can you create these KPI Cards?](https://donnacoles.home.blog/2024/02/29/can-you-create-these-kpi-cards/)
- 2024-02-27 — [Can you create an area chart tile map?](https://donnacoles.home.blog/2024/02/27/can-you-create-an-area-chart-tile-map/)
- 2024-02-16 — [Can you include and exclude options with a custom control?](https://donnacoles.home.blog/2024/02/16/can-you-include-and-exclude-options-with-a-custom-control/)
- 2024-02-09 — [Top & Bottom Variance](https://donnacoles.home.blog/2024/02/09/top-bottom-variance/)
- 2024-02-01 — [Excel at Tableau Interactivity with Dynamic Zone Visibility](https://donnacoles.home.blog/2024/02/01/excel-at-tableau-interactivity-with-dynamic-zone-visibility/)
- 2024-01-26 — [Can you create donut charts exceeding 100%?](https://donnacoles.home.blog/2024/01/26/can-you-create-donut-charts-exceeding-100/)
- 2024-01-18 — [Can you dynamically zoom into a clustered area?](https://donnacoles.home.blog/2024/01/18/can-you-dynamically-zoom-into-a-clustered-area/)
- 2024-01-12 — [Can you create a time-focused Gantt chart?](https://donnacoles.home.blog/2024/01/12/can-you-create-a-time-focused-gantt-chart/)
- 2024-01-04 — [Can you compare salaries to the median?](https://donnacoles.home.blog/2024/01/04/can-you-compare-salaries-to-the-median/)

## 2023（46）

- 2023-12-22 — [Elf Economics](https://donnacoles.home.blog/2023/12/22/elf-economics/)
- 2023-12-15 — [Can you build this simple KPI card?](https://donnacoles.home.blog/2023/12/15/can-you-build-this-simple-kpi-card/)
- 2023-12-08 — [Can you find how many quarters it took for a customer to order again?](https://donnacoles.home.blog/2023/12/08/can-you-find-how-many-quarters-it-took-for-a-customer-to-order-again/)
- 2023-11-23 — [Can you create a Monthly Driver Analysis dashboard?](https://donnacoles.home.blog/2023/11/23/can-you-create-a-monthly-driver-analysis-dashboard/)
- 2023-11-16 — [Can you make dynamic indexed bars & measures?](https://donnacoles.home.blog/2023/11/16/can-you-make-dynamic-indexed-bars-measures/)
- 2023-11-09 — [Help me choose my wine!](https://donnacoles.home.blog/2023/11/09/help-me-choose-my-wine/)
- 2023-11-02 — [Can you build an UpSet Plot with just one calculated field?](https://donnacoles.home.blog/2023/11/02/can-you-build-an-upset-plot-with-just-one-calculated-field/)
- 2023-10-26 — [Can you create a dynamic small multiple chart?](https://donnacoles.home.blog/2023/10/26/can-you-create-a-dynamic-small-multiple-chart/)
- 2023-10-19 — [Can you proportionally brush from multiple selections?](https://donnacoles.home.blog/2023/10/19/can-you-proportionally-brush-from-multiple-selections/)
- 2023-10-13 — [Can you build a flexible tabular display?](https://donnacoles.home.blog/2023/10/13/can-you-build-a-flexible-tabular-display/)
- 2023-10-05 — [Let’s Analyse New Product Sales](https://donnacoles.home.blog/2023/10/05/lets-analyse-new-product-sales/)（无工作簿链接）
- 2023-09-28 — [Target Achievement Report](https://donnacoles.home.blog/2023/09/28/target-achievement-report/)
- 2023-09-22 — [Can you build a drunken tree chart?](https://donnacoles.home.blog/2023/09/22/can-you-build-a-drunken-tree-chart/)
- 2023-09-15 — [Can you show placeholders for a maximum of 6 goals?](https://donnacoles.home.blog/2023/09/15/can-you-show-placeholders-for-a-maximum-of-6-goals/)
- 2023-09-08 — [Can you build a dashboard for pre-aggregated metrics?](https://donnacoles.home.blog/2023/09/08/can-you-build-a-dashboard-for-pre-aggregated-metrics/)
- 2023-09-01 — [Can you build an interactive Viz in Tooltip?](https://donnacoles.home.blog/2023/09/01/can-you-build-an-interactive-viz-in-tooltip/)
- 2023-08-26 — [Can you build a scatterbox?](https://donnacoles.home.blog/2023/08/26/can-you-build-a-scatterbox/)
- 2023-08-03 — [Can you find the most popular sub-category sales by state?](https://donnacoles.home.blog/2023/08/03/can-you-find-the-most-popular-sub-category-sales-by-state/)
- 2023-07-27 — [Can you build a dynamic drill down scatterplot in one view?](https://donnacoles.home.blog/2023/07/27/can-you-build-a-dynamic-drill-down-scatterplot-in-one-view/)
- 2023-07-21 — [Re-Viz : Blind leading the blind](https://donnacoles.home.blog/2023/07/21/re-viz-blind-leading-the-blind/)
- 2023-07-14 — [Can you hide & show legends?](https://donnacoles.home.blog/2023/07/14/can-you-hide-show-legends/)
- 2023-07-06 — [Re-viz: Discovery Dashboard](https://donnacoles.home.blog/2023/07/06/re-viz-discovery-dashboard/)
- 2023-06-29 — [Antarctic Ice Extent](https://donnacoles.home.blog/2023/06/29/antarctic-ice-extent/)
- 2023-06-22 — [Can you calculate a percent difference between a range of dates?](https://donnacoles.home.blog/2023/06/22/can-you-calculate-a-percent-difference-between-a-range-of-dates/)
- 2023-06-15 — [Can you build a mobile KPI app?](https://donnacoles.home.blog/2023/06/15/can-you-build-a-mobile-kpi-app/)
- 2023-06-08 — [Can you compare state sales – Part 2?](https://donnacoles.home.blog/2023/06/08/can-you-compare-state-sales-part-2/)
- 2023-06-01 — [Filtering and Highlighting](https://donnacoles.home.blog/2023/06/01/filtering-and-highlighting/)
- 2023-05-26 — [Profit vs Target (with Tolerance)](https://donnacoles.home.blog/2023/05/26/profit-vs-target-with-tolerance/)
- 2023-05-18 — [Can you build a heat map with bathymetry lines?](https://donnacoles.home.blog/2023/05/18/can-you-build-a-heat-map-with-bathymetry-lines/)
- 2023-05-15 — [Can you create a jitterfly chart?](https://donnacoles.home.blog/2023/05/15/can-you-create-a-jitterfly-chart/)
- 2023-05-05 — [Can you combine relative and custom date filters?](https://donnacoles.home.blog/2023/05/05/can-you-combine-relative-and-custom-date-filters/)
- 2023-04-27 — [Custom Map Analysis](https://donnacoles.home.blog/2023/04/27/custom-map-analysis/)
- 2023-04-20 — [Can you build an insightful text table?](https://donnacoles.home.blog/2023/04/20/can-you-build-an-insightful-text-table/)
- 2023-04-13 — [Can you create digital signage in Tableau?](https://donnacoles.home.blog/2023/04/13/can-you-create-digital-signage-in-tableau/)
- 2023-03-30 — [Can you use dynamic axis titles?](https://donnacoles.home.blog/2023/03/30/can-you-use-dynamic-axis-titles/)
- 2023-03-23 — [Can you build a dashboard using containers?](https://donnacoles.home.blog/2023/03/23/can-you-build-a-dashboard-using-containers/)
- 2023-03-16 — [Can You Compare State Sales? Part 1](https://donnacoles.home.blog/2023/03/16/can-you-compare-state-sales-part-1/)
- 2023-03-10 — [Let’s practice using the Device Designer](https://donnacoles.home.blog/2023/03/10/lets-practice-using-the-device-designer/)
- 2023-03-02 — [A tricky filter](https://donnacoles.home.blog/2023/03/02/a-tricky-filter/)
- 2023-02-16 — [Can you create a jittered bar chart?](https://donnacoles.home.blog/2023/02/16/can-you-create-a-jittered-bar-chart/)
- 2023-02-09 — [Can you create a normalised jitter plot?](https://donnacoles.home.blog/2023/02/09/can-you-create-a-normalised-jitter-plot/)
- 2023-02-02 — [Can you build a funnel chart?](https://donnacoles.home.blog/2023/02/02/can-you-build-a-funnel-chart/)
- 2023-01-26 — [Can you visualise survey data?](https://donnacoles.home.blog/2023/01/26/can-you-visualise-survey-data/)
- 2023-01-19 — [Calculating Year-on-Year Percentage Change](https://donnacoles.home.blog/2023/01/19/calculating-year-on-year-percentage-change/)
- 2023-01-12 — [Can you visualise orders?](https://donnacoles.home.blog/2023/01/12/can-you-visualise-orders/)
- 2023-01-06 — [Can you use Image Role & Dynamic Zone Visibility?](https://donnacoles.home.blog/2023/01/06/can-you-use-image-role-dynamic-zone-visibility/)

## 2022（49）

- 2022-12-30 — [Can you create a waffle chart?](https://donnacoles.home.blog/2022/12/30/can-you-create-a-waffle-chart/)
- 2022-12-23 — [Let’s show quarterly sales with end-user flexibility](https://donnacoles.home.blog/2022/12/23/lets-show-quarterly-sales-with-end-user-flexibility/)
- 2022-12-15 — [Interactive Proportional Brushing](https://donnacoles.home.blog/2022/12/15/interactive-proportional-brushing/)
- 2022-12-09 — [Can you make a pie chart?](https://donnacoles.home.blog/2022/12/09/can-you-make-a-pie-chart/)
- 2022-12-01 — [Can you do this in one dashboard?](https://donnacoles.home.blog/2022/12/01/can-you-do-this-in-one-dashboard/)
- 2022-11-24 — [Can you label & sort small multiples?](https://donnacoles.home.blog/2022/11/24/can-you-label-sort-small-multiples/)
- 2022-11-21 — [Building My Tableau Journey](https://donnacoles.home.blog/2022/11/21/building-my-tableau-journey/)
- 2022-11-17 — [Let’s Build a Map!](https://donnacoles.home.blog/2022/11/17/lets-build-a-map/)
- 2022-11-10 — [Average Patient Wait Times](https://donnacoles.home.blog/2022/11/10/average-patient-wait-times/)
- 2022-11-03 — [What is the lifetime value of customers?](https://donnacoles.home.blog/2022/11/03/what-is-the-lifetime-value-of-customers/)
- 2022-10-28 — [Selected Sub-Category Influence](https://donnacoles.home.blog/2022/10/28/selected-sub-category-influence/)
- 2022-10-23 — [Can you use Tableau to estimate Aaron Judge’s home run trajectories?](https://donnacoles.home.blog/2022/10/23/can-you-use-tableau-to-estimate-aaron-judges-home-run-trajectories/)
- 2022-10-13 — [Can you do YoY comparisons?](https://donnacoles.home.blog/2022/10/13/can-you-do-yoy-comparisons/)
- 2022-10-07 — [Applying accessibility principals to data visualisation](https://donnacoles.home.blog/2022/10/07/applying-accessibility-principals-to-data-visualisation/)
- 2022-09-29 — [Where were COVID-19 cases most active?](https://donnacoles.home.blog/2022/09/29/where-were-covid-19-cases-most-active/)
- 2022-09-23 — [Can you create a Waterfall Pipeline using Salesforce data?](https://donnacoles.home.blog/2022/09/23/can-you-create-a-waterfall-pipeline-using-salesforce-data/)
- 2022-09-15 — [Can you create a common starting point?](https://donnacoles.home.blog/2022/09/15/can-you-create-a-common-starting-point/)
- 2022-09-09 — [Let’s build a Marrimeko Chart!](https://donnacoles.home.blog/2022/09/09/lets-build-a-marrimeko-chart/)
- 2022-08-17 — [Can you compare the latest month to the prior X months average?](https://donnacoles.home.blog/2022/08/17/can-you-compare-the-latest-month-to-the-prior-x-months-average/)
- 2022-08-04 — [Let’s Build a KPI Dashboard](https://donnacoles.home.blog/2022/08/04/lets-build-a-kpi-dashboard/)
- 2022-07-28 — [Dynamic Dates in a Heat Map](https://donnacoles.home.blog/2022/07/28/dynamic-dates-in-a-heat-map/)
- 2022-07-21 — [What is the time-weighted return?](https://donnacoles.home.blog/2022/07/21/what-is-the-time-weighted-return/)
- 2022-07-15 — [Can you build a butterfly chart?](https://donnacoles.home.blog/2022/07/15/can-you-build-a-butterfly-chart/)
- 2022-07-07 — [Can you make a bullet chart?](https://donnacoles.home.blog/2022/07/07/can-you-make-a-bullet-chart/)
- 2022-07-02 — [Let’s make a dynamic relative date filter!](https://donnacoles.home.blog/2022/07/02/lets-make-a-dynamic-relative-date-filter/)
- 2022-06-23 — [Double drill-down with set actions](https://donnacoles.home.blog/2022/06/23/double-drill-down-with-set-actions/)
- 2022-06-18 — [How is the Arctic ice melt trending?](https://donnacoles.home.blog/2022/06/18/how-is-the-arctic-ice-melt-trending/)
- 2022-06-10 — [Prep that and build this!](https://donnacoles.home.blog/2022/06/10/prep-that-and-build-this/)
- 2022-06-06 — [Can you maintain rank?](https://donnacoles.home.blog/2022/06/06/can-you-maintain-rank/)
- 2022-05-26 — [Let’s build a trellis chart!](https://donnacoles.home.blog/2022/05/26/lets-build-a-trellis-chart/)
- 2022-05-23 — [Monthly Sales vs Targets – the #data22 Vegas Edition](https://donnacoles.home.blog/2022/05/23/monthly-sales-vs-targets-the-data22-vegas-edition/)
- 2022-05-12 — [Can you format the dashboard?](https://donnacoles.home.blog/2022/05/12/can-you-format-the-dashboard/)
- 2022-05-09 — [This is me](https://donnacoles.home.blog/2022/05/09/this-is-me/)（无工作簿链接）
- 2022-05-05 — [Can You Optimize This?](https://donnacoles.home.blog/2022/05/05/can-you-optimize-this/)
- 2022-04-28 — [Can you switch between KPIs?](https://donnacoles.home.blog/2022/04/28/can-you-switch-between-kpis/)
- 2022-04-22 — [Can you make a hexbin map?](https://donnacoles.home.blog/2022/04/22/can-you-make-a-hexbin-map/)
- 2022-04-14 — [Filter Challenge : How well do you know Tableau’s Order of Operations?](https://donnacoles.home.blog/2022/04/14/filter-challenge-how-well-do-you-know-tableaus-order-of-operations/)
- 2022-04-07 — [Can you track headcount?](https://donnacoles.home.blog/2022/04/07/can-you-track-headcount/)
- 2022-03-31 — [Can you use multiple mark layers?](https://donnacoles.home.blog/2022/03/31/can-you-use-multiple-mark-layers/)
- 2022-03-24 — [Can you create a jittered box plot?](https://donnacoles.home.blog/2022/03/24/can-you-create-a-jittered-box-plot/)
- 2022-03-17 — [Can you navigate a hierarchy?](https://donnacoles.home.blog/2022/03/17/can-you-navigate-a-hierarchy/)
- 2022-03-10 — [Sales Budget “Burndown” Chart](https://donnacoles.home.blog/2022/03/10/sales-budget-burndown-chart/)
- 2022-03-03 — [How many patients were admitted every 15 minutes?](https://donnacoles.home.blog/2022/03/03/how-many-patients-were-admitted-every-15-minutes/)
- 2022-02-24 — [Let’s switch those measures!](https://donnacoles.home.blog/2022/02/24/lets-switch-those-measures/)
- 2022-02-17 — [Adding more detail & context](https://donnacoles.home.blog/2022/02/17/adding-more-detail-context/)
- 2022-02-11 — [Adding Detail & Context](https://donnacoles.home.blog/2022/02/11/adding-detail-context/)
- 2022-02-03 — [Can you build a reference box?](https://donnacoles.home.blog/2022/02/03/can-you-build-a-reference-box/)
- 2022-01-27 — [How have successful products performed?](https://donnacoles.home.blog/2022/01/27/how-have-successful-products-performed/)
- 2022-01-20 — [Can you visualise percent difference from a selected date?](https://donnacoles.home.blog/2022/01/20/can-you-visualise-percent-difference-from-a-selected-date/)

## 2021（8）

- 2021-11-25 — [Thanksgiving Day NFL Games](https://donnacoles.home.blog/2021/11/25/thanksgiving-day-nfl-games/)
- 2021-11-18 — [Can you recreate this difference chart?](https://donnacoles.home.blog/2021/11/18/can-you-recreate-this-difference-chart/)
- 2021-11-11 — [Customer Purchasing Habits (RFM Analysis)](https://donnacoles.home.blog/2021/11/11/customer-purchasing-habits-rfm-analysis/)
- 2021-11-04 — [Can you show the top and bottom profit performers for the selected time period?](https://donnacoles.home.blog/2021/11/04/can-you-show-the-top-and-bottom-profit-performers-for-the-selected-time-period/)
- 2021-10-28 — [Filtering Table Calcs](https://donnacoles.home.blog/2021/10/28/filtering-table-calcs/)
- 2021-10-21 — [Can you use set actions to create a reference date range?](https://donnacoles.home.blog/2021/10/21/can-you-use-set-actions-to-create-a-reference-date-range/)
- 2021-10-14 — [How much do top sub-categories contribute to sales?](https://donnacoles.home.blog/2021/10/14/how-much-do-top-sub-categories-contribute-to-sales/)
- 2021-05-06 — [Can you performance tune this workbook?](https://donnacoles.home.blog/2021/05/06/can-you-performance-tune-this-workbook/)（无工作簿链接）

## 2019（1）

- 2019-07-16 — [Taking the plunge](https://donnacoles.home.blog/2019/07/16/taking-the-plunge/)（无工作簿链接）
