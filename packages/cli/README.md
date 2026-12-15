# Fabloom-Plus CLI · @zzqbiv05cx/fabloom

用 Node.js 18.17+ 和 uv 启动 Fabloom-Plus。也可使用带 venv 和 pip 的 Python 3.12+。首次启动需要联网下载按哈希锁定的依赖。

在目标工作区运行候选版，打开 Agent 多选菜单。

```powershell
npx @zzqbiv05cx/fabloom@rc init
```

需要经常使用时可以全局安装。

```powershell
npm install -g @zzqbiv05cx/fabloom@rc
fabloom init
fabloom skills list
fabloom mcp status
```

在目标工作区运行 `fabloom init` 进入多选菜单。检测到的客户端默认勾选，已安装的客户端自动保留。用上下方向键移动、空格勾选、`a` 全选、`n` 清空、回车确认、`Esc` 取消。`fabloom setup <目录> -a opencode,qwen,kiro` 指定目录与客户端。`--all` 安装全部适配器，`--dry-run` 预览变动。`-y` 或非交互环境使用自动检测。对 `imports` 列出的客户端，在各自的 MCP 设置中合并对应片段。重新载入工作区后调用 `fabloom-design`。

`fabloom init <产品目录>` 创建产品。`fabloom doctor --profile core` 检查核心运行环境，`fabloom doctor` 还会检查 KiCad 10 和 KiCad MCP。

更换安装包版本后执行 `fabloom update --dry-run` 和 `fabloom update`。用 `fabloom status` 检查改动，`fabloom repair` 补齐缺失内容，`fabloom uninstall -a cursor` 移除指定客户端。发现冲突时先核对 `conflicts` 中的文件。
