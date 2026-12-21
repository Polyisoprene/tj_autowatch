"""领域异常。

单一职责：只描述"业务上出了什么问题"，不关心是哪个 HTTP 状态码导致的。
这样上层编排可以按业务含义决策（重试 / 放弃 / 提示人工），
而不必到处判断字符串或状态码。
"""


class DomainError(Exception):
    """所有业务异常的基类。"""


class NetworkError(DomainError):
    """网络层失败：连不上、超时、DNS 解析不了等。

    这类失败通常是环境问题（网络断了、代理没配、目标站点挂了），
    跟账号密码无关，必须和「登录被拒绝」区分开，
    否则用户会以为是自己的账号问题。
    """


class ApiError(DomainError):
    """业务接口返回了非 0 code。"""


class CaptchaError(DomainError):
    """验证码获取或识别失败（可重试）。"""


class CredentialsError(DomainError):
    """用户名或密码错误（不可重试）。"""


class ManualActionRequired(DomainError):
    """账号需要在浏览器里完成额外流程（选机构 / 人脸 / 扫码），纯 HTTP 无法继续。"""


class LoginRejected(DomainError):
    """服务端明确拒绝了登录，但没有更细的原因。"""


class SessionInvalid(DomainError):
    """拿到的 token 无法通过会话校验。"""


class PlanNotFound(DomainError):
    """没有找到匹配的培训计划。"""


class CourseNotFound(DomainError):
    """课程或小节不存在。"""


class PlaybackError(DomainError):
    """播放页打不开、解析不出上报 token，或视频时长未知。"""


class RecordRejected(DomainError):
    """服务端拒绝了学时上报。"""