# 扩展文件协议 v2

扩展是独立 Python CLI，只依赖自己的文件和第三方库。主体负责来源解析、参数表单、执行与报告展示，不按扩展 ID 选择科学算法。扩展不导入 `backend`、不读取工作台数据库，也不自己提交作业。v1 SDK/API 继续供历史兼容；新安装、结构分析、所选结果后处理和多个结果分析都使用 v2。

## 独立分析原则（2026-12-16）

后处理卡是计算路线的终点。主程序向每个独立 CLI 交付本次选定的原始计算文件、来源证据和用户参数。分析输出仅供本次展示、历史回看、导出和工作台比较。新分析不依赖其他分析或本扩展此前的运行。本文优先于旧讨论稿及交接示例。

| 环节 | 主程序 | 扩展 |
| --- | --- | --- |
| 输入 | 按来源和文件角色列出候选，固定用户选择，在独立目录交付 | 声明角色、候选名、数量、可选性和适用阶段 |
| 参数 | 生成表单，处理草稿、可复用参数、运行位置 | 定义类型、默认值、单位、条件，按用户选择构造原生命令 |
| 运行 | 解释器、远端连接、文件保护、预检、确认、批量队列、回执与恢复 | 检查科学必要条件，执行本次固定流程，返回原生诊断 |
| 结果 | 收集、展示、导出、比较和保存历史 | 提供带单位的数据、方法、警告、验证证据及可选展示 |

1. 扩展可读取一至多个原始计算来源及对应的冻结输入。结构分析仍支持独立结构草稿。允许 VASP → Wannier90 等计算链，允许同一计算连接多个并列后处理。批量执行由宿主逐项创建分析，多来源拟合或做差由单个 CLI 一次完成。
2. 允许复用有版本的通用库。禁止导入其他扩展、读取其目录、查询工作台数据库、搜索最新结果、要求用户手工搬运报告或自行 SSH。必要中间量在一次运行内生成，只写本次输出或临时目录。文件路径由宿主给出，原件不可改动。
3. 优先调用原生程序。缺必需输入、单位或模型明确不兼容时给出具体原因。样本不足保留 BASIC。标签、手动分组和专用展示失败时保留有效原始结果。程序结束、数值验证和物理解释分别记录。
4. 扩展安装、卸载、升级或运行失败不得干扰其他分析。验收时在只安装当前包的独立目录，用小型原始样本执行 doctor、check、run，核对输出、来源顺序和原件未变。

## 同一扩展内的独立入口

可选的 `ui_schema["ui:analysisChoices"]` 用 `field` 指向一个字符串枚举。每个 `items` 项声明 `value/title/hint/stages`，按 `defaultStages` 预选。单卡和批量采用相同的默认值。先按原 `analysis_modes` 选阶段，保留必需输入，再从该阶段的可选角色中启用 `include`，将 `require` 列出的角色作为必需输入。`extras` 中的布尔 `field` 为真时启用附加角色。可选的 `needs` 列出附加组前提，单个来源缺少其中任一文件时不准备该组的可选文件。预检、冻结和执行使用相同的选择。未声明入口的扩展维持原行为。

## 最短开发路径

新增或调整参数时，参照[统一参数表单](./PARAMETER_FORMS.md)和[可复制的清单片段](./parameter-form.example.json)。

1. 在 [extensions 分支](DEVELOPMENT_BRANCH.md)根目录执行 `python scripts/extension_dev.py new ./demo-volume`。目录名作为扩展 ID，已有目录不会被覆盖。开发工具需要已有 Python 含 jsonschema。
2. 在新目录修改清单、`scripts/cli.py` 的 check 和 analyze，以及 `tests/case.json` 中的原始样本和预期结果。
3. 在分支根目录执行 `python scripts/extension_dev.py check ./demo-volume`，用临时副本验证 doctor、check、run、输入保护和产物。仅运行可信包。模板自身的 `python tests/test_standalone.py` 可在新目录用标准库独立运行。
4. 在“扩展管理”填新目录的绝对路径，点击“导入并启用”；也可导入包含唯一清单的 ZIP。
5. 在结构页或所选结果旁选择扩展并运行。缺依赖会保留安装记录并列出模块；主体不会重建环境或升级软件。

模板中的 `protocol/` 和主体 `resources/extension-protocol/` 提供 manifest、request、result 与可选 presentation 的 Draft 7 schema。当前包限普通文件、1000 项、20 MiB，至少含一个 fixture。模块依赖写 Python 导入名，如 `spglib`；版本约束和算法许可应由扩展自己的 README/依赖文件说明。

## 所有工作台后处理扩展的运行前检查

本规范适用于通过 v2 安装的本地与 SSH 后处理扩展，包括单来源、多来源和多模式分析。选择扩展后，由工作台自动预检。用户修改来源、文件、参数或运行环境后，运行按钮只接受与当前选择匹配的预检回执。

| 能提前判断的问题 | 扩展作者应如何声明或处理 |
|---|---|
| 来源阶段、数量、执行位置、所需证据、必选与可选文件 | 写入清单；分模式的要求写入 `analysis_modes`。宿主据此统一生成阻塞原因。 |
| 参数缺失、类型、范围和枚举 | 写入 `options_schema`。页面提示、修改位置和预检资格共用同一份问题列表。 |
| 解释器或依赖不可用 | 由所选环境的 `doctor` 报告缺少的依赖或具体错误。连接失败应可重试。 |
| 文件名正确，但内容或参考与所选计算不匹配 | 若能用少量输入可靠判定，应在扩展包中提供内容预检，复用正式解析器的判断规则。 |
| 必须读取完整大文件、矩阵或全部来源才能判断 | 预检返回 `BASIC`，并写清运行时还要核对什么；完整核验由正式 `check` 或解析器承担。 |

兼容已有包。没有内容探针的扩展自动获得基础检查，成功时页面显示“基础检查通过”。内容探针仅读取宿主提供的样本，不调用 run、不自行 SSH 或提交任务。仅在证据足够时返回“不适用”，原因中写明涉及的文件或参数及可行的修正操作。缺依赖、断线和扩展异常属于检查未完成。适用性通过仅表示可以启动分析，物理有效性仍需结合结果审核。

**开发验收。** 新增扩展或修改适用条件时，用一个适用输入和一个已知不适用输入验证提示及运行按钮；没有内容规则的扩展可用缺少必需文件作反例。涉及抽样时另测截断或缺失样本，不能因片段里没找到标志就断言完整文件不适用。重现过的晚失败应作为回归样例。宿主负责测试回执失效、并发复用、连接失败重试以及只有显式运行才创建分析记录，各扩展只需验证自己的清单和内容规则。

### 内容探针接口


仅根据参数和已冻结元数据生成预览时，`preflight.json` 可设置 `"sample_role": null`。宿主传入空 `samples`、按来源排序的 `input_summaries` 与所选解释器路径 `python`。探针仍在本机运行，不额外读取服务器文件。旧宿主可能省略后两个字段。

包根目录的 `preflight.json` 可通过 `sample_role` 指定一个清单已有的输入角色。宿主以 JSON 标准输入调用包内 `scripts/preflight.py`。输入包含 `options`、`source_count` 和 `samples`。每份样本带来源 `id`、`stage`、已选 `roles`、文本 `text` 和完整性标记 `complete`。宿主最多抽查前 8 个来源，每文件末尾最多 512 KiB，合计最多 2 MiB。远端文件由宿主只读抽样，本机解释样本。

扩展在标准输出返回含 `status` 和 `reason` 的 JSON。已确认所查内容时返回 `APPLICABLE`，能够证明输入不兼容时返回 `NOT_APPLICABLE`。抽样不足或仍需完整解析时返回 `BASIC`，说明待查内容。异常会显示为检查未完成。预检不执行分析，独立分析目录仍执行原有 doctor/check/run。

## 清单：`extension.manifest.json`

协议标识为 `fpilot.extension.v2`，完整示例见可运行模板。

| 字段 | 含义 |
|---|---|
| `id`、`name`、`version`、`description` | 独立包的身份、显示名、版本与用途 |
| `entrypoint` | 包内 CLI 相对路径；由选定 Python 执行 |
| `contexts`、`stages` | 来源类型 `structure`/`attempt` 与适用计算阶段；空阶段列表表示不限阶段 |
| `sources.min/max` | 1–64 个来源（包括当前任务）；每个扩展仍使用自己的最小/最大值，按用户选择顺序排列 |
| `inputs` | 每个来源需要的角色；包含 `role/title/names/max_bytes`，可选 `required`（默认 true） |
| `evidence` | 所需证据，如 `COMPLETED`、`vasp_timing`、`ediff_reached`；布尔证据必须严格为 true |
| `execution` | 新运行支持 `local`、`ssh`，以及 CLI 超时；旧 `scheduler` 声明只供历史解析，不赋予执行能力；可选 `preferred_location`（默认本机，须为支持位置） |
| `dependencies` | doctor 要检查的 Python 模块 |
| `options_schema`、`ui_schema` | object JSON Schema 与 RJSF 展示设置；只接受本 schema 内 `$ref` |
| `presentation`（可选） | `{entrypoint:"scripts/presentation.py"}`，包内独立展示整理 CLI；旧扩展缺省使用基础表格/曲线 |
| `outputs`、`fixtures` | table/curve/image/file 输出能力，以及可用于独立检查的包内输入 |

主体按清单筛选阶段和来源；缺文件、证据或环境时显示具体原因。“不适用”与“缺依赖”分别记录。默认角色要求每个来源提供候选文件；`required=false` 允许部分或全部来源缺少该角色，最终组合由扩展 check 判断。明确选择的无效文件不能回退；可选角色空字符串表示本次不提供。

计算结果后处理提供“批量选择已有任务”，搜索节点名称、作业号、备注或服务器并勾选。当前任务固定为来源 1；已选任务保留顺序，新任务按列表顺序加入。取消不改变来源；批量调整按来源身份保留已选输入文件；超过扩展上限不能全选，不截断选择。同一来源不能重复，回收记录与其他项目不参与选择。原逐个添加入口保留。来源列表包含本项目全部已知任务，不受执行页默认 100 条历史限制；读取列表不连接服务器。采用后继续按文件、证据和实际运行位置核验。参考 [EOS 等多来源扩展接入](MULTI_SOURCE_INTEGRATION.md)。

## CLI 与请求

```text
python scripts/cli.py doctor
python scripts/cli.py check --request /absolute/request.json
python scripts/cli.py run --request /absolute/request.json
```

doctor 在 stdout 返回单个 JSON：`schema=fpilot.extension-doctor.v2`、布尔 `ready`、`missing` 模块列表和可选原因。推荐同时返回 `python`（实际解释器路径）、`python_version`、`versions`（模块名称到版本的映射）；科学程序版本也可用 `version` 返回。检查实际模块导入，不能把残留安装元数据当作可用。旧 helper 将 Python 版本放在 python 字段的回执仍兼容。check 返回 `schema=fpilot.extension-check.v2`、`status=APPLICABLE/NOT_APPLICABLE`、`reason`。stdout 不混入其他文字，诊断写 stderr。 仅已知输入不适用返回 NOT_APPLICABLE。check 侧重来源、参数和文件元信息，完整解析在 run 执行。环境、读取和内部失败以非零退出及阶段诊断报告。run 将结果写到请求的 `result_file`，正常结束返回 0；非零退出不能视为完成。

请求 `fpilot.extension-request.v2` 包含 `analysis_id`、`inputs`、`sources`、`options`、`output_dir`、`result_file`。`inputs.<role>` 按来源顺序排列，每项给出 `path/name/source_id/size_bytes`，可能附小文件 sha256。可选角色可能只有部分来源，或整个键缺省；扩展须按 source_id 关联，不能按数组下标配对。扩展只读宿主交付的路径，只向 output_dir 写文件。

### 文件交付与预览

新任务按完整的 `sources` 顺序从 1 编号，保留原始文件名。例如 `inputs/source_01/wannier90.1_hr.dat` 与同一来源的 `.win` 共用目录。不同来源的同名文件隔离，同一来源的多个角色可共享同一文件。可选角色跳过第 2 个来源时，第 3 个来源的文件仍在 `source_03`。CLI 按 `source_id` 和角色读取请求中的 `path`，不得拼接路径、枚举邻近目录或依赖历史文件名。旧结果与已保存请求不迁移。

单卡和批量预检共用同一份来源、文件选择、参数、环境和目标目录。预检清单明确列出来源序号、角色、相对路径、大小与拟用交付方式，可选缺项单独标明。此时尚未实际复制或建立链接。用户确认后重新核对预览，准备时核对文件是否改变。本机通过临时目录接收文件，完整校验后才放入正式路径。服务器大文件规则见下方运行环境章节。

sources 是宿主冻结的来源摘要，包含具体 attempt、节点、主机、阶段、程序/收敛证据和实际冻结输入摘要。Wannier 摘要补充 seed、DFT 父 attempt、可读父运行名称、自旋模式、num_wann、冻结结构的 elements（已记录时）及本次冻结 energy_reference；不抓取其他计算或最新草稿的能量参考。结构草稿包含当前几何内容身份及原始文件身份提示。来源、选项、包 revision 和运行时创建时冻结，报告与下载 JSON 沿用冻结来源。

数组选项可以在 `ui_schema[field]["ui:options"].source_enum` 声明 `"elements"`。宿主把冻结来源的元素并集作为该字段的字符串选项；不自动勾选或判断磁性。来源没有元素摘要时保持手工数组输入。独立 CLI 仍接收普通字符串数组，不依赖界面服务。缺少输入或运行时只阻止执行操作，允许先编辑参数。

顶层文件选项可声明为字符串 `format: "data-url"`，表单把附件编码后保存于 `options`。附件遵循字段的 `maxLength`，全部附件的编码内容合计最多 16 MiB。其他选项合计最多 64 KiB，并须为有限 JSON。

文件控件只用于本次分析的用户输入，例如手工指定的参数表。计算软件原始文件统一走 `inputs`。禁止把其他分析产物伪装成普通文件选项。

### 旧报告兼容

- 新导入的目录和 ZIP 不接受 `ui:projectArtifact` 或 `ui:projectArtifacts`。新建分析拒绝 `upstream_artifact` 和 `upstream_artifacts`，包括旧客户端发来的请求。历史报告、原始参数和已创建分析的冻结包保持原样。
- 已安装的旧包如果只含可选报告，新的独立分析隐藏该字段并关闭自动导入。需要必选报告的包须更新为独立版本。旧版报告卡保留结果和运行记录，不自动改接计算，不再参与新批量运行或整条路线复制。
- 需要复用旧卡时，在画布右键选择「复制并连接到多个节点…」，指定原始计算节点，在副本中核对文件、参数及来源顺序。历史卡片和记录保留。相同输入的并排查看与数值比较使用工作台比较界面。

## 结果与通用展示

结果 `fpilot.extension-result.v2` 必须是有限 JSON，包含：

- `status`：COMPLETED、FAILED 或 NOT_APPLICABLE；`summary`、`warnings`、`scientific_validation`、`sources`。
- `tables`：title、columns（key/label/unit）、rows；无量纲可写 `1` 或空单位。
- `curves`：title、x_label/x_unit、y_label/y_unit、series（label 和 `[x,y]` points）。
- `artifacts` 为用户可下载文件的清单。每项填写输出目录内的相对 path、label、media_type。图片使用准确的 `image/*` 类型，已回传的图片直接展示。嵌套目录保留相对路径。请逐项声明希望交付的文件，宿主不会扫描临时目录或输入目录。

项目中的分析运行与计算任务共用文件表、下载目录和传输队列。主程序另列出本机已有的 result.json、analysis.json 和非空 stdout.log、stderr.log。工作台优先取本机副本，仅在需要时从原服务器下载已登记的远端产物。独立归档继续读取自己的副本。

在运行记录或结果页选择「删除远端目录」会预览本次分析的服务器、目录和缺少本机副本的文件。确认后仅清理该目录，保留本机运行记录、已回传文件和上游计算。下载目录中的导出副本不计入工作台本机副本。未确认终态时仍可手动确认删除，删除不会取消远端进程。分析文件正在传输或远端展示正在生成时，需等该操作结束。清理后无法重新从原目录收集结果或在该目录重建展示。

结果 JSON 最多 10 MiB；路径必须指向独立输出目录中的普通文件。表格界面显示约 8 位有效数字，JSON/CSV 保留算法原始精度。程序完成、数值证据和物理结论分别表达；宿主不因扩展返回成功就升级原计算的科学审核状态。

首批提供体积/元素统计、普通空间对称性、配位多面体畸变、LCALCPOL 单结果及双结果分析。后三者薄封装包内既有算法。对称性保留三个 symprec 容差，不分析磁空间群。极化比较按来源 2−来源 1 计算，保留原始差和极化量子约化；它不能单凭两个端点证明同分支或绝缘路径，科学验证保持 INSUFFICIENT。

## 本机与服务器直接命令行

界面按“本地运行 / 服务器运行”组织，一个扩展可支持两边；仍由 execution.locations 和 preferred_location 声明能力和默认位置，不新增互斥类型。本地使用“本地默认 Python”，未配置时沿用工作台解释器。每台服务器使用原 runtimes 登记作为服务器默认环境。扩展可按本地或具体服务器单独指定 Python；服务器直接命令行使用该服务器覆盖。覆盖优先于默认，恢复默认会清除覆盖。环境配置保存在本机数据的 extensions-v2/runtime-bindings.json，不进入扩展包或 GitHub。

环境选择只影响扩展子进程，不改变工作台启动环境。直接调用 Python 绝对路径，[无需 activate](https://docs.python.org/3/library/venv.html#how-venvs-work)。不自动安装、升级或创建环境。不存在的覆盖路径明确失败，不能静默回退。来源 attempt 的单个文件仅经受控工具回传，必须是已知大小、非空、普通文件且不超过 10 MiB；大文件应选择远端运行。草稿结构保存独立副本。本机 run 超时停止整个独立子进程组，失败保留日志。

远端运行时登记已有 SSH 别名、Python 绝对路径和工作区，不创建环境。SSH 直接执行扩展，新入口不提供调度、节点、核数、时限资源表单。大型计算由计算节点与脚本管理。TB2J 默认 SSH + 来源服务器已有 Python，无调度节点检测或调度核数预算。预览绑定来源、选项、包版本和运行时，10 分钟内点击“按此来源与脚本运行”。新调度预览与派发请求拒绝，未启动的旧调度预览失效；历史已启动分析保留只读核查。

远端独立目录位于 `<remote_workspace_root>/analyses/<analysis_id>`。宿主统一准备输入，扩展按请求中给出的路径读取，结果写入 `outputs`。

- 超过 10 MiB 的工作台来源文件及 `.amn`、`.mmn` 在来源服务器准备。通过 bwrap 只读挂载探测后才尝试硬链接。只要有一个硬链接成功，doctor、check、run 都在只读保护下执行，可写分析目录中的 `outputs` 和临时目录。宿主不修改硬链接权限。
- 无法保护或建立硬链接时，所有文件均可在服务器创建独立副本。小输入及外部登记目录的文件直接走独立副本。支持时用 `cp --reflink=auto` 优先写时复制，否则普通复制。仅对创建的独立副本设置 0400，不回传大文件。
- 预检按目标路径去重估算完整复制占用的空间。准备前后比对来源大小和修改时间，再检查目标大小。来源变化、目标已存在或复制失败时停止准备，保留来源和错误信息，不启动扩展。

“检查所选环境”使用指定解释器只执行扩展 doctor，远端小包保存在 `<remote_workspace_root>/extension-checks/<check_id>`，不读取计算来源、不运行分析、不探测容量或提交作业。检查结果与启用状态分开。一个环境缺依赖只阻止该环境执行，参数仍可编辑。

doctor → check → run 全程使用同一解释器。创建分析时冻结实际 Python、服务器配置、参数、扩展包；实际执行的 doctor 版本回执保存到 runtime_doctor。修改默认或覆盖使旧预览不再匹配，须重新检查或预览；已创建记录继续使用自己的冻结配置。旧本地历史未记录解释器时界面显示“未记录”，不按当前默认补填。UNKNOWN 仍只核查原记录，不重执行。

## 环境 API 与兼容

- `GET /api/extension-host/runtimes` 保留原 `runtimes`、`aliases`，新增 `local:{python,inherited,scope}` 和 `overrides:{extension_id:{local?,remote?:{alias:python}}}`。local.inherited 表示是否沿用工作台解释器；执行解析后 inherited 表示是否继承默认环境。
- `PUT /api/extension-host/runtimes/local` 接收 `{python:"/absolute/python"}`；`python:null` 恢复工作台解释器。
- 原 `PUT /api/extension-host/runtimes` 的服务器登记字段保持不变。
- `PUT /api/extension-host/packages/{id}/runtime` 接收 `{scope:"local",python:"/absolute/python"}`，或 `{scope:"remote",alias:"source-server",python:"/absolute/python"}`；python:null 清除此范围的覆盖。
- `POST /api/extension-host/packages/{id}/doctor` 可接收 `{location:"local"}` 或 `{location:"ssh",alias:"source-server"}`（新运行仅 local/ssh）。返回 runtime 和 doctor；无请求体的旧调用仍检查所选本地默认/覆盖环境。
- check、preview、analyses 可携带 `runtime_python`；与当前解析路径不符时拒绝旧选择。远端预览继续绑定整个运行配置；本地预览也可返回 preview_id，提交时若携带则核对冻结绑定。旧本地直接运行请求保持兼容。

脚本顺序为 doctor→check→run，记录 doctor.json/check.json、日志和原子 exit.json；doctor/check 最多 30/60 秒，run 使用清单超时，超时停止子进程组并写退出码 124。SSH 直接运行先在原分析目录独占保留 launch.once，再由选定 Python 启动脱离连接的持久监督进程；仅短时等待启动回执，后续按 PID、启动时钟与系统启动标记核对精确进程，排除 PID 复用。超时停止该监督树并写退出回执。连接中断不会重跑。旧分析缺少 exit.json 时，仅在成功 CLI 回执的 result_file 精确对应原目录且结果协议有效时恢复结果，记录 wrapper_exit_recorded=false，不补造退出码；其他情况保留 UNKNOWN。调度器提前终止且没有足够结束证据也保持 UNKNOWN，只核对原目录/精确 job ID，不重投。缺依赖、输入不适用、非零退出分别记 FAILED、NOT_APPLICABLE、FAILED。

每个分析返回 analysis_id，通过独立 API 读取状态/历史/产物。文件锁和派发前持久状态防止 API/worker 重复执行；历史 scheduler 在途与 UNKNOWN 继续按原记录保留额度，不能重投。恢复读取原 job.id、exit.json 和精确队列状态；qstat/squeue 消失或 exit 0 单独都不能证明分析产物有效。小产物经受控脚本逐文件回传，超过 10 MiB 的产物留在远端并显示路径。

## 生命周期与依赖选择

安装复制包并按小包内容形成 revision；清单和 doctor 按版本/所选解释器缓存。“导入并启用”在包验证通过后启用，依赖检查单独保存，缺依赖不自动停用；旧安装/启用状态保留。重新检查只刷新所选环境，停用立即移出可运行动作。卸载取消登记并移入 extensions-v2/recycle，历史 analyses-v2 中的包、请求、日志、报告和产物保留。已创建的分析继续使用自己的冻结包与 Python。

前端薄接 [react-jsonschema-form 6.11.0](https://rjsf-team.github.io/react-jsonschema-form/docs/quickstart/)（Apache-2.0），按需加载表单；后端使用 [jsonschema 4.25.1](https://github.com/python-jsonschema/jsonschema/blob/v4.25.1/pyproject.toml)（MIT，Python 3.9）。两者按锁定版本使用，不自建表单/JSON Schema 引擎。用户扩展自己的算法许可须随包保存。

TB2J 独立包见 [使用指南](../../resources/extensions/tb2j/README.md)，接入证据见 [TB2J 验收](TB2J_ACCEPTANCE.md)。

## 可选独立交互展示

旧扩展不用添加字段。新扩展可以声明 `presentation.entrypoint` 并实现：

```text
/path/to/frozen/python scripts/presentation.py render --request /absolute/presentation-request.json
```

请求标识 `fpilot.extension-presentation-request.v1`，包含 analysis_id、source_dir（已有输出只读）、output_dir（本次独立展示版本），以及可选 view_state（已保存的展示状态 revision/value 快照；缺省为空）。重新生成展示可读取该快照，仅处理冻结输出，不读取研究来源。stdout 返回 `fpilot.extension-presentation.v1`、entry_html、assets（path/media_type），可附 data_schema。assets 必须是输出目录中的普通文件，最多 1000 项，每个不超过 10 MiB；扩展自行分片。数据含义与科学算法由包负责，宿主不解析扩展格式。

首次完成可用冻结包自动生成；旧记录或手动更新采用当前启用包，保存新的展示包副本和版本，缺省沿用原分析冻结 Python 与服务器。远端原始大数据留在原主机，宿主仅上传展示包、执行整理 CLI 并受控回传小文件，不调用分析 run。失败保留原结果及下载；并发请求共用同一生成记录。停用/卸载不能破坏已保存展示。上版保存的展示设置随更新继承，旧版本仍保留。

可选 `presentation.location` 为 `source`（缺省）或 `local`。`local` 必须声明 `presentation.inputs`：最多 64 项 `{path, required?}`，required 缺省 true。路径相对原分析 outputs，只接受安全的普通文件；宿主仅从已回传本机文件独立复制，每个不超过 10 MiB，绝不因缺失自动连接服务器。整理使用当前本地扩展 Python，展示快照单独冻结实际位置、解释器、包版本和输入副本；原分析的 Python、服务器、参数和产物不变。新分析按清单指定位置生成展示。迁移至 source 的扩展可保留本机 inputs 清单，声明新版 renderer 仍能读取历史 local 快照。已按 local 生成的展示或冻结为 local 的历史分析继续从本机准备输入。

通用表单支持包自定义 `ui:groups`（title/fields/collapsed），按声明顺序展示常用区和折叠区；`ui:visibility` 按同表单字段值条件显示，source_spinors 仅在 auto 模式兼容冻结来源的 spinors。`ui:preview` 指定预览需突出显示的参数；预览 API 返回对应冻结 `options`。这些只改变展示，不跳过原 schema 校验；未声明分组的普通参数对象自动归入常用参数。数组操作使用可辨认文字，固定长度数组可在原 ui:options 禁用添加/删除/排序。

HTML 内联脚本、样式和绘图库，以无同源权的 iframe sandbox 隔离，禁止外部连接；普通运行不依赖网络或主体组件。页面与宿主使用 `fpilot.extension-view.v1` postMessage：read-file 只读清单内 JSON，read-state/save-state 保存最大 64 KiB 有限 JSON，resize 调整高度，failed 回退基础结果，download 交付本机生成的 CSV/JSON/文本/PNG（有限内容、简单文件名，最多 64 MiB）。新增 refresh-view RPC 仅供原分析可更新展示：保存状态后调用既有展示生成接口并刷新记录，不重新运行分析或读取来源；归档/数据集只读展示拒绝更新。每条 RPC 带字符串 id，宿主验证消息来源为当前 iframe，返回 kind=response、同 id 和 value/error。扩展不调用工作台 API，也不读取宿主 DOM；原生单位、映射与计算规则不进入宿主。

通用 API：POST analyses/{id}/presentation 生成；GET presentation/{version}/files/{path} 只读声明文件；GET/PUT presentation/{version}/state 读写独立展示设置。均位于 `/api/extension-host/`。设置每次保存写独立版本，不改原分析来源、选项、产物或科学状态。分析可返回 presentation、presentation_supported、last_checked_at、refresh_message、refresh_busy；界面显示核对进度、完成/错误反馈和最后核对时间。
# 可选的阶段分析模式（2026-10-20）

v2 清单可追加 `analysis_modes`：非空列表，每项包含 `id`、`title`、`stages`、`input_roles`、`evidence`。模式 ID 唯一，各模式阶段不重叠且共同覆盖清单 stages；输入角色引用清单 inputs 中的角色。无此字段时完全沿用原合同。

宿主按本次来源的 stage 选择同一模式；混合模式来源报错。模式筛选输入角色，保留角色原 required 和大小限制；模式证据与清单公共 evidence 合并。上下文返回该模式的有效输入及阶段，检查、预览、冻结和执行采用同一规则。原始完整清单冻结在分析记录，来源、大小/mtime、解释器和预览身份核验不变。请求 schema 不增加业务字段，独立 CLI 仍可从 sources.stage 确定自己的算法。宿主不认识任何扩展 ID 或物理量。

兼容性：旧包不需要更新；声明 analysis_modes 的新包需要此版宿主。协议源码/校验/测试在 main，扩展分支只维护兼容文档与 schema 快照，不整体合并分支。

## 面向计算节点与分析卡的开发路径

计算结果页的后处理入口和画布分析卡共享一套 v2 清单与 CLI。结构草稿还可使用声明了 structure 上下文的包。作者按下面三页准备一个可独立运行的包。

| 页面 | 宿主提供 | 包需要交付 |
| --- | --- | --- |
| 参数 | 选择具体计算运行、核对文件、表单与来源清单 | 声明 contexts、stages、inputs、参数默认值与单位。用可选角色或阶段模式表达不同数据需求 |
| 提交与监控 | 解析选定来源、同服务器大文件复用、选定解释器、运行记录与日志 | doctor 检查环境，check 核对来源和科学适用性，run 仅向本次输出目录写入 |
| 结果 | 展示表格与产物、回看历史配置、比较独立结果、手动登记数据集 | 输出摘要、单位、警告、来源及可下载产物。交互展示从本次结果读取，表格或曲线已足够时可省略展示程序 |

### 最小验收用例

- 文件配对按 `source_id` 和角色确定。三个来源 A、B、C 中只有 A 和 C 有可选文件时，B 的该项仍为空。极化差等操作沿用用户指定的顺序。显式文件失效必须提示重选。
- 只安装待测包，输入同一份原始样本和参数，独立 CLI、单卡和批量中的该卡应得到相同的有效输入和核心数据。删除其他扩展或其输出不影响运行。改动输入或扩展版本后复核预览。
- TB2J 示例用 Wannier90 的选定模型文件与用户参数运行，轨道分解使用原生选项。保留原始编号，缺乏可靠映射时不推断标签。局域轴 PDOS 在本次流程中从结构和投影数据计算坐标轴。两者都不需要先运行另一张卡。
- 缺必要证据和缺附加标签分开测试。展示失败仍可读取已完成的表格及原始数据。覆盖断线后核查原回执、历史结果重开。

工作台扩展的统一交付检查在 extensions 分支运行 `python scripts/package-extensions.py --check` 和 `python -m unittest discover -s tests -p test_workbench_contract.py`。旧报告交接样例仅作历史参考。
