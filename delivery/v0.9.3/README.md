# v0.9.3 交付目录

本目录是 v0.9.3 的发布元数据目录，包含校验和、发布 manifest 和发布说明；wheel/sdist 发布包在 GitHub Release，不随 Git 分发。

发布提交：`c95c3bf8b0725018caf744b5b7b6e917d44662f1`
GitHub Release：[v0.9.3](https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.9.3)（Release ID `443739062`）
annotated tag object：`294702066c7ab9c3696bf98473e346d86e9b2f6c`

| 文件 | 用途 |
|---|---|
| `goalanchor-0.9.3-py3-none-any.whl` | GitHub Release 上的正式 wheel（不随 Git 分发） |
| `goalanchor-0.9.3.tar.gz` | GitHub Release 上的正式 sdist（不随 Git 分发） |
| `SHA256SUMS.txt` | wheel/sdist 校验和 |
| `release-manifest.json` | 发布提交、tag、Release、镜像和资产哈希 |
| `release-notes.md` | 发布说明正文 |

资产哈希和 GitHub 状态以 `release-manifest.json` 为唯一来源。

当前资产：

```text
ee23ce3e340c37bdda7516971a93c3e77b1018351dbecd69c2421e17b7542fab  goalanchor-0.9.3-py3-none-any.whl
0641326c799e777563c5871e5414a6ea244e8b4ecc3c8be310b60eaf2a3804df  goalanchor-0.9.3.tar.gz
```

## 校验

发布包从 [GitHub Release](https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.9.3) 下载；下载文件的 SHA-256 应与 `SHA256SUMS.txt` 一致。

## 版本边界

- 版本类型：PATCH，向后兼容；旧 `Workflow` 路径与序列化格式保持可用。
- 原生宿主仍为 `PARTIAL/BOUNDED`；58 项原生场景按证据记录 `NOT_RUN`，不因本版本发布升级为完成。
- Gitee 镜像：`master` 与 `v0.9.3` 标签已于 2026-11-13 与 GitHub 对齐（单向镜像，`git push --mirror` 未使用）；Gitee 的 v0.9.3 Release 页面尚未创建，需要本地没有的 Gitee access token。
