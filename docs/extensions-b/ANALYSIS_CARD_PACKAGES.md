# 分析卡开发与验收索引

先阅读 [v2 开发路径](PROTOCOL.md#面向计算节点与分析卡的开发路径)。下表列出本分支六种 v2 扩展的实际交付物和应核对的科学含义。表中列出的结果文件可供人或 AI 阅读；只有消费包明确声明角色的文件才会出现“用此结果继续”。

| 扩展 | 参数页与上游 | 结果与下游 | 重点验收 |
| --- | --- | --- | --- |
| 局域轨道 | 按 VASP 占据、PDOS、Wannier 能级选择对应来源。可选局域轨道参考须核对晶胞、位点和配体几何 | occupation.json、pdos.json、onsite.json 随模式变化；有参考时输出 local-orbital-reference.json；具备 WF 身份证据时输出 wf-identity.json | 保留全局谱与局域成分。PDOS 重心须带积分区间和能量参考。WF 身份报告须区分自旋和模型 |
| TB2J | 从 WF 生产卡继续，核对两次 Wannier 计算，开启轨道分解并选用固定的 wf-identity.json | exchange.json 保留原生交换与轨道贡献，分组展示沿用本次模型和基底 | 错误的 hr/win、通道或 WF 编号应提示重新选源；VASP 局域参考应被识别为错误报告类型 |
| 极化 | 单端点或双端点各有结构与 OUTCAR。双端点的顺序定义差值方向 | polarization.json 保存端点、量子和约化候选，表格使用 C/m² | 文件清单乱序时按来源配对。重复或来源不明的端点应报错。形式极化差仍需路径证据 |
| 压力与 EOS | SCF 或弛豫的多个运行。每个来源有 OUTCAR，结构、INCAR、KPOINTS 按来源选配 | pressure-eos.json 与 CSV 保存逐点证据和拟合资格 | 缺可选文件可继续；重复、陌生来源应明确指出文件角色。截断的离子步不能覆盖最后完整步 |
| 结构对称性 | 单结构或计算的结构文件；配置长度和角度容差 | symmetry.json 与 CSV 记录容差扫描和失败采样点 | 辨别容差稳定区间和偶然识别；几何群不能证明磁有序 |
| 配位畸变 | 按结构选择中心、配体与配位条件 | distortion.json、distortion.csv 保存逐位点指标 | 用已知理想多面体验证数值和位点；不满足配位条件时保留说明 |

局域参考与最终 WF 身份是两种不同用途的报告。从 VASP 的占据或态密度进入 Wannier 阶段时，要先完成位点与轨道基底的对应，不能用轨道标签相似代替模型核对。

开发测试使用各包 tests/ 的独立用例。两包示例见 [生产模板](../../tests/fixtures/report-templates/structure-statistics/README.md) 和 [消费模板](../../tests/fixtures/report-templates/compare-volumes/README.md)。这对夹具只用于开发与回归测试。

## 统一验收

在扩展开发分支使用已登记的开发解释器执行以下命令。

```sh
python scripts/package-extensions.py --check
python -m unittest discover -s tests -p test_workbench_contract.py
```

第一项只读核对发布清单、程序入口、样例文件、报告选项与 ZIP 内容。六种画布扩展统一使用 v2。分发目录另外保留电子结构表征和 PyW90 两个独立命令行工具，按其 v1 入口校验。

第二项在临时目录逐个执行六种扩展的 doctor、缺少输入时的 check，以及有效样例的 check 和 run。验收核对 result.json 的协议、冻结来源与产物实际路径。TB2J 使用包内模拟求解器，验证从输入到原生产物读取的交接；运行环境是否装有正式 TB2J 由 doctor 单独报告。新增工作台扩展时，在同一测试中登记该包的最小有效请求，并补充对应的科学反例。
