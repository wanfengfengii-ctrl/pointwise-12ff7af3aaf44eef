# 条件补印联

原稿、编印轮和两席原纸单沿用 README 中的约定。编印页可申请补印联并查本轮已有的联。联页列出各组原单选项、可以采用的动作及许可规则，可从浏览器打印。补印也在网页报回。两席原印仍从各自的旧纸单报回。

## 办理入口

沿用原表单编码。默认返回 HTML，请求头 `Accept: application/json` 时返回同一业务结果的 JSON。各字段只提交一次。

| 方法和路径 | 字段 | 成功结果 |
| --- | --- | --- |
| `POST /reprint-slip` | `book`、同册候选 `revision` | `slip`、空的 `receipt` |
| `GET /reprint-slip` | `id` 为补印联号 | `slip`、实际 `receipt`，尚无实补时为空 |
| `POST /reprint-return` | `book`、`slip` 为补印联号、`left_option`、`right_option`、补印的 `seat` 和 `page` | `receipt` |

`left_option` 和 `right_option` 使用各自原单选项的完整 `value`，包含纸单归属。`seat` 取 `left` 或 `right`，`page` 是实补纸上指向的正整数页号，所指引文由该席原印确定。

`slip` 含 `id`、`book`、`round`、`issued_revision`、`policy` 和 `groups`。`policy` 为 `single` 或 `all`，分别表示每个须补组只授权一项或授权签发时可办的全部动作。每个组含 `left_option`、`right_option`、`direct` 和 `actions`。直成组的 `direct` 为真且 `actions` 为空。须补组的 `direct` 为假，动作列出 `seat`、`quote`、`page`。查联和打印均按签发时的原内容显示。`receipt` 含 `id`、`slip`、`left_option`、`right_option`、`seat`、`quote`、`page`，同项重投仍返回首执。

申请限本轮两张纸单已发且尚无固定册、尚无补印联。已报席只按它的首次合法原印计算可报组合。发联和发布候选稿同时生效。若有组合无法凭原印或一张补印纸成册，返回 409。JSON 含 `reason` 和 `blocked`，`blocked` 给出该组的 `left_option` 和 `right_option`，网页同样可辨认这一组。未报齐、串用补印联、错组、改报或越过许可的实补请求返回 409，保留已有的实补结果。字段不合法返回 400，未知的册、修订或联号返回 404。原改版仍用 `/amend`，已被首次原印排除的组合不再限制改版，仍可能的每组须兑现其联上全部许可。原成册仍用 `/bind`。

## 查阅固定册

有联的轮次在成册和 `/read` 的结果中带有固定的 `slip`、`receipt` 和 `original_prints`。`original_prints` 记两席各自实际报回的原单和选项，沿用普通固定册的 `citations` 条目格式。固定册的 `citations` 指向实际入册索引。沿用原印的席保留原纸单出处，实补的席以 `reprint_receipt` 标明采用的实补执号，并给出实装的 `seat`、`quote` 和 `page`。`verified` 仍表示两席实际入册索引与固定正文相符。网页区分原印和入册索引，并能从实际入册索引跳到对应正文。原号查阅和普通轮保持原约定。

## 样件

`samples/reprint.json` 给出在 `samples/yuqiao.json` 原文字下换页格的候选稿。两席各领取并保存一张原纸单后，申请发布 `conditional`。第 2 页的左索引和第 4 页的右索引同时报回时，原成册入口须等待实补。凭纸联报妥实际动作后，从固定册同时核对两张原纸和用了哪张补印纸。另从两单都待报的同样首稿申请 `two_reprints`，应退回这次申请并继续用原稿。

## 运行入口

`.pointwise-runtime.json` 登记 Web 服务的 `start` 和 `readiness_path`。启动仅监听 `127.0.0.1`，使用平台传入的 `${POINTWISE_HOST}` 和 `${POINTWISE_PORT}`。`setup` 为命令数组列表，`verify` 和 `demo` 各登记一条 argv 命令。交付后的核验保留原回归，并检查发联、凭原单报回、实补及查册。演示走实际 Web 请求并显示这些办理结果，核验失败时非零退出。
