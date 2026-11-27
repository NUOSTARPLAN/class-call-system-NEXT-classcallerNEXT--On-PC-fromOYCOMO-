# 课程表悬浮窗（独立模块）

一个**可以单独拷给上游原版**的小模块：桌面上浮一块小板子，显示

```
2026年11月25日 星期三 · 农历十月十七 · 小雪
21:03:50
────────────────────────────
今日课程              · 第 6 周
08:00-09:40  高等数学   301
10:00-11:40  大学英语   205   ← 当前课（带进度条）
14:00-15:40  程序设计   机房A
```

## 一、文件

| 文件 | 作用 |
|---|---|
| `2.0.0/coursetable.py` | 全部逻辑（农历、节气、节日、课程表解析、悬浮窗），**单文件、无第三方依赖** |
| `2.0.0/coursetable.bat` | 双击启动（自动找 `..\python\` 便携版 / `..\.venv\` / PATH 里的 Python） |
| `data/schedule.json` | 你的课程表（首次运行自动生成示例） |
| `data/coursetable.json` | 窗口位置 / 透明度 / 锁定状态（自动维护） |

**它不 import 本项目的任何模块**，只读 `data/` 下的两个 JSON。所以把 `coursetable.py`
和 `coursetable.bat` 两个文件丢进上游 `github-xiaoli/class-call-system` 的 `2.0.0/` 目录，
双击 bat 就能用——不需要改上游任何一行代码。

## 二、运行

```bat
2.0.0\coursetable.bat                 :: 打开悬浮窗
python 2.0.0\coursetable.py           :: 同上（控制台可见报错）
python 2.0.0\coursetable.py --check   :: 只打印今天的解析结果，不开窗口
python 2.0.0\coursetable.py --demo    :: 用内置示例课表预览（不读 data/）
```

要求：Python 3.10+，且带 tcl/tk（Windows 官方安装包默认自带；装的时候勾上 "tcl/tk and IDLE"）。

## 三、界面操作

| 操作 | 效果 |
|---|---|
| 左键拖动 | 移动窗口（位置自动记住） |
| 右键 | 菜单：窗口置顶 / 锁定位置 / 不透明度（100–60%）/ 重新载入课程表 / 打开数据目录 / 退出 |
| 修改 `data/schedule.json` | 保存后 1 秒内自动重载（按文件 mtime） |

窗口特性：无边框、圆角、始终置顶（可关）、半透明、位置越界会自动拉回屏幕内。
不占任务栏（`overrideredirect`），退出用右键菜单。

## 四、课程表格式（`data/schedule.json`）

```json
{
  "term": { "name": "2026 秋季学期", "start": "2026-09-07", "weeks": 20 },
  "periods": [
    { "no": 1, "start": "08:00", "end": "08:45" },
    { "no": 2, "start": "08:55", "end": "09:40" }
  ],
  "courses": [
    { "name": "高等数学", "teacher": "王老师", "room": "301",
      "day": 1, "periods": [1, 2], "weeks": "1-16" },
    { "name": "英语听力", "teacher": "李老师", "room": "语音室",
      "day": 5, "periods": [1, 2], "weeks": "1-16单" }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `term.start` | 学期第一周的**任意一天**（内部按当周周一校准），用来算"第几周" |
| `term.weeks` | 学期总周数，仅用于周次解析的边界 |
| `periods[].no` | 节次号，`courses[].periods` 引用它 |
| `periods[].start/end` | `HH:MM`，24 小时制 |
| `courses[].day` | 1=周一 … 7=周日 |
| `courses[].periods` | 节次号数组，如 `[1,2]`；也可以直接给 `start`/`end` 跳过节次表 |
| `courses[].weeks` | 周次：`"1-16"`、`"1-8,10-16"`、`"1-16单"`、`"1-16双"`、`"odd"`/`"even"`；空 = 全学期 |
| `courses[].room` / `teacher` | 可选，显示在右侧 |

解析规则：一节课的起止时间 = 它引用节次里**最早开始**和**最晚结束**。
当天课程按开始时间排序；当前正在上的那节会高亮并显示进度条。

## 五、农历与节气的来源

| 内容 | 实现 |
|---|---|
| 农历（含闰月、干支年） | 优先调用 Windows 自带的 .NET `ChineseLunisolarCalendar`（PowerShell，**按天缓存**，一天只算一次）；没有 PowerShell 时退回 `pip install lunardate`；都没有就只显示公历 |
| 二十四节气 | 1900 基准 + 经典 24 节气分钟偏移表，误差 ±1 天 |
| 节日 | 公历固定节日（元旦/劳动节/国庆…）+ 农历节日（春节/元宵/端午/中秋/重阳/腊八…）+ 除夕（腊月最后一天，用"明天是否正月初一"判定） |

`--check` 会打印当前用的农历来源，方便排查（`dotnet` / `lunardate` / `none`）。

## 六、配色

自动跟随主程序 `data/config.json` 里的 `theme`：

| 主题 | 悬浮窗配色 |
|---|---|
| 空 / `office-light` | 白底蓝字 |
| `fur-restrained` | 深色 + 琥珀 |
| `fur-full` | 奶油 + 珊瑚 |
| `poolside` | 深海 + 青蓝 |
| `nightpack` | 暖褐 + 橙 |
| `bloomcat` | 白玻璃 + 蓝 |

主程序换主题后，右键"重新载入课程表"即可跟着换色（或等下次启动）。

## 七、想接进主程序？（可选，需改上游文件）

模块本身不需要改主程序。如果希望托盘或设置页里能打开它，可以在 `app.py` 里加一句
`subprocess.Popen([sys.executable, os.path.join(BASE_DIR, "coursetable.py")])`，
或在 `desktop.py` 的托盘菜单里加一项。这部分属于"改上游"，所以默认没做。

## 八、已知限制

- 只在 Windows 上测过（圆角裁切、置顶用 Win32 / tkinter 属性）；Linux/macOS 需要去掉圆角那一段。
- 农历依赖 PowerShell 时，首次取当天农历约有 0.2–0.5 秒延迟（之后走缓存）。
- 只显示"今天"的课表；不显示明日预览（需要的话在 `_draw()` 里加一段）。
- 悬浮窗只支持鼠标拖动，不响应触摸板手势。
