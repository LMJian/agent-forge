# 远端交付记录

仅当已授权创建文档或发布时读取。以下 operation 命令只写本地状态；实际 Lark 请求仍按 prepare → 原生执行 → finish 记录，phase=delivery。结果不确定时先按 state.md 对账。所有示例 ID、字段路径和检查内容均替换为真实回执。

## 绑定输入，再提交

先登记 background.md、background.xml、实际引用的 .mmd（无图时不登记），或 index.html。每种操作 start 绑定本次真实输入的 artifact_ids，首项为直接提交文件，其余是相关正文/图。文件哈希自动计算，不手填。

```json
{"kind":"document","action":"start","artifact_ids":["xml","report","relations"],"checks":["应当出现的关键结论短句","另一个关键原文片段"]}
```

```bash
python3 <技能目录>/scripts/run_state.py operation <任务目录> --file operation.json
```

kind 为 document/app/publish。start 保留唯一标签和 inflight；新应用以 HTML 为输入。成功 app_id 的实际可见范围核验后才能 start publish。已授权的首次 create 可沿用同环境成功的只读探测，但必须单次提交；不能把写入当作权限探测。

## 保存回执

```json
{"kind":"document","action":"result","status":"succeeded","call_id":"真实创建调用ID","receipt":{"id":"真实document_id","url":"真实URL"}}
```

ID 和 URL 必须来自该次成功调用的原始 JSON 中对应的字段。创建 app 的 receipt 只需 id，取自 `data.app.app_id`。直接发布成功时用 `data.url`，仅受理时记 submitted 并保留 `data.release_id`。查询同一应用和版本的 `+release-get` 时，只有 `data.status=finished` 才能用 `data.online_url` 确认发布成功。查询失败时保留待确认状态，不能据此重新发布。

超时记 unknown，保留旧 ID/输入指纹。对账找到唯一对象后，result 可带 reconciled=true、reason 与 checks，引用实际 token 的 docs +fetch、已定位应用的 access-scope-get 或已知 release 的 release-get 回执，更新原尝试而不重新 create。仍需做后续 verify。明确失败使用实际失败 call_id；只有可靠对账证明未应用、写明 reason 才可 confirmed_not_applied=true 并重试一次。本地记录器只认可与原请求绑定的明确否定回执。对直接写入，要求响应 `ok=false`、`identity=user`、`data.status=rejected`、`data.applied=false` 且未返回已创建对象。发布状态对账时，无论成功还是失败，版本 ID 都须来自本次原始提交回执。超时后自行提供的旧版本不能用于对账。确认可以重发还要求最新同应用同版本的状态为 failed 且 applied=false。以上是本地判定条件，不能假设平台一定提供这些字段，更不能补造字段。无可靠否定回执时保留不确定性，不重发。空搜索不证明未写入；同一 inflight 写入不能再次预留。脚本不自动重试、不删除对象、不改变权限。

重试必须沿用同一主文件、同一组输入摘要和原有检查项。对账先核对初次写入与后续回读返回的应用或文档 ID，不能以不同对象的同名内容代替。文档 ID 和 URL 分别来自对象对应字段，不能取父级信息。发布回执如果包含状态，只有 finished 且未明确标为未生效时才支持已发布结论。pending 或失败时即使附带 URL 也不能作为成功回执。

## 窄回读与可见范围

回读和对账需使用本次写入之后的查询，不能沿用写入前的探测。文档创建成功后，窄读实际 token 对应的关键结论和图结果。operation verify 从原始响应的 `data.document.content` 核验关键文本，并核对回读对象和 revision。

```json
{"kind":"document","action":"verify","call_id":"真实回读调用ID","checks":["应当出现的关键结论短句","另一个关键原文片段"]}
```

checks 在 start 时固定，应从提交的 XML 选择标题、关键结论等真实短句。verify 和对账必须提供相同列表并逐项命中，忽略标签、实体编码和空白差异。规范化正文不超过 1000 字时可省略 start 的 checks，此时按完整正文核验。同一目标和相同范围的后续回读冲突会使旧结果失效。旧操作缺少提交前约定时，人工对账，不能据此重复提交。文本通过不代表画板已渲染，仍检查 warnings、资源块和实际返回的图结果；图失败应在正文和交付中说明。语义一致性与图内容需执行者核对，脚本不宣称自动证明。

应用创建后，用 +access-scope-get 查询该 app_id。以下以响应 data.scope="creator" 为合成示例；实际字段和值以本机 CLI 为准，先核对帮助和真实响应，不猜平台默认值：

```json
{"kind":"app","action":"verify","call_id":"真实权限读取调用ID","checks":["creator"],"visibility_locator":"data.scope"}
```

仅使用同一应用、同一执行环境和身份的最新权限回执。新的冲突、失败、尚未完成或重叠的权限查询会阻止沿用旧结论。解决冲突后重新读取并 verify，通过后再预留发布，不自动扩大权限。

脚本沿 visibility_locator 从原始 JSON 取值，并与 run.delivery.expected_visibility（默认 creator）比较。只接受 data 或 data.app 下的 scope、visibility、access_scope、visibility_scope 范围字段，多个值互相冲突或无法识别时暂停。若 CLI 使用不同的创建者枚举，先根据已读官方命令说明记录对应的 expected_visibility 和依据；不能把全租户/指定成员值改称创建者范围。扩大受众必须取得独立授权，不执行 +access-scope-set 来消除差异。无法可靠映射时保留未确认，停止发布。

check 的 delivery_missing 分别报告未绑定的历史操作、输入版本变化、缺少成功调用/回读、权限未核验。正文、XML 或图更新后，旧成功回执不会证明当前版本已交付；保留旧操作历史，按用户对更新目标的授权另行处理，不能清空历史重复 create。

## 已授权的单段替换如何离线核对

此工具只比较现有文件，不执行写入，不替代创建账本、正文语义复核或批注核对。只有对明确 Docx 及指定修改已有授权时才能执行相应操作。若写入超时、修订冲突或结果未知，先核对原操作，不能据此重复提交。

在受保护的本机目录保存原生 JSON 标准输出和实际退出码。先后两次为同一 Docx 的 `docs +fetch --scope full --detail with-ids --doc-format xml`。中间为绑定原修订号的 `docs +update --command str_replace`。有敏感文本时直接在受信本地进程中调用模块函数 `check_document_update(before, receipt, after, doc_id=..., old=..., new=..., before_exit=..., receipt_exit=..., after_exit=...)`，前三项传解析后的 JSON 对象，避免把敏感值写入命令历史。

```bash
python3 -B <技能目录>/scripts/check_document_update.py \
  --before before.json --receipt update.json --after after.json \
  --doc-id DocFixture --old '原文字样' --new '修订字样' \
  --before-exit 0 --receipt-exit 0 --after-exit 0
```

只有三次退出均为 0、本人身份成功、返回同一目标、相邻整数修订、写入回执 `data.result=success` 且 `data.warnings=[]` 才能通过。写入目标仅按观察到的 `https://子域.larkoffice.com/docx/令牌` 严格匹配。原词须唯一且位于带 ID 的顶层纯文本段落中，替换后完整 XML 须逐字一致，所有其他锚点与内容保持原样。仅支持单行、非空、标准 XML 文本转义，不跨标签。拒绝 DTD、实体声明、处理指令、注释、CDATA、重复 JSON 键和超过 4 MiB 的单个文件。

CLI 仅输出状态和数值，退出 0 表示本地核对通过。缺项、未知格式和非零退出均无法验证。省略退出码表示调用方已另行确认成功。仅凭标准输出无法证明实际命令、读取范围、授权或回执真实性。原始文件与标识不得直接放入公开样本。

后续授权修改可能使创建时的验收原句过期。例如初版 v3 已核实，随后 v4 改了时间。原创建记录仍保留 v3 绑定，读回 v4 后，合并检查可报告旧版核验失效。不要删除新回执或重写旧检查项。分别报告创建时的核验与新版本的替换核验，不能把旧版通过当成现版通过。创建账本本身不登记更新操作，也不能证明更新权限。
