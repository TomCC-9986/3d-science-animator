# 3D 科普 Skill

**3D Science Animator** · 作者　**汤姆CC**

用 Codex 和 Blender 把一个看不见的动作讲清楚。比如，燕尾榫能从上面装进去，为什么从侧面拉不出来？

这个 Skill 可以从选题、口播和配音开始，带你做白模、调材质和灯光，最后检查连续画面并合成视频。已有文案、录音或模型时，也可以从当前进度接着做。

## 安装到 Codex

复制下面这段话，发给 Codex。

```text
请用 $skill-installer 从下面的 GitHub 目录安装 3d-science-animator，保留整个目录和练习素材。
https://github.com/TomCC-9986/3d-science-animator/tree/main/skills/3d-science-animator
如果已安装同名 Skill，先告诉我，不要覆盖。安装后检查 SKILL.md、agents、references、scripts 和 assets 是否齐全。
```

也可以[下载 ZIP](https://github.com/TomCC-9986/3d-science-animator/archive/refs/heads/main.zip)，解压后把 `skills` 下的整个 `3d-science-animator` 文件夹交给 Codex 安装。只复制 `SKILL.md` 会漏掉脚本和工程。

## 试做一个动作

安装后在新对话里发送下面这段话。

```text
用 $3d-science-animator 讲清楚燕尾榫为什么从侧面拉不出来。先用随附的燕尾榫工程副本，固定机位，比较榫头末端宽度为 28 毫米和 16 毫米时，侧向试拉 5 毫米的结果。只看几何阻挡，先别渲染整片。
```

只想看效果，可以在解压后打开 `skills/3d-science-animator/assets/workshop/燕尾榫实操/看对照.html`。页面支持方向键切图。练习包还包含倒角与木纹、金属反光两份 Blender 工程。

## 制作前准备

- 选题和写稿可以先做。建模与渲染需要本机可用的 Blender，随附练习工程使用 Blender 5.2 制作。
- 视频合成和检查使用 FFmpeg、FFprobe 和 Python 3。可以使用后台脚本，也可以连接已有的 Blender MCP。
- 配音可以自己录，也可以使用可用的语音工具。画风样图用于选择光线和质感，结构与尺寸另查实物资料。

[查看完整 Skill](skills/3d-science-animator/SKILL.md) · [练习说明](skills/3d-science-animator/references/workshop.md) · [预览流程](skills/3d-science-animator/references/preview.md)
