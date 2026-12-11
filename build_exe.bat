@echo off
chcp 65001 >nul
echo 正在安装所需依赖 (Pillow, NumPy, RapidOCR, PyInstaller)...
pip install -r requirements.txt
if errorlevel 1 (
    echo 依赖安装失败，请确认已安装 Python 并勾选了 Add Python to PATH。
    pause
    exit /b 1
)

echo.
echo 正在打包为 Windows 可执行文件 (.exe)...
pyinstaller --noconfirm --onefile --windowed --collect-all rapidocr_onnxruntime --collect-all onnxruntime --name "ImageTextEditor" image_text_editor.py
if errorlevel 1 (
    echo 打包失败，请检查上方错误信息。
    pause
    exit /b 1
)

echo.
echo 打包完成！请前往 dist 文件夹双击运行「ImageTextEditor.exe」。
pause
