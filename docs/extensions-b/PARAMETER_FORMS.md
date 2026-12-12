# 后处理扩展参数表单

后分析卡片和结果页的扩展入口共用一套表单。开发新扩展时，从[参数模板](./parameter-form.example.json)复制 `options_schema` 和 `ui_schema` 到扩展清单，再删去不需要的字段和对应的分组引用。示例是清单片段，不能单独导入。示例中的数值仅用于展示输入方式。

## 页面分工

1. 来源与输入文件由宿主按 `sources`、`inputs` 和计算记录生成。扩展需要其他分析报告时，优先用[项目报告协议](./PROTOCOL.md)的 `ui:projectArtifact` 或 `ui:projectArtifacts`。计算文件沿用来源选择，避免要求用户再输入服务器路径。
2. 分析参数放进 `options_schema.properties`。用 `title` 写清名称和单位，如“能量下限 / eV”。用 `description` 解释参考零点、原子编号、坐标系、空值或默认值的含义。约束和默认值在 schema 声明，保留现有 CLI 字段名和类型。
3. 用 `ui_schema["ui:groups"]` 按操作顺序分组。常用项展开，低频项用 `collapsed: true`。宿主按面板宽度排列普通字段，文件、列表、长文本和多选独占一行。标题在控件上方，说明与报错放在下方。
4. 运行环境、适用性检查、提交和历史由宿主管理，不放入分析选项。

## 选择输入方式

| 输入 | 清单写法 | 模板示例 |
| --- | --- | --- |
| 文本或数字 | `string`、`integer` 或 `number`，需要整行时加 `ui:options.fullWidth: true` | 图题、能量上下限 |
| 是或否 | 顶层普通 `boolean` 有布尔默认值时自动展开。需要独立确认框时指定 `ui:widget: "checkbox"` | 导出数据表 |
| 单选 | `enum` 或带 `const` 和 `title` 的 `oneOf` 默认用下拉框。选项较少时指定 `ui:widget: "radio"` | 小数位数、能量参考 |
| 多选 | `array` 配 `uniqueItems: true`、`items.enum` 和 `ui:widget: "checkboxes"`。元素可改用 `ui:options.source_enum: "elements"` | 分析元素 |
| 等长数值组 | `minItems` 与 `maxItems` 相同，提供完整默认数组。固定方向时关闭增删与排序 | 三维网格 |
| 可增删列表 | `array` 的 `items` 可为字符串、数字或包含多项的对象。按含义选择是否允许排序 | 位点标签 |
| 多行文本 | `ui:widget: "textarea"`，可配置 `ui:options.rows` | 分析备注 |
| 小文件 | 顶层 `string` 配 `format: "data-url"`，用 `ui:options.accept` 提示文件类型。由扩展核验内容 | 补充报告 |

## 兼容与验收

- 普通参数对象未分组时显示“常用参数”。分组漏掉的字段进入“其他参数”，重复字段只显示一次，空组不占空间。可动态增加属性的对象保留 RJSF 原生编辑方式。
- 关联项用 `ui:visibility` 控制显隐。隐藏不清空已填值，也不豁免校验。按需必填请同步声明 JSON Schema 条件，CLI 根据控制项决定是否使用该值。示例只在“手动指定”时要求填写参考能量。
- 来源有元素摘要时显示多选，没有摘要时允许手动添加。不要预选磁性元素或把未设置的确认项当作已确认。
- 发布前分别试用后分析卡片和结果页，检查窄面板、放大字号、长文件名、增删列表、切换后回填和错误定位。用独立测试核对 `request.options` 的键、类型、数组顺序与单位。
