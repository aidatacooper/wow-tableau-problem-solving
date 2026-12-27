# 2026 W50 · 客户画像 / Customer profile

[挑战要求](https://www.workout-wednesday.com/2026w50tab/) · [Sean Miller 的原作](https://public.tableau.com/views/WOW202650CustomerProfile/Profile) · [构建](build_replication.py) · [独立复核](verify_replication.py)

选择一个客户后，可查看首次和最近消费月份、六项指标、交易时间线、按销售额分区并按利润着色的树图，以及含退货状态的订单明细。这是独立新增题，原 133 题的统计保持不变。

## 重建

使用 Python 3.12。在本目录操作。先从上方作者作品下载打包工作簿，核对 [输入指纹](inputs/source-lock.json)，只将包内的 `Data/Datasources/Sample - Superstore.hyper` 提取到 `inputs/Orders.hyper`。公开仓库不包含原始数据和工作簿。若作者更新了文件，须取回与指纹一致的版本。

```sh
python -m pip install tableauhyperapi "cwtwb @ git+https://github.com/aidatacooper/cwtwb.git@702057dd48073c39d6bcf70f52e3b4efc5c3d0f1"
python build_replication.py
python verify_replication.py
```

构建脚本只用锁定的 Hyper 数据和 cwtwb 的公开接口，从空白工作簿生成 `outputs/replicated-workbook.twbx`。验证脚本需启用 Python 断言。打包时间和内部标识会变化，重建时按内容复核。

## 指标口径

- 按原作的客户姓名控件分组。804 个编号对应 800 个姓名，同名者保留所有编号和客群。
- 订单按订单编号去重，退货表先去重再关联。折扣是行均值，利润率为利润合计除以销售合计。
- 构建阶段按姓名预计算六项指标、降序排名和客户中位数，同值按姓名升序。切换参数只筛选展示，不改变比较人群。未使用 Tableau LOD 表达式。更换源数据须重新构建。
- 原图第四张卡的标题与内容不符，按题意显示订单数。利润率卡同时显示客户中位数 14.4% 和全体订单利润率 12.6%。

## 2026-12-27 验收

独立验证使用 Hyper SQL 和逐行对照，覆盖 10,194 行、5,111 笔订单、5,066 个客户交易日、6,014 个客户子类别组合与 4,800 组指标、排名和中位数。另查 XSD、原生筛选、日期轴和度量列。Desktop 2026.3 加载成功。浏览器交互与 Cloud 导出单独实测，回执见 [acceptance.json](acceptance.json)。

默认 Sean Miller 的销售额为 $25,043，排名第一，订单 5 笔。首单提示显示销售额 $23,661、利润 −$1,790，Machines 占销售额 93.7%。依次选择 Aaron Bergman、Emily Phan、Harry Olson，再恢复 Sean Miller。每次核对首单提示。Cloud 默认图和标题 CSV 恢复前后逐字节一致。CSV 只含标题，业务量由独立复算核实。

功能、数据和交互通过。保留的外观差异包括明细行距、负利润文字颜色和货币负号位置，未按逐像素一致计分。公开记录仅提供摘要和校验值，原始网页截图及私有站点信息保留在本地。
