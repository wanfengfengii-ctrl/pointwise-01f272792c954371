# 单拍换线渐变的业务约定

沿用 README.md 中的 HTTP 接口及业务约定，在原接口上增加以下行为。`transition` 用于导播主动选择的单拍渐变。每场次独立办理。

## 改线与发拍

- 场次已开场且已有生效线路时，`POST /routing` 的请求可在原来的 `show`、`channels` 之外携带 `"transition": true`。`true` 是该可选字段唯一接受的值，其他值返回 400 `invalid_fields`。合法请求成功返回 200，保留原成功响应中的场号、`revision` 和 `channels`，另有 `from_revision`。`revision` 和 `channels` 是此次目标版，`from_revision` 是改线前的生效版。
- 无生效线路时请求渐变返回 409 `no_routing`，已收场时请求渐变返回 409 `show_closed`。已有待兑现渐变时，该开放场次的再次改线返回 409 `transition_pending`，包括未携带 `transition` 的普通改线。
- 渐变只用在该场下一次成功的 `POST /air`。拒绝的发拍保留同一次渐变，也保留下一正式位置。成功的过渡拍之后使用目标版。若先收场，尚未兑现的渐变作废，复盘只列成功播出的拍，历史领听照常办理。
- 过渡拍请求仍为 `show`、`tick`、`samples`。`samples` 的允许名称是两版已配置发送名的并集，必填名称是任一版启用的发送名。一个名称只交一个样值，两版分别用各自的启用状态、增益和发言者解释它。两版都停用的已配置发送可省略，若提交仍须为整数。缺样、未知名称和非整数沿用原 `missing_samples`、`unknown_channel` 和 `invalid_sample` 错误。
- 公播合成两版各一半的有效贡献。个人返听先在两版都排除属于该人的全部有效贡献，再各取一半合成。公播和每份返听独立把精确结果舍入到最近整数，恰为半整数时远离零，然后限幅到 `[-100, 100]`。公共背景参与公播和各人的返听。

## 出处、首执及兼容

过渡拍的 201 响应仍含 `show`、`tick`、`position`、`revision`、`public`，其中 `revision` 是目标版，另附如下结构的 `transition` 对象，权重为 JSON 数字。

```json
{"from_revision": 1, "to_revision": 2, "from_weight": 0.5, "to_weight": 0.5}
```

收场响应和随后 `GET /review` 的同一节目项含相同的 `transition` 对象，原 `channels` 是目标版的完整线路，另加 `from_channels`，为原版的完整线路。两份线路均取该拍实际使用的版本，频道对象和排列沿用原线路响应。普通拍沿用原有发拍响应和复盘节目项。复盘的正式位置、公共峰值和首执封存范围沿用原规则。

`POST /monitor/listen` 请求及首执形状沿用原约定。用新号首次领取过渡拍时，按当前席位所绑发言者取得当拍的个人返听。按原号原参复领时取原首执。支持已有 V1 库直接由服务重开，包括旧拍的首次领取、原号复领和既有复盘。

## 联排样例

`samples/transition.json` 是可以逐项提交的请求体。主例先开场、启用 `old_routing`、绑定 `first_seat`、发布 `old_tick` 并领取 `old_listen`。也可直接从 `samples/transition-v1.sql` 恢复这一刻的旧库。若目标库路径尚不存在，可在独立工作目录中执行以下命令，再按 README.md 启动同一库。

```sh
python3 -B -c 'from contextlib import closing; from pathlib import Path; import sqlite3; p=Path("rehearsal.sqlite3"); assert not p.exists(); script=Path("samples/transition-v1.sql").read_text(encoding="utf-8"); db=sqlite3.connect(p); db.executescript(script); db.close()'
```

提交 `transition_routing` 后，`missing_old_send` 的新版样值已经齐备，但缺原版启用的 `room`，须返回 400。尝试按 `try_routing_while_pending` 改线须返回 409。再用 `midpoint_tick` 补交同一拍号，成功发布到正式位置 2。甲用 `listen_jia` 首领，换手后乙用 `listen_yi` 首领，甲可复领原单。用 `new_tick` 发布正式位置 3，收场并重开查复盘。另有 `negative_half` 样例可核对负半整数。若从同样的旧库约定渐变后直接收场，复盘只有位置 1 的旧拍，原号仍可复领。

现有 `.pointwise-runtime.json` 以版本 1、`kind: cli` 调用自行启动环回服务的脚本。`setup` 是准备命令的参数数组列表，`verify` 和 `demo` 各为一个命令参数数组。交付时让核验入口保留完整原回归并运行渐变业务断言，断言失败应返回非零。演示应走真实请求，展示过渡拍、换席返听和收场后的查源结果。
