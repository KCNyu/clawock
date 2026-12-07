运行回执的 `context` 包含包路径与作者输入路径，`delivery` 包含投递和发布结果。收到 `status=revise` 时执行**唯一一轮**修订，机器已经把每个 `severity=error` 的 issue 点名到位置，直接照抄，不要自己再找：

1. 只处理点名的 `severity=error`。prose 类 issue 带 `excerpt`（原稿原文）、`fix`/`suggestion` 与 `patch_template`：可用 `{"old":"...","new":"..."}` 精确替换（`new` 必须真正补齐缺失维度或删去错误，绝不原样照抄 `old`），也可直接按模板用结构化补段 `{"section":"▎情绪面","append":"补写句"}` 或 `{"next_trigger":"下一触发：[[/ctx/trigger_prices/...]]"}`。brief 类 issue 带 `path`（JSON 指针），可直接写新值、用 `{"old":"...","new":"..."}` 局部替换字符串，或用 `{"$delete":true}` 删除非法键。
2. 只用一个 `write` 生成修订 JSON（模板在下方），同一轮里用原 `context_id` 加 `--patch-file <修订JSON路径>` 再 submit 一次。修订不改点名之外的段落；长度 warning 只在顺手处裁，不重写全文。
3. 第二次 submit 返回**任何**状态都立即按各自流程的收尾规则结束本轮：不第三次提交、不读校验器源码、不用临时命令复刻校验、不在回复里重贴全文。仍有 error 的由 watchdog 接管。`pipeline_error` 也是终态，直接记录后结束。
