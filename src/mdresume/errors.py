"""mdresume 的异常类型。"""


class MdResumeError(RuntimeError):
    """可预期的用户侧错误（文件不存在、找不到渲染引擎等），CLI 只打印错误信息而不抛堆栈。"""
