# AlbumTrace · 相册迁移核对

把多批原件和目标相册导出的文件放在本地，用内容指纹查漏、查重，再检查相册最终采用的拍摄时间。即使两批导出都有同路径的 `IMG_1.jpg`，核对单仍分别保留批次、路径、JSON 日期来源和目标位置。

程序只读取输入，新建目录保存报告。无需登录、联网或连接相册数据库。**报告不能单独作为删除原件的依据。**

## Windows 便携版

[下载 AlbumTrace v0.1.0 · Windows x64](https://github.com/HIT-xsw/albumtrace/releases/download/v0.1.0/AlbumTrace-v0.1.0-windows-x64.zip)　|　[发行说明与校验值](https://github.com/HIT-xsw/albumtrace/releases/tag/v0.1.0)

完整解压后双击 **AlbumTrace.exe**，不需要安装 Python。右上角的「运行示例」会生成一份新的合成样例及报告，结果目录可以自选。也可以先在浏览器里打开包内的 `example/report.html`。

逐批添加已解压的原件目录，选择目标副本目录。想检查相册实际采用的日期，再提供 path、taken_at 两列的 CSV。结果位置应在所有输入目录之外。

原件与目标各 7 份，只有 5 份精确对应。点“日期不符”，可看到同名照片来自不同批次，目标记录的时间与另一张原片相同。

![AlbumTrace 合成样例的报告截图](docs/preview.png)

Audit photo migrations across batches. Compare content fingerprints, Google Takeout sidecars and exported capture times, without modifying your library.

## 从源码使用

如果要在本地启动图形界面，按下文安装依赖后执行 `python desktop.py`。图形界面使用 Tk，命令行处理不依赖图形桌面。Windows 可使用 Ctrl + Enter 开始处理。

### 先跑合成演示

在含本 README 的工程根目录运行，使用 Python 3.11 或更高版本。命令行和测试仅用标准库，无需安装依赖。

```powershell
python -m albumtrace demo -o album-demo
```

打开 `album-demo/report.html`，点击“日期不符”。示例中，两张 `旅行/IMG_1.png` 内容不同。S01 原件拍于 5 月 1 日，目标显示 8 月 7 日，与 S02 的同名文件相同。核对单列出两条日期来源和疑似串用的线索。另一张照片在两个时区下显示为不同日期，换算后为同一时刻。

| 演示结果 | 数量 | 复核方式 |
| --- | ---: | --- |
| 原件和目标 | 各 7 份 | 数量相等仍有漏片 |
| 内容匹配 | 5 份 | 含 1 份改名 |
| 原件缺少等字节副本 | 2 份 | 含 1 份 PNG 转 BMP 的待核线索 |
| 目标多出 | 2 份 | 含 1 份多余重复和 1 份 BMP |
| 已配对文件的拍摄时间 | 3 份一致，1 份疑似串用，1 份待核 | 清单缺时区另记为 1 条异常 |

可用生成的样本复跑一次。每次 `-o` 必须是全新目录。

```powershell
python -m albumtrace run --source album-demo/sample/source-a --source album-demo/sample/source-b --target album-demo/sample/target --manifest album-demo/sample/manifest.csv -o album-audit
```

## 使用自己的导出目录

```powershell
python -m albumtrace run --source "D:\照片\导出批次1" --source "D:\照片\导出批次2" --target "D:\迁移后导出" --manifest "D:\目标日期.csv" -o "D:\核对单-01"
```

- 每个 `--source` 指定一个已解压的原件目录，可只传一次。按参数顺序分配 S01、S02 等批次。各输入目录和输出目录不能相同或互相包含。
- `--target` 是目标相册实际导出的本地文件。扫描期间尽量保持输入稳定。只核对目录中可读的受支持文件。
- `--manifest` 可省略。未提供时仍核对内容，日期列标为待核。程序不会用文件修改时间、导入时间、目标文件自带的 JSON 或本机时区替代相册最终显示的拍摄时间。
- `-o` 不覆盖已有目录。返回码 0 表示报告已写完，报告中仍可能有异常或差异。参数、CSV 结构或读写错误导致任务无法完成时返回 2。中断或写入失败后可能有部分输出，请换新目录重跑。

### 日期清单

使用 UTF-8 CSV，可含 BOM。表头必须各含一个 `path` 和 `taken_at`。示例如下。

```csv
path,taken_at
旅行/IMG_1.jpg,2024-05-01T08:00:00+08:00
夜景/改名后.mp4,2024-04-30T19:00:00-05:00
相册/另一张.heic,1714521600
```

`path` 为相对于目标目录的完整路径，斜杠和反斜杠均可，大小写要与实际导出路径一致。绝对路径、越级路径、未知路径和重复行都记录异常。重复路径的日期不参与判断。

`taken_at` 应来自目标相册采用的时间，支持带时区的 ISO 8601 日期时间或 Unix **秒**。只给日期、本地时间缺时区、时区写为 `-00:00`、毫秒时间戳等均不可靠。清单来源需自行确认，工具无法判断用户是否曾手动改期。

### 原件 JSON

对 `照片.jpg`，只读取同一目录下文件名严格对应的 `照片.jpg.json` 或 `照片.jpg.supplemental-metadata.json`。只采用 `photoTakenTime.timestamp` 的 Unix 秒值。

```json
{"title":"照片.jpg","photoTakenTime":{"timestamp":"1714521600"}}
```

找不到对应文件、有多份 JSON、title 不符、JSON 过大（超过 4 MiB）或损坏时，日期留待复核。暂不猜测截断的文件名、跨目录元数据或特殊重名后缀的对应关系。

## 如何读报告

- **report.html** 是独立离线网页。按缺少、重复、转码待查、疑似串用等类别筛选，再按批次、路径、日期或指纹搜索。展开单条记录可查看日期原值、来源和完整 SHA-256。打开“异常”检查未成功读取的项目。
- **report.csv** 采用带 BOM 的 UTF-8，末尾附异常行。为降低表格公式注入风险，危险开头的字段前会加英文单引号。
- **report.json** 为 UTF-8 结构化结果，包含 `summary`、`sources`、`target`、`manifest`、`rows`、`issues`。文件名或路径需原样处理时请读取 JSON。三个报告均可能含本地路径、指纹与时间，分享前请检查隐私。

统计以成功读取的文件份数为单位。`source_files = matched + missing`，`target_files = matched + extra`。其中 `missing` 包含 `transcode_review`，`extra` 包含 `duplicate_extra`，`date_mismatch` 包含 `date_swap_suspected`。这些子项不能重复相加。

## 判断依据与局限

1. 按 1 MiB 分块读取媒体，文件大小与完整 SHA-256 同时相等才配对。一个目标副本只配一份原件。同一内容多次出现时，组内先按相对路径相同配对，再按稳定顺序分配。只能确认副本数量，不一定能确认具体副本来源。
2. 改名不影响内容匹配。不同内容即使同名、同大小也不配对。未配对原件若有同主文件名的目标独有内容，列为转码待查。改名又转码、仅修改 EXIF 等情况可能同时计入缺少和多出。程序不做视觉相似度识别。
3. 只有内容配对且日期来源明确才比较 UTC 时刻。同一内容多份原件有冲突日期，或目标多出的副本日期有冲突时，保留待核。原件只精确到秒，目标若仅多出小数秒也待核。目标时间恰好命中另一个同名、不同内容原件的时间时，标记疑似串用，无法据此推断具体成因。
4. 按扩展名识别常见照片、RAW 和视频格式，完整列表见 [scan.py](albumtrace/scan.py) 的 `MEDIA`。不解码媒体、不验证文件能否播放。其他扩展名不计入总数。零字节媒体、链接、Windows 重解析点、权限错误和扫描中检测到变化的文件记录到异常栏。无法读取的目标可能造成表面缺失。
5. 文件本身按块读取，清单和离线报告仍随文件数增长而占用内存。超大相册建议先用少量导出批次核实清单格式。示例仅使用程序本地生成的图片和时间，没有接入实际在线相册。

## 测试与集成

```powershell
python -m unittest discover -s tests -v
```

进程内可调用 `albumtrace.cli.main(["run", "--source", "A", "--target", "T", "-o", "new-report"])`。函数返回整数，不切换当前目录，不自动打开浏览器。

## 本次验证

Windows x64、Python 3.11 共通过 20 项自动测试。Windows 便携程序还用另一组独立生成的样例做了端到端复测，核对输入文件前后的字节，确认已存在的结果目录不会被覆盖。

独立生成两个批次、各次可同名的 PNG。原件和副本各 4 张，报告识别 3 份精确匹配、1 张缺失、1 份多余副本和 1 条疑似日期串用。两个时区表示同一时刻时不报错，无日期清单时不凭文件修改时间推断。另测目标目录内输出会被拒绝。

以上使用合成数据。处理真实资料前建议先拿一份副本试用。报告可能包含文件路径、原文或业务信息，提交问题时请提供最小脱敏样例。

## 自行构建 Windows 程序

在干净的 Windows x64 Python 3.11 虚拟环境中执行以下命令。程序出现在 `dist/AlbumTrace.exe`。发布包未签名，校验文件见同一发行页。

```powershell
python -m pip install -r requirements.txt -r requirements-build.txt
python -m unittest discover -s tests -v
python build_windows.py
```

打包依赖的声明和许可文本见 [THIRD_PARTY.txt](THIRD_PARTY.txt)。
