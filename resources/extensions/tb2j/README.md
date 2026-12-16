# TB2J 2.7.0 · 交换参数与轨道分解

勾选「轨道分解」即传入官方 `--orb_decomposition`。选择来源和参数后，预检显示相对于分析输出目录的命令，实际参数保存在 `command.json`。不再读入 WF 身份报告或推断轨道名称。

## 编号与分组

在「手动 WF 分组」按原子、WF 和 orb 编号勾选，输入组名并保存。分组仅影响展示，按原矩阵元素求和。任一端未分组的项单列，矩阵和与总 J 分开核对。原始矩阵和编号见 `orbitals.csv`。WF 取自本次 TB2J 的 `assigned_basis.txt`，无法一一核对时保留原子内 orb 编号，WF 留空。原始基底表可展开查看。编号不代表特定 d 轨道成分。

独立扩展只做输入检查、选项到命令参数的转换和结果整理。数值计算使用[官方 TB2J](https://github.com/mailhexu/TB2J)（BSD-2-Clause），不导入工作台 backend，不自行 SSH，也不提交 PBS/Slurm。服务器执行由通用扩展宿主负责。

## 使用

1. 在扩展管理导入并启用 TB2J。在“服务器默认 Python”登记来源服务器已有 `bin/python` 绝对路径和分析工作区；也可在 TB2J 卡片的“Python 环境 · 默认或单独指定”中，对该主机单独指定 TB2J 环境。选择“使用默认环境”会清除这项覆盖；本地选择及其他服务器分别保存。保存后点击“检查所选环境”，它只运行 doctor，实际导入 TB2J、核对版本与 CLI 能力，不分析或提交任务。缺依赖不会自动停用扩展。无需 activate，不安装或升级环境；调度资源选项可保持折叠。
2. 打开完成的 Wannier attempt 结果页，选择本扩展。默认“服务器运行 · 直接命令行”，默认同来源主机；未登记该主机时先登记，不能自动换到其他服务器。结果页显示选定解释器，修改设置后点击“刷新环境设置”，重新检查或预览。小输入也可选择本地运行，继承本地默认或 TB2J 的本地覆盖；大文件会提示留在服务器运行。
3. SOC 选择一个 `spinors=true` 来源。共线追加同服务器、同 DFT 父 attempt 的另一通道，`.1` 为上自旋、`.2` 为下自旋。界面显示冻结的 seed、父 attempt 和费米能。
4. 每个来源选择 `.win`、`.wout` 和 `seed_hr.dat + seed_centres.xyz`，或 `seed_tb.dat`。`centres` 是可选角色，但选择 hr 时必须提供。文件前缀、完成记录、晶胞、原子顺序、num_wann、自旋模式和两通道兼容性由扩展检查。
5. 默认使用此来源冻结的能量参考。缺少时切换 `manual`，填写绝对费米能（eV）与来源说明；积分下/上界则是相对 E_F 的 eV。不会拿最新草稿或其他计算替代。
6. 磁性元素列出来源冻结 `.win` 中的元素，由用户勾选；缺少旧元数据时可手动填写。磁性元素与从 1 开始的原子序号二选一。填写 k 网格、积分范围/点数、最大距离（默认 9 Å，严格 d < 9）和 TB2J 进程数（默认 1）。官方起步默认值不是收敛推荐。SOC 必须明确选择 `groupby` 并勾选基底确认。未登记环境或缺少文件时仍可编辑参数，检查和执行按钮会说明阻塞原因。
7. 检查选项，预览后点击“按此来源与脚本运行”。宿主把文件复制到独立分析目录，依次执行 doctor → check → run，等待服务器命令结束；不检测调度节点，不请求调度核数，不创建 job ID。

服务器直接执行由通用宿主在独立目录启动一次持久进程；SSH 只等待启动回执，随后读取原进程和结束回执。连接断开不打断分析，原记录不会重复执行。清单 run 超时为 86400 秒。若旧版缺少包装程序退出记录，但保留有效成功 CLI 回执与结果，核对会收集原产物并明确记录退出码未保存；证据不足时仍保留 UNKNOWN。实际结束、超时或断线均不代表数值收敛。

## 参数怎样变成命令

表单 → 冻结请求 JSON → `command_args.argv()` → `subprocess.run(argv)`。
选定 Python 运行 `python -m TB2J.scripts.wann2J`，不调用 PATH 中另一个环境的 `wann2J.py`，不拼接可执行 shell 文本。示意：

```text
/path/to/python -m TB2J.scripts.wann2J --path /analysis/outputs/model --posfile POSCAR --efermi 2.3 --kmesh 5 5 5 --elements Fe --spinor --groupby spin --prefix_spinor spinor --emin -14 --emax 0 --nz 100 --np 1 --output_path /analysis/outputs/TB2J_results
```

标准文件名和 POSCAR 只在输出目录生成，原 Wannier 文件不修改、不重跑。原子顺序按 .win 保留。新 Wannier 配置可选择 `write_hr=true`、`write_xyz=true`；旧 attempt 缺产物会给出具体提示。

