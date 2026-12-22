# NanoForm

NanoForm 保存 Starsector 的源码重建配方。SectorDevGradle（SDG）解析配方 ZIP 和工具依赖，NanoFormRuntime 使用本机游戏文件生成开发 JAR 与源码。

当前配方为 **0.98a-RC8 · Windows · 英文原版 · Java 17**。

## 构建配方

克隆本仓库，安装 JDK 21，在仓库根目录运行以下命令。Linux 和 macOS 使用 `./gradlew`。

```powershell
.\gradlew.bat build
.\gradlew.bat publishToMavenLocal
```

`build` 使用仓库内的 `obf → named` 快照，核对映射格式、游戏版本、入口方法和 SHA-256，再检查打包后的 ZIP。首次下载 Gradle 后，可用 `--offline` 离线打包。`publishToMavenLocal` 供本机的 SDG 工程使用。

| 要找的内容 | 位置 |
| --- | --- |
| 配方 ZIP | `build/recipes/0.98a-RC8-windows-en-base/distributions/` |
| 校验报告 | `build/recipes/0.98a-RC8-windows-en-base/reports/` |
| 工件坐标 | `io.github.nanoforged:starsector-nanoform:0.98a-RC8-windows-0.1.0-SNAPSHOT@zip` |

NanoForge 的 userdev 选择配套的配方版本。独立 SDG 工程可以设置 `starsector.mappings.recipeArtifact`，或用 `starsector.mappings.recipeDirectory` 直接指定本地目录。

## 更新映射

[RC8 配方目录](versions/0.98a-RC8/windows/en-base/) 中的四个文件一起描述这次重建。

| 文件 | 用途 |
| --- | --- |
| [recipe.properties](versions/0.98a-RC8/windows/en-base/recipe.properties) | 游戏版本、平台、语言、修订号与额外工具 |
| [config.json](versions/0.98a-RC8/windows/en-base/config.json) | 合并、重映射、反编译、重编译和源码合并步骤 |
| [mappings-provenance.json](versions/0.98a-RC8/windows/en-base/mappings-provenance.json) | 锁定上游 Maven 坐标、游戏输入与映射摘要 |
| `mappings-named.tiny` | 目录和 ZIP 共用的 Tiny v2 两列快照 |

维护者更新映射时需要访问对应版本的 Intermediary 与 Paragon 工件。

1. 在 Paragon 中复核命名并发布新修订。RC8 选用 `obf-named-intermediary-fallback` 分类器，映射位于 JAR 的 `mappings/mappings.tiny`。
2. 从导出文件的 Tiny 头部移除以制表符和 `sourcesector-` 开头的计数器及迁移记录。保留标准头部、声明和 LF 换行，保存为 `mappings-named.tiny`。
3. 更新来源清单的版本坐标和 SHA-256。`exportSha256` 对应原始导出，`sha256` 对应公开快照，`stableTableSha256` 和 `readableSha256` 对应稳定表和权威可读名。
4. 用下面任一命令复核来源。构建先验证上游文件摘要，再过滤原始导出的头部，逐字节核对快照和 ZIP 中的映射。
5. 在 CoreMod MDK 中运行 `build prepareRunGame` 和 `runGame`，验证重编译和游戏启动。

```powershell
# 指定同时提供两份工件的 Maven 仓库
.\gradlew.bat build '-PmappingRepository=file:///E:/maven/releases/'

# 按顺序查询 Maven Local 和 NanoForged releases
.\gradlew.bat build -PuseRecipeSnapshot=false
```

复核通过后，报告中的 `verifiedIntermediary` 记录使用的 Intermediary 坐标。默认快照构建的该字段为 `null`。

## 发布与维护

默认坐标的版本为 `<游戏版本>-<平台>-<修订>`。非英文基础配方在修订号前增加语言和变体。修改配方本身时递增 `revision`，其他输入分别使用自己的工件版本。

Gradle 模块元数据提供配方 ZIP、`-dependencies` 游戏库和 `-tools` 工具类路径。消费仓库需要保留 `.module`。组织 Maven 的发布命令见[发布指南](https://github.com/NanoForged/SectorDevGradle/blob/master/docs/publishing.md)。

使用 JitPack 时，在 `gradle.properties` 里设置已发布的 `sourcefixArtifact` 完整坐标。构建按仓库 ref 生成版本号，使用子项目名作为 artifactId，并同步更新 ZIP 中的配置和工具能力。

```powershell
python tests/packaging_regression.py
```

回归测试在 `build/packaging-regression/` 中创建独立工程和本地 Maven 仓库，覆盖离线构建、上游摘要校验、内部元数据过滤、路径安全、缺失文件、可复现打包和配置缓存。
