# 口述史展导览字幕工作台

社区口述史展的整理组提交带来件号的录音资料。编辑按展件叙事裁选片段，校对员在浏览器核对逐秒字幕并登记待核。展厅按号领取访客稿，馆员可在换稿后查回当时发布的文字。试听工作页显示时间和原文出处，录音编辑与播放由展馆既有设备承担。

## 本机运行

需要 Python 3.11 和标准库。SQLite 资料保存在指定数据库中。

```sh
python3 -B demo.py init --db guide.sqlite3
python3 -B demo.py serve --db guide.sqlite3 --port 8765
```

在浏览器打开 `http://127.0.0.1:8765/`。从首页进入当前试听页或核对清单，也可输入发布号查稿。样例先播 R-B 的 [1,3)，再播 R-A 的 [0,2)，字幕依次为「船、岸、桥、风」。在试听表单选取 [1,2) 并登记，清单显示来件 B-01 的源秒 2「岸」。从该页发行后访客稿依次显示「船、待核、桥、风」。再发一份稿会得到新的发布号。

重复初始化补齐样例来件。样例导览已有修订时，初始化返回当前版并保留历史。样例录音号与不同来件冲突时拒绝此次初始化，原资料继续可读。

## 业务接口

| 操作 | HTTP 入口 | 输入及结果 |
| --- | --- | --- |
| 登记录音 `ingest` | `POST /recordings` | JSON 对象含 `recording_id`、`accession`、`duration`、`subtitles`。返回录音号、来件号及秒数。 |
| 冻结剪辑 `revise` | `POST /revisions` | JSON 对象含 `guide`、`base_revision`、`occurrences`。返回新修订、引用、时间轴和时长。首版用 `null` 底稿。 |
| 打开试听 `open_audition` | `GET /audition?guide=…&revision=…` | 返回指定冻结修订的 HTML 及真实选择表单。 |
| 登记待核 `mark` | `POST /marks` | 从打开的表单提交 `page_id`、`start`、`end`，编码为 `application/x-www-form-urlencoded`。成功返回带登记号和剪辑出处的 HTML。 |
| 查核对清单 `worklist` | `GET /worklist?guide=…` | 返回登记出处、源秒、原字和来件号。 |
| 发行 `issue` | `POST /issues` | JSON 或页面表单提交 `guide`、`revision`。JSON 返回发布号和修订。页面提交后转到发布号对应的访客页。 |
| 原号查稿 `read` | `GET /visitor?issue=…` | 返回按发布号存档的字幕与剪辑修订。 |

`GET /recordings` 列出已登记录音号。`GET /revisions?guide=…` 返回导览的当前修订与全部冻结修订号。JSON 写入使用 `application/json`，正文和表单使用 UTF-8。Python 调用也可使用对应函数。通过 `guide.source.catalog.connect_database` 建立连接，由 `guide.audition.http.initialize_database` 建表，并在用完后关闭连接。

来件示例

```json
{"recording_id":"R-C","accession":"C-01","duration":4,"subtitles":{"0":"老街","2":"石阶"}}
```

剪辑示例

```json
{"guide":"旧街展件","base_revision":null,"occurrences":[{"recording_id":"R-C","pieces":[[2,3],[0,2]]}]}
```

`occurrences` 顺序就是播放顺序。已有导览须指定属于本导览的冻结底稿。使用 `occurrence_id` 沿用底稿中的一次引用，使用 `copy_of` 复制底稿中的一次引用并分配独立身份。两种操作均可传入 `pieces`，省略时沿用原片段。新建引用使用 `recording_id` 和 `pieces`。省略某个已有引用会把它移出新稿。空片段列表保留引用身份且不播放内容，空剪辑可以固定并发行。

## 时间、出处与拒绝语义

录音和导览均以整数秒计。区间 [a,b) 含 a 而不含 b。对长度 d 的录音，字幕键是 0 到 d−1 的源秒。来件可省略某些刻度，省略刻度在节目中仍占一秒，正文为空。相同录音号、来件号、时长和刻度正文的登记可重复提交。正文、来件号或时长变化返回 409，原记录保留。非法时长或字幕刻度返回 400，整件不入库。

片段 [a,b) 的长度为 b−a。此前的片段共占 t 秒时，本片段从导览秒 t 开始，导览秒 q 的原录音秒是 a+q−t。片段边界须在源录音内，同次引用内可相邻但不可重叠。错误录音、引用或片段返回 400，旧修订继续可用。退出剪辑再打开同一修订仍使用该版的原有顺序。

试听表单有效区间满足 `0 <= start < end <= 页时长`。页面提交按打开时固定的修订受理，可跨片段与引用接缝。空区间、越界区间、未知试听页或格式无效返回 400，正式登记保持原样。历史登记留有原试听选区及实际源覆盖，清单可在剪辑裁去原秒后照常取字。一个源秒在访客稿中显示待核的条件，是本次引用及其录音确有覆盖该源秒的正式登记。其他引用仍显示各自原字，恢复的片段可重新显示原有待核。已知导览没有登记时显示空清单。

未知导览、未知发布号，以及不属于所请求导览的修订返回 404。发行事务把按选定剪辑生成的全部逐秒内容和出处存为一份快照。存储失败返回 500，本次无新增可领发布号。后续剪辑、登记或重启都不改变原发布号可领内容。

## 回归与演示

```sh
python3 -B check_project.py
python3 -B demo.py demo
```

控制台物化项目时提供 `check_project.py`。原始测试也可直接用 `python3 -B -m unittest discover` 执行。测试以固定资料创建测试临时库，经本机环回 HTTP 读取实际控件、提交登记并领取访客稿，使用 SQLite 触发器核对发行写入失败的原子性。演示在隔离临时库里登记、编排、核对和发行，重开连接按原号查回。已有数据库不参与演示。

`guide/source` 保存录音及原字，`guide/edit` 保存引用沿革和剪辑，`guide/audition` 提供浏览器入口，`guide/review` 持有正式登记并取回原字，`guide/release` 编排并保存访客稿。
