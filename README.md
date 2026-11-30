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
