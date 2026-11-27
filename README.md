# 榆荫社区剧场节目册印务

这是为榆荫社区剧场制作普通易读节目册的本地服务。编辑校对节目文字，版务签定有原段出处的纸面版，印务向一台打印台发印，值班员分拣点纸并签交，前台凭签交号领回发放记录。

## 运行

使用 Python 3.11 标准库。在工程根目录运行控制台提供的完整回归入口。

```text
python3 -B check_project.py
```

原测试均在 `tests` 包内，也可以直接发现并运行。

```text
python3 -B -m unittest discover -s tests -t .
```

运行一天样例。演示启动环回 HTTP 服务，在临时库完成签版、自检、两份打印、点纸和签交，并重新打开同一库查询首次签交件。

```text
python3 -B -m examples.ordinary_day
```

以固定库路径启动交互服务。`--stock` 设置新库的初始供纸，已有库保持实际余纸。默认后台每 0.2 秒尝试执行一个普通设备步。使用 `--manual` 可从 HTTP 显式推进。

```text
python3 -B -m dispatch.service --db booklets.sqlite3 --port 8000 --stock 5 --manual
```

服务绑定 `127.0.0.1`。POST 使用 UTF-8 JSON 对象。路径中的标识按 URL 路径段编码。参数错误返回 400，未知资源返回 404，业务冲突或设备暂时缺纸使用 409。

## 原稿和纸面版

| 请求 | 请求字段与结果 |
| --- | --- |
| `POST /script` | `program_id` 和有序 `paragraphs`。每段含 `id`、`text`，可用 `kind: title` 标记带段号标题，默认 `body`。返回递增的当前 `draft_id`。重复段号退回并保留原稿。 |
| `GET /script/{program_id}` | 读取当前草稿。 |
| `POST /proof` | `program_id`、`draft_id`。冻结当前校对文字并返回 `revision_id`。旧草稿冲突，标题或全空白正文无法通过。 |
| `GET /proof/{revision_id}` | 读取原冻结文字、段序和草稿号。 |
| `POST /edition` | `revision_id` 和含 `width`、`height`、`char_width`、`line_height` 的 `profile`。返回冻结的 `edition_id` 和有序页。 |
| `GET /edition/{edition_id}` | 读取签版时的纸型、文字修订和纸面。 |

纸型尺寸、字符宽和行距使用同一整数单位。正文可用宽整除字符宽得到列数，可用高整除行距得到页内最大行数。零列或零行拒绝签版。每个 Unicode 码点占一列。先按 LF 或 CRLF 保留显式换行与空行，再按列数换行。每行带原段 ID 和零基半开区间，LF 或 CRLF 占原文索引但不出现在行文字内。页号从 1 开始，`source_ranges` 保留页内每行的来源，`print_text` 由页内各行用 LF 连接。改稿和重新签版保留原版号及内容。

## 印务与打印台

| 请求 | 请求字段与结果 |
| --- | --- |
| `POST /selfcheck` | 可传 `text`。打印一张公共盘自检纸并返回 `check_id` 和出纸结果。缺纸返回 409 和可重办记录。补纸后可再次发起。 |
| `GET /selfcheck/{check_id}` | 读取该次自检观察。 |
| `POST /print` | `order_id`、`edition_id`、正整数 `copies`。按份次、份内页序接纳单张投递。原参复领返回原接纳，改版或改份数冲突。 |
| `GET /order/{order_id}` | 返回原版、应印量、展开页序及接纳记录。应印量等于原版页数乘份数。 |
| `GET /press/feed` | 查看供纸 `available`。 |
| `POST /press/stock` | 补入正整数 `sheets`。 |
| `POST /press/step` | 执行一步。可传 `channel` 只推进该通道的队首。结果为 `printed`、`out_of_paper` 或 `idle`。 |
| `POST /press/submissions` | 设备单张入口。传 `channel`、`text` 和可选 `tray`、`edge`。`tray` 可取 `public` 或 `side`，默认 `public`。 |
| `GET /press/trays/{tray}` | 读回该盘内原始纸件及实际落纸顺序。 |
| `GET /press/channels/{channel}` | 读取该通道当前接纳水位 `through`。 |
| `GET /press/channels/{channel}/{through}` | 读取该水位的 `clear` 确认。确认成立时，该通道在水位以内已接纳的投递后续不再落纸。 |

普通纸单和自检走公共盘。接纳登记和实际执行分开。设备成功执行时一次耗一张并追加一张实际纸件，同时消费原待执行项。缺纸保留队首，重开后可补纸继续。原始纸件含 `paper_id`、`sequence`、`tray`、`text`、`edge`。接纳号和原始纸件编号分别分配。设备端口测试通过真实 HTTP 在发送答复处扣留连接，也能延迟执行或丢弃未执行项。服务重开继续读取原 SQLite 文件。

## 前台签交

| 请求 | 请求字段与结果 |
| --- | --- |
| `POST /order/{order_id}/count` | `counted` 为值班员点得的非负整数。待交时可重报，张差为应印张数减已点数。 |
| `POST /order/{order_id}/release` | 使用空对象申请签交。未点、缺件或超件时返回 409 和当前状态。足数时保存首次签交件，重复请求按原号读取。 |
| `GET /release/{release_id}` | 返回首次签交的纸单号、原纸面版和确认张数。 |

普通签交采用人工分拣后的点纸结果。签交之后点数固定，重开服务及后续改稿均保留首次签交快照。所有 GET 只读取相应记录。

## 补印

补印是一种单独的印务流程，每次办理一份冻结版、一台打印机，投递走专用侧盘。详细约定见 MAKEUP.md。

| 请求 | 请求字段与结果 |
| --- | --- |
| `POST /makeup` | `order_id`、`edition_id`。登记该冻结版全部有序页位，初次只建单。同号同版返回原单，同号改版 409。 |
| `POST /makeup/{order_id}/advance` | 空对象。按原版页序核查已投递页，每次至多新投或重投一个页位。旧投递未排除时保留该页待核。 |
| `GET /makeup/{order_id}` | 返回当前单与逐页状态。查询不改记录、不投递、不推进设备。 |
| `POST /makeup/{order_id}/release` | 空对象。凭逐页核实的互不相同实纸签交。未齐 409 并给出 `missing_pages`；成功后按原号复领首次签交件。 |

页状态取 `pending`、`uncertain` 或 `verified`。每张投递带唯一可撕边条，只有侧盘中凭边条查得的实纸才算核实，接纳号、正文相同或张数相同都不作为证据。旧投递仍可能出纸时该页为 `uncertain`，此时不新增投递、普通自检照常。只有确认该通道水位以内旧投递不再落纸、且侧盘查无该页实纸后，才补投一张。失答或重开按原号原版继续。签交件固定 `order_id`、`edition_id` 与按原版页序排列的每页 `paper_id` 和 `source_ranges`。

