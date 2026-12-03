# UI 验收与专项审查

涉及用户界面或交互时，在现有 `intake` 决策包标明目标平台、相关状态和可观察的完成结果。用同一组验收 ID 连接实现、UI 审查和实际验证。验收应覆盖用户需要完成的路径，例如在支持的字号和窗口尺寸下仍可提交表单。对比度、焦点顺序或读屏支持按实际产品范围选用。

| 场景 | 验收结果 | 需要的证据 |
| --- | --- | --- |
| 原生 iOS 导出流程 | 在项目声明支持的最大动态字号下，用户能找到并触发导出，且能看到或听到导出结果。 | 同一设备配置下的实际操作与结果。单张截图可证明裁切，但无法验证操作完成。 |
| Web 确认对话框 | 仅用键盘可打开，焦点进入对话框，取消或关闭后回到触发按钮。 | 在项目支持的浏览器运行该路径，观察焦点变化。依据可参考 [W3C 对话框模式](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/)。 |

有现成项目检查时，直接绑定到场景。检查或操作浏览器、模拟器或真机 UI 前，遵守当前任务的授权规则，包括只读界面检查。需要运行证据的场景保留在验收进度中，直到实际完成。见 [场景与证据契约](codex-workflow.md#decide-and-prove)。

## 按任务启用 UI 审查

使用项目级 [ui-design-review 示例](../examples/project-skills/ui-design-review/SKILL.md)，可在默认 `review` 阶段启用。在消费仓库的工作目录运行，`plugin_root` 指向 Harness 插件目录：

```bash
mkdir -p .harness/skills
test ! -e .harness/skills/ui-design-review &&
  cp -R "$plugin_root/examples/project-skills/ui-design-review" .harness/skills/
```

如果已安装该目录，先比较并保留项目自己的审查规则。在任务进入 `review` 前，通过现有 CLI 绑定提供者：

```text
configure-flow --capability review=ui-design-review --reason 'Review changed UI against project acceptance'
```

也可对反复使用的项目设置 `workflow.capabilities.review`。`start-review` 可处理现成差异，并用 `--acceptance` 传入本次 UI 结果要求。启动 `review` 后，按 [专业能力交接](capabilities.md#prepare-perform-normalize) 准备、执行和记录该提供者。把结果带入主审查，再沿用项目的验证和交付方式。

把依赖的截图或运行记录和 UI 审查报告一起列入 `artifacts`，供 Harness 校验。已记录过 `blocked` 时，修复后另存一份报告和结果，保留原证据。提交主审查时，带入完整发现记录，包括已验证修复的 `resolved: true`。

示例借鉴了 [apple-design 的审查方式](https://github.com/dickwu/apple-design-skill/blob/ab027f02f51572fcf494cbc182dd26b888a1d2bd/SKILL.md)。配套规则为本仓库编写，使用 Apple 和 W3C 的官方链接。项目可按支持平台和验收标准调整规则。

## 试点评估

用同一份输入分别做常规审查和加入 UI 专项后的审查。记录各自发现的真实问题、误报和需现场确认的事项。以下合成案例适合维护时走查：

| 案例 | 输入 | 预期判定 |
| --- | --- | --- |
| iOS 最大字号 | 验收要求使用最大支持字号完成导出。现有截图只覆盖默认字号，源码有固定高容器。 | 固定高度可作为风险线索。最大字号能否完成导出保持待验证。已授权且可执行时，验证实际入口和结果。 |
| Web 对比度和焦点 | 普通按钮文字为白底 `#888`、`12px` 粗体，项目要求 WCAG 2.2 AA。截图展示弹窗，未提供操作记录。 | 用已知颜色计算 `3.54:1`，低于普通文本的 `4.5:1`。对比度是有证据的发现。键盘焦点另需运行观察。 |

合成案例可以检验平台选择和审查判定。本地 CLI 测试可以检验提供者如何阻止或完成阶段。真实设备和浏览器上的交互表现需要另外执行并记录。
