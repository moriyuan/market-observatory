# 短线观察台

盘中跟踪开盘啦市场情绪、涨跌分布、涨停梯队、市场直播和近期核心股票。页面、数据源适配器、后台调度和 SQLite 存储均在本项目内。拆分起点为复盘研究台测试分支 `chenjuyin` 的 `c140348`。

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

## 测试

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
node --test short_term/test-*.cjs
```

Node.js 仅用于运行前端测试。

## 收盘复盘

2026-12-01 版本纳入周期日历、次日计划、模式内机会统计、节点日涨停池、题材个股明细、周期轨迹及独立周期档案（REQ-046 至 REQ-052 已开发）。双分和高度图支持点击查看独立大图。REQ-044 的高峰性能复核及 REQ-045 的部分历史区间榜、赚钱载体仍在跟踪。

页面入口为 `/short-term/review`，后端路由为 `/api/short-term/review`。以 `python -m short_term` 正常启动后，独立子进程在盘后读取已归档的收盘快照，写入数据目录内的 `review.sqlite3`。复盘页面只查询已准备好的行情。个人日评、模式记录和历史版本按私人空间保存，可在自己的设备间通过页面的「私人复盘空间」连接。

初始化历史时使用同一数据目录。原系统的已发布双分可由 `--scores` 导入，文件为含 `rows` 的 JSON 或 gzip；持有原系统 SQLite 快照库时也可使用 `--legacy-db` 只读导入。交易日历文件使用按日期升序的完整开市日列表，包含下一交易日后方可确认次日计划。

    python -m short_term.review_sync --root runtime --scores scores.json.gz --calendar trading-days.json
    python -m short_term.review_sync --root runtime --board-history boards-history.json
    python -m short_term.review_sync --root runtime --day 2026-11-30 --market --height-days 60

自动任务可通过 `SHORT_TERM_REVIEW_CALENDAR` 和 `SHORT_TERM_REVIEW_LEGACY_DB` 指向相应文件。若部署使用 `SHORT_TERM_DATA_DIR`，手工同步时将同一路径传给 `--root`。数据源未覆盖的历史榜单、实际换手或评分分项均在页面保留缺口。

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
