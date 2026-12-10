# agents.md

## 项目概述

`clice-py` 是一个 Python 打包项目，将 [clice](https://docs.clice.io/clice/)（基于 LLVM/Clang 的 C/C++ 语言服务器，由 C++ 编写）的预编译发行包打包为 Python wheel，发布到 PyPI。

- **名称**: `clice-py`
- **上游**: https://github.com/clice-io/clice
- **仓库**: https://github.com/trim21/clice-py
- **许可证**: Apache-2.0

## 项目结构

```
clice-py/
├── scripts/
│   └── sync_version.py  # 同步 project.version 到上游版本
├── build.py              # 自定义 wheel 构建脚本
├── taskfile.yaml         # Task 任务定义（版本发布）
├── readme.md             # 项目说明
└── .github/              # CI/CD 配置
    ├── mergify.yml
    ├── renovate.json
    └── workflows/
        ├── _build_wheels.yaml   # 可复用的 wheel 构建
        ├── auto-tag.yaml        # 合并 PR 后自动打 tag
        ├── lint.yaml            # pre-commit 检查
        ├── release.yaml         # tag 触发 → 构建并发布到 PyPI
        ├── sync-version.yaml    # Renovate PR 中同步 project.version
        └── test.yaml            # 构建并测试 wheel
```

## 工作原理

`build.py` 从 clice 的 GitHub Releases 下载各平台归档（Linux/macOS 是 `.tar.gz`，Windows 是 `.zip`），解开后把整棵树放进 wheel：

- `clice/bin/clice`（Windows 为 `clice.exe`）→ wheel 的 `<pkg>.data/scripts/`，安装后是环境 bin 里的 `clice`；
- `clice/lib/clang/<major>/…` → wheel 的 `<pkg>.data/data/lib/clang/<major>/`，安装后位于环境前缀的 `lib/clang/<major>`；
- 上游同 tag 源码归档里 `docs/**/*.md` → wheel 的 `<pkg>.data/data/share/doc/clice/`，安装后位于环境前缀的 `share/doc/clice/`（只带 Markdown 源码，不带构建出的站点）。

clice 用 clang 的 `GetResourcesPath` 定位资源目录：它会去掉可执行文件所在目录，再拼上 `lib/clang/<major>`。所以安装后 `<prefix>/bin/clice` 对应 `<prefix>/lib/clang/23`，与上游归档里的相对布局一致。

wheel 的 long description（METADATA 里的 `Description`）由两段拼成：本仓库 `readme.md` 的前言，加上上游对应 tag 的 README（`[tool.pack-binary].readme_url` 是带 `{{ version }}` 的模板）。上游 README 里的相对链接（目前只有 logo）会被补成 `raw.githubusercontent.com` 上对应 tag 的绝对地址，因为包索引页面没有仓库里的文件。上游发版时只需改 `context.version`，README 内容自动跟着 tag 走。

### 支持的平台

上游 v1.0.0 发布的发行包与对应 wheel tag：

| 平台     | 架构   | 上游 triple                 | wheel tag                |
|----------|--------|-----------------------------|--------------------------|
| Linux    | x86_64 | x86_64-unknown-linux-gnu    | manylinux_2_17_x86_64    |
| Linux    | arm64  | aarch64-unknown-linux-gnu   | manylinux_2_17_aarch64   |
| macOS    | arm64  | aarch64-apple-darwin        | macosx_13_0_arm64        |
| macOS    | x86_64 | x86_64-apple-darwin         | macosx_13_0_x86_64       |
| Windows  | x86_64 | x86_64-w64-mingw32          | win_amd64                |
| Windows  | arm64  | aarch64-w64-mingw32         | win_arm64                |

glibc 下限来自实测：x86_64 二进制最高要求 `GLIBC_2.16`（→ manylinux_2_17），aarch64 最高 `GLIBC_2.17`；macOS 的 `LC_BUILD_VERSION` 是 13.0（`--macos_minimum_os=13.0`）。

## 构建

```bash
python build.py
```

构建产物输出到 `dist/` 目录，wheel 命名格式：`clice_py-{version}-py3-none-{tag}.whl`

## 配置说明

所有打包配置位于 `pyproject.toml` 的 `[tool.pack-binary]` 段：

- `cmd`: 归档内的顶层目录名，也是命令名（`clice`）
- `readme_url`: 上游 README 的 URL 模板，构建时按 `context.version` 渲染
- `source_url`: 上游源码归档的 URL 模板，从中取该 tag 的 `docs/**/*.md`
- `context.version`: clice 上游版本号
- `project`: 最终 wheel 的 PyPI 项目元数据（名称、版本、描述、作者等）
- `target`: 各平台下载 URL 模板和 wheel tag

## CI/CD 自动化

### 上游更新 → 自动发版流程

1. **Renovate** 检测 `clice-io/clice` 上游新 release → 自动创建 PR 更新 `context.version`
2. **sync-version** workflow 调用 `scripts/sync_version.py` 自动同步 `project.version`（格式为 `{upstream}.0`）
3. **Mergify** 检测到 `ci:auto-merge` 标签 + CI 通过 → 自动 squash merge
4. **auto-tag** workflow 在 PR 合并到 master 后自动创建 `v{project.version}` tag（使用 PAT 推送以触发 release）
5. **release** workflow 由 tag 触发 → 构建 wheel 并发布到 PyPI

## 发布流程

使用 Task 进行手动版本发布：

```bash
task bump
```

该命令会：

1. 提交 `pyproject.toml` 的修改
2. 创建带 `v` 前缀的 git tag
3. 推送到远程仓库

## 技术栈

- **Python 3.12** (构建环境)
- **依赖**: httpx, pydantic, jinja2
- **包管理器**: uv
- **任务运行器**: Task (go-task)
