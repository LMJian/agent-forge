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
