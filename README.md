<p align="center"><img src="packaging/icons/fpilot.svg" alt="First Principles Pilot" width="88" /></p>
<h1 align="center">First Principles Pilot</h1>
<p align="center"><strong>A visual workbench for first-principles calculations.</strong><br />把结构、计算流程、远端任务与结果分析放在同一个工作台。</p>
<p align="center">
  <a href="https://github.com/Kakakit/first-principles-pilot/releases/tag/v1.1.0"><img src="https://img.shields.io/badge/GitHub-Release%20v1.1.0-287965?logo=github" alt="GitHub Releases" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT License" /></a>
  <a href="https://github.com/Kakakit/first-principles-pilot/releases/download/v1.1.0/FPilot-1.1.0-macos-arm64.dmg"><img src="https://img.shields.io/badge/installer-macOS%20Apple%20Silicon-black?logo=apple" alt="macOS Apple Silicon" /></a>
  <a href="https://github.com/Kakakit/first-principles-pilot/releases/download/v1.1.0/FPilot-1.1.0-Windows-x64-Setup.exe"><img src="https://img.shields.io/badge/installer-Windows%20x64-0078D4" alt="Windows x64" /></a>
</p>
<p align="center"><a href="#安装">安装</a> · <a href="#快速上手">快速上手</a> · <a href="#文档">文档</a> · <a href="https://github.com/Kakakit/first-principles-pilot/tree/extensions">扩展</a> · <a href="CONTRIBUTING.md">参与贡献</a></p>

First Principles Pilot（FPilot）面向使用 **VASP、Wannier90 和 HPC 集群**开展材料研究的用户。你可以在本机浏览器中搭建计算流程、编辑输入、选择服务器和任务脚本，跟踪运行记录，并围绕同一份计算来源查看结果和执行后处理。

工作台主要界面为中文。计算程序、赝势与服务器环境由使用者自行提供。工作台负责组织和追踪计算，数值收敛与物理结论仍需按研究问题验证。

## 功能

| 工作环节 | 能做什么 |
| --- | --- |
| **结构与流程** | 导入和编辑晶体结构，查看三维模型，在流程画布中连接计算节点，从已有任务提取独立结构。 |
| **输入配置** | 编辑 VASP 参数与 INCAR 原文、KPOINTS、赝势选择及 Wannier90 投影，预览并冻结实际运行输入。 |
| **远端运行** | 通过系统 OpenSSH 连接服务器，导入 PBS / Slurm 脚本，预览资源与运行目录，提交并记录准确的任务回执。 |
| **计算链与扫描** | 组织阶段依赖、批量结构计算、参数列表和范围扫描，查看各项计算的进度、暂停原因与运行记录。 |
| **结果与分析** | 查看结构、能量、能带、态密度与 Wannier 拟合比较；通过扩展接入更多科学后处理。 |
| **记录与恢复** | 保留输入来源、运行身份和分析关联；自动保存草稿，使用命名检查点、项目快照和回收站恢复工作。 |

一个常见流程可以是：

```mermaid
flowchart LR
    S[晶体结构] --> R[结构优化]
    R --> C[自洽计算]
    C --> B[能带 / 态密度]
    C --> W[Wannier90]
    W --> A[比较与扩展分析]
```

新建项目的计算目录按 `项目目录/阶段编号-名称/本次运行` 保存，例如 `fecr/03-scf/20261223-093000-a1b2/`。从配方创建、导入为新项目和复制为独立项目也使用这个布局。打开或恢复原项目会保留原有目录层级，包括后续追加的计算。已有记录始终按保存的路径读取，不迁移文件。

每次运行有独立的 attempt 记录。任务回执不明时保留 `UNKNOWN` 并核查原回执；新建远端扩展分析优先保存在来源计算项目的 `analyses/` 下，便于计算与分析一一对应。

## 安装

在 [GitHub Release v1.1.0](https://github.com/Kakakit/first-principles-pilot/releases/tag/v1.1.0) 的 **Assets** 中下载对应系统的安装包与 SHA-256 校验文件。安装包内置 Python 和运行依赖，装好后打开 First Principles Pilot 即可进入浏览器工作台。

| 平台 | 安装方式 |
| --- | --- |
| Windows x64 | 下载文件名含 `Windows-x64` 的 `Setup.exe` 并运行。 |
| macOS · Apple Silicon（M 系列） | 下载文件名含 `macos-arm64` 的 `.dmg`，打开后将应用拖入「应用程序」。 |
| Intel Mac / Linux | 可参考下方的[源码运行步骤](#从源码运行)。 |

可用随包提供的 SHA-256 文件校验安装包。安装、更新、数据目录和启动诊断见[安装指南](docs/INSTALLATION.md)。

## 查找历史作业

在顶部「搜索作业号」输入数字，也可以按 **⌘K** 或 **Ctrl+K**。输入 253 查找含这段数字的作业，253xx 匹配以 253 开头的五位号，253* 匹配以 253 开头的任意长度作业号。可以粘贴完整的 25301.server。用方向键选择，按 Enter 跳到原任务，按 Esc 关闭。同号作业请核对项目、节点、服务器和时间。搜索范围为本机工作区中保留的运行记录，不查询服务器队列。

## 登记已有 VASP 计算

在结构优化、SCF、能带、DOS 或 VASP–Wannier 节点的「节点摘要」里，点击「登记已有计算」，选择已登记的服务器，填写单个计算目录的绝对路径，再点「登记并自动核验」。目录内至少需要非空的 INCAR、POSCAR 和 OUTCAR，使用真实路径和普通文件。登记会打开结果页。没有结束证据的记录可以查阅，暂时不能作为下游计算来源。

工作台只读访问原目录，自动在本机保存小型输入副本、文件信息和结果摘要。原路径没有变化但文件已更新时，请在节点摘要点「重新核验或登记其他目录」。重复登记相同版本会打开已有记录。删除工作台节点或记录会保留外部原件。

要继续计算，在同一服务器的新任务中选择这条来源，按正常流程审阅、冻结并提交。所需文件取决于用途，例如优化后的结构需要 CONTCAR，固定电荷密度需要 CHGCAR。工作台不会补造这些科学文件，也不会为历史计算创建作业号或自动重算。

## 快速上手

1. **启动工作台。**首次启动会打开配置清单，项目列表为空。点击「新建项目」，确认工作区根目录和远端项目目录名后再创建。取消或跳过引导不会创建项目。随后可导入 POSCAR 或 CIF 结构。
2. **搭建流程。**添加计算节点，连接结构与计算来源，检查参数和预期继承的文件。
3. **连接服务器。**打开「设置 → 服务器与脚本 → 添加服务器」。首次使用请选「首次配置免密登录」，填写地址、端口、用户名，按需添加跳板机。在系统终端核对地址，按[免密登录说明](docs/submission/SETUP_AND_SCRIPT_ACCEPTANCE.md)选择公钥登记方式。已有 SSH 别名可以直接验证。通过后确认工作目录、导入任务脚本并配置合法的 POTCAR。
4. **预览后运行。**选择服务器、节点和资源，检查冻结输入、脚本与远端目录，再确认本次提交。
5. **查看结果。**在运行记录中分别检查调度状态、程序结束与收敛证据；进入结果页或选择扩展继续分析。

后处理扩展支持本地运行时，若来源服务器未登记分析环境，默认使用工作台的本地 Python。可在「运行位置」切换。读取远端算例仍需要连接来源服务器。仅支持服务器运行的扩展，以及需要在服务器上链接复用大文件的分析，仍需配置对应的服务器环境。

仅浏览结构和编辑草稿无需提交远端任务。关闭浏览器后后台服务可继续运行；停止或更新前，请保存草稿并通过“工作台控制”正常退出。数据目录独立于应用目录，更新应用不会自动迁移旧项目。

## 下载运行文件

在「计算结果 → 文件与日志 → 运行文件」点击文件行的「下载」，或勾选多行后点击「批量下载」。表头复选框和「全选」只选择当前筛选出的可下载文件。「清空」取消勾选。

「下载路径」可选择本机文件夹，也可以填写绝对路径并保存。所有项目共享该设置，默认使用当前用户的 `~/Downloads`。更改路径不移动已完成或已排队的文件。

下载完成后自动按原名保存，CHGCAR 和 WAVECAR 不加扩展名。同名文件添加序号，如 `CHGCAR (1)`。灰底绿环显示进度，核对来源和大小并成功保存后显示 100%。大文件支持暂停后续传，远端大文件下载需要本机和服务器均有 rsync。

## 扩展

后处理扩展独立于主程序开发和分发，入口是同仓库的 **[extensions 分支](https://github.com/Kakakit/first-principles-pilot/tree/extensions)**。下载对应 ZIP 后，在“扩展管理”中导入，选择本地或服务器环境并检查依赖。

扩展可使用独立 Python 环境，分析记录保留实际使用的环境和输入来源。主分支中的旧扩展源码是兼容快照；新版本以扩展分支的说明和清单为准。

## 从源码运行

准备 Node.js 22 和已有的 Python 3.11 解释器。以下 `python` 指你选定的解释器：

```sh
git clone https://github.com/Kakakit/first-principles-pilot.git
cd first-principles-pilot
python -m pip install -r packaging/requirements-runtime.txt
npm ci
npm run build
python launch.py --check
python launch.py
```

前后端开发使用 `npm start`。启动器可通过 `FPILOT_PYTHON` 指定已有解释器；停止、重启与状态检查分别使用 `npm stop`、`npm run restart`、`npm run status`。配置和本机数据不应提交到 Git。

安装包的构建与运行方式见 [源码与打包指南](docs/GITHUB.md)，开发及测试说明见 [CONTRIBUTING.md](CONTRIBUTING.md)。

### 仅追踪已有 VASP 作业

在 **设置 → 任务与监控 → 启动后的后台职责** 选择 **只追踪已有 VASP 作业（PBS / Slurm）**，保存并重启工作台。在“当前监控”核对实际运行模式。此模式针对当前本机工作区的普通 VASP attempt（含链或扫描已提交的 VASP 步骤）。后台按原主机、作业号和运行目录刷新状态；后续节点的自动派发暂停。手动提交仍使用原有审阅入口。

守护进程在运行工作台的机器上持有工作区锁并保存跟踪记录。服务器继续运行原有调度器和 VASP，仅需现有 SSH 账户能查询自己的作业、读取原计算目录。电脑休眠期间调度器照常工作，本机恢复并重连后补查。缺少作业号时核对原目录的 `.job-id`，证据不足时保留待核查状态。锁的范围是同一工作区；另一台机器上的独立副本不共享这把锁。

## 文档

| 主题 | 入口 |
| --- | --- |
| 安装、更新、数据目录与启动诊断 | [安装指南](docs/INSTALLATION.md) |
| 源码运行与打包 | [GitHub 与源码指南](docs/GITHUB.md) |
| SSH、服务器与任务脚本 | [首次配置](docs/submission/SETUP_AND_SCRIPT_ACCEPTANCE.md) |
| 计算提交与运行来源 | [提交流程](docs/submission/ACCEPTANCE.md) |
| VASP 失败分类、历史试匹配与逐项恢复 | [失败处理规则](docs/submission/FAILURE_RULES.md) |
| Wannier 能窗与拟合比较 | [Wannier 工作流](docs/wannier-window/README.md) |
| 扩展开发与环境设置 | [扩展协议](docs/extensions-b/PROTOCOL.md) · [环境配置](docs/extensions-b/ENVIRONMENTS_ACCEPTANCE.md) |
| 自动保存、检查点与恢复 | [保存与恢复](docs/storage/SAVE_RECOVERY_20261028.md) |

版本变化见 [更新记录](CHANGELOG.md)。

## 参与贡献与反馈

欢迎通过 [Issues](https://github.com/Kakakit/first-principles-pilot/issues) 报告问题、讨论功能，或提交 Pull Request 改进代码和文档。请附上软件版本、操作系统、复现步骤及经过脱敏的最小输入；涉及科学结果时注明单位、输入来源和收敛条件。具体流程见 [贡献指南](CONTRIBUTING.md)。

## 许可证与致谢

FPilot 的原创代码采用 **[MIT License](LICENSE)**。仓库中的第三方代码、资源与运行依赖保留各自许可证；安装包附带第三方声明和可用的许可证文本。VASP、POTCAR 及外部计算程序不包含在本项目的许可授权中。

感谢 [pymatgen](https://github.com/materialsproject/pymatgen)、[spglib](https://github.com/spglib/spglib)、[React](https://github.com/facebook/react)、[React Flow](https://github.com/xyflow/xyflow)、[FastAPI](https://github.com/fastapi/fastapi)、[3Dmol.js](https://github.com/3dmol/3Dmol.js) 和 [Apache ECharts](https://github.com/apache/echarts) 等开源项目。
