# 双数据源题库

[最新清单](https://github.com/aidatacooper/wow-tableau-problem-solving/tree/challenge-catalogue) · [每周任务](https://github.com/aidatacooper/wow-tableau-problem-solving/actions/workflows/refresh-challenges.yml) · [2026-12-27 初始快照](snapshot)

[WOW 官网 Tableau 分类](https://www.workout-wednesday.com/wp-json/wp/v2/posts?categories=4&per_page=100)决定题目范围。每个官方文章 ID 占一行。即使 [Donna Coles](https://donnacoles.home.blog/) 尚未写解法，题目也会出现。Donna 的文章和文内 Tableau Public 链接只供分析。原有 `crawler.py`、`index.json`、下载脚本和旧文章清单继续用于本地存档。

## 查题和刷新

GitHub Actions 每周六北京时间 09:17、主分支合并相关索引变更时运行，也可在 Actions 手动选择 main 运行。每次读取两个来源的全部分页，按来源和文章 ID 比较上次成功快照。在任务摘要列出新增和改动链接。清单有变化时只更新 `challenge-catalogue` 分支。个人机器无需在线。

本地运行需要 Python 3.10 或以上，仅使用标准库。在仓库根目录执行以下命令。

```sh
python scripts/refresh_challenges.py
python scripts/case_intake.py 23328 --catalogue scratch/challenges/challenges.csv
python scripts/case_intake.py https://donnacoles.home.blog/2026/12/18/lets-build-a-customer-profile/ --catalogue scratch/challenges/challenges.csv
```

离线复核和额外工作区去重可分别这样运行。增加的记录只用于本次输出。

```sh
python scripts/refresh_challenges.py --offline challenges/snapshot/sources.jsonl --out scratch/replay
python scripts/refresh_challenges.py --case-index ../other-checkout/usage/case-index.json --out scratch/combined
python -m unittest discover -s tests -p test_challenges.py
```

## 如何读结果

- `challenges.csv` 列出官方题目、解题参考、仓库记录和状态。按发布日期倒序。同一题多个记录保存在 records 列，汇总只计一次。
- `backlog.csv` 包含未收录的 unlisted 和已有部分成果的 partial。开工前检查 records 可避免重复。
- `review.csv` 保留错链、多个状态、来源不明和疑似非题目文章，供人工核实。
- `sources.jsonl` 是离线输入，仅含公开文章元数据和相关链接，不含文章正文、作者工作簿或登录信息。

数据来自 `usage/case-index.json`、`benchmarks/wow-133/index.json` 和单题 `benchmarks/*/acceptance.json`。同题优先显示已通过的记录。accepted 来自专项通过记录或具有加载、导出和截图回执的独立验收。verified 和 historical 分别来自旧库 replicated 对应的已验证和历史记录。excluded 或 blocked 单列。已有记录仅表示仓库收录。刷新不会执行不受信任的脚本、发布工作簿或提升验收等级。

## 特殊情况

[映射表](mappings.json)中的 case 键只作用于特定仓库记录。22 个早期 VizWiz 题源对应 2017 年官方归档。2026 年 8 月的集合高亮题采用文章 22440。名称形似 W32 的 21987 实为第 23 周的甘特图，和 21991 各占一行。2017 年第 36 周的天际线与迪士尼题也分开保留。

Donna 链接会去除日期前缀和查询串，再与官方路径及已知文章对应关系交叉核对。多链接、旧题和明确错链可在 donna 中按文章 ID 指定目标。未经确认的文章列入 review，个人随笔列入 non_challenge。官方解答和招募列在 exclude。新题不能仅凭周数或名称相似度覆盖旧题。

当分页缺失、数量变化、ID 重复、任一来源中断或旧文章消失时，任务报错并保留上一份完整清单。先检查两站和任务日志。若确认为文章永久删除，核对映射后才更新基线。主分支初始快照用于复现首次对账，日常请使用最新清单分支。
