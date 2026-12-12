# 五个原生看板的复核记录（2026-12-12）

本次从本地已有的 `partial` 案例中选取五项，首次将这些案例纳入远端分支。沿用原有 TWBX 和 Tableau Desktop 2026.3 打开记录，使用 PyPI cwtwb 0.28.0 在临时目录重建并运行每题验证脚本。原包 SHA-256 与 Tableau Cloud 工作簿名后缀及上传回执一致。截图和 CSV 由 Cloud REST 分别请求，每个状态独立加载。返回默认值也采用独立请求，未操作网页复位按钮。

| 2024 年题号 | REST 控件 | 本次检查结果 | 网页待验 |
|---|---|---|---|
| W09 | pSelectedPeriod | P10、P1、P12 销售额依次为 83,475、44,259、85,175。P1 三卡均显示无上期 | 期间切换、三卡悬停 |
| W11 | States to show | 全部 49 州，非紧急 40 州，紧急 9 州 | 控件复位、红点和零值提示 |
| W32 | pAge | 41、43、73、42 岁对应 623、461、0、542 人 | 年龄输入、灰区、金银铜提示 |
| W35 | Year | 2021 至 2024 每年均有 17 个子类别及 1 行 Furnishings 对照，条形起点对齐 | 点选 Phones、Paper，清除后保留及还原 |
| W37 | Country | 阿尔巴尼亚、美国、英国按奖牌 ID 去重后为 2、126、65 枚，横轴保留 16 天 | 国家切换、团体和个人奖牌提示 |

每题 `evidence/rest-states/states.json` 按请求顺序记录工作簿、截图和数据摘要，文件编号从 0 开始。本轮按用户指定的 API 范围验收，5/5 题通过，合计 17 个状态。网页交互留待后续验证，完整功能状态仍为 `partial`，本轮无需登录或恢复保活。全新检出后，5 题独立构建与验证、17 组导出文件核验、85 项单元测试全部通过。随后在 `tests/test_native_five_states.py` 增加五项业务回归测试，全套 90 项通过。

## 重跑方法

- `python scripts/refresh_unsolved_posts.py` 使用 `usage/extension-exclusions.json` 过滤五道扩展题。2025-W13 仍允许使用原生桑基图。未解清单只反映当前检出分支的文章索引与案例目录。
- `python scripts/validate_iteration.py iterations/<目录名>` 先核对 `batch-ready.json` 的包哈希，在临时目录重建，再单独验证原包。无该回执的案例沿用原流程。
- `python scripts/check_cloud_states.py iterations/<目录名>` 检查归档包、PNG、CSV 的哈希和行数，检测不同选项误返回同一截图的情况。业务数值需另行对照上表。
- 使用 `scripts/capture_case_cloud.py` 复查这批状态时，在 `filters` 中填写表内的控件显示名及值。例如 W09 使用 `{"filters":{"pSelectedPeriod":"P1 Y2022/23"}}`。本次实测 SDK 的 `Parameters.` 前缀使前三题一直返回默认值，改用显示名后才生效。
