# First Principles Pilot 扩展开发

开发画布后处理扩展请从[原始文件输入与独立分析规范](docs/extensions-b/PROTOCOL.md#面向计算节点与分析卡的开发路径)开始。[六种扩展的验收索引](docs/extensions-b/ANALYSIS_CARD_PACKAGES.md)列出了各自的样例和科学边界。

本分支 `extensions` 是独立扩展的唯一开发入口；主程序在 [main 分支](https://github.com/Kakakit/first-principles-pilot/tree/main)。本分支不包含主体 backend、React 应用、数据库、服务器配置或研究数据。

- [扩展目录与 ZIP 下载](extensions/README.md)：优先选择“工作台 ZIP 导入”的包。
- [扩展源码](resources/extensions/)：独立 CLI、参数、科学处理、展示、测试和许可证。
- [开发测试模板](tests/fixtures/report-templates/structure-statistics/) 与 [协议参考](docs/extensions-b/PROTOCOL.md)。协议以 main 的通用宿主文档为准，此处保留兼容快照。

## 独立开发

```sh
git clone --single-branch --branch extensions https://github.com/Kakakit/first-principles-pilot.git fpilot-extensions
cd fpilot-extensions
```

### 创建并验证第一个扩展

使用已安装 jsonschema 的 Python，在仓库根目录执行

```sh
python scripts/extension_dev.py new ./demo-volume
python scripts/extension_dev.py check ./demo-volume
```

目录名用小写字母开头，允许小写字母、数字、连字符，共 2–80 个字符。已有目录不会覆盖。生成包的版本为 0.1.0。修改清单、scripts/cli.py 和 tests/case.json 后重复 check。用 `--case tests/another.json` 切换包内样本。参数声明见[表单示例](docs/extensions-b/parameter-form.example.json)。

用例的 sources 按顺序提供 kind、stage 和 files（角色到包内相对路径），options 覆盖默认参数，expect.artifacts 列出预期文件，expect.first_row 指定首行需匹配的字段。检查器在临时副本执行 doctor、check、run，核对协议、输入和产物。请仅运行可信代码和小样本，临时目录不提供安全沙箱。无需安装到工作台或连接服务器。生成的示例不进入分发目录。

### 已有扩展

使用已有 Python。只运行所改扩展的独立测试，例如 TB2J：

```sh
python -m unittest discover -s resources/extensions/tb2j/tests -p test_v2.py
python -m unittest discover -s tests -p test_tb2j_display.py
```

仅在修改交互展示时需要 Node。`package-lock.json` 锁定 ECharts、esbuild、tsx 及所需依赖，不依赖主程序的 React/Vite：

```sh
npm ci
npm test
npm run build:tb2j
```

无需修改展示时直接使用包内已有 viewer.html；用户安装扩展不需要 Node。Python 第三方依赖由每个扩展的 README 和 doctor 说明，不自动安装或升级环境。

## 打包与安装

```sh
python scripts/package-extensions.py --extension tb2j
```

仅重建选中扩展的 ZIP，同时更新目录索引；不执行扩展、不发 SSH、不提交任务。省略 --extension 才重建全部扩展。ZIP 位于 extensions/packages，导入工作台“扩展管理”即可；源码目录也可直接导入。导入会生成独立安装副本，修改本分支不改变已安装版本，更新时重新导入。

源码、模板和测试均不导入 backend，不读取工作台数据库，不自行 SSH；宿主只负责普通 JSON 协议、环境、传输与执行。只改扩展时，不构建或回归整套主程序。

## 与 main 的边界

本分支独立提交，不合并整个分支到 main。主体的内置兼容分析现由 main 自有模块提供，不再从旧扩展目录加载；独立扩展只从已导入包运行。main 打包不携带扩展源码、ZIP 或开发模板。旧内置安装入口提示 ZIP／目录导入，已安装包和历史结果保持。

新扩展和后续功能更新只维护本分支，通过 ZIP 或目录导入接入主程序。只有确实需要通用协议能力时，才单独修改 main 的宿主接口，并保留旧扩展兼容；不得添加按扩展 ID 分派的科学算法。

源码从已发布 main 提取，未纳入开发机尚未发布的其他扩展改动。许可遵循各扩展和第三方文件中的原有声明，不重新授权上游项目。


## 独立测试归属

科学算法和展示测试在本分支运行，不进入 main 的默认回归。`npm test` 覆盖 TB2J、EOS 与极化数值展示；极化新旧结果兼容可运行 `python -m unittest discover -s tests -p test_polarization_presentation.py`。这些测试不导入 backend，不要求安装主程序。本轮仅整理测试归属与边界说明，没有重建或更新扩展 ZIP。

检查发布目录时运行 `python scripts/package-extensions.py --check`。六种工作台扩展使用相同的[运行与结果验收](docs/extensions-b/ANALYSIS_CARD_PACKAGES.md#统一验收)。
