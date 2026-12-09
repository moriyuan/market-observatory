# 短线观察台

盘中跟踪开盘啦市场情绪、涨跌分布、涨停梯队、市场直播和近期核心股票。页面、数据源适配器、后台调度和 SQLite 存储均在本项目内。拆分起点为复盘研究台测试分支 `chenjuyin` 的 `c140348`。

## 盘中观察与分时对照

REQ-086、REQ-087 已开发。盘中观察页并排展示板块排行、分时、直播、核心池、梯队和涨停时间流。图表默认跟随强度前三。在「选板块」中按当日榜单的名称或代码勾选 1 至 3 个，自选顺序和颜色保存在当前浏览器。点图例单看，点「自选对照」返回。左侧题材筛选改变涨停名单及其时点标记，不替换自选曲线。

分时相对昨收计算，同一分钟缺报价时留空。自选优先复用主行情，额外请求单独排队，每进程每分钟至多 12 个，跨页面按代码去重。额外分时仅存在内存中，跨日清空。后台标签页暂停补取，回到前台恢复。沿用现有鉴权和数据目录，无数据库迁移。

REQ-088 已开发。腾讯财经的上证指数和创业板指默认显示为虚线，点名称可独立开关，偏好保存在当前浏览器。指数独立取数和缓存，不占三个开盘啦板块名额。按北京时间对齐已完成的分钟，未完成、缺失或跨午休的点不计算一分钟变化。大字是相对昨收的涨跌幅，小字是较上一分钟变化的百分点。点「最新可比」定位到所有显示曲线都有报价的最近一分钟，再用左右键逐分钟查看。同一分钟内的先后无法判断。

REQ-021 分钟异动和 REQ-090 重点板块已开发。在分时图点「异动」或启动标记，选择上证或创业板指，看板块启动顺序与已核实的个股样本。每波默认最多五个板块，优先保留指数启动时仍上涨的最早先动板块和同窗涨幅为正的最强跟涨板块，其余按同窗变化补足。点「查看全部」展开联动名单。缺分钟的板块不参与强弱排名。时间顺序不能证明指数点数贡献。

指数异动由服务端监测，前台页面仅提醒新事件。开盘啦板块及腾讯个股分时按额度独立补取。按交易日压缩更新数据目录下的 `pulse-events.sqlite3`，保留最近 30 个自然日。首次盘后启动可回放指数，缺少盘中核验的板块和个股明细会标为待核实。无旧库迁移。

## 本机启动

使用 Python 3.11 或更新版本。在本目录执行一次：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

启动：

```sh
.venv/bin/python -m short_term
```

打开 [短线观察台](http://127.0.0.1:8796/)。按 Ctrl+C 停止，换端口可加 `--port 8797`。服务限定本机访问。程序运行期间由一个进程负责分钟调度，页面刷新会复用当前采集状态。

## 数据

默认写入项目的 `runtime/`。如需使用其他目录，在启动前设置 `SHORT_TERM_DATA_DIR`。每个运行实例使用独占目录。新项目首次启动时为空库，历史依赖本实例采集。交易日和来源数据通过核验后展示；页面可查看刷新状态、数据日期与部分模块失败原因。本实例持续保留已采集的行情快照、核心报价、直播修订和核心池来源版本，实时来源仍校验交易日。

## 竞价观察

从首页点击「竞价观察」可打开[竞价看板](http://127.0.0.1:8796/api/short-term/auction)。当日北京时间 09:25 前默认打开过程页，此后打开结果页，两页可随时切换。过程页按股展示加单、首次入池和峰值回落，可在顶部调整规则并试算。结果页展示已取得的最终截面、板块委买排名与个股明细。

竞价看板从数据目录读取 `auction/runs/<批次>/cycles.ndjson`、同批次的 `snapshots/` 以及 `auction/final/YYYY-MM-DD.json`。已有录制也可通过 `SECTOR_AUCTION_RUNS` 指定。缺少录制或最终截面时，页面提示缺失。可使用[合成样例](http://127.0.0.1:8796/api/short-term/auction?day=2026-11-25&demo=true&view=process)核对规则效果。

使用正常入口 `python -m short_term` 启动服务后，内置录制器在北京时间 09:15 至 09:25 前按三秒采样，保存通过日期和字段校验的委买榜。配置外部录制路径时，过程采样由外部录制器负责，服务可将自行补取的最终截面存入 `auction/collected-final/`，有效的外部最终截面优先展示。最终撮合成交额与过程委买额分开归档，结果页标明样本范围。可通过 `/api/short-term/auction/status?day=YYYY-MM-DD` 核对时段目标、最近成功、失败原因和最终截面版本。

正式服务默认独立向开盘啦读取涨停委买榜。只有日期、金额、分页完整性和接收时间通过校验的快照才参与加单与回落计算。分页中断会保留已取得的部分记录。另一条采集任务按昨日连板高度选取最多 24 只涨停股，逐股从开盘啦 `GetStockBid` 取得竞价参考价。两页都能查看样本范围、行情分钟和服务器接收时间。`/api/short-term/auction/paths?day=YYYY-MM-DD` 返回这份观察池。采集在浏览器关闭时继续运行。

09:25 至连续交易前，服务器向腾讯查询候选名册，仅保留行情日期、撮合时段、开盘价和成交量额均已核验的股票。开盘啦历史榜到达后按代码合并并标示来源。若需收盘后核对指定日期的参考价，可运行 `python -m short_term.auction_paths --day YYYY-MM-DD --pool-root /path/to/data --root /path/to/data`。成功的回看单独写入 `auction/paths/YYYY-MM-DD.replay.json`，页面保留「盘后回看」标识。

## 测试

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
node --test short_term/test-*.cjs
```

Node.js 仅用于运行前端测试。

## 收盘复盘

正式复盘采用 `emotion-19-v2` 十一项收盘评分，冰点、高潮各满分 19 分。主图、周期日卡和评分明细共用 `review.sqlite3` 中的 `scores`。缺项时显示已知分，全部未知时显示待补。五风格灯与情绪标签独立展示。高位抱团按昨日风向标与沪深近 10、20 个交易日的各前 20 名取并集。排名使用连续有效收盘涨跌幅复利，剔除 ST、退市整理和 N/C 新股。20cm 弹性剔除退市整理期及上市首五个交易日的股票，五日涨幅也按逐日复利计算。第 8 项按开盘啦明确标注板数的昨日涨停股、连板股取样。标签「一致透支高潮」的数量条件使用开盘啦涨停数减自然涨停数（至少 25 只）。页面另列收盘封板且全天同价的实际一字涨停数。微盘股优先使用开盘啦 803010 的收盘涨跌幅。16 分模型保存在 `scores_v1`，更早的导入记录保存在 `legacy_scores`。替换前的 21 分记录归档到 `scores_21_archive`。在「评分明细与对照」可按原始分或满分比例比较两版。

生产启动时自动将已有旧分保留到对照表并按收盘数据重算。建议升级前用 SQLite backup 做一致性备份。离线全量重算可执行 `python -m short_term.official_scores 数据目录`。盘后同步使用 `python -m short_term.review_sync --root 数据目录 --day YYYY-MM-DD --market`。运行中的本地服务在盘后补采非 ST 家数、涨停成交额、容量股和十日强势题材；交易日日历须覆盖目标日期。网络或名单缺失时保留缺项，近期不完整交易日将在之后的盘后检查中重试。历史容量股可一次性从本机已有的 six-preview.json 导入，后续交易日从实际行情归档，不依赖该预览文件。

REQ-092 已开发。日评和当日判断合为「当日复盘」。周期节点、盘面、赚钱方向一次提交，同名题材可记录多个形式和龙头。旧状态有分歧时保留原值，手选状态后才统一。提交校验私人空间、日期和版本，次日计划独立。原有记录保留，无需批量迁移。

REQ-093 已开发。宽屏左侧为今日主线，右侧为昨日梯队去向，窄屏上下排列。日期旁的「写复盘」「查看复盘」、节点日历及周期日卡共用同一浮窗。已提交先查看，点编辑才能修改。草稿随日期在当前页面保留，刷新或关闭网页会丢失。

REQ-094 已开发。当日复盘和周期日卡仅列已写的题材方向。跟踪题材仍可在编辑和修改记录中查看。

REQ-095 已开发。编辑时「我的方向」置顶，首个题材默认展开。原条目可直接修改，行情候选单独新增。空白新项不提交，服务端阻止新增完全重复的方向。历史报价缺失时，仅沿用同日同代码同名称且无冲突的已存涨跌幅。不同名题材不自动合并。

REQ-091 已开发。「当日判断」的「题材与载体」首先展示所选复盘日的「今日主线」，顺序及今日、昨日涨停只数与主线榜一致。收盘强度前五中未上主线的题材及手动载体列在下方。两榜重合的题材只显示一次，保留强度值和原排名。主线不自动勾选，已存载体与状态保持不变，无数据库迁移。

昨日梯队的「今日涨幅」表头支持降序和升序排列，缺报价的个股排在末尾。节点日股票池可用「补取全池报价」获取当前所选复盘日的行情，并查看已补与仍缺的数量。返回浏览器前台时，页面核对服务端版本后刷新行情，保留手动选择的日期和未保存的私人草稿。

2026-12-01 版本纳入周期日历、次日计划、模式内机会统计、节点日涨停池、题材个股明细、周期轨迹及独立周期档案（REQ-046 至 REQ-052 已开发）。复盘首页并排展示情绪和市场高度，点击绘图区可在原页放大。大图可在支持的桌面 Chrome 中置顶，也可用「新标签打开」单独查看。三页导航共用深浅配色，浏览器会记住选择。REQ-044 的高峰性能复核及 REQ-045 的部分历史区间榜、赚钱载体仍在跟踪。

页面入口为 `/short-term/review`，后端路由为 `/api/short-term/review`。以 `python -m short_term` 正常启动后，独立子进程在盘后读取已归档的收盘快照，写入数据目录内的 `review.sqlite3`。复盘页面只查询已准备好的行情。个人日评、模式记录和历史版本按私人空间保存，可在自己的设备间通过页面的「私人复盘空间」连接。

「跟随最新」随盘后归档切换交易日，带有 `?day=YYYY-MM-DD` 的链接固定查看指定日期。Chrome 切回前台或网络恢复后会核对行情版本，保留编辑中的日评和图表选区。同日公开行情可独立更新。查看盘中全景时，可从快照时刻和模块采集状态判断行情的新鲜程度。

初始化历史时使用同一数据目录。原系统的已发布双分可由 `--scores` 导入，文件为含 `rows` 的 JSON 或 gzip；持有原系统 SQLite 快照库时也可使用 `--legacy-db` 只读导入。交易日历文件使用按日期升序的完整开市日列表，包含下一交易日后方可确认次日计划。

    python -m short_term.review_sync --root runtime --scores scores.json.gz --calendar trading-days.json
    python -m short_term.review_sync --root runtime --board-history boards-history.json
    python -m short_term.review_sync --root runtime --day 2026-11-30 --market --height-days 60

自动任务可通过 `SHORT_TERM_REVIEW_CALENDAR` 和 `SHORT_TERM_REVIEW_LEGACY_DB` 指向相应文件。若部署使用 `SHORT_TERM_DATA_DIR`，手工同步时将同一路径传给 `--root`。数据源未覆盖的历史榜单、实际换手或评分分项均在页面保留缺口。

盘后可分别设置 `SHORT_TERM_REVIEW_LEGACY_SCORE_URL`（发布双分的旧服务）、`SHORT_TERM_REVIEW_LEGACY_QUOTES_URL`（提供按日收盘个股榜的旧服务）和 `SHORT_TERM_REVIEW_LEGACY_LEADERS_URL`（情绪核心池服务）。值为各服务的根地址。收盘个股榜按同一日期、修订和总数核验，恢复大面、涨停股成交额和昨日涨停池反馈。只有当日盘后可以采集活动核心池，历史日保留原有快照。

开盘啦的 1、10、20 日目录分别入库。盘后任务也可读取数据目录里的 `review-market.sqlite3` 或 `SHORT_TERM_REVIEW_TDX_DB` 指定的文件。以下命令在数据准备机运行，获取公司行为需要 `xmtdx==4.0.0`。生产网页读取已准备好的数据。

    python -m short_term.review_tdx --catalog stocks_list.csv --delisted exchange-delist.csv --actions actions.sqlite3 --end YYYY-MM-DD --server HOST:PORT
    python -m short_term.review_tdx --catalog stocks_list.csv --delisted exchange-delist.csv --actions actions.sqlite3 --end YYYY-MM-DD --zip hsjday.zip --calendar trading-days.json --start YYYY-MM-DD --output review-market.sqlite3
    python -m short_term.review_sync --root runtime --market-archive review-market.sqlite3

输入使用[通达信沪深京日线包](https://www.tdx.com.cn/article/vipdata.html)、对应日期的公司行为缓存，以及包含上市和退市日期的 A 股名册。补充名册字段为 `symbol,exchange,name,list_date,delist_date`，市场为 SH、SZ、BJ，日期为 YYYYMMDD。交易日历需覆盖首日前至少 20 个交易日。可用 `--reference` 指定逐日独立行情 CSV 目录，校验字段为 symbol、trade_date、close、pre_close。重算采用截至观察日的前复权基期收盘价，要求有完整上市窗口。观察日无成交仍可有区间收益，其当日涨幅留空。未能归类的历史股票、无法解释的公司行为或交叉核价冲突会阻止该日重算榜首发布。供应商已提供的区间榜优先。

部署 REQ-044 至 REQ-052 时，在盘后以服务账号运行一次历史导入。先确认运行实例的备份可恢复，将四份行情文件放在同一目录，核对随包提供的 SHA-256，再指定正式服务的数据目录。

    cd /path/to/history-package
    sha256sum -c SHA256SUMS
    cd /opt/short-term-dashboard
    HISTORY=/path/to/history-package
    .venv/bin/python -m short_term.review_sync --root /var/lib/short-term-dashboard \
      --calendar "$HISTORY/calendar.json" --scores "$HISTORY/scores.json.gz" \
      --board-history "$HISTORY/boards.json" --close-history "$HISTORY/close-history.json.gz"

`--close-history` 读取每日收盘涨停名单及包内已有的当日报价，检查日期和去重数量。已有收盘记录、已发布评分和报价优先保留。原系统最高板名单用于填缺，个人日评和周期档案仍在正式库内。部分覆盖的日期保留已核实的个股和供应商总数。导入后在复盘页选择区间首尾交易日，核对双分分项、最高板名单和收盘池覆盖数。

2026-06-01 至 2026-11-30 的部署包在空库验证了 124 个交易日。121 天沿用旧版已发布双分，其中 120 天为日 K 近似口径。最后 3 天按可得收盘分项计算。124 天均有最高板及股票名称，108 天的涨停池数量核对一致，另外 16 天合计缺 18 条个股记录。逐日差额在包内 `coverage.json`。

### 节点日涨停股追踪

REQ-085 已开发。复盘页的「自选日期」默认从节点日到观察日，起止日可选观察日及此前已归档的交易日，也可全部早于节点。股票名单取自节点日。应用后仅替换区间涨幅，使用开盘啦原值，缺报价显示「—」。节点前回看使用后来的涨停名单，不代表当时已知的选股结果。

默认区间沿用 SQLite 缓存。自选区间按名单日期、开始日和结束日区分，在服务进程内最多保留 64 组。切换观察日或节点日恢复默认区间。

## 服务器备份和恢复

服务器每小时第 10 分钟通过 short-term-backup.timer 启动独立备份进程。每个 SQLite 库通过在线备份接口生成事务一致的副本，各库的取样时刻可能略有不同。Borg 仓库位于 /var/lib/short-term-backup/repo。保留 24 个小时、14 个日、8 个周和 12 个月恢复点，轮换只作用于备份。每份包含 SHA-256 清单，每周检查最新归档及回收备份空间。网页存储栏显示最近成功备份时间。该仓库与业务数据在同一台机器。

查看备份和恢复到新的空目录（在服务器以有权限的账号运行）：

    systemctl status short-term-backup.timer
    journalctl -u short-term-backup.service -n 30
    borg list /var/lib/short-term-backup/repo
    cd /path/to/empty-restore-directory
    borg extract /var/lib/short-term-backup/repo::ARCHIVE
    python3 /opt/short-term-dashboard/ops/backup.py verify .

正式恢复前先停止 short-term-dashboard，保留整个原数据目录（含 WAL），然后将验证后的数据库放入新的 /var/lib/short-term-dashboard 目录，目录和文件归 short-term-dashboard 账号，重启服务后核对行情日期和快照数量。不得将旧 WAL 混入恢复库。
