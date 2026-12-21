"""适配器层：端口的具体实现，所有第三方库只允许出现在这一层。

注意：这里刻意不在模块顶层 import 具体实现。
    ddddocr 是可选依赖（装了才能用 OCR 引擎切到 ddddocr），
    如果在 __init__ 里无条件导入，没装 ddddocr 的环境会直接 ImportError，
    打包出来的单文件也会启动失败。

需要什么就显式从子模块导入，例如：
    from auto_watch.adapters.template_ocr import TemplateOcr
"""
