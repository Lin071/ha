# Hoymiles Official · Home Assistant 集成

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2023.8%2B-41BDF5.svg)](https://www.home-assistant.io)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

把**禾迈微储**（MS-A2、HiBattery 4020 X / 4020 AC / 1920 AC）和**禾迈微逆**
（HiFlow 800、HiFlow Pro 1 进 1 / 2 进 2 / 4 进 4）接入 Home Assistant。数据全部留在
局域网：集成直接用设备已经在用的 MQTT Broker，并自带
**十张自绘 Lovelace 卡片**和**分时（TOU）计划可视化编辑**。

**简体中文** · [English](README.md)

> **这是预览通道。** 新功能先在这里发布，更新可能比正式版更频繁。
> 需要稳定版请在 HACS 中搜索 **Hoymiles Official** 安装。

| 想了解 | 去哪儿 |
|---|---|
| 安装与使用 | 本页 |
| 每张卡片的全部参数 | **[docs/CARDS.zh-Hans.md](docs/CARDS.zh-Hans.md)** |

---

## 能做什么

- **一切都在本地。** 集成复用 Home Assistant 自带的 MQTT 集成——不需要禾迈云账号，
  不需要 App，不需要第二个 Broker，数据不出局域网。
- **添加设备只需点一下。** 集成会列出 Broker 上已经在发布数据的设备，从下拉框里选
  自己的那台即可，不用手抄编号。
- **开箱即用的仪表板。** 添加设备时会询问是否生成三页仪表板
  （System / Device / Control）：实时功率流、按实际电池包数量绘制的电池堆
  （逐包 SOC 与温度）、今日与历史曲线、能量流桑基图、当前告警。
- **只显示设备真正支持的功能。** 控制页按设备启动时声明的能力生成，并在设备更换配置后
  跟着变化；硬件没有的功能就没有对应卡片，不会出现点了没反应的按钮。
- **分时计划不用猜。** 读取设备上现有的计划，可视化编辑日计划与星期映射后下发。卡片
  用设备回执判断是否成功，不用再把整周读回来，几秒就能下发完；设备不接受时也会明确
  提示。
- **十张捆绑卡片**，集成启动时自动注册为前端模块，**无需手动添加资源**。全部自绘
  SVG，不依赖 CDN、不依赖第三方卡片，离线可用。
- **适配现有固件。** 部分固件发布的 discovery 报文会被 Home Assistant 拒收，集成在
  报文生效时自动修正，不需要升级固件。
- **三语，而且由看的人决定。** 英文 / 简体中文 / 德文，切换框只有一个，在 Home Assistant
  顶部工具栏里；选一次整页卡片一起切换，选择记在浏览器里，**默认英文**。你自己写的
  文字也能跟随——把 `title` / `name` / `label` 写成映射
  （`{en: History, zh: 历史数据, de: Verlauf}`）而不是字符串即可，详见
  [docs/CARDS.zh-Hans.md](docs/CARDS.zh-Hans.md#让自己写的文字也跟随语言)。
- **诚实的可用性判定。** 设备停止推送 2 分钟内实体转为 `unavailable`，而不是一直展示
  陈旧值。

## 兼容性

| 项目 | 要求 |
|---|---|
| **Home Assistant** | 2023.8 或更高 |
| **MQTT 集成** | 必须，指向设备所用的同一个 Broker |
| **设备** | 微储：MS-A2、HiBattery 4020 X / 4020 AC / 1920 AC；微逆：HiFlow 800、HiFlow Pro 1 进 1 / 2 进 2 / 4 进 4 |
| **固件** | 在 `homeassistant/` 前缀下发布 MQTT discovery |
| **Recorder** | 可选——只有历史曲线卡片与能量流桑基图需要 |

> 不同型号上报的数据不同。设备没有上报的字段不会创建实体或卡片，而不是永远显示一个
> 短横线。

---

## 安装

### HACS 安装（推荐）

1. 打开 **HACS → 集成**
2. 点右上角 **⋮ → 自定义存储库**
3. 仓库地址填 `https://github.com/hoymiles-ha/ha_beta`，类别选 **Integration**
4. 点 **添加**，然后搜索 **Hoymiles Official (Beta)** → **下载**
5. **重启 Home Assistant**（完整重启，不是「重载配置项」）

> 必须完整重启：新下载的 Python 模块需要重新导入，只 reload config entry 不会加载新代码。

### 手动安装

把 `custom_components/hoymiles/` 整个目录拷贝到 Home Assistant 配置目录：

```
/config/custom_components/hoymiles/
```

然后**重启 Home Assistant**。

- **HAOS / Supervised** —— 用 Samba share 或 SSH add-on 上传
- **HA Core / Docker** —— `cp -r` 或 `docker cp`

### 开始前确认

- Home Assistant **2023.8+**
- 已安装并配置 **MQTT 集成**
- 设备已连接**同一个** Broker，并在 `homeassistant/...` 前缀下发布 discovery

---

## 添加设备

**设置 → 设备与服务 → 添加集成 → 搜索 `Hoymiles Official`。**

集成会扫描 Broker 上的 retained discovery 主题，把发现的设备列在下拉框里，通常直接
选一个就行；也可以手动输入 `dev_id` —— 它是 `<client_prefix>-<SN>`，未配置前缀时
就是 SN。

添加时会询问是否生成随附仪表板。选是，就能得到和其他设备一样的三个视图：
**System**、**Device**、**Control**。版式是模板，只有实体 id 不同；你之后做的修改也
会保留。

---

## 快速上手

设备添加完之后就有实体和十张卡片了。生成的仪表板通常已经够用；自己写的话，
一个最小示例：

```yaml
type: vertical-stack
cards:
  - type: custom:hoymiles-power-flow
    dev_id: MSA-280520260806

  - type: custom:hoymiles-battery
    dev_id: MSA-280520260806

  - type: grid
    columns: 3
    square: false
    cards:
      - type: custom:hoymiles-gauge
        entity: sensor.msa_280520260806_system_pv_energy_today
        name: 今日发电量
        unit: kWh
        scale: 0.001
        icon: ☀️
        max: 10
      - type: custom:hoymiles-gauge
        entity: sensor.msa_280520260806_battery_discharge_energy_today
        name: 今日放电量
        unit: kWh
        scale: 0.001
        icon: 🔋
      - type: custom:hoymiles-gauge
        entity: sensor.msa_280520260806_battery_charge_energy_today
        name: 今日充电量
        unit: kWh
        scale: 0.001
        icon: ⚡
```

> 上面两张卡都没有写 `language`，因此都使用工具栏切换框里的选择 ——
> 没人选过就是英文。仪表盘卡片是例外 —— 它的文字来自你填的 `name`，
> 想显示哪种语言就填哪种。详见
> [docs/CARDS.zh-Hans.md](docs/CARDS.zh-Hans.md#语言是怎么选的)。

TOU 计划的配置见下一节。

---

## 控制页

控制页按设备**当前支持的功能**逐张生成卡片：电源、截止电量、风扇、功率上限、加热、
EMS 模式。它来自设备对自己能力的声明，所以没有风扇的机型就没有风扇卡；设备更换配置
后，下次启动时卡片也会跟着变。

| EMS 模式 | 设备行为 |
|---|---|
| `general` | 自发自用，设备自己决定充放电 |
| `mqtt_ctrl` | 跟随你下发的目标功率（租约，需要持续刷新） |
| `fine_ctrl` | 跟随精准控制字段（电网/光伏功率、充放电截止） |
| `tou_plan` | 执行分时计划 |
| `meter_ctrl` | 跟随虚拟电表 |

可选哪些模式由设备上报的角色决定（主机 / 单机 / 从机）。`mqtt_ctrl` 是**租约**：
设定值必须持续下发，所以卡片把定时器跑在 Home Assistant 里，而不是浏览器里。
一旦离开 `mqtt_ctrl`，或者重启 Home Assistant，重发就会停止，设备约一分钟后
恢复自行控制。

## 设置分时计划

1. 把 EMS 模式切到 **`tou_plan`**，控制页的 EMS 卡片里会出现编辑器。
2. 点 **读取**。读取是显式操作：用设备上的内容替换屏幕上的内容。设备里没有计划时
   会回答「未配置」并停下。
3. 编辑**日计划**：添加时段，选模式（强制充电 / 光伏充电 / 放电）、时间窗
   （15 分钟一档）、充放电截止电量和功率上限。时段是串起来的，不可能录入重叠或
   起止颠倒的区间；结束时间选 `24:00` 就占满当天剩余时间。
4. 填写**周计划**：每个星期用哪个日计划。没有被任何星期引用的日计划会存到设备里，
   但不会执行。
5. 点 **下发**。卡片会先把 EMS 切到 `tou_plan`，依次下发日计划和周计划，并核对
   设备返回的回执。设备接受即代表格式正确、已经生效，不需要再把整周读回来验证。

> 日计划和周计划是两层数据，缺任何一层都不会运行。

---

## 十张卡片

| 卡片 | 作用 |
|---|---|
| `custom:hoymiles-power-flow` | 接线示意图，叠加光伏1 / 光伏2 / 电网 / 负载 / 智能插座 / 微储实时功率与流动动画 |
| `custom:hoymiles-battery` | 按**实际电池包数量**（1~4）自适应的电池堆，逐包 SOC 与温度，以及主机温度和头部状态显示条 |
| `custom:hoymiles-pack-list` | 紧凑电池包列表 —— SOC 进度条、温度、加热标记 |
| `custom:hoymiles-history-chart` | 日 / 月 / 年曲线 + 日期导航，读取长期统计 |
| `custom:hoymiles-gauge` | 单值仪表盘，支持量程换挡（如 Wh → kWh） |
| `custom:hoymiles-control` | 开关机 / EMS 模式 / 截止电量 / 风扇 / 功率上限 / 加热 / 目标功率 / 虚拟电表 / 精准控制 / 重启；处于 `tou_plan` 时还内嵌 TOU 编辑器 |
| `custom:hoymiles-tou-editor` | 分时计划可视化编辑器，也可以单独使用 |
| `custom:hoymiles-energy-sankey` | 能量流桑基图，读取长期统计 |
| `custom:hoymiles-alarms` | 当前告警，已把代码翻译成可读文字 |
| `custom:hoymiles-diagnostics` | 设备与 Home Assistant 的实时 MQTT 日志（仅管理员可见） |

每张卡片都以 `ha-card` 为根、自绘 SVG，不依赖 CDN，并跟随工具栏的语言切换。

> **微逆**（HiFlow 800 / HiFlow Pro）使用另一套 `custom:hoymiles-g2-*` 卡片和自己的
> 仪表板；上表是微储的卡片。

**→ 每张卡片的完整参数说明：[docs/CARDS.zh-Hans.md](docs/CARDS.zh-Hans.md)**

> 卡片在集成启动时自动注入为前端模块。界面没变化时请硬刷新浏览器（`Ctrl` + `F5`）。

---

## 服务

日常使用用卡片就够了。这些服务面向自动化：

| 服务 | 说明 |
|---|---|
| `hoymiles.set_ems_mode` | 切换 EMS 模式 |
| `hoymiles.set_tou_day_plan` | 下发 `day1`…`day8` 中某一天的日计划 |
| `hoymiles.set_tou_week_plan` | 下发「星期 → 日计划」映射 |
| `hoymiles.get_tou_plan` | 查询某个星期对应的计划 |
| `hoymiles.set_power_ctrl` / `stop_power_ctrl` | 下发目标功率，并持续重发 |
| `hoymiles.set_meter_ctrl` / `stop_meter_ctrl` | 虚拟电表设定值，持续重发 |
| `hoymiles.set_fine_ctrl` / `stop_fine_ctrl` | 精准控制字段，持续重发 |
| `hoymiles.set_phase_output_power` | 一次性设置 A/B/C 三相输出功率限值 |
| `hoymiles.reboot` | 重启设备 |
| `hoymiles.create_dashboard` | （重新）生成随附仪表板 |
| `hoymiles.get_region` / `set_region` | 设备「今天」按哪个时区计算 |

目标设备二选一：

- `device_id` —— 在 UI 里从设备下拉中选择（推荐，自动补全）
- `dev_id` —— 直接填设备标识字符串，如 `MSA-280520260806`

```yaml
service: hoymiles.set_tou_day_plan
data:
  dev_id: MSA-280520260806
  day_idx: 1
  day_plan:
    - {mode: 1, ts: 0, te: 5, sh: 55, sl: 10, pc: 1000, pd: 1000}
    - {mode: 4, ts: 5, te: 96, sh: 55, sl: 10, pc: 1000, pd: 1000}
```

> ⚠️ 服务**不支持** `target.device` 这种写法 —— HA 明确禁止在服务的 `target` 下使用
> device 过滤器。设备只能通过上面的 `device_id` 字段（device selector）指定。

---

## 实体

实体覆盖设备上报的读数——功率、电量、温度、SOC、电池包数据和告警——另有加热状态的
`binary_sensor`、各项上限的 `number`、EMS 模式的 `select`、电源 `switch`，以及 TOU
状态与回执传感器。

设备不上报的读数就没有对应实体，所以不同型号、不同固件的实体清单会不一样，不需要
手动配置任何东西。

---

## 更新

集成通过 HACS 管理更新，厂商发版后：

- HACS 最长 **48 小时**检查一次新版本，**HA 每次启动也会立即检查**
- 有新版本时，HACS 侧边栏出现红点、**设置 → 系统 → 更新** 出现 `update` 实体，并弹一条通知
- 点 **更新** → 提示后 **重启 Home Assistant Core** 即生效

> HACS 的检查间隔是**硬编码**的，HACS 配置里没有这个选项。
> 想立刻检查：重启 HA，或在 HACS 面板手动重载，或对 update 实体调
> `homeassistant.update_entity`（可写成自动化，但别太频繁，否则会触发 GitHub 限流）。

手动安装方式**不会**自动升级，需要重新拷贝文件并完整重启。

---

## 排错

| 现象 | 处理 |
|---|---|
| 添加集成时列表为空 | 确认 MQTT 集成已配置、Broker 地址一致；设备需已连接并发过 retained discovery |
| 实体一直 `unknown` | 确认 `dev_id` 大小写与 topic 完全一致；`system/state` 仅在主机 / 单机发布 |
| 控制页少了一张卡 | 控制页只画设备声明的能力；这个型号没有的功能本来就不会有卡片 |
| 卡片找不到 / 还是旧版 | 集成启动时自动注入前端模块，请强制刷新浏览器（`Ctrl` + `F5`） |
| 下发 TOU 提示设备未接受 | 说明设备回执不是 `0`。确认设备状态正常后重新读取再下发；没有被任何星期引用的日计划设备不会执行 |
| 日志报 `Invalid config for [switch.mqtt]` | 固件重连时先发了自己的旧报文，集成随后会修正；实体正常则无需理会 |
| 开关状态显示 `unknown` | 已按设计改为乐观实体，只能反映本集成下发的状态 |
| 实体全部 `unavailable` | 设备停止推送了；静默 2 分钟即判定离线 |
| 升级后实体不跟随 | 需**完整重启** Home Assistant，只重载配置项不够 |

---

## 许可证

MIT —— 见 [LICENSE](LICENSE)。
