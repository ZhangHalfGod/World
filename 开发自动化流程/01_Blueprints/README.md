# UE5 蓝图结构 Demo

## 资源浏览器建议结构

```text
Content/
└── ArrayDemo/
    ├── Blueprints/
    │   ├── BP_TwinArray_<版本标识>     编辑器脚本生成的静态快照
    │   ├── BP_OffsetGrid_<版本标识>    另一份示例快照
    │   └── BP_ArrayBuilder             手工搭建的可调版，可选
    ├── Meshes/                         自有静态网格，可选
    ├── Materials/                      材质及实例，可选
    └── Maps/
        └── L_ArraySandbox              自建空白测试地图，可选
```

[UE5 脚本](../04_UE5/README.md)只尝试创建新快照。它不自动创建地图、材质、可调节点图或游戏逻辑。示例直接引用引擎内置 Cube 和 Cylinder。

## 一个 Actor 如何组织零件

```text
BP_TwinArray
└── 场景根节点                 整体移动及旋转
    ├── ISM · Cube             60 个基座 + 60 个顶盖
    └── ISM · Cylinder         60 个柱身
```

这里把同一路径的网格归到同一个实例化静态网格组件（ISM）。每个实例拥有独立的局部位置、旋转与缩放。组件名字以编辑器实际创建结果为准。需要不同材质的变体时，可扩展为按网格和材质组合分组。单独互动的物件可另建 Actor，使用保留位避开生成区域。

## 可选练习 · 在 Details 面板改数量

手工新建 Actor 蓝图 `BP_ArrayBuilder`，添加一个 Scene 根和两个 ISM 组件，指定 Cube、Cylinder。下面复现双列样例的基础布局。变量勾选 Instance Editable。先做平地双列，再扩展到完整配置。

| 蓝图变量 | 类型 | 初值 | 对应 JSON |
|---|---|---|---|
| RowCount | Integer | 3 | counts[0] |
| SpacingCm | Float | 800 | spacing_cm[0] |
| WidthCm | Float | 1200 | spacing_cm[1] |
| SkipSlots | String Array | 空 | skip |

**Construction Script 的节点顺序**

```text
Construction Script
  → Branch  检查 RowCount 为 1 至 1000，间距和宽度为正
  → True
    → 仅清空本蓝图两个 ISM 的实例（Clear Instances）
    → For Loop   i = 0 … RowCount − 1
      → For Loop   j = 0 … 1
        → 如果 SkipSlots 含字符串 “i:j”，跳过本格
        → X = i × SpacingCm
        → Y = (j − 0.5) × WidthCm
        → Make Transform → Cube.Add Instance      Z=22.5   Scale=(1.8,1.8,0.45)
        → Make Transform → Cylinder.Add Instance  Z=322.5  Scale=(1.2,1.2,5.55)
        → Make Transform → Cube.Add Instance      Z=622.5  Scale=(1.65,1.65,0.45)
```

坐标均为局部厘米。Add Instance 的 World Space 关闭。旋转蓝图整体时，内部柱位跟随。Event Graph 只放需要运行时响应的事件。不要在 Event Tick 循环生成固定布局。

| 人工复测 | 预期 |
|---|---|
| 3 排变 30 排 | 从 6 个模块变成 60 个，共 180 个实例。 |
| 30 排重建两次 | 仍为 180 个实例。 |
| 调回 3 排，保留 0:0 | 剩 5 个模块、15 个实例。手工放置的对象不受影响。 |
| 整体移动，偏航 90 度 | 阵列方向随之旋转，柱距不变。 |

参考 Epic 的 [Construction Script](https://dev.epicgames.com/documentation/en-us/unreal-engine/construction-script-in-unreal-engine) 和 [ISM 组件](https://dev.epicgames.com/documentation/en-us/unreal-engine/instanced-static-mesh-component-in-unreal-engine)。
