# 原色图文字编辑器 (Windows 桌面版)

## 功能特点
- 打开任意 PNG / JPG / BMP / WebP 图片（自带示例图可直接测试）
- 鼠标框选图片中的文字区域，自动分离前景与背景像素，提取并锁定原图字体颜色与估算字号
- 支持智能边缘插值擦除旧文字（适配纯色与渐变背景），也可切换纯色填充或仅叠加
- 支持吸管取色、微软雅黑/黑体/宋体/楷体等 Windows 系统字体、按住对比原图及高清导出

## 方式一：在 GitHub 上自动编译为 `.exe`（无需本地配置环境）

本压缩包已内置 `.github/workflows/build-exe.yml` 工作流配置：
1. 在 GitHub 上新建一个仓库（Public 或 Private 均可）。
2. 将解压后的**所有文件**（注意包含隐藏文件夹 `.github`）上传并推送到 `main` 分支。
3. 打开仓库顶部的 **Actions** 标签页，等待 `Build Windows EXE` 任务运行完成（约 1 分钟）。
4. 点击该任务底部的 **Artifacts -> ImageTextEditor-Windows-EXE**，即可直接下载编译好的 `ImageTextEditor.exe`。

## 方式二：在本地 Windows 电脑直接运行或打包

1. 确保电脑已安装 **Python 3.10+**（安装时勾选 *Add Python to PATH*）。
2. 解压后直接双击 `build_exe.bat`，即可在 `dist\` 文件夹生成独立的 `.exe` 程序；或执行 `pip install -r requirements.txt && python image_text_editor.py` 直接运行。
