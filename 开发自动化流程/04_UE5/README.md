# UE5 编辑器适配器

本地预览与 UE5 使用同一份配置和 [layout.py](../03_Tools/layout.py)。适配器读取源配置并重新计算，避免误用旧的 layout.json。仅支持静态网格，按路径合并成 ISM，资产使用局部坐标。不会打开、清空、保存或改写任何地图。

配置路径相对于开发自动化流程根目录，例如 `V1.5/scatter.json`。旧调用仍可传唯一的示例文件名，重名时请写明版本。

## V1.5 · 预检区域散布

将下方预检代码中的 `V1.0/array.json` 换成 [V1.5/scatter.json](../V1.5/scatter.json)，预期 100 个模块，159 个圆柱和 6 个立方体。先核对两处手工固定位置，再检查树冠外伸、模型重叠和实际碰撞。每个矩形只约束区域内放置原点的水平距离。[间距对照](../V1.5/scatter_limit.json) 的 tight 区域会提示缺 9 个位置。预检将报告缺额，有实例时仍允许显式生成部分结果，空布局会停止。

## V1.4 · 预检路径排列

将下方预检代码中的 `V1.0/array.json` 换成 [V1.4/path.json](../V1.4/path.json) 或 [V1.4/spline.json](../V1.4/spline.json)。前者预期 21 个立方体，后者预期 57 个立方体和 26 个圆柱。核对整圆没有重复端点，双列第 8 排左侧留空，柱子随高差上升且保持竖直。在空白测试关卡检查内弯间距与碰撞。路径在 Python 中展开，仍然只创建静态 ISM 快照。

## V1.3 · 预检随机变体

将下方预检示例中的 `V1.0/array.json` 换成 [V1.3/variation.json](../V1.3/variation.json)。保持种子 12345 和示例配置不变，预期 11 个位置、28 个实例，按网格分成 18 个立方体和 10 个圆柱。检查两端固定柱、第 6 个空位和柱底高度。适配器重算本地配置，预览中的「复制固定配置」需要粘贴保存到 JSON 才会生效。

## V1.2 · 预检嵌套模块

按下方说明启用插件，将蓝图预检示例里的 `V1.0/array.json` 换成 [V1.2/stack.json](../V1.2/stack.json)。预期为 2 种网格、16 个实例。嵌套模块在 Python 中展开，沿用同一个蓝图快照和 ISM 分组流程。内置尺寸也会核对原始包围盒。若与网格不符，先确认原尺寸与轴心，必要时改用扫描目录。[V1.2/alignment.json](../V1.2/alignment.json) 使用模拟目录，仅供离线预览。

## V1.1 · 从 UE5 扫描一小批真实模型

把整个工具目录复制到可写位置，在测试工程中启用 Python Editor Script Plugin 和 Editor Scripting Utilities。等资产注册表加载完毕。在编辑器 Python 控制台执行下列代码，将示例路径改为本机目录和真实内容子目录。

```python
import runpy
scanner = runpy.run_path(r"D:/Tools/开发自动化流程/04_UE5/scan_assets.py")
scanner["scan"]("/Game/Props/Test")
```

[扫描脚本](scan_assets.py)递归查询指定目录，只加载 StaticMesh。默认上限 250 个，首次建议用 1–3 个。目录为空、资产过多或边界读取失败时停止。它不会改地图或模型。文件写到工具目录的 `V1.1/catalogs/ue_scan.json`，其中保留网格对象路径、局部包围盒、引擎版本，以及可读取的 LOD 数量、LOD0 三角面、材质槽、简单与凸碰撞计数。无法取得的可选计数为 null。碰撞计数不能证明实际通行无误。

默认不覆盖文件。再次完整扫描同一个目录，可传入 `replace=True`。换目录时使用新的输出文件。该版本每次重新读取限定目录，尚未实现增量更新。若需要在另一台电脑离线生成配置，只需同步目录 JSON 与工具文件，资产包仍留在工程内。

**在系统终端运行下面两步。** 先从目录读取 ID，再把示例中的 ID 换成实际输出的完整对象路径。命令从工具根目录启动。单模型示例不会覆盖已有文件。

```powershell
python -B 03_Tools/catalog.py V1.1/catalogs/ue_scan.json
python -B 03_Tools/catalog.py V1.1/catalogs/ue_scan.json --asset "/Game/Props/Test/SM_Post.SM_Post" --example V1.1/trial.json --height 1400
python -B 03_Tools/build.py V1.1/trial.json --open
```

将 `V1.1/trial.json` 和对应目录放回开发机的同一相对位置，下面的 `V1.0/array.json` 替换为 `V1.1/trial.json`。V1.1 预检会比较真实网格与目录中的包围盒。若不匹配，先更新目录并重做离线预览。模拟目录禁止进入蓝图生成流程。

参考 Epic 的 [StaticMesh.get_bounding_box](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/StaticMesh?application_version=5.7) 与 [AssetRegistry](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/AssetRegistry?application_version=5.7)。读取的是静态网格局部包围盒，包含资产的边界扩展。手工更改过的关卡实例轴心和世界位置不在此次扫描范围内。

## 在有 UE5 的电脑上试用蓝图生成

1. 整个目录一起复制。先在独立测试工程启用 Python Editor Script Plugin 和 Editor Scripting Utilities，再打开编辑器的 Python 控制台。先试小阵列。当前工作机没有 UE5，以下步骤待验证。
2. 将路径替换为实际目录，执行以下 Python 代码。预检只查接口、网格和数量，不创建资产。

```python
import runpy
demo = runpy.run_path(r"D:/Tools/开发自动化流程/04_UE5/bake_blueprint.py")
demo["bake"]("V1.0/array.json")
```

3. 核对预检给出的目标目录和网格数量。确认在测试工程后再执行生成。它会尝试编译新蓝图，核对实例数并保存新资产。

```python
demo["bake"]("V1.0/array.json", create=True)
```

4. 在 `/Game/ArrayDemo/Blueprints` 找到新资产，手动拖到空白测试关卡。按 `frame.origin_cm` 设置位置，`frame.yaw_deg` 设置 Yaw，整体缩放 1。对照本地预览检查相对位置。关闭重开后检查 ISM 数量、碰撞和显示。预检通过不代表编译和保存已通过。
5. 第二个例子用 `V1.0/grid.json`。相同布局命中同名资产时会跳过。配置改变后会生成新版本。需要替换时由你决定在关卡里使用哪份，避免两个版本重叠。不要用此脚本覆盖手工资产。

若编辑器 API 或插件不兼容，保留首条错误与 UE 版本。创建过程中失败可能留下未保存或不完整的新资产。检查目标目录后再重试，脚本不会自动删除。快照本身没有可编辑排数的节点图，详见[可调版蓝图结构](../01_Blueprints/README.md)。

接口参考版本为 Epic 的 UE 5.7 Python 文档，包括 [BlueprintEditorLibrary](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/BlueprintEditorLibrary?application_version=5.7)、[SubobjectDataSubsystem](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/SubobjectDataSubsystem?application_version=5.7) 和 [InstancedStaticMeshComponent](https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/InstancedStaticMeshComponent?application_version=5.7)。其他版本需按目标编辑器验证。
