# 2026 年超级碗甘特图

[挑战题面](https://www.workout-wednesday.com/2026w32tab/) · [解题文章](https://donnacoles.home.blog/2026/06/07/fun-with-gantt-charts/) · [作者作品](https://public.tableau.com/views/2026_06_03_WW22_Super_Bowl_Performance_Gantt/2026_06_03_WW23_Super_Bowl_Performance_Gantt)

作者包名含 WW22，按该编号归档。官方标题与作者视图写第 23 周，文章 URL 为 2026w32tab，发布日期为 6 月 4 日。以文章和工作簿唯一地址区分同周其他题目。

## 构建

将比分拆成两队得分并求和，减去赛前总分线。左侧用有符号甘特条和箭头表示起止，右侧在统一零点比较差额。

## Cloud API 核验

60 届比赛中首届没有总分线。其余 59 届逐年核对编号及差额，29 届高于总分线，30 届低于总分线。

[作者截图](outputs/cloud-author.png) · [复刻截图](outputs/cloud-replica.png) · [哈希与导出记录](evidence/rest.json)

两张表并列，右表保留年份以便逐行检查。首届保留空行，作者导出只含有总分线的 59 届。

## 待验

悬停左右两图，核对比赛、比分和差额。 本轮未执行 Desktop 或网页操作。REST 请求独立渲染，不证明交互动作已经执行。
